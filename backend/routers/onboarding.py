import base64
import logging
import secrets
from initial_passwords import initial_employee_password
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import email_service
from auth import get_current_user, hash_password, require_permission, user_can
from database import maybe_single_data, supabase
from workflow_log import record_step
import re

from models import ReorderIn, OnboardingFieldIn, OnboardingLocationIn, OnboardingResolve, OnboardingSubmissionCreate, OnboardingUpload

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])

BUCKET = "onboarding-documents"
# Kept comfortably under Vercel's serverless function request-body limit —
# base64 inflates this ~33% before it even reaches the JSON envelope.
MAX_UPLOAD_BYTES = 4 * 1024 * 1024

DATE_FIELDS = ("date_of_birth", "date_of_joining", "date_of_offer_letter")

# Compensation + bank fields — gated by salary.view the same way
# routers/employees.py's SALARY_FIELDS are; the salary-slip uploads are
# just as sensitive so their signed URLs are withheld alongside these.
SENSITIVE_SUBMISSION_FIELDS = (
    "basic", "hra", "conveyance", "other_allowance", "monthly_ctc",
    "bank_name", "bank_account_no", "bank_ifsc",
)


@router.post("/upload")
def upload_document(body: OnboardingUpload):
    """Public — a new joinee has no login yet. Called once per file from the
    onboarding form rather than bundling every file into the final submit
    payload, so one large photo never risks blowing past the request body
    size limit. Mirrors routers/selfie.py's base64-in-JSON upload pattern."""
    try:
        raw = body.content_base64.split(",", 1)[-1]
        file_bytes = base64.b64decode(raw)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid file data")
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="File too large — please use an image under 4MB")

    now = datetime.now(timezone.utc)
    safe_name = body.filename.replace("/", "_").replace("\\", "_") or "file"
    path = f"{now.strftime('%Y%m%d_%H%M%S')}_{now.microsecond}_{safe_name}"
    try:
        supabase.storage.from_(BUCKET).upload(path, file_bytes, {"content-type": body.content_type})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Upload failed: {e}")
    return {"path": path}


FIELD_TYPES = {"text", "textarea", "number", "date", "select", "checkbox", "file"}
KEY_RE = re.compile(r"[^a-z0-9]+")


def _all_active_fields() -> list[dict]:
    """HR-defined extra fields. Empty if sql/080 hasn't been applied, so the
    built-in form keeps working either way."""
    try:
        return (
            supabase.table("hr_onboarding_fields").select("*").eq("is_active", True)
            .order("sort_order").order("created_at").execute().data or []
        )
    except Exception:
        return []


def _active_fields() -> list[dict]:
    """The extra fields the CANDIDATE answers (public form + validation).
    Fields HR marked "filled by HR" are left out: the candidate never sees or
    owes them."""
    return [f for f in _all_active_fields() if not f.get("hr_only")]


@router.get("/fields")
def public_fields():
    """Public — the form renders these after the built-in sections."""
    return [
        {k: f[k] for k in ("field_key", "label", "field_type", "options", "required", "section", "help_text")}
        for f in _active_fields()
    ]


DEFAULT_LOCATIONS = [
    {"value": "Madhu Estate, Mumbai", "is_hq": True, "sort_order": 1,
     "address": "Jade Lifestyles India, Madhu Estate, 2nd Floor B wing, Pandurang Budhkar Marg, Lower Parel, Mumbai 400013"},
    *[{"value": v, "is_hq": False, "sort_order": i, "address": ""} for i, v in enumerate(
        ["Pedder Road, Mumbai", "Mehrauli (Ambawatta), Delhi", "Emporio, Delhi", "Ahmedabad", "Kolkata"], start=2)],
]


def _active_locations() -> list[dict]:
    """Place-of-work options; built-in defaults if sql/084 isn't applied yet."""
    try:
        rows = (supabase.table("hr_onboarding_locations").select("*").eq("is_active", True)
                .order("sort_order").order("created_at").execute().data)
        return rows or DEFAULT_LOCATIONS
    except Exception:
        return DEFAULT_LOCATIONS


@router.get("/locations")
def public_locations():
    return [{k: l.get(k) for k in ("value", "address", "is_hq")} for l in _active_locations()]


@router.get("/admin/locations")
def admin_locations(user: dict = Depends(require_permission("onboarding.manage"))):
    try:
        return supabase.table("hr_onboarding_locations").select("*").order("sort_order").order("created_at").execute().data or []
    except Exception:
        return [{**l, "id": None} for l in DEFAULT_LOCATIONS]


def _clean_location(body: OnboardingLocationIn) -> dict:
    value = body.value.strip()
    if not value:
        raise HTTPException(status_code=400, detail="A place of work needs a name")
    return {"value": value, "address": body.address.strip(), "is_hq": body.is_hq,
            "sort_order": body.sort_order, "is_active": body.is_active}


@router.post("/admin/locations")
def create_location(body: OnboardingLocationIn, user: dict = Depends(require_permission("onboarding.manage"))):
    try:
        return supabase.table("hr_onboarding_locations").insert(_clean_location(body)).execute().data[0]
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=409, detail="Could not save — name already exists, or sql/084_onboarding_locations.sql is not applied")


@router.put("/admin/locations/{location_id}")
def update_location(location_id: str, body: OnboardingLocationIn, user: dict = Depends(require_permission("onboarding.manage"))):
    resp = supabase.table("hr_onboarding_locations").update(_clean_location(body)).eq("id", location_id).execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Place of work not found")
    return resp.data[0]


