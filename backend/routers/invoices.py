"""Vendor invoices: public submission link -> automatic verification ->
approval -> accounting notified -> paid. Every step is written to
hr_invoice_events with who did it (the approver ID is also on the invoice)."""
import base64
import hmac
import html
import logging
import os
import re
import secrets
from urllib.parse import quote
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query

import email_service
from auth import require_permission
from database import maybe_single_data, supabase
from invoice_check import extract_fields, extract_text, verify
from auth import get_current_user
from workflow_log import record_step
from models import EmployeeBillSubmit, FinalSignoff, InvoiceDecision, InvoicePay, InvoiceSubmit, OnboardingUpload, PhotoshootBill, RerouteHod

router = APIRouter(prefix="/api/invoices", tags=["invoices"])
log = logging.getLogger("invoices")

BUCKET = "invoice-documents"
MAX_UPLOAD_BYTES = 3 * 1024 * 1024  # base64 inflates ~33%; Vercel caps a request body at 4.5 MB
ALLOWED_TYPES = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s.]{1,255}(?:\.[^@\s.]{1,63}){1,8}$")  # no overlapping quantifiers: linear time
# Who hears about approvals/rejections. Falls back to the HR notify address
# so nothing is silently dropped if no accounting inbox has been set.
ACCOUNTING_EMAIL = os.environ.get("INVOICE_ACCOUNTING_EMAIL") or email_service.HR_NOTIFY_EMAIL

STATUS_LABEL = {
    "pending_verification": "Awaiting verification",
    "verification_rejected": "Verification rejected",
    "verified": "Verified, awaiting approval",
    "hod_approved": "Approved by the HOD, awaiting Accounts",
    "approved": "Approved, payment pending",
    "rejected": "Rejected",
    "paid": "Paid",
}


APP_URL = os.environ.get("APP_URL", "https://jade-hr.vercel.app")
FINAL_APPROVER_EMAIL = os.environ.get("INVOICE_FINAL_APPROVER_EMAIL", "")


def _label(inv: dict) -> str:
    """Status text for people. Vendor bills routed to a HOD show the extra stages."""
    if inv.get("hod_id") and inv["status"] == "approved":
        return "Paid" if inv.get("paid_at") else ("Approved, payment pending" if inv.get("final_signoff_at") else "Approved by Accounts, awaiting final sign-off")
    return STATUS_LABEL[inv["status"]]


def _chain(inv: dict) -> bool:
    """True for vendor bills routed to a HOD: they need HOD -> Accounts -> final sign-off before payment."""
    return bool(inv.get("hod_id"))


def _fully_approved_at(inv: dict) -> str | None:
    return inv.get("final_signoff_at") if _chain(inv) else inv.get("approved_at")


def _days_to_approval(inv: dict) -> int | None:
    done, start = _fully_approved_at(inv), inv.get("submitted_at")
    if not done or not start:
        return None
    try:
        return (datetime.fromisoformat(done) - datetime.fromisoformat(start)).days
    except ValueError:
        return None


def _final_approver_email() -> str:
    if FINAL_APPROVER_EMAIL:
        return FINAL_APPROVER_EMAIL
    try:
        rows = (supabase.table("hr_employees").select("email").eq("is_active", True).ilike("first_name", "nehal%").execute().data or [])
        for r in rows:
            if r.get("email"):
                return r["email"]
    except Exception:
        pass
    return ACCOUNTING_EMAIL


# Owner decision 2026-12-16: these logins (jadehr, Nehal, Nimit 14456) can do every stage of a vendor bill (HOD, Accounts approval,
# final sign-off, payment), including several stages of the same bill. Nobody else gets this.
# That includes bills they submitted themselves (_not_own is skipped for them).
INVOICE_ALL_STAGES_CODES = {"jadehr", "nehal", "14456"}   # 14456 = Nimit


def _all_stages(user: dict) -> bool:
    return str(user.get("employee_code") or "").lower() in INVOICE_ALL_STAGES_CODES


def _is_final_approver(user: dict) -> bool:
    """The logged-in user is the person who gives the final sign-off (matched by email, same rule as the emailed link)."""
    if _all_stages(user):
        return True
    mine = (user.get("email") or "").strip().lower()
    return bool(mine) and mine == _final_approver_email().strip().lower()


def _stages(inv: dict) -> list[dict]:
    """Plain progress steps for the vendor's tracking page: {label, state: done|current|pending|stopped, at}. No internal ids."""
    st, chain = inv.get("status"), _chain(inv)
    stopped = st in ("rejected", "verification_rejected")
    if chain:
        steps = [
            ("Submitted", True, inv.get("submitted_at")),
            ("Verified", st not in ("pending_verification", "verification_rejected"), None),
            ("Approved by the department head", bool(inv.get("hod_approved_at")), inv.get("hod_approved_at")),
            ("Approved by Accounts", st in ("approved", "paid"), inv.get("approved_at")),
            ("Final sign-off", bool(inv.get("final_signoff_at")), inv.get("final_signoff_at")),
            ("Paid", st == "paid", inv.get("paid_at")),
        ]
    else:
        steps = [("Submitted", True, inv.get("submitted_at")), ("Verified", st not in ("pending_verification", "verification_rejected"), None),
                 ("Approved", st in ("approved", "paid"), inv.get("approved_at")), ("Paid", st == "paid", inv.get("paid_at"))]
    out, found_open = [], False
    for label, done, at in steps:
        if done:
            out.append({"label": label, "state": "done", "at": at})
        elif not found_open:
            found_open = True
            out.append({"label": "Not approved" if stopped else label, "state": "stopped" if stopped else "current", "at": None})
        else:
            out.append({"label": label, "state": "pending", "at": None})
    return out


def _bill_no(inv: dict) -> str:
    """The bill's proper number, JADE-INV-<year>-<reference>, e.g. JADE-INV-2026-5011. Derived from the system reference
    (no stored column), so it never changes and old bills get one too. The vendor's own invoice number is a separate field."""
    year = str(inv.get("submitted_at") or datetime.now(timezone.utc).isoformat())[:4]
    return f"JADE-INV-{year}-{inv['reference_no']}"


def _ref_from(text: str) -> int:
    """Accepts 5011, #5011 or JADE-INV-2026-5011 (what a vendor copies from an email or the page)."""
    m = re.search(r"(\d+)\s*$", str(text).strip())
    if not m:
        raise HTTPException(status_code=404, detail="No invoice found for that reference and email")
    return int(m.group(1))


def _vendor_update(inv: dict, subject: str, line: str) -> None:
    """A short progress email to the vendor (vendor bills only; employees follow My reimbursements)."""
    if _is_employee_bill(inv) or ((inv.get("extracted") or {}).get("submitter") or {}).get("kind") == "photoshoot_bill":
        return
    ref, email = inv.get("reference_no"), inv.get("vendor_email") or ""
    _mail(email, f"{subject} ({_bill_no(inv)})", [f"Hello {inv['vendor_name']},", "", line, "",
                                             f"Track it any time: {APP_URL}/invoices/submit?ref={ref}&email={quote(email)}"])


def _log(invoice_id: str, action: str, actor: dict | None, note: str = "") -> None:
    try:
        supabase.table("hr_invoice_events").insert({
            "invoice_id": invoice_id, "action": action, "note": note,
            "actor_id": actor["id"] if actor else None,
            "actor_label": (f"{actor.get('first_name', '')} {actor.get('last_name') or ''}".strip() if actor else "System / vendor"),
        }).execute()
    except Exception:
        pass  # the audit log must never block the workflow step itself


def _mail(to: str, subject: str, lines: list[str]) -> None:
    if not to:
        return
    text = "\n".join(lines)
    body = "".join(f"<p>{html.escape(ln)}</p>" if ln else "" for ln in lines)
    try:
        email_service.send_email_detailed(to, subject, text, kind="invoice", html=body)
    except Exception:
        pass


