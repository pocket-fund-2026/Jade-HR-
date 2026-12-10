import base64
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

import email_service
from idempotency import find_recent_duplicate
from auth import get_current_user, my_report_ids, require_permission, ensure_applications_open
from config import IST
from database import drop_inactive, maybe_single_data, supabase
from workflow_log import record_step
from models import AbsenceRequestCreate, AbsenceResolve, AbsenceUpload


def _current_cycle_start(today: date) -> date:
    """Absences may only be reported for the current pay cycle (23rd of the
    prior month → 22nd). Returns the most recent 23rd on/before `today`."""
    if today.day >= 23:
        return date(today.year, today.month, 23)
    if today.month == 1:
        return date(today.year - 1, 12, 23)
    return date(today.year, today.month - 1, 23)

router = APIRouter(tags=["absence"])

BUCKET = "absence-attachments"
# Same limit as the onboarding upload — comfortably under Vercel's serverless
# function request-body size limit once base64 inflation is accounted for.
MAX_UPLOAD_BYTES = 4 * 1024 * 1024


@router.post("/api/absence-requests/upload")
def upload_attachment(body: AbsenceUpload, user: dict = Depends(get_current_user)):
    ensure_applications_open(user)
    try:
        raw = body.content_base64.split(",", 1)[-1]
        file_bytes = base64.b64decode(raw)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid file data")
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="File too large — please use a file under 4MB")

    now = datetime.now(timezone.utc)
    safe_name = body.filename.replace("/", "_").replace("\\", "_") or "file"
    path = f"{user['id']}/{now.strftime('%Y%m%d_%H%M%S')}_{now.microsecond}_{safe_name}"
    try:
        supabase.storage.from_(BUCKET).upload(path, file_bytes, {"content-type": body.content_type})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Upload failed: {e}")
    return {"path": path, "filename": body.filename}


def _signed_urls(paths: list[str | None]) -> dict[str, str | None]:
    """One batched Storage call for every row's attachment instead of a
    signed-URL round-trip per row."""
    unique_paths = [p for p in dict.fromkeys(paths) if p]
    if not unique_paths:
        return {}
    try:
        results = supabase.storage.from_(BUCKET).create_signed_urls(unique_paths, 3600)
        return {r["path"]: (r.get("signedURL") or r.get("signedUrl")) for r in results if not r.get("error")}
    except Exception:
        return {}