@router.delete("/admin/locations/{location_id}")
def delete_location(location_id: str, user: dict = Depends(require_permission("onboarding.manage"))):
    supabase.table("hr_onboarding_locations").update({"is_active": False}).eq("id", location_id).execute()
    return {"ok": True}


# Built-in questions HR can never hide: the name and email are how a submission is
# matched to a biometric code and how the offer letter and login reach the person.
LOCKED_CORE_FIELDS = frozenset({"full_name", "email"})
CORE_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,48}$")


class CoreFieldIn(BaseModel):
    is_hidden: bool = False
    hr_only: bool = False  # not asked of the candidate; HR fills it in on the submission
    label: Optional[str] = None
    required: Optional[bool] = None


def _core_overrides() -> dict:
    try:
        rows = supabase.table("hr_onboarding_core_fields").select("field_key,is_hidden,hr_only,label,required,sort_order").execute().data or []
    except Exception:  # sql/087 not applied yet: every built-in field behaves as before
        return {}
    return {
        r["field_key"]: {
            "hidden": bool(r["is_hidden"]), "hr_only": bool(r.get("hr_only")),
            "label": r.get("label") or "", "required": r.get("required"), "order": r.get("sort_order"),
        }
        for r in rows
    }


@router.get("/core-fields")
def public_core_fields():
    """Public — the form reads this to hide/rename/re-require built-in questions."""
    out = _core_overrides()
    for key in LOCKED_CORE_FIELDS:
        if key in out:
            out[key]["hidden"] = False
            out[key]["hr_only"] = False
    return out


@router.put("/admin/core-fields/{field_key}")
def set_core_field(field_key: str, body: CoreFieldIn, user: dict = Depends(require_permission("onboarding.manage"))):
    if not CORE_KEY_RE.match(field_key):
        raise HTTPException(status_code=400, detail="Unknown field")
    if field_key in LOCKED_CORE_FIELDS and (body.is_hidden or body.hr_only or body.required is False):
        raise HTTPException(status_code=400, detail="Name and email must be filled in by the candidate")
    label = (body.label or "").strip()[:120] or None
    if not body.is_hidden and not body.hr_only and label is None and body.required is None:
        # nothing left to override: back to the built-in label/required/visibility. The row stays only if it
        # carries a position (drag-and-drop order), otherwise it is removed.
        try:
            supabase.table("hr_onboarding_core_fields").update(
                {"is_hidden": False, "hr_only": False, "label": None, "required": None}
            ).eq("field_key", field_key).execute()
            supabase.table("hr_onboarding_core_fields").delete().eq("field_key", field_key).is_("sort_order", "null").execute()
        except Exception:
            pass
        return {"ok": True, "reset": True}
    try:
        supabase.table("hr_onboarding_core_fields").upsert({
            "field_key": field_key, "is_hidden": body.is_hidden, "hr_only": body.hr_only, "label": label, "required": body.required,
            "updated_by": user["id"], "updated_at": datetime.now(timezone.utc).isoformat(),
        }, on_conflict="field_key").execute()
    except Exception:
        raise HTTPException(status_code=503, detail="The form builder is not fully set up yet (run sql/087_onboarding_core_fields.sql)")
    return {"ok": True}


class CoreOrderIn(BaseModel):
    keys: list[str]


@router.put("/admin/core-fields-order")
def reorder_core_fields(body: CoreOrderIn, user: dict = Depends(require_permission("onboarding.manage"))):
    """Drag-and-drop order of the built-in questions within a section (position in `keys`)."""
    keys = [k for k in body.keys if CORE_KEY_RE.match(k)]
    now = datetime.now(timezone.utc).isoformat()
    try:
        supabase.table("hr_onboarding_core_fields").upsert(
            [{"field_key": k, "sort_order": i, "updated_by": user["id"], "updated_at": now} for i, k in enumerate(keys)],
            on_conflict="field_key",
        ).execute()
    except Exception:
        raise HTTPException(status_code=503, detail="Reordering needs sql/087_onboarding_core_fields.sql")
    return {"ok": True}


@router.put("/admin/fields-order")
def reorder_custom_fields(body: ReorderIn, user: dict = Depends(require_permission("onboarding.manage"))):
    for position, field_id in enumerate(body.ids):
        supabase.table("hr_onboarding_fields").update({"sort_order": position}).eq("id", field_id).execute()
    return {"ok": True}


@router.put("/admin/locations-order")
def reorder_locations(body: ReorderIn, user: dict = Depends(require_permission("onboarding.manage"))):
    for position, location_id in enumerate(body.ids):
        supabase.table("hr_onboarding_locations").update({"sort_order": position}).eq("id", location_id).execute()
    return {"ok": True}


@router.get("/admin/core-fields")
def admin_core_fields(user: dict = Depends(require_permission("onboarding.manage"))):
    return _core_overrides()


def _clean_field(body: OnboardingFieldIn) -> dict:
    label = body.label.strip()
    if not label:
        raise HTTPException(status_code=400, detail="A field needs a label")
    if body.field_type not in FIELD_TYPES:
        raise HTTPException(status_code=400, detail=f"Field type must be one of: {', '.join(sorted(FIELD_TYPES))}")
    options = [o.strip() for o in body.options if o.strip()]
    if body.field_type == "select" and not options:
        raise HTTPException(status_code=400, detail="A dropdown needs at least one option")
    return {
        "label": label,
        "field_type": body.field_type,
        "options": options if body.field_type == "select" else [],
        "required": body.required,
        "section": body.section.strip() or "Additional Details",
        "help_text": body.help_text.strip(),
        "sort_order": body.sort_order,
        "is_active": body.is_active,
        "hr_only": body.hr_only,
    }