def _summary(inv: dict) -> list[str]:
    return [
        f"Vendor: {inv['vendor_name']}",
        f"Invoice: {inv['invoice_number']} ({_bill_no(inv)})",
        f"Amount: {float(inv['amount']):,.2f}",
    ]


def _signed_url(path: str | None) -> str | None:
    if not path:
        return None
    try:
        resp = supabase.storage.from_(BUCKET).create_signed_url(path, 3600)
        return resp.get("signedURL") or resp.get("signed_url")
    except Exception:
        return None


def _download_url(path: str | None, inv: dict) -> str | None:
    """Same file, but the browser saves it (named after the bill) instead of showing it."""
    if not path:
        return None
    ext = path.rsplit(".", 1)[-1] if "." in path else "pdf"
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{_bill_no(inv)}-{inv.get('vendor_name', '')}-{inv.get('invoice_number', '')}").strip("_")[:90]
    try:
        resp = supabase.storage.from_(BUCKET).create_signed_url(path, 3600, {"download": f"{stem}.{ext}"})
        return resp.get("signedURL") or resp.get("signed_url")
    except Exception:
        return None


# ── Public: vendor submission ───────────────────────────────────────────────


def _sniff(data: bytes) -> str | None:
    """The file's real type from its first bytes. The declared content-type is client-supplied and never trusted."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _claim_attachment(path: str) -> None:
    """One uploaded file belongs to one bill: stops a path being re-attached to a second submission."""
    if supabase.table("hr_invoices").select("id").eq("attachment_path", path).limit(1).execute().data:
        raise HTTPException(status_code=400, detail="This file is already attached to another bill. Please upload it again.")


@router.post("/upload")
def upload_attachment(body: OnboardingUpload):
    """Public — vendors have no login. One file per call, PDF or image."""
    if body.content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail="Please attach a PDF, PNG, JPG or WEBP file")
    try:
        data = base64.b64decode(body.content_base64.split(",", 1)[-1])
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid file data")
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="File must be under 3MB")
    real = _sniff(data)   # trust the bytes, not the label or the file extension (a renamed .png is fine; an .exe or .html is not)
    if not real:
        raise HTTPException(status_code=400, detail="That file does not look like a real PDF or image. Please attach the original bill.")
    now = datetime.now(timezone.utc)
    path = f"{now.strftime('%Y%m%d_%H%M%S')}_{secrets.randbelow(9 * 10**15) + 10**15}.{ALLOWED_TYPES[real]}"  # unguessable
    try:
        supabase.storage.from_(BUCKET).upload(path, data, {"content-type": real})
    except Exception as e:
        log.error("invoice attachment upload failed: %s", repr(e)[:600])
        # Most likely the invoice-documents bucket doesn't exist yet (sql/081 not applied).
        raise HTTPException(status_code=503, detail="Invoice submission isn't open yet. Please try again later or contact JADE accounts.")
    return {"path": path, "content_type": real}


@router.post("/submit")
def submit_invoice(body: InvoiceSubmit):
    name, email, phone = body.vendor_name.strip(), body.vendor_email.strip().lower(), body.vendor_phone.strip()
    number = body.invoice_number.strip()
    if not (name and phone and number):
        raise HTTPException(status_code=400, detail="Vendor name, phone and invoice number are required")
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Enter a valid email address")
    if not (0 < body.amount < 1_000_000_000):
        raise HTTPException(status_code=400, detail="Enter a valid amount")
    if not re.fullmatch(r"[0-9]{8}_[0-9]{6}_[0-9]+\.(pdf|png|jpg|webp)", body.attachment_path):
        raise HTTPException(status_code=400, detail="Attach the invoice (PDF or image) before submitting")
    hod = _find_hod(body.hod_id)
    _claim_attachment(body.attachment_path)

    ext = body.attachment_path.rsplit(".", 1)[-1]
    content_type = {v: k for k, v in ALLOWED_TYPES.items()}[ext]
    try:
        data = supabase.storage.from_(BUCKET).download(body.attachment_path)
    except Exception:
        raise HTTPException(status_code=400, detail="The attachment could not be found — please upload it again")

    text = extract_text(data, content_type)
    # Compared in Python: ilike treats "_" and "%" in an invoice number as wildcards.
    same_vendor = (
        supabase.table("hr_invoices").select("invoice_number")
        .eq("vendor_email", email).not_.in_("status", ["verification_rejected", "rejected"]).execute().data or []
    )
    dup = [r for r in same_vendor if r["invoice_number"].strip().lower() == number.lower()]
    outcome = verify(number, body.amount, text, has_attachment=True, duplicate=bool(dup))
    status = {"passed": "verified", "rejected": "verification_rejected", "manual": "pending_verification"}[outcome["result"]]
    failed = "; ".join(c["detail"] for c in outcome["checks"] if not c["ok"])

    extracted = extract_fields(text)
    extracted["submitter"] = {"name": name, "email": email, "phone": phone}
    row = {
        "vendor_name": name, "vendor_email": email, "vendor_phone": phone, "invoice_number": number,
        "amount": body.amount, "invoice_date": body.invoice_date.isoformat() if body.invoice_date else None,
        "bill_details": body.bill_details.strip(), "attachment_path": body.attachment_path,
        "attachment_type": content_type, "extracted": extracted, "status": status,
        "verification_source": "auto", "verification_checks": outcome["checks"],
        "verification_note": failed if status == "verification_rejected" else "",
        "hod_id": hod["id"],
    }
    try:
        inv = supabase.table("hr_invoices").insert(row).execute().data[0]
    except Exception as e:
        log.error("invoice insert failed: %s", repr(e)[:600])
        raise HTTPException(status_code=503, detail="Invoice submission isn't open yet. Please try again later or contact JADE accounts.")
    _log(inv["id"], "submitted", None, f"Auto-verification: {outcome['result']}" + (f" ({failed})" if failed else ""))

    ref = inv["reference_no"]
    bn = _bill_no(inv)
    if status == "verification_rejected":
        _mail(email, f"Invoice {number} could not be verified ({bn})",
              [f"Hello {name},", "", f"We could not verify invoice {number} ({bn}).", f"Reason: {failed}", "",
               "Please check the details and submit it again from the same link."])
    else:
        _mail(email, f"Invoice {number} received ({bn})",
              [f"Hello {name},", "", f"We have received invoice {number} for {body.amount:,.2f}.",
               f"Your bill number is {bn}. Keep it: you need it, with this email address, to track the bill.", f"Track it any time: {APP_URL}/invoices/submit?ref={ref}&email={quote(email)}"])
        if status == "verified":
            _notify_hod(inv, hod)
    return {"reference_no": ref, "bill_no": bn, "status": status, "status_label": STATUS_LABEL[status], "reason": failed if status == "verification_rejected" else ""}


def _hod_ids() -> set[str]:
    """Who can approve a vendor bill as department head: the named list kept on Invoices > Bill approvers (hr_employees.invoice_hod).
    Head-office HODs for now (HR meeting, 16 Dec 2026); store managers are added there later. The final approver (Nehal) is never
    a HOD, so the chain keeps two different people."""
    final = _final_approver_email().strip().lower()
    try:
        emps = supabase.table("hr_employees").select("id,email,is_active,invoice_hod").execute().data or []
    except Exception as e:
        # The database in use does not have sql/112 yet (e.g. the office server after a failback). Do not take the vendor form down:
        # fall back to the head-office HODs picked by the HRMS rule that seeded the list, and say so in the log.
        log.error("hr_employees.invoice_hod is unavailable (%s): using the head-office HOD rule until sql/112 is applied", repr(e)[:200])
        return _fallback_hq_hod_ids(final)
    return {e["id"] for e in emps if e.get("invoice_hod") and e.get("is_active") and (e.get("email") or "").strip().lower() != final}


def _fallback_hq_hod_ids(final_email: str) -> set[str]:
    """The seed rule from sql/112: head-of-department flag or somebody's reporting manager, head office only, never the final approver."""
    profs = supabase.table("hr_employee_profile").select("employee_id,head_of_department,reporting_to_id").execute().data or []
    ids = {p["employee_id"] for p in profs if p.get("head_of_department")} | {p["reporting_to_id"] for p in profs if p.get("reporting_to_id")}
    emps = supabase.table("hr_employees").select("id,email,is_active,location").execute().data or []
    return {e["id"] for e in emps if e["id"] in ids and e.get("is_active") and e.get("location") == "Madhu Estate, Mumbai"
            and (e.get("email") or "").strip().lower() != final_email}


