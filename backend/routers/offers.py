"""Offer letter approval + e-sign flow.

HR issues an offer letter, then sends it for approval: the approver (Head-HR)
gets an emailed link, types their full name and signs; the candidate then
gets their own link to sign and accept; the signed copy goes to the
candidate, team HR, accounts and any extra emails / employee codes HR listed
(employee codes also see a notice on their dashboard). The two public links
are unguessable tokens, same pattern as the careers assignment links."""

import base64
import html as html_lib
import os
import re
import secrets
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

import email_service
from auth import get_current_user, require_permission
from database import maybe_single_data, supabase
from letter_email import HR_CONTACT, build_letter_email_html
from letter_pdf import build_letter_pdf
from routers.letters import DEFAULT_APPROVER, _person_name, apply_signatory, resolve_signatory

router = APIRouter(prefix="/api/offers", tags=["offers"])

APP_URL = "https://jade-hr.vercel.app"
ACCOUNTS_EMAIL = os.environ.get("OFFER_ACCOUNTS_EMAIL", "")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s.]{1,255}(?:\.[^@\s.]{1,63}){1,8}$")  # no overlapping quantifiers: linear time


DRAFT_BODY_KEY = "_draft_body"      # unsigned body saved when the approver signs (see recall)
PDF_KEY = "_signed_pdf"             # storage path of the signed PDF copy
PDF_BUCKET = "onboarding-documents"  # existing private bucket, signed letters live under signed-letters/
HISTORY_KEY = "_history"            # [{action, by, at, reason}] audit trail of cancel / recall


class SendForApproval(BaseModel):
    approver_email: str = ""
    candidate_email: str
    # Extra emails and/or employee codes that get the signed copy; codes
    # also see it on their dashboard.
    notify: list[str] = []
    include_accounts: bool = True


class SignBody(BaseModel):
    initials: str = ""
    signature: str = ""  # the signer's typed FULL name
    signature_image: str = ""  # PNG data URI of that name in a handwriting font, drawn in the browser
    confirm: bool = False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stamp(label: str, who: str, extra: str) -> str:
    return (
        '<div class="lt-accept" style="margin-top:1.2em"><span class="lt-label">' + html_lib.escape(label) + "</span>"
        f'<p style="font-family:Georgia,serif;font-size:20px;font-style:italic;margin:4px 0">{html_lib.escape(who)}</p>'
        f'<p style="font-size:11.5px;color:#666;margin:0">{html_lib.escape(extra)}</p></div>'
    )


SIGNATURE_FONT_STACK = "'Great Vibes','Brush Script MT','Segoe Script','Lucida Handwriting',cursive"


def _clean_full_name(raw: str) -> str:
    name = " ".join(re.sub(r"[^A-Za-z .'\-]", "", raw or "").split())
    if len(name) < 5 or " " not in name:
        raise HTTPException(status_code=400, detail="Type your full name (first and last name) to sign")
    return name


def _signature_html(name: str, image: str) -> str:
    """A handwriting-style signature: the PNG the browser drew (works in the
    PDF, print and the sign page), with a script-font text fallback."""
    if image.startswith("data:image/png;base64,") and len(image) < 200_000 and re.fullmatch(r"[A-Za-z0-9+/=:;,]+", image):
        return (
            f'<img src="{image}" alt="{html_lib.escape(name)}" '
            'style="height:58px;width:auto;display:block;margin:2px 0">'
        )
    return f'<span style="font-family:{SIGNATURE_FONT_STACK};font-size:34px;line-height:1.2;color:#1a2a6c">{html_lib.escape(name)}</span>'


def _place_signature(body_html: str, name: str, image: str) -> str:
    """Drop the signature into the letter's own signing space above the
    printed signatory name; letters without that block get it appended."""
    sig = _signature_html(name, image)
    marker = '<div class="lt-sign-space"></div>'
    if marker in body_html:
        return body_html.replace(marker, f'<div class="lt-sign-space" style="height:auto;min-height:40px">{sig}</div>', 1)
    return body_html + f'<div style="margin-top:1.2em">{sig}</div>'


def _letter_by_token(token: str) -> tuple[dict, str]:
    for col, role in (("approver_token", "approver"), ("candidate_token", "candidate")):
        row = maybe_single_data(supabase.table("hr_generated_letters").select("*").eq(col, token).maybe_single().execute())
        if row:
            return row, role
    raise HTTPException(status_code=404, detail="This link is not valid. Ask HR to send a fresh one.")


def _is_offer(row: dict) -> bool:
    return str(row.get("letter_type") or "").startswith("offer")


def _candidate_name(row: dict) -> str:
    return (row.get("field_values") or {}).get("employee_name", "") or "the candidate"


def _split_notify(items: list[str]) -> tuple[list[str], list[str]]:
    emails, codes = [], []
    for raw in items:
        v = raw.strip()
        if not v:
            continue
        (emails if "@" in v else codes).append(v.lower() if "@" in v else v)
    return list(dict.fromkeys(emails)), list(dict.fromkeys(codes))