def _without_hr_only(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "hr_only"}


@router.get("/admin/fields")
def admin_fields(user: dict = Depends(require_permission("onboarding.manage"))):
    try:
        return supabase.table("hr_onboarding_fields").select("*").order("sort_order").order("created_at").execute().data or []
    except Exception:
        return []


@router.post("/admin/fields")
def create_field(body: OnboardingFieldIn, user: dict = Depends(require_permission("onboarding.manage"))):
    row = _clean_field(body)
    base = KEY_RE.sub("_", row["label"].lower()).strip("_") or "field"
    taken = {f["field_key"] for f in supabase.table("hr_onboarding_fields").select("field_key").execute().data or []}
    key, n = base, 2
    while key in taken:  # keys are permanent once answers exist, so never reuse one
        key, n = f"{base}_{n}", n + 1
    row.update({"field_key": key, "updated_by": user["id"]})
    try:
        try:
            return supabase.table("hr_onboarding_fields").insert(row).execute().data[0]
        except Exception:
            if not row.get("hr_only"):  # sql/087 (hr_only column) not applied yet: save without it
                return supabase.table("hr_onboarding_fields").insert(_without_hr_only(row)).execute().data[0]
            raise
    except Exception:
        raise HTTPException(status_code=503, detail="Custom fields are not set up yet (run sql/080 and sql/087)")


@router.put("/admin/fields/{field_id}")
def update_field(field_id: str, body: OnboardingFieldIn, user: dict = Depends(require_permission("onboarding.manage"))):
    row = _clean_field(body)
    row.update({"updated_by": user["id"], "updated_at": datetime.now(timezone.utc).isoformat()})
    try:
        resp = supabase.table("hr_onboarding_fields").update(row).eq("id", field_id).execute()
    except Exception:
        if row.get("hr_only"):
            raise HTTPException(status_code=503, detail="'Filled by HR' needs sql/087_onboarding_core_fields.sql")
        resp = supabase.table("hr_onboarding_fields").update(_without_hr_only(row)).eq("id", field_id).execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Field not found")
    return resp.data[0]


@router.delete("/admin/fields/{field_id}")
def delete_field(field_id: str, user: dict = Depends(require_permission("onboarding.manage"))):
    # Hide, don't drop: answers already stored on submissions stay readable.
    resp = supabase.table("hr_onboarding_fields").update({"is_active": False}).eq("id", field_id).execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Field not found")
    return {"ok": True}


def _validated_custom_values(values: dict, fields: list[dict]) -> dict:
    out, missing = {}, []
    for f in fields:
        raw = values.get(f["field_key"])
        if f["field_type"] == "checkbox":
            val = bool(raw)
            empty = not val
        elif isinstance(raw, list):
            val = [str(x) for x in raw][:10]
            empty = not val
        else:
            val = ("" if raw is None else str(raw)).strip()[:2000]
            empty = not val
            if f["field_type"] == "select" and val and val not in (f.get("options") or []):
                raise HTTPException(status_code=400, detail=f"Invalid choice for {f['label']}")
        if f["required"] and empty:
            missing.append(f["label"])
        out[f["field_key"]] = val
    if missing:
        raise HTTPException(status_code=400, detail="Please fill in: " + ", ".join(missing))
    return out


@router.post("/submit")
def submit_onboarding(body: OnboardingSubmissionCreate):
    """Public — the new-joinee-details form (replaces the external Zoho
    form). Lands in the review queue below; never writes to hr_employees/
    hr_employee_profile directly — see resolve_submission for that."""
    row = body.model_dump()
    if row.get("current_same_as_permanent"):
        for n in ("1", "2", "3", "4"):
            row["current_address_line" + n] = row.get("address_line" + n, "")
    custom = _validated_custom_values(row.pop("custom_values", {}) or {}, _active_fields())
    if custom:
        row["custom_values"] = custom
    for date_field in DATE_FIELDS:
        if row[date_field] is not None:
            row[date_field] = row[date_field].isoformat()
    row["status"] = "pending"
    row["submitted_at"] = datetime.now(timezone.utc).isoformat()
    inserted = supabase.table("hr_onboarding_submissions").insert(row).execute()
    email_service.notify_onboarding_submitted(row, email_service.HR_NOTIFY_EMAIL)
    return {"id": inserted.data[0]["id"], "reference_no": inserted.data[0].get("reference_no")}


def _signed_url(path: str | None, download_as: str | None = None) -> str | None:
    if not path:
        return None
    try:
        opts = {"download": download_as} if download_as else None
        resp = supabase.storage.from_(BUCKET).create_signed_url(path, 3600, opts)
        return resp.get("signedURL") or resp.get("signed_url")
    except Exception:
        return None


def _download_name(submission: dict, label: str, path: str) -> str:
    """'Rahul Shah - Aadhar front.jpg': the file name HR gets when they press Download."""
    import re
    who = re.sub(r"[^A-Za-z0-9 ._-]+", "", (submission.get("full_name") or "Candidate")).strip() or "Candidate"
    ext = path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
    return f"{who} - {label}" + (f".{ext}" if ext else "")