def _find_hod(hod_id: str | None) -> dict:
    if not hod_id:
        raise HTTPException(status_code=400, detail="Choose the department head this bill is for")
    emp = maybe_single_data(supabase.table("hr_employees").select("id,first_name,last_name,email,is_active").eq("id", hod_id).maybe_single().execute())
    if not emp or not emp.get("is_active") or hod_id not in _hod_ids():
        raise HTTPException(status_code=400, detail="Choose the department head this bill is for")
    return emp


def _notify_hod(inv: dict, hod: dict) -> None:
    """Tell the routed HOD a bill is waiting. Sent once the bill is verified (not while it is waiting on verification)."""
    if hod.get("email"):
        _mail(hod["email"], f"Vendor bill for your approval: {inv['vendor_name']}, {float(inv['amount']):,.2f} ({_bill_no(inv)})",
              [f"Hello {hod.get('first_name', '')},", "", *_summary(inv),
               "", f"Open the HRMS and go to Bills to approve ({APP_URL}/employee/bill-approvals) to approve or reject it."])


@router.get("/hods")
def list_hods():
    """Public: the dropdown on the vendor form. Name, department and the store/office they work at (so three Retail managers can be told apart)."""
    emps = supabase.table("hr_employees").select("id,first_name,last_name,department,location").eq("is_active", True).execute().data or []
    heads = _hod_ids()
    out = [{"id": e["id"], "name": f"{e['first_name']} {e.get('last_name') or ''}".strip(), "department": e.get("department") or "", "location": e.get("location") or ""}
           for e in emps if e["id"] in heads]
    return sorted(out, key=lambda h: (h["department"].lower(), h["location"].lower(), h["name"].lower()))


@router.get("/track")
def track_invoice(reference_no: str = Query(...), email: str = Query(...)):
    """Public — a vendor checks progress with the reference number AND the
    email they submitted with (so refs can't be enumerated by strangers)."""
    row = maybe_single_data(
        supabase.table("hr_invoices")
        .select("reference_no,invoice_number,amount,status,verification_note,decision_note,submitted_at,approved_at,paid_at,payment_ref,vendor_email,hod_id,hod_approved_at,final_signoff_at,extracted")
        .eq("reference_no", _ref_from(reference_no)).maybe_single().execute()
    )
    kind = ((row or {}).get("extracted") or {}).get("submitter", {}).get("kind")
    # Employee and photoshoot bills are never shown here: references are sequential and staff emails are easy to know.
    if not row or kind in ("employee_bill", "photoshoot_bill") or row["vendor_email"].lower() != email.strip().lower():
        raise HTTPException(status_code=404, detail="No invoice found for that reference and email")
    row.pop("vendor_email")
    row.pop("extracted", None)
    row["bill_no"] = _bill_no(row)
    row["status_label"] = _label(row)
    row["stages"] = _stages(row)
    row["approved_on"] = _fully_approved_at(row)
    row["days_to_approval"] = _days_to_approval(row)
    row["utr"] = row["payment_ref"] if row["status"] == "paid" else ""   # the vendor can verify the payment themselves
    for k in ("hod_id", "final_signoff_at", "payment_ref"):
        row.pop(k, None)
    return row


# ── Employee bills: any logged-in employee submits, HR reviews and approves ───────────────
# Stored in hr_invoices (no schema change): the employee is the "vendor" (their own email) and
# extracted.submitter carries employee_id / kind="employee_bill" / category. HR uses the same
# verify -> approve -> pay screens as vendor invoices.

# Same five options as the Zoho "Expense Voucher Submission" form's "Type of submission".
SUBMISSION_TYPES = ["Petty cash expense", "Advance to self / vendor / supplier", "Vendor bill submission for payment",
                    "For approval only - no immediate payment to be made", "Expense against Happay Card advances"]
BILL_CATEGORIES = ["Travel", "Meals", "Fuel", "Courier", "Stationery", "Repairs", "Client entertainment", "Photoshoot", "Other"]


def _who(inv: dict) -> str:
    """Name to greet: the employee for employee bills, otherwise the vendor."""
    sub = (inv.get("extracted") or {}).get("submitter") or {}
    return (sub.get("name") if sub.get("kind") in ("employee_bill", "photoshoot_bill") else None) or inv["vendor_name"]


def _is_employee_bill(inv: dict) -> bool:
    return ((inv.get("extracted") or {}).get("submitter") or {}).get("kind") == "employee_bill"


@router.post("/mine")
def submit_employee_bill(body: EmployeeBillSubmit, user: dict = Depends(get_current_user)):
    merchant = body.merchant.strip()
    if not merchant:
        raise HTTPException(status_code=400, detail="Enter who the bill is from")
    if not (0 < body.amount < 10_000_000):
        raise HTTPException(status_code=400, detail="Enter a valid amount")
    if not re.fullmatch(r"[0-9]{8}_[0-9]{6}_[0-9]+\.(pdf|png|jpg|webp)", body.attachment_path):
        raise HTTPException(status_code=400, detail="Attach the bill (PDF or photo) before submitting")
    if body.bill_date and body.bill_date > (datetime.now(timezone.utc) + timedelta(days=1)).date():
        raise HTTPException(status_code=400, detail="The bill date is in the future. Check the date on the bill.")
    category = body.category if body.category in BILL_CATEGORIES else "Other"
    if body.submission_type and body.submission_type not in SUBMISSION_TYPES:
        raise HTTPException(status_code=400, detail="Choose the type of submission from the list")
    _claim_attachment(body.attachment_path)
    ext = body.attachment_path.rsplit(".", 1)[-1]
    content_type = {v: k for k, v in ALLOWED_TYPES.items()}[ext]
    try:
        data = supabase.storage.from_(BUCKET).download(body.attachment_path)
    except Exception:
        raise HTTPException(status_code=400, detail="The attachment could not be found, please upload it again")

    emp_name = f"{user.get('first_name', '')} {user.get('last_name') or ''}".strip()
    emp_email = (user.get("email") or "").strip().lower()
    typed_number = bool(body.bill_number.strip())
    number = body.bill_number.strip() or f"EMP-{datetime.now(timezone.utc).strftime('%y%m%d')}-{body.attachment_path.split('_')[1]}"
    text = extract_text(data, content_type)

    mine = (supabase.table("hr_invoices").select("invoice_number,amount,invoice_date,vendor_name,extracted")
            .eq("extracted->submitter->>employee_id", user["id"]).not_.in_("status", ["verification_rejected", "rejected"]).execute().data or [])
    mine = [r for r in mine if _is_employee_bill(r)]
    dup = [r for r in mine if (body.bill_number.strip() and r["invoice_number"].strip().lower() == number.lower())
           or (abs(float(r["amount"]) - body.amount) < 0.01 and str(r.get("invoice_date") or "") == str(body.bill_date or "")
               and r["vendor_name"].strip().lower() == merchant.lower())]
    outcome = verify(number, body.amount, text, has_attachment=True, duplicate=bool(dup), check_number=typed_number)
    # Employees are never bounced by the automatic check: only a clean pass skips straight to "awaiting approval".
    status = "verified" if outcome["result"] == "passed" else "pending_verification"
    flagged = "; ".join(c["detail"] for c in outcome["checks"] if not c["ok"])
    flagged = flagged.replace("This vendor already submitted this invoice number", "You already submitted this bill (possible duplicate)")

    extracted = extract_fields(text)
    extracted["submitter"] = {"kind": "employee_bill", "employee_id": user["id"], "employee_code": user.get("employee_code"),
                              "name": emp_name, "email": emp_email, "phone": user.get("phone") or "", "category": category,
                              "submission_type": body.submission_type, "possible_duplicate": bool(dup)}
    row = {
        "vendor_name": merchant, "vendor_email": emp_email or f"{user['id']}@no-email.invalid", "vendor_phone": user.get("phone") or "",
        "invoice_number": number, "amount": body.amount, "invoice_date": body.bill_date.isoformat() if body.bill_date else None,
        "bill_details": f"[{category}{' · ' + body.submission_type if body.submission_type else ''}] {body.bill_details.strip()}".strip(), "attachment_path": body.attachment_path,
        "attachment_type": content_type, "extracted": extracted, "status": status, "verification_source": "auto",
        "verification_checks": outcome["checks"], "verification_note": flagged,
    }
    try:
        inv = supabase.table("hr_invoices").insert(row).execute().data[0]
    except Exception as e:
        log.error("employee bill insert failed: %s", repr(e)[:600])
        raise HTTPException(status_code=503, detail="Bill submission isn't open yet. Please try again later or contact HR.")
    _log(inv["id"], "submitted", user, f"Employee bill ({category}). Auto-check: {outcome['result']}" + (f" ({flagged})" if flagged else ""))
    ref = inv["reference_no"]
    bn = _bill_no(inv)
    _mail(emp_email, f"Bill received ({bn})",
          [f"Hello {user.get('first_name', '')},", "", f"HR has received your bill from {merchant} for {body.amount:,.2f}.",
           f"Your bill number is {bn}. You can follow it under My reimbursements; you will get an email when HR decides."])
    _mail(ACCOUNTING_EMAIL, f"Employee bill to review: {emp_name}, {body.amount:,.2f} ({bn})",
          [f"{emp_name} submitted a bill from {merchant} ({category}) for {body.amount:,.2f}.",
           f"Auto-check: {outcome['result']}" + (f". Flagged: {flagged}" if flagged else ""), "Review it under Invoices in the HR console."])
    return {"reference_no": ref, "bill_no": bn, "status": status, "status_label": STATUS_LABEL[status], "flagged": flagged}