def _recipients(notify: list[str], include_accounts: bool) -> list[str]:
    """Validated "also send the signed copy to" list: emails as typed, employee codes checked, accounts team optionally added."""
    emails, codes = _split_notify(notify)
    for e in emails:
        if not EMAIL_RE.match(e):
            raise HTTPException(status_code=400, detail=f"'{e}' is not a valid email address")
    if codes:
        found = {r["employee_code"] for r in supabase.table("hr_employees").select("employee_code").in_("employee_code", codes).execute().data or []}
        missing = [c for c in codes if c not in found]
        if missing:
            raise HTTPException(status_code=400, detail=f"No employee with ID {', '.join(missing)}")
    recipients = emails + codes
    if include_accounts and ACCOUNTS_EMAIL and ACCOUNTS_EMAIL.lower() not in recipients:
        recipients.append(ACCOUNTS_EMAIL.lower())
    return recipients


@router.post("/{letter_id}/send-for-approval")
def send_for_approval(letter_id: str, body: SendForApproval, user: dict = Depends(require_permission("letters.generate"))):
    row = maybe_single_data(supabase.table("hr_generated_letters").select("*").eq("id", letter_id).maybe_single().execute())
    if not row:
        raise HTTPException(status_code=404, detail="Letter not found")
    if row.get("approval_status") in ("awaiting_candidate", "accepted", "signed"):
        raise HTTPException(status_code=409, detail="This letter is already signed off. It cannot be restarted.")
    # First signee from Team JADE: blank = Nimit (default); otherwise an email or an
    # employee ID. Never left without a usable address.
    approver, approver_person = resolve_signatory(supabase, body.approver_email, DEFAULT_APPROVER, explicit=True)
    candidate = body.candidate_email.strip().lower()
    if not EMAIL_RE.match(approver) or not EMAIL_RE.match(candidate):
        raise HTTPException(status_code=400, detail="Enter valid approver and candidate email addresses")
    recipients = _recipients(body.notify, body.include_accounts)

    token = secrets.token_urlsafe(24)
    update = {
        "approval_status": "awaiting_approval", "approver_email": approver, "approver_token": token,
        "candidate_email": candidate, "notify_recipients": recipients, "approver_initials": None, "approved_at": None,
    }
    sig_name = ""
    if approver_person:
        # The printed signatory under the signature must be the person actually signing.
        sig_name = _person_name(approver_person)
        new_title = (approver_person.get("designation") or "").strip()  # blank keeps the letter's own title
        if sig_name:
            fv = dict(row.get("field_values") or {})
            fv["signatory_name"] = sig_name
            fv["signatory_email"] = approver
            if new_title:
                fv["signatory_title"] = new_title
            update.update({"rendered_body": apply_signatory(row["rendered_body"], sig_name, new_title), "field_values": fv})
    supabase.table("hr_generated_letters").update(update).eq("id", letter_id).execute()

    name, title = _candidate_name(row), row.get("title") or "Letter"
    link = f"{APP_URL}/sign/{token}"
    after = (
        "Once you approve, it goes to the candidate to sign and accept."
        if _is_offer(row) else "Once you sign, the signed copy goes to the recipient and HR."
    )
    text = (
        f"The {title} for {name} is ready for your e-signature.\n\n"
        f"Review it, type your full name and sign: {link}\n\n{after}"
    )
    subject = f"E-signature needed: {title} for {name}"
    ok, err = email_service.send_email_detailed(approver, subject, text, kind="offer_approval", reply_to=HR_CONTACT, letter_id=letter_id)
    if not ok:  # one retry, then never fail the request: the letter also pops up on the signee's dashboard
        ok, err = email_service.send_email_detailed(approver, subject, text, kind="offer_approval", reply_to=HR_CONTACT, letter_id=letter_id)
    if not ok:
        try:  # tell HR so the link is not lost
            email_service.send_email_detailed(
                HR_CONTACT, f"Could not email the e-sign link: {title} for {name}",
                f"The e-sign email to {approver} failed ({err}).\nShare this link with them directly: {link}\n",
                kind="offer_approval_failed", reply_to=HR_CONTACT, letter_id=letter_id,
            )
        except Exception:
            pass
    return {
        "ok": True, "approval_status": "awaiting_approval", "approver_email": approver, "email_sent": bool(ok),
        "sign_link": link, "warning": None if ok else f"The e-sign email could not be sent ({err}). It still shows on {approver}'s dashboard; you can also send them this link.",
        "signatory_name": sig_name or None,
    }


@router.get("/sign/{token}")
def view_for_signing(token: str):
    row, role = _letter_by_token(token)
    status = row.get("approval_status")
    can_act = (role == "approver" and status == "awaiting_approval") or (role == "candidate" and status == "awaiting_candidate")
    return {
        "role": role, "status": status, "can_act": can_act, "title": row.get("title") or "Letter", "is_offer": _is_offer(row),
        "candidate_name": _candidate_name(row), "rendered_body": row["rendered_body"],
        "approver_initials": row.get("approver_initials"), "signed_at": row.get("candidate_signed_at"),
    }