def _with_signed_urls(submission: dict, include_salary_slips: bool = True) -> dict:
    for key, field, label in (
        ("aadhar_front_url", "aadhar_front_path", "Aadhar front"),
        ("aadhar_back_url", "aadhar_back_path", "Aadhar back"),
        ("pan_card_url", "pan_card_path", "PAN card"),
        ("photo_url", "photo_path", "Photo"),
        ("resume_url", "resume_path", "Resume"),
    ):
        path = submission.get(field)
        submission[key] = _signed_url(path)
        submission[key.replace("_url", "_download_url")] = (
            _signed_url(path, _download_name(submission, label, path)) if path else None
        )
    slips = submission.get("salary_slip_paths") or [] if include_salary_slips else []
    submission["salary_slip_urls"] = [u for u in (_signed_url(p) for p in slips) if u]
    submission["salary_slip_download_urls"] = [
        _signed_url(p, _download_name(submission, f"Salary slip {i + 1}", p)) for i, p in enumerate(slips)
    ]
    return submission


def _sanitize_submission(submission: dict, user: dict) -> dict:
    # No self-view exception here — a submission isn't a logged-in employee
    # yet, just a candidate record; only salary.view unlocks the compensation
    # figures and bank details, same as everywhere else in this app.
    if not user_can(user, "salary.view"):
        for field in SENSITIVE_SUBMISSION_FIELDS:
            submission.pop(field, None)
        submission.pop("salary_slip_paths", None)
    return submission


def _mask(value, keep: int = 4) -> str:
    """Show only the last digits of an ID or account number on the self-view page."""
    text = str(value or "").strip()
    return ("•" * max(len(text) - keep, 0) + text[-keep:]) if text else ""


def own_record_view(emp: dict, prof: dict, manager_name: str = "") -> dict:
    """The employee's own details, shaped like an onboarding submission so the same page can show it. Pure (unit-tested).
    Aadhaar, PAN and the bank account number are masked to the last 4; documents are held by HR; pay is never included."""
    full_name = f"{emp.get('first_name') or ''} {emp.get('last_name') or ''}".strip()
    hours = emp.get("standard_hours_per_day")
    return {
        "source": "employee_record", "submitted_at": None,
        "employee_code": emp.get("employee_code") or "", "full_name": full_name,
        "date_of_birth": prof.get("date_of_birth"), "mobile": emp.get("phone") or "", "emergency_contact_no": prof.get("emergency_contact_no") or "",
        "email": emp.get("email") or prof.get("personal_email_id") or "",
        "address_line1": prof.get("permanent_address") or "", "address_line2": "", "address_line3": "", "address_line4": "",
        "current_address": prof.get("current_address") or "",
        "designation": emp.get("designation") or "", "department": emp.get("department") or "", "company": prof.get("company") or "",
        "place_of_work": emp.get("location") or "", "date_of_joining": emp.get("date_of_joining"),
        "confirmation_date": prof.get("confirmation_date"),
        "reporting_manager": manager_name or prof.get("reporting_to") or "",
        "timings_and_days": prof.get("time_slot") or "", "shift_hours": f"{float(hours):g} hours a day" if hours else "",
        "bank_name": prof.get("bank_name") or "", "bank_account_no": _mask(prof.get("bank_account_no")), "bank_ifsc": prof.get("bank_ifsc") or "",
        "aadhar_no": _mask(prof.get("aadhar_no")), "pan_no": _mask(prof.get("pan_no")),
    }


def _own_record_view(employee_id: str) -> dict | None:
    emp = maybe_single_data(supabase.table("hr_employees").select(
        "employee_code,first_name,last_name,designation,department,location,date_of_joining,phone,email,standard_hours_per_day"
    ).eq("id", employee_id).maybe_single().execute())
    if not emp:
        return None
    prof = maybe_single_data(supabase.table("hr_employee_profile").select(
        "date_of_birth,emergency_contact_no,personal_email_id,current_address,permanent_address,company,confirmation_date,time_slot,"
        "bank_name,bank_account_no,bank_ifsc,aadhar_no,pan_no,reporting_to,reporting_to_id"
    ).eq("employee_id", employee_id).maybe_single().execute()) or {}
    manager = ""
    if prof.get("reporting_to_id"):
        m = maybe_single_data(supabase.table("hr_employees").select("first_name,last_name").eq("id", prof["reporting_to_id"]).maybe_single().execute())
        manager = f"{(m or {}).get('first_name') or ''} {(m or {}).get('last_name') or ''}".strip()
    return own_record_view(emp, prof, manager)


@router.get("/my-submission")
def my_submission(user: dict = Depends(get_current_user)):
    """Self-view for an employee whose onboarding form got auto-resolved (or
    manually resolved by HR) onto their own employee_id — lets them see what
    they originally submitted (personal/bank/document details) from their
    own dashboard. Unlike get_submission below, this is scoped to exactly
    the caller's own record, so it's never gated by onboarding.manage —
    same self-view reasoning as /api/me/my-payslip."""
    resp = (
        supabase.table("hr_onboarding_submissions").select("*")
        .eq("created_employee_id", user["id"]).eq("status", "approved")
        .order("resolved_at", desc=True).limit(1).maybe_single().execute()
    )
    submission = maybe_single_data(resp)
    if not submission:
        # Almost everyone joined before the online form existed (HR 2026-12-12: "employees are unable to see their own details"),
        # so show what HR holds on their own record instead of an empty page. Their own data only; never pay.
        record = _own_record_view(user["id"])
        if record:
            return record
        raise HTTPException(status_code=404, detail="No onboarding submission on file")
    return _with_signed_urls(submission, include_salary_slips=True)


class SendLinkBody(BaseModel):
    name: str = ""
    email: str
    intern: bool = False