@router.get("/mine")
def my_bills(user: dict = Depends(get_current_user)):
    rows = (supabase.table("hr_invoices")
            .select("id,reference_no,vendor_name,invoice_number,amount,invoice_date,bill_details,status,verification_note,decision_note,submitted_at,approved_at,paid_at,payment_ref,extracted")
            .eq("extracted->submitter->>employee_id", user["id"]).order("submitted_at", desc=True).limit(200).execute().data or [])
    out = []
    for r in rows:
        if not _is_employee_bill(r):
            continue
        r["category"] = r["extracted"]["submitter"].get("category", "Other")
        r["status_label"] = STATUS_LABEL[r["status"]]
        r["bill_no"] = _bill_no(r)
        r.pop("extracted")
        out.append(r)
    return out


@router.get("/categories")
def bill_categories(user: dict = Depends(get_current_user)):
    return BILL_CATEGORIES


@router.get("/submission-types")
def bill_submission_types(user: dict = Depends(get_current_user)):
    return SUBMISSION_TYPES


# ── Accounting side ─────────────────────────────────────────────────────────

LIST_COLS = "id,reference_no,vendor_name,vendor_email,invoice_number,amount,invoice_date,status,submitted_at,extracted,attachment_type,approved_at,paid_at,payment_ref,hod_id,hod_approved_at,final_signoff_at"


def _hod_names(rows: list[dict]) -> dict:
    ids = list({r["hod_id"] for r in rows if r.get("hod_id")})
    if not ids:
        return {}
    emps = supabase.table("hr_employees").select("id,first_name,last_name").in_("id", ids).execute().data or []
    return {e["id"]: f"{e['first_name']} {e.get('last_name') or ''}".strip() for e in emps}


@router.get("")
def list_invoices(
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    user: dict = Depends(require_permission("invoices.view")),
):
    query = supabase.table("hr_invoices").select(LIST_COLS).order("submitted_at", desc=True).limit(limit)
    if status:
        query = query.eq("status", status)
    rows = query.execute().data or []
    names = _hod_names(rows)
    for r in rows:
        r["status_label"], r["hod_name"] = _label(r), names.get(r.get("hod_id"), "")
        r["bill_no"] = _bill_no(r)
        r["approved_on"], r["days_to_approval"] = _fully_approved_at(r), _days_to_approval(r)
    if q:
        needle = q.strip().lower()
        rows = [
            r for r in rows
            if needle in " ".join([r["vendor_name"], r["vendor_email"], r["invoice_number"], str(r["reference_no"]), _bill_no(r),
                                   (r.get("extracted") or {}).get("company_name") or ""]).lower()
        ]
    return rows


# ── Photoshoot bridge: the PR dashboard forwards photoshoot invoices here so HR/Accounts review and pay them ──
# Authenticated by a narrow shared key (env INVOICE_BRIDGE_KEY, header X-Bridge-Key), not an HR login: it can only create
# photoshoot bills and read their status. Disabled (404) when the key is not set.

def _bridge(key: str | None) -> None:
    expected = os.environ.get("INVOICE_BRIDGE_KEY", "")
    if not expected or not key or not hmac.compare_digest(key.encode(), expected.encode()):
        raise HTTPException(status_code=404, detail="Not found")


@router.post("/bridge/upload")
def bridge_upload(body: OnboardingUpload, x_bridge_key: str | None = Header(default=None)):
    _bridge(x_bridge_key)
    return upload_attachment(body)


@router.post("/bridge/photoshoot")
def bridge_photoshoot(body: PhotoshootBill, x_bridge_key: str | None = Header(default=None)):
    _bridge(x_bridge_key)
    if not (0 < body.amount < 1_000_000_000):
        raise HTTPException(status_code=400, detail="Invalid amount")
    if not re.fullmatch(r"[0-9]{8}_[0-9]{6}_[0-9]+\.(pdf|png|jpg|webp)", body.attachment_path):
        raise HTTPException(status_code=400, detail="Invalid attachment")
    email = (body.submitted_by or "").strip().lower()
    if not EMAIL_RE.match(email):
        email = "photoshoot@jadecouture.com"
    existing = supabase.table("hr_invoices").select("reference_no,status,extracted").eq("vendor_email", email).execute().data or []
    for r in existing:  # idempotent: one HR bill per PR invoice
        if r["status"] not in ("rejected", "verification_rejected") and ((r.get("extracted") or {}).get("submitter") or {}).get("pr_invoice_id") == body.pr_invoice_id:
            return {"reference_no": r["reference_no"], "status": r["status"], "existing": True}
    _claim_attachment(body.attachment_path)
    ext = body.attachment_path.rsplit(".", 1)[-1]
    content_type = {v: k for k, v in ALLOWED_TYPES.items()}[ext]
    try:
        data = supabase.storage.from_(BUCKET).download(body.attachment_path)
    except Exception:
        raise HTTPException(status_code=400, detail="Attachment not found")
    number = (body.invoice_number or "").strip() or f"PS-{body.pr_invoice_id[:8]}"
    text = extract_text(data, content_type)
    dup = [r for r in (supabase.table("hr_invoices").select("invoice_number,vendor_name").not_.in_("status", ["verification_rejected", "rejected"]).execute().data or [])
           if r["vendor_name"].strip().lower() == body.vendor.strip().lower() and r["invoice_number"].strip().lower() == number.lower()]
    outcome = verify(number, body.amount, text, has_attachment=True, duplicate=bool(dup))
    status = "verified" if outcome["result"] == "passed" else "pending_verification"   # a person always decides; nothing is bounced
    flagged = "; ".join(c["detail"] for c in outcome["checks"] if not c["ok"])
    extracted = extract_fields(text)
    extracted["submitter"] = {"kind": "photoshoot_bill", "pr_invoice_id": body.pr_invoice_id, "shoot_id": body.shoot_id,
                              "shoot_name": body.shoot_name, "category": body.category, "name": email.split("@")[0], "email": email}
    row = {"vendor_name": body.vendor.strip(), "vendor_email": email, "vendor_phone": "", "invoice_number": number, "amount": body.amount,
           "invoice_date": body.invoice_date.isoformat() if body.invoice_date else None,
           "bill_details": f"[Photoshoot: {body.shoot_name}] {body.description}".strip(), "attachment_path": body.attachment_path,
           "attachment_type": content_type, "extracted": extracted, "status": status, "verification_source": "auto",
           "verification_checks": outcome["checks"], "verification_note": flagged}
    try:
        inv = supabase.table("hr_invoices").insert(row).execute().data[0]
    except Exception as e:
        log.error("photoshoot bill insert failed: %s", repr(e)[:600])
        raise HTTPException(status_code=503, detail="HR bills are not available right now")
    _log(inv["id"], "submitted", None, f"From PR dashboard photoshoot '{body.shoot_name}'. Auto-check: {outcome['result']}" + (f" ({flagged})" if flagged else ""))
    _mail(ACCOUNTING_EMAIL, f"Photoshoot bill to review: {body.vendor.strip()}, {body.amount:,.2f} ({_bill_no(inv)})",
          [f"Photoshoot: {body.shoot_name}", f"Vendor: {body.vendor.strip()}", f"Amount: {body.amount:,.2f}", f"Auto-check: {outcome['result']}" + (f". Flagged: {flagged}" if flagged else ""),
           "", "Review it under Invoices in the HR console."])
    return {"reference_no": inv["reference_no"], "bill_no": _bill_no(inv), "status": status, "existing": False}