def _sync_after_signing(row: dict) -> str:
    """Candidate signed an offer: carry their joining-form details over to the employee record. Fills blanks only on an
    EXISTING employee (never creates one: that needs HR to assign the code and login); if they are not an employee yet,
    tell HR their form is ready to approve. Best effort: returns a short note and never raises."""
    try:
        from routers.onboarding import sync_personal_info_from_submission
        fv = row.get("field_values") or {}
        email = str(row.get("candidate_email") or fv.get("email") or "").strip().lower()
        name = str(fv.get("employee_name") or "").strip().lower()
        subs = (supabase.table("hr_onboarding_submissions").select("*").order("submitted_at", desc=True).limit(300).execute().data or [])
        subs = [x for x in subs if x.get("status") != "rejected"]
        match = next((x for x in subs if email and str(x.get("email") or "").strip().lower() == email), None) \
            or next((x for x in subs if name and str(x.get("full_name") or "").strip().lower() == name), None)
        who = _candidate_name(row)
        if not match:
            return "no joining form found"
        if match.get("created_employee_id"):
            n = sync_personal_info_from_submission(match, match["created_employee_id"])
            note = f"Offer signed by {who}. Their record was updated from the joining form ({n} blank field(s) filled; nothing already on file was changed)."
        else:
            note = f"Offer signed by {who}. Their joining form is ready to approve: open Onboarding in the HR console, set the employee ID and approve it to create the employee."
        email_service.send_email_detailed(HR_CONTACT, f"Offer signed: {who}", note + "\n", kind="offer_sync", reply_to=HR_CONTACT, letter_id=row["id"])
        return note
    except Exception:
        return "sync skipped"