@router.post("/send-link")
def send_onboarding_link(body: SendLinkBody, user: dict = Depends(require_permission("onboarding.manage"))):
    """HR emails the joining-form link to a candidate (for people who did not come through Careers)."""
    from careers_dispatch import ONBOARDING_URL
    from letter_email import HR_CONTACT
    email = body.email.strip().lower()
    if not re.fullmatch(r"[^@\s]{1,64}@[^@\s.]{1,255}(?:\.[^@\s.]{1,63}){1,8}", email):
        raise HTTPException(status_code=400, detail="Enter a valid email address")
    first = (re.sub(r"[^A-Za-z .'\-]", "", body.name).split() or ["there"])[0]
    link = ONBOARDING_URL + ("?for=intern" if body.intern else "")
    text = (f"Dear {first},\n\nWelcome to JADE. Please complete your onboarding form so we can set up your joining: {link}\n\n"
            f"Keep your ID proofs and bank details handy. Questions? Write to {HR_CONTACT}.\n")
    ok, err = email_service.send_email_detailed(email, "Complete your JADE onboarding form", text, kind="onboarding_link", reply_to=HR_CONTACT)
    if not ok:
        return {"ok": False, "link": link, "error": err, "message": f"The email could not be sent ({err}). You can send this link by hand."}
    return {"ok": True, "link": link, "message": f"Link emailed to {email}."}


@router.get("/submissions")
def list_submissions(status: str | None = None, user: dict = Depends(require_permission("onboarding.manage"))):
    cols = (
        "id,status,submitted_at,full_name,designation,department,place_of_work,date_of_joining,"
        "admin_note,resolved_at,created_employee_id"
    )
    for select in (cols + ",reference_no", cols):  # second pass: sql/080 not applied yet
        try:
            query = supabase.table("hr_onboarding_submissions").select(select)
            if status:
                query = query.eq("status", status)
            return query.order("submitted_at", desc=True).execute().data
        except Exception:
            if select == cols:
                raise


@router.get("/submissions/{submission_id}")
def get_submission(submission_id: str, user: dict = Depends(require_permission("onboarding.manage"))):
    resp = supabase.table("hr_onboarding_submissions").select("*").eq("id", submission_id).maybe_single().execute()
    submission = maybe_single_data(resp)
    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found")
    can_view_salary = user_can(user, "salary.view")
    submission = _with_signed_urls(submission, include_salary_slips=can_view_salary)
    return _sanitize_submission(submission, user)


from shift_hours import ALLOWED_SHIFT_HOURS, hours_from_work_hours

OFFER_LETTER_TYPES = ("offer_employment", "offer_internship")


def _offer_details_for(submission: dict) -> dict:
    """What the candidate's offer letter already says, so HR does not retype it at approval: the newest offer letter (not
    withdrawn) matched on the candidate's email, else their exact name. Returns {} when there is none. Never raises."""
    try:
        email = (submission.get("email") or "").strip().lower()
        name = (submission.get("full_name") or "").strip().lower()
        rows = (supabase.table("hr_generated_letters").select("letter_type,field_values,created_at")
                .in_("letter_type", list(OFFER_LETTER_TYPES)).order("created_at", desc=True).limit(500).execute().data or [])
        for r in rows:
            fv = r.get("field_values") or {}
            if fv.get("approval_status") == "cancelled":
                continue
            if (email and str(fv.get("email", "")).strip().lower() == email) or (name and str(fv.get("employee_name", "")).strip().lower() == name):
                out = {
                    "letter_type": r["letter_type"],
                    "company": fv.get("company_name") or "",
                    "department": fv.get("department") or "",
                    "designation": fv.get("designation") or "",
                    "employee_category": "intern" if r["letter_type"] == "offer_internship" else (fv.get("employee_category") if fv.get("employee_category") in VALID_APPROVAL_CATEGORIES else ""),
                    "reporting_to_id": "", "reporting_to_name": (fv.get("reporting_manager") or "").strip(),
                    "work_hours": fv.get("work_hours") or "", "shift_hours": hours_from_work_hours(fv.get("work_hours")),
                }
                mgr_name = out["reporting_to_name"].lower()
                if mgr_name:
                    for e in supabase.table("hr_employees").select("id,first_name,last_name").eq("is_active", True).execute().data or []:
                        if f"{e.get('first_name','')} {e.get('last_name') or ''}".strip().lower() == mgr_name:
                            out["reporting_to_id"] = e["id"]
                            break
                return out
    except Exception:
        logging.getLogger(__name__).exception("offer letter lookup failed for onboarding submission")
    return {}


@router.get("/submissions/{submission_id}/offer-details")
def submission_offer_details(submission_id: str, user: dict = Depends(require_permission("onboarding.manage"))):
    submission = maybe_single_data(supabase.table("hr_onboarding_submissions").select("*").eq("id", submission_id).maybe_single().execute())
    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found")
    return {"offer": _offer_details_for(submission)}


INTERN_TIME_SLOT = "10:00 AM – 6:30 PM"  # intern default shift; must match payroll.SHIFT_START_BY_TIME_SLOT. (The older "Intern (10:00 AM – 6:00 PM)" slot stays registered for interns already set up with it.)
VALID_APPROVAL_CATEGORIES = ("corporate", "factory_retail", "intern")


def _category_fields(category: str) -> tuple[str, bool]:
    """(employee_category, is_intern). "Intern" is an approval preset, not a stored category: hr_employees.employee_category
    is constrained to corporate/factory_retail (sql/009), and interns get the same non-corporate leave/late rules as
    retail staff, so they are stored as factory_retail with is_intern set."""
    if category == "intern":
        return "factory_retail", True
    return category, False