@router.post("/api/me/absence-requests")
def create_absence_request(body: AbsenceRequestCreate, user: dict = Depends(get_current_user)):
    ensure_applications_open(user)
    if body.end_date < body.start_date:
        raise HTTPException(status_code=400, detail="End date must be on or after start date")

    today = datetime.now(IST).date()
    # Backdating is open (HR request 27 Nov 2026): any past date, including earlier pay cycles. No future dates.
    if body.end_date > today:
        raise HTTPException(status_code=400, detail="Absences can only be reported up to today — no future dates.")

    row = {
        "employee_id": user["id"],
        "department": body.department or user.get("department", ""),
        "employee_code": user["employee_code"],
        "first_name": user["first_name"],
        "last_name": user.get("last_name", ""),
        "email": user.get("email", ""),
        "start_date": body.start_date.isoformat(),
        "end_date": body.end_date.isoformat(),
        "number_of_days": body.number_of_days,
        "details": body.details,
        "approver_name": body.approver_name,
        "approver_email": body.approver_email,
        "attachment_path": body.attachment_path,
        "attachment_filename": body.attachment_filename,
    }
    punches = {
        "punch_in_date": body.punch_in_date.isoformat() if body.punch_in_date else None,
        "punch_in_time": body.punch_in_time.isoformat() if body.punch_in_time else None,
        "punch_out_date": body.punch_out_date.isoformat() if body.punch_out_date else None,
        "punch_out_time": body.punch_out_time.isoformat() if body.punch_out_time else None,
    }
    if body.punch_in_date and body.punch_out_date and body.punch_out_date < body.punch_in_date:
        raise HTTPException(status_code=400, detail="Punch-out date cannot be before the punch-in date")
    if body.punch_in_date and body.punch_out_date and body.punch_in_time and body.punch_out_time \
            and body.punch_out_date == body.punch_in_date and body.punch_out_time <= body.punch_in_time:
        raise HTTPException(status_code=400, detail="Punch-out must be after punch-in. For night work, set the punch-out date to the next day.")
    dup = find_recent_duplicate("hr_absence_requests", {
        "employee_id": row["employee_id"], "start_date": row["start_date"],
        "end_date": row["end_date"], "details": row["details"],
    })
    if dup:
        return dup
    try:
        inserted = supabase.table("hr_absence_requests").insert({**row, **{k: v for k, v in punches.items() if v}}).execute()
    except Exception as e:
        if "punch_" not in str(e):
            raise
        # sql/097 not applied: keep the punch details in the free-text details instead.
        extra = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in punches.items() if v)
        row["details"] = f"{row['details']}\n\n({extra})" if extra else row["details"]
        inserted = supabase.table("hr_absence_requests").insert(row).execute()

    if body.save_approver:
        supabase.table("hr_employee_profile").upsert(
            {
                "employee_id": user["id"],
                "reporting_to": body.approver_name,
                "reporting_to_email": body.approver_email,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            on_conflict="employee_id",
        ).execute()

    employee_name = f"{user['first_name']} {user.get('last_name', '')}".strip()
    email_service.notify_absence_submitted(
        employee_name, row["department"], body.start_date.isoformat(), body.end_date.isoformat(),
        body.number_of_days, body.details, body.approver_email, email_service.HR_NOTIFY_EMAIL,
    )

    return inserted.data[0]


@router.get("/api/me/absence-requests")
def my_absence_requests(user: dict = Depends(get_current_user)):
    resp = (
        supabase.table("hr_absence_requests")
        .select("*")
        .eq("employee_id", user["id"])
        .order("created_at", desc=True)
        .execute()
    )
    urls = _signed_urls([r.get("attachment_path") for r in resp.data])
    for r in resp.data:
        r["attachment_url"] = urls.get(r.get("attachment_path"))
    return resp.data


@router.get("/api/absence-requests")
def list_absence_requests(status: str | None = None, user: dict = Depends(require_permission("absence.manage"))):
    query = supabase.table("hr_absence_requests").select(
        "*, hr_employees!hr_absence_requests_employee_id_fkey(first_name,last_name,employee_code,location,is_active)"
    )
    if status:
        query = query.eq("status", status)
    resp = query.order("created_at", desc=True).execute()
    resp.data = drop_inactive(resp.data)
    urls = _signed_urls([r.get("attachment_path") for r in resp.data])
    for r in resp.data:
        r["attachment_url"] = urls.get(r.get("attachment_path"))
    return resp.data


@router.get("/api/absence-requests/my-team")
def list_team_absence_requests(status: str | None = None, user: dict = Depends(get_current_user)):
    """Work absence requests from the people who report to this user (their reporting manager / leave approver)."""
    report_ids = [i for i in my_report_ids(user) if i != user["id"]]
    if not report_ids:
        return []
    query = supabase.table("hr_absence_requests").select(
        "*, hr_employees!hr_absence_requests_employee_id_fkey(first_name,last_name,employee_code,location,is_active)"
    ).in_("employee_id", report_ids)
    if status:
        query = query.eq("status", status)
    resp = query.order("created_at", desc=True).execute()
    urls = _signed_urls([r.get("attachment_path") for r in resp.data])
    for r in resp.data:
        r["attachment_url"] = urls.get(r.get("attachment_path"))
    return resp.data


def _resolve_absence(request_id: str, body: AbsenceResolve, user: dict, allowed_employee_ids: set | None = None):
    existing = supabase.table("hr_absence_requests").select("*").eq("id", request_id).maybe_single().execute()
    absence_request = maybe_single_data(existing)
    if not absence_request:
        raise HTTPException(status_code=404, detail="Absence request not found")
    if allowed_employee_ids is not None and (
        absence_request["employee_id"] not in allowed_employee_ids or absence_request["employee_id"] == user["id"]
    ):
        raise HTTPException(status_code=403, detail="This request is not from someone who reports to you")
    if absence_request["status"] != "pending":
        raise HTTPException(status_code=409, detail="Absence request already resolved")
    if body.action not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'")
    if body.action in ("approve", "reject") and len((body.admin_note or "").strip()) < 5:
        body.admin_note = "Approved by HR" if body.action == "approve" else "Rejected by HR"
    if len((body.admin_note or "").strip()) < 5:
        raise HTTPException(status_code=400, detail="A remark is required: write why you are approving or rejecting this absence")

    status = "approved" if body.action == "approve" else "rejected"
    claimed = supabase.table("hr_absence_requests").update({
        "status": status,
        "admin_note": body.admin_note,
        "resolved_by": user["id"],
        "resolved_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", request_id).eq("status", "pending").execute()
    if not claimed.data:  # someone else resolved it between the check above and now
        raise HTTPException(status_code=409, detail="Absence request already resolved")
    record_step(
        "absence", request_id, body.action, user, employee_id=absence_request.get("employee_id"),
        basis={"start": absence_request["start_date"], "end": absence_request["end_date"]}, note=body.admin_note or "",
    )

    employee_name = f"{absence_request.get('first_name', '')} {absence_request.get('last_name', '')}".strip()
    email_service.notify_absence_resolved(
        absence_request.get("email", ""), employee_name, status,
        absence_request["start_date"], absence_request["end_date"], body.admin_note,
    )

    return {"ok": True}


@router.put("/api/absence-requests/my-team/{request_id}")
def resolve_team_absence_request(request_id: str, body: AbsenceResolve, user: dict = Depends(get_current_user)):
    """A reporting manager approves or rejects a work absence request from someone on their team."""
    return _resolve_absence(request_id, body, user, set(my_report_ids(user)))


@router.put("/api/absence-requests/{request_id}")
def resolve_absence_request(
    request_id: str, body: AbsenceResolve, user: dict = Depends(require_permission("absence.manage"))
):
    return _resolve_absence(request_id, body, user)