@router.get("/bridge/status")
def bridge_status(refs: str = Query(...), x_bridge_key: str | None = Header(default=None)):
    _bridge(x_bridge_key)
    wanted = [int(x) for x in refs.split(",") if x.strip().isdigit()][:200]
    if not wanted:
        return []
    rows = (supabase.table("hr_invoices").select("reference_no,status,approved_at,paid_at,payment_ref,decision_note,verification_note,extracted")
            .in_("reference_no", wanted).execute().data or [])
    return [{**{k: r[k] for k in ("reference_no", "status", "approved_at", "paid_at", "payment_ref", "decision_note", "verification_note")},
             "status_label": STATUS_LABEL[r["status"]]} for r in rows if ((r.get("extracted") or {}).get("submitter") or {}).get("kind") == "photoshoot_bill"]


@router.post("/chase")
def chase_bills(dry_run: bool = Query(default=False), user: dict = Depends(require_permission("invoices.view"))):
    """Daily nudge (pipeline job bills_chaser), sent to whoever is holding the bill:
      - HR: employee/legacy bills waiting >2 days for review or approval
      - the routed HOD: vendor bills waiting >2 days for their approval (one email per HOD)
      - Accounts: HOD-approved bills waiting >2 days for Accounts, and fully approved bills unpaid >5 days
      - the final approver: bills waiting >2 days for sign-off (with the sign-off link)
    Sends nothing when nothing is stuck."""
    now = datetime.now(timezone.utc)
    rows = (supabase.table("hr_invoices")
            .select("id,reference_no,vendor_name,invoice_number,amount,status,submitted_at,approved_at,hod_id,hod_approved_at,final_signoff_at,final_token,extracted")
            .in_("status", ["pending_verification", "verified", "hod_approved", "approved"]).order("submitted_at").limit(500).execute().data or [])

    def age(ts):
        return (now - datetime.fromisoformat(str(ts).replace("Z", "+00:00"))).days if ts else 0

    def line(r, since):
        sub = (r.get("extracted") or {}).get("submitter") or {}
        who = f"{sub.get('name')} (employee)" if sub.get("kind") == "employee_bill" else r["vendor_name"]
        return f"#{r['reference_no']} {who}: {r['vendor_name'] if sub.get('kind') == 'employee_bill' else r['invoice_number']}, {float(r['amount']):,.2f}, {since} days"

    review = [line(r, age(r["submitted_at"])) for r in rows
              if (r["status"] == "pending_verification" or (r["status"] == "verified" and not r.get("hod_id"))) and age(r["submitted_at"]) >= 2]
    by_hod: dict[str, list[str]] = {}
    for r in rows:
        if r["status"] == "verified" and r.get("hod_id") and age(r["submitted_at"]) >= 2:
            by_hod.setdefault(r["hod_id"], []).append(line(r, age(r["submitted_at"])))
    to_accounts = [line(r, age(r["hod_approved_at"])) for r in rows if r["status"] == "hod_approved" and age(r["hod_approved_at"]) >= 2]
    signoff = [(r, line(r, age(r["approved_at"]))) for r in rows
               if r["status"] == "approved" and r.get("hod_id") and not r.get("final_signoff_at") and age(r["approved_at"]) >= 2]
    unpaid = [line(r, age(r["final_signoff_at"] if r.get("hod_id") else r["approved_at"])) for r in rows
              if r["status"] == "approved" and (r.get("final_signoff_at") if r.get("hod_id") else True)
              and age(r["final_signoff_at"] if r.get("hod_id") else r["approved_at"]) >= 5]
    if not dry_run:
        if review:
            _mail(email_service.HR_NOTIFY_EMAIL, f"{len(review)} bill(s) waiting for HR review or approval",
                  ["These have been waiting 2+ days (oldest first):", *review, "", "Open Invoices in the HR console to verify, approve or reject."])
        if by_hod:
            heads = {e["id"]: e for e in (supabase.table("hr_employees").select("id,first_name,email").in_("id", list(by_hod)).execute().data or [])}
            for hod_id, lines in by_hod.items():
                h = heads.get(hod_id) or {}
                _mail(h.get("email", ""), f"{len(lines)} vendor bill(s) waiting for your approval",
                      [f"Hello {h.get('first_name', '')},", "", "These bills have been waiting 2+ days for you (oldest first):", *lines, "",
                       f"Approve or reject them under Bills to approve: {APP_URL}/employee/bill-approvals"])
        if to_accounts:
            _mail(ACCOUNTING_EMAIL, f"{len(to_accounts)} HOD-approved bill(s) waiting for Accounts",
                  ["HOD-approved 2+ days ago, waiting for Accounts approval (oldest first):", *to_accounts, "", "Approve them under Invoices in the HR console."])
        if signoff:
            _mail(_final_approver_email(), f"{len(signoff)} bill(s) waiting for your final sign-off",
                  ["Approved by the HOD and Accounts 2+ days ago (oldest first):", *[f"{ln}\n{APP_URL}/invoices/signoff/{r['final_token']}" for r, ln in signoff if r.get("final_token")]])
        if unpaid:
            _mail(ACCOUNTING_EMAIL, f"{len(unpaid)} approved bill(s) not yet paid",
                  ["Fully approved 5+ days ago and still unpaid (oldest first):", *unpaid, "", "Pay and mark them paid with the UTR in the HR console."])
    stuck = bool(review or by_hod or to_accounts or signoff or unpaid)
    return {"awaiting_review": len(review), "awaiting_hod": sum(len(v) for v in by_hod.values()), "awaiting_accounts": len(to_accounts),
            "awaiting_signoff": len(signoff), "approved_unpaid": len(unpaid), "emailed": (not dry_run) and stuck, "dry_run": dry_run}


# ── HOD: the routed department head reviews vendor bills sent to them (first approval) ──────────────

HOD_COLS = "id,reference_no,vendor_name,invoice_number,amount,invoice_date,bill_details,status,submitted_at,hod_approved_at,decision_note,attachment_path,hod_id"