def _pdf_filename(title: str, name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", f"{title} {name}").strip("-")[:80] or "signed-letter"
    return f"{slug}.pdf"


def _store_signed_pdf(row: dict, title: str, name: str) -> list[dict]:
    """Build the signed PDF from the signed text, keep it in the HRMS (private storage, path saved on the letter) and
    return it as an email attachment. Never raises: without a PDF the emails still go out as before."""
    try:
        pdf = build_letter_pdf(row["rendered_body"], title)
        if not pdf:
            return []
        path = f"signed-letters/{row['id']}.pdf"
        try:
            supabase.storage.from_(PDF_BUCKET).upload(path, pdf, {"content-type": "application/pdf", "upsert": "true"})
            fv = dict(row.get("field_values") or {})
            fv[PDF_KEY] = path
            supabase.table("hr_generated_letters").update({"field_values": fv}).eq("id", row["id"]).execute()
        except Exception:
            pass  # kept-copy failed: the emailed PDF still goes, and the download below rebuilds it from the signed text
        return [{"filename": _pdf_filename(title, name), "content": base64.b64encode(pdf).decode()}]
    except Exception:
        return []


@router.get("/{letter_id}/signed-pdf")
def signed_pdf(letter_id: str, user: dict = Depends(require_permission("letters.generate"))):
    """The signed copy as a PDF: the stored file, or rebuilt from the signed text when none was stored."""
    row = maybe_single_data(supabase.table("hr_generated_letters").select("*").eq("id", letter_id).maybe_single().execute())
    if not row:
        raise HTTPException(status_code=404, detail="Letter not found")
    if row.get("approval_status") not in ("accepted", "signed"):
        raise HTTPException(status_code=409, detail="The signed PDF exists once the letter is fully signed.")
    pdf = None
    path = (row.get("field_values") or {}).get(PDF_KEY)
    if path:
        try:
            pdf = supabase.storage.from_(PDF_BUCKET).download(path)
        except Exception:
            pdf = None
    if not pdf:
        pdf = build_letter_pdf(row["rendered_body"], row.get("title") or "Letter")
    if not pdf:
        raise HTTPException(status_code=500, detail="Could not build the PDF. The signed text is still on the letter.")
    name = _pdf_filename(row.get("title") or "Letter", _candidate_name(row))
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


def _send_final_copies(row: dict) -> None:
    title = row.get("title") or "Letter"
    name = _candidate_name(row)
    html_doc = build_letter_email_html(
        row["rendered_body"], f"The {title} for {name} has been approved and signed. This is the final copy for your records.", title,
    )
    emails, codes = _split_notify(row.get("notify_recipients") or [])
    to_all = list(dict.fromkeys([a for a in [row.get("candidate_email"), HR_CONTACT, *emails] if a]))
    attachments = _store_signed_pdf(row, title, name)
    # Runs AFTER the signature is saved: nothing here may ever turn a recorded
    # signature into an error, and one bad address must not stop the others.
    for addr in to_all:
        try:
            email_service.send_email_detailed(
                addr, f"Signed: {title} | {name}", f"The {title} for {name} is approved and signed. The final copy is in this email.\n",
                kind="offer_signed", html=html_doc, reply_to=HR_CONTACT, letter_id=row["id"], attachments=attachments or None,
            )
        except Exception:
            pass
    for code in codes:
        try:
            supabase.table("hr_offer_notices").insert({
                "letter_id": row["id"], "employee_code": code,
                "message": f"{name} accepted their {title}." if _is_offer(row) else f"{title} for {name} was signed.",
            }).execute()
        except Exception:
            pass


@router.post("/sign/{token}")
def sign(token: str, body: SignBody):
    row, role = _letter_by_token(token)
    status = row.get("approval_status")
    title, name = row.get("title") or "Letter", _candidate_name(row)
    if status == "cancelled":
        raise HTTPException(status_code=409, detail="This letter has been withdrawn by HR. Please contact HR if you have questions.")
    if role == "approver":
        if status != "awaiting_approval":
            raise HTTPException(status_code=409, detail="This letter has already been signed.")
        full_name = _clean_full_name(body.signature)
        initials = "".join(w[0] for w in full_name.split() if w[0].isalpha()).upper()[:6]
        if not body.confirm:
            raise HTTPException(status_code=400, detail="Tick the box to confirm your signature")
        now = _now()
        if not _is_offer(row):
            # Non-offer letters need only the approver's e-signature: stamp it,
            # then send the signed copy to the recipient, HR and notify list.
            stamped = _place_signature(row["rendered_body"], full_name, body.signature_image) + _stamp(
                "Signed electronically", full_name, f"{row['approver_email']} on {now[:10]}")
            updated = supabase.table("hr_generated_letters").update({
                "rendered_body": stamped, "approver_initials": initials, "approved_at": now, "approval_status": "signed",
            }).eq("id", row["id"]).execute().data[0]
            _send_final_copies(updated)
            return {"ok": True, "status": "signed"}
        stamped = _place_signature(row["rendered_body"], full_name, body.signature_image) + _stamp(
            "Approved electronically", full_name, f"{row['approver_email']} on {now[:10]}")
        ctoken = secrets.token_urlsafe(24)
        fv = dict(row.get("field_values") or {})
        fv[DRAFT_BODY_KEY] = row["rendered_body"]  # unsigned text, so a recall can hand HR back an editable draft
        supabase.table("hr_generated_letters").update({
            "rendered_body": stamped, "approver_initials": initials, "approved_at": now,
            "approval_status": "awaiting_candidate", "candidate_token": ctoken, "field_values": fv,
        }).eq("id", row["id"]).execute()
        link = f"{APP_URL}/sign/{ctoken}"
        text = (
            f"Dear {name},\n\nYour {title} from JADE Lifestyles India is ready. Please read it and sign to accept: {link}\n\n"
            f"Questions? Write to {HR_CONTACT}.\n"
        )
        ok, err = email_service.send_email_detailed(
            row["candidate_email"], f"Your {title} from JADE Lifestyles India", text, kind="offer_candidate",
            reply_to=HR_CONTACT, letter_id=row["id"],
        )
        email_service.send_email_detailed(
            HR_CONTACT, f"Offer approved: {name}", f"{title} for {name} was approved ({initials}). It has been sent to {row['candidate_email']} to sign.\n",
            kind="offer_approved", reply_to=HR_CONTACT, letter_id=row["id"],
        )
        return {"ok": True, "status": "awaiting_candidate", "candidate_emailed": ok, "error": err}

    if status != "awaiting_candidate":
        raise HTTPException(status_code=409, detail="This offer has already been signed." if status == "accepted" else "This offer is not ready to sign yet.")
    signature = _clean_full_name(body.signature)
    if not body.confirm:
        raise HTTPException(status_code=400, detail="Type your full name and tick the acceptance box")
    now = _now()
    stamped = row["rendered_body"] + f'<div style="margin-top:1em">{_signature_html(signature, body.signature_image)}</div>' + _stamp(
        "Accepted and signed", signature, f"Signed electronically on {now[:10]}")
    updated = supabase.table("hr_generated_letters").update({
        "rendered_body": stamped, "candidate_signature": signature, "candidate_signed_at": now, "approval_status": "accepted",
    }).eq("id", row["id"]).execute().data[0]
    _send_final_copies(updated)
    if _is_offer(updated):
        _sync_after_signing(updated)
    return {"ok": True, "status": "accepted"}


class WithdrawBody(BaseModel):
    reason: str = ""


def _withdraw(letter_id: str, action: str, reason: str, user: dict) -> dict:
    """Shared by cancel and recall. Allowed only while nobody has signed as the candidate: an accepted
    offer is a signed record and is never changed here."""
    row = maybe_single_data(supabase.table("hr_generated_letters").select("*").eq("id", letter_id).maybe_single().execute())
    if not row:
        raise HTTPException(status_code=404, detail="Letter not found")
    status = row.get("approval_status")
    if status in ("accepted", "signed"):
        raise HTTPException(status_code=409, detail="This letter has already been signed, so it can no longer be cancelled or recalled.")
    if status == "cancelled":
        raise HTTPException(status_code=409, detail="This letter has already been cancelled.")
    if status not in ("awaiting_approval", "awaiting_candidate"):
        raise HTTPException(status_code=409, detail="This letter has not been sent for approval yet, so there is nothing to " + action + ".")
    reason = (reason or "").strip()[:500]
    if not reason:
        raise HTTPException(status_code=400, detail="Give a reason for the " + action + ". It is kept in the audit trail and sent to the people involved.")
    fv = dict(row.get("field_values") or {})
    history = list(fv.get(HISTORY_KEY) or [])
    history.append({"action": action, "from_status": status, "by": user.get("email") or user.get("employee_code") or user.get("id"), "at": _now(), "reason": reason})
    fv[HISTORY_KEY] = history
    update: dict = {"field_values": fv}
    if action == "cancel":
        update["approval_status"] = "cancelled"  # tokens kept on purpose: the old link then says "withdrawn" instead of "not valid"
    else:
        # Back to an editable draft: restore the unsigned text, drop every signature/token so the old links die.
        draft = fv.pop(DRAFT_BODY_KEY, None)
        if draft:
            update["rendered_body"] = draft
        update.update({
            "approval_status": None, "approver_token": None, "candidate_token": None, "approver_initials": None,
            "approved_at": None, "field_values": fv,
        })
    supabase.table("hr_generated_letters").update(update).eq("id", letter_id).execute()

    title, name = row.get("title") or "Letter", _candidate_name(row)
    who = row.get("candidate_email") if status == "awaiting_candidate" else row.get("approver_email")
    notes = f" Reason: {reason}." if reason else ""
    verb = "withdrawn" if action == "cancel" else "recalled for changes"
    mails = [(HR_CONTACT, f"Offer {verb}: {name}", f"The {title} for {name} was {verb} by {user.get('email') or 'HR'}.{notes} Its signing link no longer works.\n")]
    if who:
        mails.append((who, f"{title} {verb}", f"The {title} for {name} has been {verb} and the earlier link no longer works." + notes + (" You will get a new link if it is sent again." if action == "recall" else "") + f"\nQuestions? Write to {HR_CONTACT}.\n"))
    for to, subject, text in mails:
        try:
            email_service.send_email_detailed(to, subject, text, kind=f"offer_{action}", reply_to=HR_CONTACT, letter_id=letter_id)
        except Exception:
            pass  # the state change is already saved; a mail failure must not undo or hide it
    return {"ok": True, "approval_status": update["approval_status"], "notified": who}


def _checkpoints(row: dict, mails: list[dict]) -> dict:
    """Where an offer letter is, step by step, with who/when and every email sent about it. Read-only."""
    status = row.get("approval_status")
    fv = row.get("field_values") or {}
    first = {}
    for m in sorted(mails, key=lambda m: m.get("created_at") or ""):
        if m.get("status") != "failed":
            first.setdefault(m.get("kind"), m)
    sent_to_approver = bool(status in ("awaiting_approval", "awaiting_candidate", "accepted", "signed", "cancelled") and row.get("approver_email"))
    sent_to_candidate = status in ("awaiting_candidate", "accepted", "signed") or "offer_candidate" in first
    signed_by_candidate = bool(row.get("candidate_signed_at")) or status in ("accepted", "signed")
    steps = [
        {"key": "prepared", "label": "Letter prepared", "done": True, "at": row.get("created_at"), "detail": ""},
        {"key": "sent_approver", "label": "Sent to the approver to sign", "done": sent_to_approver,
         "at": (first.get("offer_approval") or {}).get("created_at"), "detail": row.get("approver_email") or ""},
        {"key": "approver_signed", "label": "Approver signed", "done": bool(row.get("approved_at")), "at": row.get("approved_at"),
         "detail": f"initials {row.get('approver_initials')}" if row.get("approver_initials") else ""},
        {"key": "sent_candidate", "label": "Sent to the candidate to sign", "done": sent_to_candidate,
         "at": (first.get("offer_candidate") or {}).get("created_at"), "detail": row.get("candidate_email") or ""},
        {"key": "candidate_signed", "label": "Candidate signed", "done": signed_by_candidate, "at": row.get("candidate_signed_at"),
         "detail": row.get("candidate_signature") or ""},
        {"key": "final_copy", "label": "Signed copy sent to everyone", "done": "offer_signed" in first,
         "at": (first.get("offer_signed") or {}).get("created_at"), "detail": ""},
    ]
    withdrawn = status == "cancelled"
    current = None
    if not withdrawn:
        for s in steps:
            if not s["done"]:
                current = s["key"]
                break
    for s in steps:
        s["state"] = "done" if s["done"] else ("current" if s["key"] == current else "pending")
    events = [{"action": h.get("action"), "at": h.get("at"), "by": h.get("by"), "reason": h.get("reason") or ""} for h in (fv.get(HISTORY_KEY) or [])]
    return {
        "letter_id": row["id"], "status": status or "draft", "withdrawn": withdrawn, "steps": steps, "events": events,
        "emails": [{"kind": m.get("kind"), "to": m.get("to_email"), "subject": m.get("subject"), "status": m.get("status"),
                    "error": m.get("error") or "", "event": m.get("last_event") or "", "at": m.get("created_at")}
                   for m in sorted(mails, key=lambda m: m.get("created_at") or "")],
    }


@router.get("/{letter_id}/checkpoints")
def offer_checkpoints(letter_id: str, user: dict = Depends(require_permission("letters.generate"))):
    row = maybe_single_data(supabase.table("hr_generated_letters").select("*").eq("id", letter_id).maybe_single().execute())
    if not row:
        raise HTTPException(status_code=404, detail="Letter not found")
    try:
        mails = supabase.table("hr_email_log").select("kind,to_email,subject,status,error,last_event,created_at").eq("letter_id", letter_id).execute().data or []
    except Exception:
        mails = []
    return _checkpoints(row, mails)


def _log(row: dict, action: str, user: dict, reason: str = "") -> dict:
    """Append to the audit trail kept in field_values._history; returns the new field_values."""
    fv = dict(row.get("field_values") or {})
    history = list(fv.get(HISTORY_KEY) or [])
    history.append({"action": action, "from_status": row.get("approval_status"), "by": user.get("email") or user.get("employee_code") or user.get("id"), "at": _now(), "reason": reason})
    fv[HISTORY_KEY] = history
    return fv


def _mail(to: str, subject: str, text: str, kind: str, letter_id: str) -> bool:
    """Send with one retry. Never raises: the change is already saved, and a mail failure must not undo or hide it
    (callers return the signing link to HR when this is False)."""
    for _ in range(2):
        try:
            ok, _err = email_service.send_email_detailed(to, subject, text, kind=kind, reply_to=HR_CONTACT, letter_id=letter_id)
            if ok:
                return True
        except Exception:
            pass
    return False


def _guarded_update(letter_id: str, expected_status, update: dict) -> None:
    """Write only if the letter is still in the state the caller checked. If the approver or candidate signed (or HR cancelled)
    in the meantime, nothing is overwritten and the caller gets a clear 409 instead of silently undoing a signature."""
    q = supabase.table("hr_generated_letters").update(update).eq("id", letter_id)
    q = q.eq("approval_status", expected_status) if expected_status else q.is_("approval_status", "null")
    if not (q.execute().data or []):
        raise HTTPException(status_code=409, detail="This letter changed while you were editing it (someone signed or it was withdrawn). Refresh and look again; nothing was changed.")


@router.get("/tracker")
def offer_tracker(user: dict = Depends(require_permission("letters.generate"))):
    """One row per letter that goes through signing (all offers, plus any other letter sent for e-signature),
    newest first, with its six checkpoints and who it is waiting on. Read-only; no letter bodies are returned."""
    cols = "id,letter_type,title,created_at,approval_status,approver_email,candidate_email,notify_recipients,approved_at,candidate_signed_at,candidate_signature,approver_initials,field_values"
    offers = supabase.table("hr_generated_letters").select(cols).like("letter_type", "offer%").order("created_at", desc=True).limit(300).execute().data or []
    try:   # other letters only appear here once they are out for e-signature; if this lookup ever fails the offers still show
        signing = [r for r in (supabase.table("hr_generated_letters").select(cols).neq("approval_status", "").order("created_at", desc=True).limit(150).execute().data or [])
                   if r.get("approval_status") and not str(r.get("letter_type") or "").startswith("offer")]
    except Exception:
        signing = []
    rows = sorted(offers + signing, key=lambda r: r.get("created_at") or "", reverse=True)
    ids = [r["id"] for r in rows]
    mails: dict[str, list[dict]] = {}
    try:
        for i in range(0, len(ids), 80):
            for m in supabase.table("hr_email_log").select("letter_id,kind,status,created_at").in_("letter_id", ids[i:i + 80]).execute().data or []:
                mails.setdefault(m["letter_id"], []).append(m)
    except Exception:
        pass
    now = datetime.now(timezone.utc)
    out = []
    for r in rows:
      try:   # one odd row must never take the whole tracker down
        cp = _checkpoints({**r, "field_values": r.get("field_values") or {}}, mails.get(r["id"], []))
        status = r.get("approval_status")
        waiting = None
        if status == "awaiting_approval":
            waiting = {"role": "approver", "email": r.get("approver_email")}
        elif status == "awaiting_candidate":
            waiting = {"role": "candidate", "email": r.get("candidate_email")}
        since = r.get("approved_at") if status == "awaiting_candidate" else None
        if not since:
            since = max([m.get("created_at") or "" for m in mails.get(r["id"], []) if m.get("kind") in ("offer_approval", "offer_candidate")] or [r.get("created_at") or ""])
        try:
            days = max(0, (now - datetime.fromisoformat(str(since).replace("Z", "+00:00"))).days)
        except Exception:
            days = None
        fv = r.get("field_values") or {}
        out.append({
            "id": r["id"], "title": r.get("title") or "Letter", "letter_type": r["letter_type"], "created_at": r.get("created_at"),
            "name": fv.get("employee_name") or "", "status": cp["status"], "withdrawn": cp["withdrawn"],
            "done": [s["done"] for s in cp["steps"]], "current": next((s["key"] for s in cp["steps"] if s["state"] == "current"), None),
            "labels": [s["label"] for s in cp["steps"]], "waiting_on": waiting, "days_waiting": days if waiting else None,
            "approver_email": r.get("approver_email") or "", "candidate_email": r.get("candidate_email") or "",
            "notify_recipients": r.get("notify_recipients") or [],
            "email_failed": any(m.get("status") == "failed" for m in mails.get(r["id"], [])),
        })
      except Exception:
        continue
    return out


class PeopleBody(BaseModel):
    approver_email: Optional[str] = None      # email or employee ID; None = leave as is
    candidate_email: Optional[str] = None
    notify: Optional[list[str]] = None        # None = leave as is
    include_accounts: bool = True


@router.post("/{letter_id}/people")
def change_people(letter_id: str, body: PeopleBody, user: dict = Depends(require_permission("letters.generate"))):
    """Change who is on a letter that is out for signature, without recalling it. Whoever's link changes gets a fresh one
    (the old link dies) and the person it was taken from is told. Nobody who has already signed can be swapped."""
    row = maybe_single_data(supabase.table("hr_generated_letters").select("*").eq("id", letter_id).maybe_single().execute())
    if not row:
        raise HTTPException(status_code=404, detail="Letter not found")
    status = row.get("approval_status")
    if status not in ("awaiting_approval", "awaiting_candidate"):
        raise HTTPException(status_code=409, detail={"cancelled": "This letter was withdrawn.", None: "Send the letter for approval first; people are set when you send it."}.get(status, "This letter is already signed, so its people can no longer be changed."))
    title, name = row.get("title") or "Letter", _candidate_name(row)
    update: dict = {}
    fv = dict(row.get("field_values") or {})
    notes: list[str] = []
    mails: list[tuple[str, str, str, str]] = []   # (to, subject, text, kind)
    cur_approver, cur_candidate = (row.get("approver_email") or "").lower(), (row.get("candidate_email") or "").lower()

    # --- approver
    if body.approver_email is not None and body.approver_email.strip() and body.approver_email.strip().lower() != cur_approver:
        if status != "awaiting_approval":
            raise HTTPException(status_code=409, detail="The approver has already signed, so they cannot be changed. Recall the letter to start again.")
        approver, person = resolve_signatory(supabase, body.approver_email, DEFAULT_APPROVER, explicit=True)
        if not EMAIL_RE.match(approver):
            raise HTTPException(status_code=400, detail="Enter a valid approver email or employee ID")
        if approver.lower() != cur_approver:
            token = secrets.token_urlsafe(24)
            update.update({"approver_email": approver, "approver_token": token})
            if person:
                sig_name = _person_name(person)
                new_title = (person.get("designation") or "").strip()
                if sig_name:
                    fv["signatory_name"], fv["signatory_email"] = sig_name, approver
                    if new_title:
                        fv["signatory_title"] = new_title
                    update["rendered_body"] = apply_signatory(row["rendered_body"], sig_name, new_title)
            after = "Once you approve, it goes to the candidate to sign and accept." if _is_offer(row) else "Once you sign, the signed copy goes to the recipient and HR."
            mails.append((approver, f"E-signature needed: {title} for {name}",
                          f"The {title} for {name} is ready for your e-signature.\n\nReview it, type your full name and sign: {APP_URL}/sign/{token}\n\n{after}", "offer_approval"))
            if cur_approver:
                mails.append((cur_approver, f"{title} for {name}: you no longer need to sign",
                              f"HR has moved the e-signature on the {title} for {name} to someone else. Your earlier link no longer works.\nQuestions? Write to {HR_CONTACT}.\n", "offer_people_changed"))
            notes.append(f"approver {cur_approver or '-'} -> {approver}")

    # --- candidate
    if body.candidate_email is not None and body.candidate_email.strip() and body.candidate_email.strip().lower() != cur_candidate:
        candidate = body.candidate_email.strip().lower()
        if not EMAIL_RE.match(candidate):
            raise HTTPException(status_code=400, detail="Enter a valid candidate email address")
        update["candidate_email"] = candidate
        if status == "awaiting_candidate":
            ctoken = secrets.token_urlsafe(24)   # the link already sent to the old address dies
            update["candidate_token"] = ctoken
            mails.append((candidate, f"Your {title} from JADE Lifestyles India",
                          f"Dear {name},\n\nYour {title} from JADE Lifestyles India is ready. Please read it and sign to accept: {APP_URL}/sign/{ctoken}\n\nQuestions? Write to {HR_CONTACT}.\n", "offer_candidate"))
            if cur_candidate:
                mails.append((cur_candidate, f"{title} sent to a different address",
                              f"The {title} for {name} was re-sent to another email address and the earlier link no longer works.\nQuestions? Write to {HR_CONTACT}.\n", "offer_people_changed"))
        notes.append(f"candidate {cur_candidate or '-'} -> {candidate}")

    # --- who gets the signed copy
    if body.notify is not None:
        recipients = _recipients(body.notify, body.include_accounts)
        if sorted(recipients) != sorted(row.get("notify_recipients") or []):
            update["notify_recipients"] = recipients
            notes.append("copy recipients changed")

    if not update:
        return {"ok": True, "changed": False, "message": "Nothing was different, so nothing changed."}
    fv = _log({**row, "field_values": fv}, "change_people", user, "; ".join(notes))
    update["field_values"] = fv
    _guarded_update(letter_id, status, update)
    sent = {to: _mail(to, subj, text, kind, letter_id) for to, subj, text, kind in mails}
    _mail(HR_CONTACT, f"People changed on {title} for {name}", f"{user.get('email') or 'HR'} changed: {'; '.join(notes)}.\n", "offer_people_changed", letter_id)
    # If a signing email did not go out, hand HR the link so it can be sent by hand: nobody is ever left without one.
    links = {}
    if update.get("approver_token") and not sent.get(update["approver_email"], True):
        links["approver"] = f"{APP_URL}/sign/{update['approver_token']}"
    if update.get("candidate_token") and not sent.get(update.get("candidate_email"), True):
        links["candidate"] = f"{APP_URL}/sign/{update['candidate_token']}"
    return {"ok": True, "changed": True, "changes": notes, "emailed": sent, "links_to_send_by_hand": links}


@router.post("/{letter_id}/resend")
def resend_link(letter_id: str, user: dict = Depends(require_permission("letters.generate"))):
    """Nudge: email the current signing link again to whoever the letter is waiting on. The link itself does not change."""
    row = maybe_single_data(supabase.table("hr_generated_letters").select("*").eq("id", letter_id).maybe_single().execute())
    if not row:
        raise HTTPException(status_code=404, detail="Letter not found")
    status = row.get("approval_status")
    title, name = row.get("title") or "Letter", _candidate_name(row)
    if status == "awaiting_approval" and row.get("approver_token"):
        to, link = row["approver_email"], f"{APP_URL}/sign/{row['approver_token']}"
        text, kind = f"Reminder: the {title} for {name} is waiting for your e-signature.\n\nReview it, type your full name and sign: {link}\n", "offer_approval"
    elif status == "awaiting_candidate" and row.get("candidate_token"):
        to, link = row["candidate_email"], f"{APP_URL}/sign/{row['candidate_token']}"
        text, kind = f"Dear {name},\n\nReminder: your {title} from JADE Lifestyles India is waiting for your signature: {link}\n\nQuestions? Write to {HR_CONTACT}.\n", "offer_candidate"
    else:
        raise HTTPException(status_code=409, detail="This letter is not waiting on anyone's signature.")
    ok = _mail(to, f"Reminder: {title}" + (f" for {name}" if kind == "offer_approval" else ""), text, kind, letter_id)
    try:
        supabase.table("hr_generated_letters").update({"field_values": _log(row, "resend", user, to)}).eq("id", letter_id).eq("approval_status", status).execute()
    except Exception:
        pass   # the reminder is the point; a failed audit line must not turn a sent reminder into an error
    return {"ok": True, "emailed": ok, "to": to, "sign_link": link if not ok else None}


@router.post("/{letter_id}/cancel")
def cancel_offer(letter_id: str, body: WithdrawBody, user: dict = Depends(require_permission("letters.generate"))):
    """Withdraw a letter for good before the candidate has signed. The old signing links show 'withdrawn'."""
    return _withdraw(letter_id, "cancel", body.reason, user)


@router.post("/{letter_id}/recall")
def recall_offer(letter_id: str, body: WithdrawBody, user: dict = Depends(require_permission("letters.generate"))):
    """Pull a letter back to an editable draft before the candidate has signed. HR then edits it
    (PUT /api/letters/history/{id}) and sends it for approval again, which issues fresh links."""
    return _withdraw(letter_id, "recall", body.reason, user)


# --- e-sign prompt for the approver's own dashboard (no emailed link needed) ---

def _my_pending(user: dict) -> list[dict]:
    email = (user.get("email") or "").strip().lower()
    if not email:
        return []
    return (
        supabase.table("hr_generated_letters").select("*").eq("approval_status", "awaiting_approval")
        .eq("approver_email", email).order("created_at", desc=True).execute().data or []
    )


@router.get("/my-pending-signatures")
def my_pending_signatures(user: dict = Depends(get_current_user)):
    return [
        {"id": r["id"], "title": r.get("title") or "Letter", "candidate_name": _candidate_name(r),
         "is_offer": _is_offer(r), "rendered_body": r["rendered_body"], "created_at": r.get("created_at")}
        for r in _my_pending(user)
    ]


@router.post("/my-pending-signatures/{letter_id}/sign")
def sign_my_pending(letter_id: str, body: SignBody, user: dict = Depends(get_current_user)):
    row = next((r for r in _my_pending(user) if r["id"] == letter_id), None)
    if not row:
        raise HTTPException(status_code=404, detail="Nothing waiting for your signature on that letter")
    return sign(row["approver_token"], body)


@router.get("/my-notices")
def my_notices(user: dict = Depends(get_current_user)):
    code = user.get("employee_code")
    if not code:
        return []
    return (
        supabase.table("hr_offer_notices").select("id,message,created_at,letter_id").eq("employee_code", code)
        .order("created_at", desc=True).limit(10).execute().data or []
    )