def _profile_row_from_submission(submission: dict, employee_id: str, time_slot: str | None = None) -> dict:
    address = "\n".join(
        line for line in (
            submission.get("address_line1", ""), submission.get("address_line2", ""),
            submission.get("address_line3", ""), submission.get("address_line4", ""),
        ) if line
    )
    current_address = "\n".join(
        line for line in (
            submission.get(f"current_address_line{n}", "") for n in (1, 2, 3, 4)
        ) if line
    )
    if submission.get("current_same_as_permanent") or not current_address:
        current_address = address   # same as permanent, or an older submission that never asked
    row = {
        "employee_id": employee_id,
        "date_of_birth": submission.get("date_of_birth"),
        "aadhar_no": submission.get("aadhar_no", ""),
        "pan_no": submission.get("pan_no", ""),
        "bank_name": submission.get("bank_name", ""),
        "bank_account_no": submission.get("bank_account_no", ""),
        "bank_ifsc": submission.get("bank_ifsc", ""),
        "emergency_contact_no": submission.get("emergency_contact_no", ""),
        "permanent_address": address,
        "current_address": current_address,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if time_slot:
        row["time_slot"] = time_slot
    return row


def _attach_submission_to_employee(submission: dict, employee_id: str, category: str = "factory_retail", time_slot: str | None = None) -> None:
    """Fills in the KYC/personal detail the onboarding form collected (DOB,
    bank, address, ...) onto an hr_employees row that already exists —
    either a bare biometric.py:_auto_provision_employees stub, or a normal
    record employee_roster_sync.py created from the SmartOffice master.
    Never touches employee_code/role/password/is_active: those belong to
    whichever process (biometric first-punch or roster sync) actually
    created this row, not to the onboarding form."""
    employee = maybe_single_data(
        supabase.table("hr_employees").select("email,phone,designation,department,location,date_of_joining")
        .eq("id", employee_id).maybe_single().execute()
    ) or {}
    fill = {
        "email": submission.get("email", ""),
        "phone": submission.get("mobile", ""),
        "designation": submission.get("designation", ""),
        "department": submission.get("department", ""),
        "location": submission.get("place_of_work", ""),
        "date_of_joining": submission.get("date_of_joining"),
    }
    # Only back-fill fields the biometric/roster-sync record left blank —
    # never overwrite real data those processes already set.
    update_body = {k: v for k, v in fill.items() if v and not employee.get(k)}
    _, is_intern = _category_fields(category)
    if is_intern:
        update_body["is_intern"] = True
    if update_body:
        supabase.table("hr_employees").update(update_body).eq("id", employee_id).execute()

    supabase.table("hr_employee_profile").upsert(
        _profile_row_from_submission(submission, employee_id, time_slot or (INTERN_TIME_SLOT if is_intern else None)), on_conflict="employee_id"
    ).execute()


def sync_personal_info_from_submission(submission: dict, employee_id: str) -> int:
    """Offer signed: copy the joining-form details onto the employee's record, FILLING BLANKS ONLY. Anything HR (or
    the employee) already set is kept, so a later sync never undoes a correction. Returns how many fields were filled.
    Never creates an employee and never touches code, role, password or pay."""
    employee = maybe_single_data(
        supabase.table("hr_employees").select("email,phone,designation,department,location,date_of_joining")
        .eq("id", employee_id).maybe_single().execute()
    ) or {}
    fill = {
        "email": submission.get("email", ""), "phone": submission.get("mobile", ""),
        "designation": submission.get("designation", ""), "department": submission.get("department", ""),
        "location": submission.get("place_of_work", ""), "date_of_joining": submission.get("date_of_joining"),
    }
    emp_update = {k: v for k, v in fill.items() if v and not employee.get(k)}
    if emp_update:
        supabase.table("hr_employees").update(emp_update).eq("id", employee_id).execute()
    profile = maybe_single_data(supabase.table("hr_employee_profile").select("*").eq("employee_id", employee_id).maybe_single().execute()) or {}
    wanted = _profile_row_from_submission(submission, employee_id, None)
    prof_update = {k: v for k, v in wanted.items() if k != "employee_id" and v not in (None, "", [], {}) and profile and profile.get(k) in (None, "", [], {})}
    if prof_update:
        supabase.table("hr_employee_profile").update(prof_update).eq("employee_id", employee_id).execute()
    elif not profile:  # no profile row at all yet: create it from the form
        supabase.table("hr_employee_profile").upsert(wanted, on_conflict="employee_id").execute()
        prof_update = {k: v for k, v in wanted.items() if k != "employee_id" and v not in (None, "", [], {})}
    return len(emp_update) + len(prof_update)


def _validated_shift_hours(value) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v in ALLOWED_SHIFT_HOURS else None


def _create_employee_from_submission(submission: dict, body: OnboardingResolve) -> str:
    first_name, _, last_name = submission.get("full_name", "").strip().partition(" ")
    category, is_intern = _category_fields(body.employee_category)
    employee_row = {
        "employee_code": body.employee_code,
        "first_name": first_name or submission.get("full_name", ""),
        "last_name": last_name,
        "designation": submission.get("designation", ""),
        "department": submission.get("department", ""),
        "location": submission.get("place_of_work") or "Madhu Estate, Mumbai",
        "date_of_joining": submission.get("date_of_joining"),
        "basic": submission.get("basic", 0),
        "hra": submission.get("hra", 0),
        "conveyance": submission.get("conveyance", 0),
        "other_allowance": submission.get("other_allowance", 0),
        "phone": submission.get("mobile", ""),
        "email": submission.get("email", ""),
        "role": "employee",
        "employee_category": category,
        "is_intern": is_intern,
        "password_hash": hash_password(body.password),
    }
    hours = _validated_shift_hours(body.standard_hours_per_day)
    if hours:
        employee_row["standard_hours_per_day"] = hours
    inserted = supabase.table("hr_employees").insert(employee_row).execute()
    employee_id = inserted.data[0]["id"]
    supabase.table("hr_employee_profile").upsert(
        _profile_row_from_submission(submission, employee_id, body.time_slot or (INTERN_TIME_SLOT if is_intern else None)), on_conflict="employee_id"
    ).execute()
    return employee_id



EMPLOYEE_CODE_FLOOR = 14851           # Zoho's last code was 14850 (confirmed 2026-11-07), so we continue from here
INTERN_CODE_FLOOR = 21193             # interns have their own series; the last one issued was 21192 (2 Dec 2026)


def _next_employee_code(intern: bool = False) -> str:
    """Next code in the Zoho sequence: the lowest unused code at or above
    14851. Deliberately NOT "highest code + 1": stray rows inside the band
    (biometric stubs from mis-enrolled device IDs, test rows such as 16041 /
    16261 / 16262) used to drag the max upward and hand real joiners random
    codes like 16263. Gaps below the floor are never reused. The new joiner
    must be enrolled on the biometric device with this same ID."""
    rows = supabase.table("hr_employees").select("employee_code").execute().data or []
    used = {int(r["employee_code"]) for r in rows if str(r["employee_code"]).isdigit()}
    code = INTERN_CODE_FLOOR if intern else EMPLOYEE_CODE_FLOOR
    while code in used:
        code += 1
    return str(code)


def _email_login_details(submission: dict, code: str, password: str) -> None:
    to = (submission.get("email") or "").strip()
    if not to:
        return
    name = (submission.get("full_name") or "").split(" ")[0] or "there"
    email_service.send_email_detailed(
        to, "Your JADE HR login",
        f"Dear {name},\n\nWelcome to JADE. Your HR console account is ready.\n\n"
        f"Employee ID: {code}\nTemporary password: {password}\n\n"
        "Sign in here and change your password: https://jade-hr.vercel.app/login\n",
        kind="new_joiner_login", reply_to="team.hr@jadecouture.com",
    )


# Submission columns HR may edit by hand after the candidate submits (typo fixes and
# the things only HR knows: KRA, designation, timings, pay). Files and the
# confirmation signature are never editable. Bank/ID numbers and pay follow the
# same salary gates as viewing them.
HR_EDITABLE_PLAIN = (
    "full_name", "date_of_birth", "mobile", "emergency_contact_no", "email",
    "address_line1", "address_line2", "address_line3", "address_line4",
    "current_address_line1", "current_address_line2", "current_address_line3", "current_address_line4", "current_same_as_permanent",
    "date_of_joining", "is_fresher", "date_of_offer_letter",
    "designation", "department", "kra", "requires_personal_email", "requires_oms_login",
    "place_of_work", "timings_and_days",
)
HR_EDITABLE_SENSITIVE = ("aadhar_no", "pan_no", "bank_name", "bank_account_no", "bank_ifsc")
HR_EDITABLE_PAY = ("basic", "hra", "conveyance", "other_allowance", "monthly_ctc")
_BOOL_FIELDS = {"is_fresher", "requires_personal_email", "requires_oms_login", "current_same_as_permanent"}


class SubmissionDetailsEdit(BaseModel):
    values: dict[str, Any] = {}
    custom_values: dict[str, Any] = {}


@router.put("/submissions/{submission_id}/details")
def edit_submission_details(
    submission_id: str, body: SubmissionDetailsEdit, user: dict = Depends(require_permission("onboarding.manage"))
):
    resp = supabase.table("hr_onboarding_submissions").select("*").eq("id", submission_id).maybe_single().execute()
    submission = maybe_single_data(resp)
    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found")
    if submission["status"] == "rejected":
        raise HTTPException(status_code=409, detail="A rejected submission cannot be edited")

    allowed = set(HR_EDITABLE_PLAIN)
    if user_can(user, "salary.view"):
        allowed |= set(HR_EDITABLE_SENSITIVE)
    if user_can(user, "salary.edit"):
        allowed |= set(HR_EDITABLE_PAY)
    updates: dict[str, Any] = {}
    for key, raw in body.values.items():
        if key not in allowed:
            raise HTTPException(status_code=400, detail=f"'{key}' cannot be edited here")
        if key in _BOOL_FIELDS:
            updates[key] = bool(raw)
        elif key in DATE_FIELDS:
            updates[key] = (str(raw).strip() or None) if raw not in (None, "") else None
        elif key in HR_EDITABLE_PAY:
            try:
                updates[key] = float(raw or 0)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"{key} must be a number")
        else:
            updates[key] = str(raw if raw is not None else "").strip()
    if "full_name" in updates and not updates["full_name"]:
        raise HTTPException(status_code=400, detail="Full name cannot be blank")

    if body.custom_values:
        known = {f["field_key"] for f in _all_active_fields()}
        unknown = [k for k in body.custom_values if k not in known]
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown field: {unknown[0]}")
        merged = dict(submission.get("custom_values") or {})
        merged.update(body.custom_values)
        updates["custom_values"] = merged

    if not updates:
        return {"ok": True, "changed": []}
    supabase.table("hr_onboarding_submissions").update(updates).eq("id", submission_id).execute()
    record_step("onboarding", submission_id, "details_edited", user, basis={"fields": sorted(k for k in updates if k != "custom_values")})
    return {"ok": True, "changed": sorted(updates)}