def _hod_load(invoice_id: str, user: dict) -> dict:
    inv = maybe_single_data(supabase.table("hr_invoices").select("*").eq("id", invoice_id).maybe_single().execute())
    if not inv or not inv.get("hod_id") or (inv.get("hod_id") != user["id"] and not _all_stages(user)):   # a bill that is not yours does not exist for you
        raise HTTPException(status_code=404, detail="Bill not found")
    return inv


@router.get("/hod/queue")
def hod_queue(user: dict = Depends(get_current_user)):
    q = supabase.table("hr_invoices").select(HOD_COLS)
    q = q if _all_stages(user) else q.eq("hod_id", user["id"])
    rows = (q.not_.in_("status", ["verification_rejected", "pending_verification"]).order("submitted_at", desc=True).limit(200).execute().data or [])
    rows = [r for r in rows if r.get("hod_id")]   # bills that do not go through a HOD have no HOD queue entry
    for r in rows:
        r["bill_no"] = _bill_no(r)
        r["status_label"], r["attachment_url"], r["download_url"] = _label(r), _signed_url(r["attachment_path"]), _download_url(r["attachment_path"], r)
        r.pop("attachment_path")
        r["can_decide"] = r["status"] == "verified"
        r.pop("hod_id")
    return rows


@router.post("/hod/{invoice_id}/approve")
def hod_approve(invoice_id: str, body: InvoiceDecision, user: dict = Depends(get_current_user)):
    inv = _hod_load(invoice_id, user)
    if inv["status"] != "verified":
        raise HTTPException(status_code=409, detail=f"Cannot approve a bill that is '{_label(inv)}'")
    out = _update(invoice_id, {"status": "hod_approved", "hod_decided_by": user["id"], "hod_approved_at": _now(), "decision_note": body.note.strip()}, "verified")
    _log(invoice_id, "hod_approved", user, body.note)
    _vendor_update(inv, f"Invoice {inv['invoice_number']} approved by the department head", "The department head has approved your invoice. Accounts is reviewing it next.")
    _mail(ACCOUNTING_EMAIL, f"Vendor bill approved by the HOD: {inv['vendor_name']} #{inv['reference_no']}",
          [*_summary(inv), f"HOD: {user.get('first_name', '')} {user.get('last_name') or ''}".strip(), f"Note: {body.note.strip() or '—'}", "",
           "Please review and approve it under Invoices in the HR console."])
    return {"status": out["status"], "status_label": _label(out)}


@router.post("/hod/{invoice_id}/reject")
def hod_reject(invoice_id: str, body: InvoiceDecision, user: dict = Depends(get_current_user)):
    inv = _hod_load(invoice_id, user)
    if inv["status"] != "verified":
        raise HTTPException(status_code=409, detail=f"Cannot reject a bill that is '{_label(inv)}'")
    if not body.note.strip():
        raise HTTPException(status_code=400, detail="Give a reason for rejecting")
    out = _update(invoice_id, {"status": "rejected", "hod_decided_by": user["id"], "decision_note": body.note.strip()}, "verified")
    _log(invoice_id, "hod_rejected", user, body.note)
    _mail(inv["vendor_email"], f"Invoice {inv['invoice_number']} was not approved ({_bill_no(inv)})",
          [f"Hello {inv['vendor_name']},", "", f"Invoice {inv['invoice_number']} was not approved.", f"Reason: {body.note.strip()}"])
    return {"status": out["status"], "status_label": _label(out)}


# ── Bill approvers: who may be picked as department head (managed by the all-stages logins) ─────────

def _manage_approvers(user: dict = Depends(get_current_user)) -> dict:
    if not _all_stages(user):
        raise HTTPException(status_code=403, detail="Only Nehal, Nimit and the jadehr account manage the bill approvers.")
    return user


def _approver_row(e: dict) -> dict:
    return {"id": e["id"], "name": f"{e.get('first_name', '')} {e.get('last_name') or ''}".strip(), "email": e.get("email") or "",
            "employee_code": e.get("employee_code"), "department": e.get("department") or "", "location": e.get("location") or ""}


@router.get("/approvers")
def list_approvers(user: dict = Depends(_manage_approvers)):
    rows = (supabase.table("hr_employees").select("id,first_name,last_name,email,employee_code,department,location,is_active")
            .eq("invoice_hod", True).eq("is_active", True).order("first_name").execute().data or [])
    return [_approver_row(e) for e in rows]


@router.get("/approvers/search")
def search_approvers(q: str = Query(default="", max_length=80), user: dict = Depends(_manage_approvers)):
    """Active employees matching a name, email or code, for the add box (already-added people are marked)."""
    needle = q.strip().lower()
    if len(needle) < 2:
        return []
    rows = (supabase.table("hr_employees").select("id,first_name,last_name,email,employee_code,department,location,is_active,invoice_hod")
            .eq("is_active", True).execute().data or [])
    hits = [e for e in rows if needle in " ".join([e.get("first_name") or "", e.get("last_name") or "", e.get("email") or "", str(e.get("employee_code") or "")]).lower()
            and not str(e.get("last_name") or "").startswith("(auto-added")]
    return [{**_approver_row(e), "already": bool(e.get("invoice_hod"))} for e in hits[:15]]


@router.post("/approvers/{employee_id}")
def add_approver(employee_id: str, user: dict = Depends(_manage_approvers)):
    emp = maybe_single_data(supabase.table("hr_employees").select("id,first_name,last_name,email,is_active").eq("id", employee_id).maybe_single().execute())
    if not emp or not emp.get("is_active"):
        raise HTTPException(status_code=404, detail="Employee not found")
    if not (emp.get("email") or "").strip():
        raise HTTPException(status_code=400, detail="This person has no email on file, so they could not be notified. Add their email first.")
    if (emp["email"] or "").strip().lower() == _final_approver_email().strip().lower():
        raise HTTPException(status_code=400, detail="The final approver cannot also be a department head")
    supabase.table("hr_employees").update({"invoice_hod": True}).eq("id", employee_id).execute()
    _log_approver_change(user, emp, "added")
    return _approver_row(emp)


@router.delete("/approvers/{employee_id}")
def remove_approver(employee_id: str, user: dict = Depends(_manage_approvers)):
    emp = maybe_single_data(supabase.table("hr_employees").select("id,first_name,last_name,email").eq("id", employee_id).maybe_single().execute())
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    if emp["id"] in _hod_ids() and len(_hod_ids()) <= 1:
        raise HTTPException(status_code=409, detail="This is the last bill approver. Add another department head first, or vendors would have nobody to pick.")
    open_bills = (supabase.table("hr_invoices").select("id").eq("hod_id", employee_id).in_("status", ["pending_verification", "verified"]).execute().data or [])
    supabase.table("hr_employees").update({"invoice_hod": False}).eq("id", employee_id).execute()
    _log_approver_change(user, emp, "removed")
    return {"ok": True, "open_bills_still_with_them": len(open_bills)}


def _log_approver_change(user: dict, emp: dict, what: str) -> None:
    try:
        record_step("invoice_approver", emp["id"], what, user, employee_id=emp["id"], basis={"name": f"{emp.get('first_name', '')} {emp.get('last_name') or ''}".strip()}, note="")
    except Exception:
        pass  # the audit trail must never block the change itself


# ── Final sign-off by emailed link (Nehal sir). The unguessable token is the credential. ────────────

def _by_token(token: str) -> dict:
    inv = maybe_single_data(supabase.table("hr_invoices").select("*").eq("final_token", token).maybe_single().execute()) if len(token) >= 20 else None
    if not inv:
        raise HTTPException(status_code=404, detail="This sign-off link is not valid")
    return inv


@router.get("/signoff/{token}")
def signoff_view(token: str):
    inv = _by_token(token)
    return {"reference_no": inv["reference_no"], "bill_no": _bill_no(inv), "vendor_name": inv["vendor_name"], "invoice_number": inv["invoice_number"], "amount": inv["amount"],
            "invoice_date": inv.get("invoice_date"), "bill_details": inv.get("bill_details"), "submitted_at": inv["submitted_at"],
            "hod_approved_at": inv.get("hod_approved_at"), "approved_at": inv.get("approved_at"), "attachment_url": _signed_url(inv["attachment_path"]),
            "status": inv["status"], "status_label": _label(inv), "signed_off": bool(inv.get("final_signoff_at")), "signed_off_at": inv.get("final_signoff_at")}


def _apply_signoff(inv: dict, who: str, body: FinalSignoff, actor: dict | None) -> dict:
    """The one place a final sign-off is decided, for the emailed link (actor None) and for the logged-in approver."""
    if inv["status"] != "approved" or inv.get("final_signoff_at") or inv.get("paid_at"):
        raise HTTPException(status_code=409, detail="This bill has already been decided")
    if body.approve:
        _update(inv["id"], {"final_signoff_at": _now(), "final_signoff_by": who}, "approved")
        _log(inv["id"], "final_signoff", actor, f"{who}. {body.note}".strip())
        _vendor_update(inv, f"Invoice {inv['invoice_number']} fully approved", "Your invoice has its final sign-off. Payment is being arranged and you will get the UTR once it is paid.")
        _mail(ACCOUNTING_EMAIL, f"Final sign-off given: {inv['vendor_name']} #{inv['reference_no']} is ready to pay",
              [*_summary(inv), f"Signed off by: {who}", f"Note: {body.note.strip() or '—'}", "", "Please pay it and record the UTR under Invoices in the HR console."])
        return {"status": "signed_off"}
    if not body.note.strip():
        raise HTTPException(status_code=400, detail="Give a reason for rejecting")
    _update(inv["id"], {"status": "rejected", "final_signoff_by": who, "decision_note": body.note.strip()}, "approved")
    _log(inv["id"], "final_rejected", actor, f"{who}. {body.note}".strip())
    _mail(ACCOUNTING_EMAIL, f"Final sign-off refused: {inv['vendor_name']} #{inv['reference_no']}", [*_summary(inv), f"Refused by: {who}", f"Reason: {body.note.strip()}"])
    _mail(inv["vendor_email"], f"Invoice {inv['invoice_number']} was not approved ({_bill_no(inv)})",
          [f"Hello {_who(inv)},", "", f"Invoice {inv['invoice_number']} was not approved.", f"Reason: {body.note.strip()}"])
    return {"status": "rejected"}


@router.post("/signoff/{token}")
def signoff_decide(token: str, body: FinalSignoff):
    inv = _by_token(token)
    return _apply_signoff(inv, body.name.strip() or "Final approver", body, None)


# ── Final sign-off from inside the HRMS (the same decision as the emailed link, but with a login) ──────────

SIGNOFF_COLS = "id,reference_no,vendor_name,invoice_number,amount,invoice_date,bill_details,status,submitted_at,hod_id,hod_decided_by,hod_approved_at,approved_by,approved_at,final_signoff_at,attachment_path"


@router.get("/signoff-queue")
def signoff_queue(user: dict = Depends(get_current_user)):
    """Vendor bills waiting for (or just given) the final sign-off. Empty for everyone except the final approver."""
    if not _is_final_approver(user):
        return {"is_final_approver": False, "rows": []}
    rows = [r for r in (supabase.table("hr_invoices").select(SIGNOFF_COLS).eq("status", "approved").order("approved_at", desc=True).limit(200).execute().data or []) if r.get("hod_id")]
    names = _hod_names(rows)
    out = []
    for r in rows:
        out.append({"id": r["id"], "reference_no": r["reference_no"], "bill_no": _bill_no(r), "vendor_name": r["vendor_name"], "invoice_number": r["invoice_number"], "amount": r["amount"],
                    "invoice_date": r.get("invoice_date"), "bill_details": r.get("bill_details"), "submitted_at": r["submitted_at"], "hod_name": names.get(r["hod_id"], ""),
                    "hod_approved_at": r.get("hod_approved_at"), "approved_at": r.get("approved_at"), "signed_off": bool(r.get("final_signoff_at")),
                    "signed_off_at": r.get("final_signoff_at"), "attachment_url": _signed_url(r.get("attachment_path")), "download_url": _download_url(r.get("attachment_path"), r),
                    "can_decide": not r.get("final_signoff_at") and (_all_stages(user) or user["id"] not in (r.get("hod_decided_by"), r.get("approved_by")))})
    return {"is_final_approver": True, "rows": out}


@router.post("/signoff-queue/{invoice_id}")
def signoff_queue_decide(invoice_id: str, body: FinalSignoff, user: dict = Depends(get_current_user)):
    if not _is_final_approver(user):
        raise HTTPException(status_code=403, detail="Only the final approver can do this")
    inv = maybe_single_data(supabase.table("hr_invoices").select("*").eq("id", invoice_id).maybe_single().execute())
    if not inv or not inv.get("hod_id"):
        raise HTTPException(status_code=404, detail="Bill not found")
    if user["id"] in (inv.get("hod_decided_by"), inv.get("approved_by")) and not _all_stages(user):
        raise HTTPException(status_code=403, detail="You already approved this bill at an earlier step. The final sign-off has to be a different person.")
    who = f"{user.get('first_name', '')} {user.get('last_name') or ''}".strip() or "Final approver"
    return _apply_signoff(inv, who, body, user)


@router.get("/{invoice_id}")
def get_invoice(invoice_id: str, user: dict = Depends(require_permission("invoices.view"))):
    inv = maybe_single_data(supabase.table("hr_invoices").select("*").eq("id", invoice_id).maybe_single().execute())
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    events = supabase.table("hr_invoice_events").select("*").eq("invoice_id", invoice_id).order("created_at").execute().data or []
    inv.pop("final_token", None)
    return {**inv, "bill_no": _bill_no(inv), "attachment_url": _signed_url(inv["attachment_path"]), "download_url": _download_url(inv["attachment_path"], inv), "events": events, "status_label": _label(inv),
            "hod_name": _hod_names([inv]).get(inv.get("hod_id"), ""), "approved_on": _fully_approved_at(inv), "days_to_approval": _days_to_approval(inv)}


def _not_own(inv: dict, user: dict) -> None:
    """Maker-checker: nobody verifies, approves, rejects or pays a bill they submitted themselves."""
    if _all_stages(user):   # owner decision 2026-12-16: these two logins give every approval, even on their own bills
        return
    sub = (inv.get("extracted") or {}).get("submitter") or {}
    mine = sub.get("employee_id") == user["id"] or (sub.get("kind") == "photoshoot_bill" and sub.get("email") and sub["email"] == (user.get("email") or "").strip().lower())
    if mine:
        raise HTTPException(status_code=403, detail="This is your own bill. Another approver has to review it.")


def _load(invoice_id: str, allowed: set[str], action: str, user: dict | None = None) -> dict:
    inv = maybe_single_data(supabase.table("hr_invoices").select("*").eq("id", invoice_id).maybe_single().execute())
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if inv["status"] not in allowed:
        raise HTTPException(status_code=409, detail=f"Cannot {action} an invoice that is '{STATUS_LABEL[inv['status']]}'")
    if user is not None:
        _not_own(inv, user)
    return inv


def _update(invoice_id: str, fields: dict, from_status: str) -> dict:
    """Only moves the invoice if it is still in the status we checked, so two
    people clicking at once can't both approve (and double-email) it."""
    rows = supabase.table("hr_invoices").update(fields).eq("id", invoice_id).eq("status", from_status).execute().data
    if not rows:
        raise HTTPException(status_code=409, detail="Someone else just changed this invoice — refresh and check its status")
    return rows[0]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@router.post("/{invoice_id}/verify")