@router.get("/next-code")
def next_code(category: str = "factory_retail", user: dict = Depends(require_permission("onboarding.manage"))):
    """The ID approval will assign when Employee Code is left blank, so HR sees
    it before approving. Same function approval uses, so they cannot disagree."""
    return {"employee_code": _next_employee_code(intern=_category_fields(category)[1] if category in VALID_APPROVAL_CATEGORIES else False)}


@router.put("/submissions/{submission_id}")
def resolve_submission(
    submission_id: str, body: OnboardingResolve, user: dict = Depends(require_permission("onboarding.manage"))
):
    resp = supabase.table("hr_onboarding_submissions").select("*").eq("id", submission_id).maybe_single().execute()
    submission = maybe_single_data(resp)
    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found")
    if submission["status"] != "pending":
        raise HTTPException(status_code=409, detail="Submission already resolved")
    if body.action not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'")
    if body.action == "approve" and body.employee_category not in VALID_APPROVAL_CATEGORIES:
        raise HTTPException(status_code=400, detail=f"employee_category must be one of: {', '.join(VALID_APPROVAL_CATEGORIES)}")

    pay_update: dict = {}
    if body.action == "approve":
        # HR-confirmed official details (prefilled from the offer letter) win over what the candidate typed.
        for key in ("department", "designation"):
            val = (getattr(body, key) or "").strip()
            if val:
                submission[key] = val
        slot = (body.time_slot or "").strip()
        if slot:
            registered = {r["label"] for r in (supabase.table("hr_time_slots").select("label").execute().data or [])}
            if slot not in registered | {"Flexible", INTERN_TIME_SLOT}:
                raise HTTPException(status_code=400, detail=f"Unknown shift timing '{slot}'. Pick one from the list or add it under Policy > Time slots.")
            body.time_slot = slot
        else:
            body.time_slot = None
        if body.pay:
            if not user_can(user, "salary.edit"):
                raise HTTPException(status_code=403, detail="You need salary edit access to set pay at approval")
            for key in ("basic", "hra", "conveyance", "other_allowance"):
                if body.pay.get(key) not in (None, ""):
                    try:
                        val = float(body.pay[key])
                    except (TypeError, ValueError):
                        raise HTTPException(status_code=400, detail=f"{key} must be a number")
                    if val < 0:
                        raise HTTPException(status_code=400, detail=f"{key} cannot be negative")
                    pay_update[key] = val

    created_employee_id = None
    issued = None
    if body.action == "approve":
        typed_code = (body.employee_code or "").strip()
        intern = _category_fields(body.employee_category)[1]
        created_employee_id = None
        for attempt in range(5):
            code = typed_code or _next_employee_code(intern=intern)
            existing = supabase.table("hr_employees").select("id").eq("employee_code", code).execute()
            if existing.data:
                if typed_code:
                    # HR typed a code that already exists: the biometric first-punch stub or the
                    # nightly roster sync created it first. Attach the details to that row.
                    created_employee_id = existing.data[0]["id"]
                    _attach_submission_to_employee(submission, created_employee_id, body.employee_category, body.time_slot)
                    break
                continue  # auto-picked code was taken by a concurrent approval: pick the next one
            body.employee_code = code
            generated = not body.password
            # Same default HR hands out everywhere else (Jade@<last 3 digits>), changed at first login.
            body.password = body.password or initial_employee_password(code)
            try:
                created_employee_id = _create_employee_from_submission(submission, body)
            except Exception:
                if typed_code or attempt == 4:
                    raise
                continue  # unique-code collision lost the race: retry with the next free code
            issued = {"employee_code": code, "password": body.password if generated else None}
            # Deliberately NOT emailed here: login details go to the candidate only together
            # with the offer letter, after they have signed and returned it.
            break
        if not created_employee_id:
            raise HTTPException(status_code=409, detail="Could not allocate an employee code, please try again")

    if body.action == "approve" and created_employee_id:
        prof: dict = {}
        if (body.company or "").strip():
            prof["company"] = body.company.strip()
        if body.reporting_to_id:
            prof["reporting_to_id"] = body.reporting_to_id
        if prof:
            try:
                supabase.table("hr_employee_profile").update(prof).eq("employee_id", created_employee_id).execute()
            except Exception:
                logging.getLogger(__name__).exception("could not save company / reporting manager at onboarding approval")
        for key in ("department", "designation"):
            if (getattr(body, key) or "").strip():
                try:  # existing stub rows keep their data unless HR set it here
                    supabase.table("hr_employees").update({key: getattr(body, key).strip()}).eq("id", created_employee_id).execute()
                except Exception:
                    logging.getLogger(__name__).exception("could not save %s at onboarding approval", key)

    if pay_update and created_employee_id:
        supabase.table("hr_employees").update(pay_update).eq("id", created_employee_id).execute()

    supabase.table("hr_onboarding_submissions").update({
        "status": "approved" if body.action == "approve" else "rejected",
        "admin_note": body.admin_note,
        "resolved_by": user["id"],
        "resolved_at": datetime.now(timezone.utc).isoformat(),
        "created_employee_id": created_employee_id,
    }).eq("id", submission_id).execute()
    record_step(
        "onboarding", submission_id, body.action, user, employee_id=created_employee_id,
        basis={"created_employee": bool(created_employee_id)}, note=body.admin_note or "",
    )

    return {"ok": True, "created_employee_id": created_employee_id, "issued": issued}