def manual_verify(invoice_id: str, body: InvoiceDecision, passed: bool = Query(...), user: dict = Depends(require_permission("invoices.verify"))):
    """A person's call on an invoice the automatic check couldn't settle (or
    overriding it). Rejecting needs a reason — the vendor is emailed it."""
    inv = _load(invoice_id, {"pending_verification", "verification_rejected", "verified"}, "verify", user)
    if not passed and not body.note.strip():
        raise HTTPException(status_code=400, detail="Give a reason so the vendor knows what to fix")
    status = "verified" if passed else "verification_rejected"
    out = _update(invoice_id, {
        "status": status, "verification_source": "manual", "verified_by": user["id"], "verified_at": _now(),
        "verification_note": "" if passed else body.note.strip(),
    }, inv["status"])
    _log(invoice_id, "verified_manually" if passed else "verification_rejected", user, body.note)
    if passed and _chain(inv) and inv["status"] != "verified":
        hod = maybe_single_data(supabase.table("hr_employees").select("id,first_name,email").eq("id", inv["hod_id"]).maybe_single().execute())
        if hod:
            _notify_hod(inv, hod)
    if not passed:
        _mail(inv["vendor_email"], f"Invoice {inv['invoice_number']} could not be verified ({_bill_no(inv)})",
              [f"Hello {inv['vendor_name']},", "", f"We could not verify invoice {inv['invoice_number']}.", f"Reason: {body.note.strip()}", "",
               "Please correct it and submit again from the same link."])
    return out


@router.post("/{invoice_id}/reroute")
def reroute_hod(invoice_id: str, body: RerouteHod, user: dict = Depends(require_permission("invoices.approve"))):
    """The vendor picked the wrong department head: HR or Accounts sends the bill to the right one. Only before any HOD has decided."""
    inv = _load(invoice_id, {"pending_verification", "verified"}, "send to another HOD")
    if not inv.get("hod_id"):
        raise HTTPException(status_code=409, detail="This bill does not go through a department head")
    if body.hod_id == inv["hod_id"]:
        raise HTTPException(status_code=400, detail="It is already with that person")
    hod = _find_hod(body.hod_id)
    old = (_hod_names([inv]).get(inv["hod_id"]) or "the previous HOD")
    out = _update(invoice_id, {"hod_id": hod["id"]}, inv["status"])
    new_name = f"{hod.get('first_name', '')} {hod.get('last_name') or ''}".strip()
    _log(invoice_id, "rerouted", user, f"From {old} to {new_name}. {body.note}".strip())
    if inv["status"] == "verified":   # a bill still being verified notifies its HOD once verification passes
        _notify_hod(inv, hod)
    return {"status": out["status"], "hod_name": new_name}


@router.post("/{invoice_id}/approve")
def approve_invoice(invoice_id: str, body: InvoiceDecision, user: dict = Depends(require_permission("invoices.approve"))):
    inv = _load(invoice_id, {"verified", "hod_approved"}, "approve", user)  # verification always comes first
    if _chain(inv) and _is_final_approver(user) and not _all_stages(user):
        raise HTTPException(status_code=403, detail="You give the final sign-off on vendor bills, so someone else has to give the Accounts approval.")
    if _chain(inv) and inv.get("hod_decided_by") == user["id"] and not _all_stages(user):
        raise HTTPException(status_code=403, detail="You approved this bill as the HOD. Accounts approval has to be someone else.")
    approver = f"{user.get('first_name', '')} {user.get('last_name') or ''}".strip()
    if _chain(inv):
        if inv["status"] != "hod_approved":
            raise HTTPException(status_code=409, detail="The HOD has to approve this bill first")
        token = secrets.token_urlsafe(32)
        out = _update(invoice_id, {"status": "approved", "approved_by": user["id"], "approved_at": _now(), "decision_note": body.note.strip(), "final_token": token}, "hod_approved")
        _log(invoice_id, "approved", user, body.note)
        _vendor_update(inv, f"Invoice {inv['invoice_number']} approved by Accounts", "Accounts has approved your invoice. It is now waiting for the final sign-off before payment.")
        _mail(_final_approver_email(), f"Final sign-off needed: {inv['vendor_name']}, {float(inv['amount']):,.2f} ({_bill_no(inv)})",
              [*_summary(inv), f"Approved by the HOD and by Accounts ({approver}).", f"Note: {body.note.strip() or '—'}", "",
               f"Review and give your final sign-off here: {APP_URL}/invoices/signoff/{token}",
               f"Or sign in to the HRMS and open Bills to approve ({APP_URL}/admin/bill-approvals)."])
        return {k: v for k, v in out.items() if k != "final_token"}
    out = _update(invoice_id, {"status": "approved", "approved_by": user["id"], "approved_at": _now(), "decision_note": body.note.strip()}, "verified")
    _log(invoice_id, "approved", user, body.note)
    _mail(ACCOUNTING_EMAIL, f"Invoice approved for payment — {inv['vendor_name']} #{inv['reference_no']}",
          [*_summary(inv), f"Approved by: {approver}", f"Note: {body.note.strip() or '—'}", "", "Please arrange payment and mark it paid in the HR console."])
    if _is_employee_bill(inv):
        _mail(inv["vendor_email"], f"Your bill was approved ({_bill_no(inv)})",
              [f"Hello {_who(inv)},", "", f"HR approved your bill from {inv['vendor_name']} for {float(inv['amount']):,.2f}.",
               f"Note: {body.note.strip() or '—'}", "Accounts will pay it; you will get another email with the payment reference."])
    return out


@router.post("/{invoice_id}/reject")
def reject_invoice(invoice_id: str, body: InvoiceDecision, user: dict = Depends(require_permission("invoices.approve"))):
    inv = _load(invoice_id, {"verified", "hod_approved"}, "reject", user)
    if not body.note.strip():
        raise HTTPException(status_code=400, detail="Give a reason for rejecting")
    out = _update(invoice_id, {"status": "rejected", "approved_by": user["id"], "approved_at": _now(), "decision_note": body.note.strip()}, inv["status"])
    _log(invoice_id, "rejected", user, body.note)
    approver = f"{user.get('first_name', '')} {user.get('last_name') or ''}".strip()
    _mail(ACCOUNTING_EMAIL, f"Invoice rejected — {inv['vendor_name']} #{inv['reference_no']}",
          [*_summary(inv), f"Rejected by: {approver}", f"Reason: {body.note.strip()}"])
    _mail(inv["vendor_email"], f"Invoice {inv['invoice_number']} was not approved ({_bill_no(inv)})",
          [f"Hello {_who(inv)},", "", f"Invoice {inv['invoice_number']} was not approved.", f"Reason: {body.note.strip()}"])
    return out


@router.post("/{invoice_id}/pay")
def mark_paid(invoice_id: str, body: InvoicePay, user: dict = Depends(require_permission("invoices.pay"))):
    inv = _load(invoice_id, {"approved"}, "mark as paid", user)
    if _chain(inv):
        if not inv.get("final_signoff_at"):
            raise HTTPException(status_code=409, detail="Final sign-off is still pending. Payment can be marked once it is given.")
        if not body.payment_ref.strip():
            raise HTTPException(status_code=400, detail="Enter the UTR / transaction ID of the payment")
    out = _update(invoice_id, {"status": "paid", "paid_by": user["id"], "paid_at": _now(), "payment_ref": body.payment_ref.strip()}, "approved")
    _log(invoice_id, "paid", user, f"Payment ref: {body.payment_ref.strip() or '—'}" + (f". {body.note}" if body.note else ""))
    _mail(inv["vendor_email"], f"Payment made for invoice {inv['invoice_number']} ({_bill_no(inv)})",
          [f"Hello {_who(inv)},", "", f"Payment for invoice {inv['invoice_number']} ({float(inv['amount']):,.2f}) has been made.",
           f"Payment reference (UTR): {body.payment_ref.strip() or '—'}"])
    return out
