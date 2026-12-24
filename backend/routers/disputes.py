import base64
import logging
from datetime import date as date_type, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from idempotency import find_recent_duplicate
from auth import get_current_user, my_report_ids, require_permission, ensure_applications_open
from database import drop_inactive, maybe_single_data, supabase
from edit_access import is_attendance_editor
from workflow_log import record_step
import dispute_policy
import dispute_hint
import dispute_rules
import dispute_auto
import dispute_photo
import request_timeline
import os
from routers.market_visits import attach_movement
from models import AttachmentIn, AttendanceImportRequest, AttendanceOverrideUpsert, DisputeCreate, DisputePhotoUpload, DisputeResolve, HrFileDisputes
from arrears_calc import ARREAR_NET_PAY_FROM, pay_period_for_date, period_bounds
import email_service
from paging import fetch_all_paged
from auth import user_can

# Automatic rejection (filing-time policy check, policy-sweep, AI review) is OFF (user request 27 Nov 2026).
# Every dispute waits for a person. Set DISPUTE_AUTO_REJECT_ENABLED=on to turn it back on.
AUTO_REJECT_ENABLED = os.environ.get("DISPUTE_AUTO_REJECT_ENABLED", "").strip().lower() in ("on", "1", "true", "yes")

router = APIRouter(prefix="/api", tags=["disputes"])

BUCKET = "dispute-photos"
# Same limit as the absence/onboarding uploads — comfortably under Vercel's
# serverless function request-body size limit once base64 inflation is accounted for.
MAX_UPLOAD_BYTES = 4 * 1024 * 1024
ISSUE_TYPES = {"missed_clock_in", "missed_clock_out", "both", "late_coming", "weekly_off", "leave", "other"}


@router.post("/disputes/upload")
def upload_photo(body: DisputePhotoUpload, user: dict = Depends(get_current_user)):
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
    """One batched Storage call for every row's photo instead of a
    signed-URL round-trip per row."""
    unique_paths = [p for p in dict.fromkeys(paths) if p]
    if not unique_paths:
        return {}
    try:
        results = supabase.storage.from_(BUCKET).create_signed_urls(unique_paths, 3600)
        return {r["path"]: (r.get("signedURL") or r.get("signedUrl")) for r in results if not r.get("error")}
    except Exception:
        return {}


MAX_IMAGES = 8          # evidence photos per dispute (the register photo counts as the first)
MAX_CCTV = 3            # CCTV clips per dispute
CCTV_TYPES = {"video/mp4", "video/quicktime", "video/webm", "video/x-matroska"}


class CctvUploadRequest(BaseModel):
    filename: str
    content_type: str


def _attach_files(rows: list[dict], include_cctv: bool, with_ai: bool = False) -> None:
    """Adds `attachments` (with signed links) to each dispute row. CCTV is only ever sent to the console.
    Quietly gives empty lists if sql/101 has not been applied."""
    for r in rows:
        r["attachments"] = []
    ids = {r["id"] for r in rows}
    if not ids:
        return
    try:
        atts = fetch_all_paged("hr_dispute_attachments", "*", ("id",), lambda q: q if include_cctv else q.eq("kind", "image"))
    except Exception:
        return
    atts = [a for a in atts if a["dispute_id"] in ids]
    urls = _signed_urls([a["path"] for a in atts])
    by: dict[str, list[dict]] = {}
    for a in sorted(atts, key=lambda a: a.get("created_at") or ""):
        a["url"] = urls.get(a["path"])
        by.setdefault(a["dispute_id"], []).append(a)
    for r in rows:
        r["attachments"] = by.get(r["id"], [])
        for a in r["attachments"]:
            read = a.pop("ai_read", None)
            a.pop("ai_read_at", None)
            if with_ai and a.get("kind") == "image" and read is not None:     # reviewers only; the employee never sees it
                a["ai_read"] = read
                a["ai_check"] = dispute_photo.compare(read, r.get("claimed_in"), r.get("claimed_out"), str(r.get("date")))


def _validate_attachment(a: AttachmentIn, user: dict) -> dict:
    if a.kind not in ("image", "cctv"):
        raise HTTPException(status_code=400, detail="kind must be image or cctv")
    prefix = f"{user['id']}/" if a.kind == "image" else f"cctv/{user['id']}/"
    if not a.path.startswith(prefix) or ".." in a.path:
        raise HTTPException(status_code=400, detail="Invalid file reference")
    if a.kind == "cctv":
        if not (a.footage_time or "").strip():
            raise HTTPException(status_code=400, detail="Enter the time shown on the CCTV footage")
        if (a.content_type or "") not in CCTV_TYPES:
            raise HTTPException(status_code=400, detail="CCTV must be a video file (MP4, MOV or WebM)")
    for v, lo, hi, label in ((a.latitude, -90, 90, "latitude"), (a.longitude, -180, 180, "longitude")):
        if v is not None and not (lo <= v <= hi):
            raise HTTPException(status_code=400, detail=f"Invalid {label}")
    return {
        "kind": a.kind, "path": a.path, "filename": (a.filename or "")[:200] or None, "content_type": a.content_type,
        "uploaded_by": user["id"], "uploaded_by_role": user.get("role"),
        "taken_at": a.taken_at.isoformat() if a.taken_at else None,
        "latitude": a.latitude, "longitude": a.longitude, "accuracy_m": a.accuracy_m,
        "footage_time": (a.footage_time or "").strip() or None, "note": (a.note or "").strip()[:500] or None,
    }


def _check_attachment_room(dispute_id: str, new: list[dict]) -> None:
    try:
        have = supabase.table("hr_dispute_attachments").select("kind").eq("dispute_id", dispute_id).execute().data or []
    except Exception as e:
        raise HTTPException(status_code=503, detail="Extra evidence needs the latest database update (sql/101)") from e
    imgs = sum(1 for h in have if h["kind"] == "image") + sum(1 for n in new if n["kind"] == "image")
    clips = sum(1 for h in have if h["kind"] == "cctv") + sum(1 for n in new if n["kind"] == "cctv")
    if imgs > MAX_IMAGES:
        raise HTTPException(status_code=400, detail=f"At most {MAX_IMAGES} images per dispute")
    if clips > MAX_CCTV:
        raise HTTPException(status_code=400, detail=f"At most {MAX_CCTV} CCTV clips per dispute")


@router.post("/disputes/cctv-upload-url")
def cctv_upload_url(body: CctvUploadRequest, user: dict = Depends(get_current_user)):
    """Clips are too big for the JSON upload, so the browser sends them straight to private storage with this one-time link."""
    ensure_applications_open(user)
    if body.content_type not in CCTV_TYPES:
        raise HTTPException(status_code=400, detail="CCTV must be a video file (MP4, MOV or WebM)")
    now = datetime.now(timezone.utc)
    safe = body.filename.replace("/", "_").replace("\\", "_") or "clip"
    path = f"cctv/{user['id']}/{now.strftime('%Y%m%d_%H%M%S')}_{now.microsecond}_{safe}"
    try:
        signed = supabase.storage.from_(BUCKET).create_signed_upload_url(path)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not prepare the upload: {e}")
    return {"path": path, "signed_url": signed.get("signed_url") or signed.get("signedUrl"), "token": signed.get("token")}


@router.post("/disputes/{dispute_id}/attachments")
def add_attachments(dispute_id: str, body: list[AttachmentIn], user: dict = Depends(get_current_user)):
    """The employee adds evidence while the dispute is pending; HR/Accounts (disputes.manage) can add at any time."""
    ensure_applications_open(user)
    d = maybe_single_data(supabase.table("hr_attendance_disputes").select("id,employee_id,status").eq("id", dispute_id).maybe_single().execute())
    if not d:
        raise HTTPException(status_code=404, detail="Dispute not found")
    is_console = user_can(user, "disputes.manage")
    if not is_console and (d["employee_id"] != user["id"] or d["status"] != "pending"):
        raise HTTPException(status_code=403, detail="Evidence can be added only to your own pending disputes")
    if not body:
        raise HTTPException(status_code=400, detail="Nothing to add")
    rows = [{"dispute_id": dispute_id, **_validate_attachment(a, user)} for a in body]
    _check_attachment_room(dispute_id, rows)
    return supabase.table("hr_dispute_attachments").insert(rows).execute().data


@router.delete("/disputes/{dispute_id}/attachments/{attachment_id}")
def remove_attachment(dispute_id: str, attachment_id: str, user: dict = Depends(get_current_user)):
    a = maybe_single_data(supabase.table("hr_dispute_attachments").select("*").eq("id", attachment_id).eq("dispute_id", dispute_id).maybe_single().execute())
    if not a:
        raise HTTPException(status_code=404, detail="Attachment not found")
    if not user_can(user, "disputes.manage"):
        d = maybe_single_data(supabase.table("hr_attendance_disputes").select("status").eq("id", dispute_id).maybe_single().execute()) or {}
        if a.get("uploaded_by") != user["id"] or d.get("status") != "pending":
            raise HTTPException(status_code=403, detail="You can remove only your own files, while the dispute is pending")
    supabase.table("hr_dispute_attachments").delete().eq("id", attachment_id).execute()
    try:
        supabase.storage.from_(BUCKET).remove([a["path"]])
    except Exception:
        pass
    return {"ok": True}


NEARBY_LEAVE_DAYS = 7


def _attach_rule_flags(pending: list[dict]) -> None:
    """`rule_flags` on each pending dispute that does not meet the 2026-12-20 filing rules. Flag only, never rejects. Best effort."""
    try:
        from routers.market_visits import movement_for
        needs_proof = [r for r in pending if r.get("issue_type") in dispute_rules.PROOF_ISSUE_TYPES]
        geo = movement_for(sorted({r["employee_id"] for r in needs_proof}), sorted({str(r["date"])[:10] for r in needs_proof})) if needs_proof else {}
        for r in pending:
            day = str(r["date"])[:10]
            r["rule_flags"] = dispute_rules.flags_for_pending(
                r, has_cctv=any(a.get("kind") == "cctv" for a in (r.get("attachments") or [])), has_geotag=bool(geo.get((r["employee_id"], day))))
    except Exception:
        logging.getLogger("jade_hr.disputes").exception("could not attach rule flags to disputes")


def _leave_context(leaves: list[dict], employee_id: str, day_str: str) -> dict:
    """Everything leave-related the reviewer needs for one disputed day, from this person's leave requests:
    `covering` = approved leave that includes the day; `pending` = a still-undecided request that includes it;
    `nearby` = approved leave ending/starting within a week of it (people often dispute the day after their leave,
    or the wrong date, and the reviewer must see that). Pure function (unit-tested)."""
    day = date_type.fromisoformat(day_str)
    mine = [l for l in leaves if l.get("employee_id") == employee_id]
    pick = lambda l: {"leave_type": l.get("leave_type"), "start_date": str(l["start_date"])[:10], "end_date": str(l["end_date"])[:10]}
    covers = lambda l: str(l["start_date"])[:10] <= day_str <= str(l["end_date"])[:10]
    covering = next((l for l in mine if l.get("status") == "approved" and covers(l)), None)
    pending = next((l for l in mine if l.get("status") == "pending" and covers(l)), None)
    nearby = []
    for l in mine:
        if l.get("status") != "approved" or covers(l):
            continue
        gap = min(abs((date_type.fromisoformat(str(l["start_date"])[:10]) - day).days), abs((date_type.fromisoformat(str(l["end_date"])[:10]) - day).days))
        if gap <= NEARBY_LEAVE_DAYS:
            nearby.append((gap, pick(l)))
    return {"covering": covering, "pending": pick(pending) if pending else None, "nearby": [n for _, n in sorted(nearby, key=lambda t: t[0])][:3]}


def _day_facts(punches: list, day_str: str, leave: dict | None, override: dict | None, context: dict | None = None) -> dict:
    """What the records already say about the disputed day, so the reviewer never has to open the attendance page.
    Times are IST HH:MM. Pure function (unit-tested)."""
    from dispute_hint import day_punches, LATE_MARK_AFTER
    ps = day_punches(punches, date_type.fromisoformat(day_str))
    times = [p.strftime("%H:%M") for p in ps]
    out = {
        "punches": times[:12], "punch_count": len(times),
        "first_in": times[0] if times else None,
        "last_out": times[-1] if len(times) > 1 else None,
        "worked_hours": round((ps[-1] - ps[0]).total_seconds() / 3600, 2) if len(ps) > 1 else None,
        "late": bool(ps) and ps[0].time() > LATE_MARK_AFTER,
        "leave": None, "override": None,
        "leave_pending": (context or {}).get("pending"), "leave_nearby": (context or {}).get("nearby") or [],
    }
    if leave:
        out["leave"] = {"leave_type": leave.get("leave_type"), "start_date": leave.get("start_date"), "end_date": leave.get("end_date")}
    if override:
        out["override"] = {k: (str(override.get(k))[:8] if override.get(k) and k in ("first_in", "last_out") else override.get(k))
                           for k in ("status_override", "first_in", "last_out", "note")}
    return out


def _attach_hints(rows: list[dict], with_hint: bool = True) -> None:
    """On every PENDING dispute from the last 45 days: `day` (the punches, approved leave and any existing correction for
    that date, read in bulk) and, when with_hint, `hint` ({verdict, reasons}) for HR. Advice only; best effort.
    Managers get `day` without the verdict."""
    pending = [r for r in rows if r.get("status") == "pending"]
    if not pending:
        return
    if with_hint:
        _attach_rule_flags(pending)
    try:
        from routers import payroll as payroll_router
        today = datetime.now(timezone.utc).astimezone(dispute_policy.IST).date()
        recent = [r for r in pending if 0 <= (today - date_type.fromisoformat(str(r["date"])[:10])).days <= 45]
        if not recent:
            return
        lo = min(date_type.fromisoformat(str(r["date"])[:10]) for r in recent)
        hi = max(date_type.fromisoformat(str(r["date"])[:10]) for r in recent)
        punches = payroll_router._fetch_all_punches_by_employee_range(lo, hi)
        ids = sorted({r["employee_id"] for r in recent})
        pad = timedelta(days=NEARBY_LEAVE_DAYS)
        leaves = (supabase.table("hr_leave_requests").select("employee_id,start_date,end_date,leave_type,status")
                  .in_("status", ["approved", "pending"]).in_("employee_id", ids)
                  .lte("start_date", (hi + pad).isoformat()).gte("end_date", (lo - pad).isoformat()).execute().data) or []
        overrides = (supabase.table("hr_attendance_overrides").select("employee_id,date,status_override,first_in,last_out,note")
                     .in_("employee_id", ids).gte("date", lo.isoformat()).lte("date", hi.isoformat()).execute().data) or []
        override_by = {(o["employee_id"], str(o["date"])[:10]): o for o in overrides}
        by_emp = {}
        for r in rows:
            by_emp.setdefault(r["employee_id"], []).append(r)
        for r in recent:
            day = str(r["date"])[:10]
            ctx = _leave_context(leaves, r["employee_id"], day)
            leave = ctx["covering"]
            code = (r.get("hr_employees") or {}).get("employee_code")
            emp_punches = punches.get(code, [])
            r["day"] = _day_facts(emp_punches, day, leave, override_by.get((r["employee_id"], day)), ctx)
            if with_hint:
                r["shadow_decision"] = dispute_auto.shadow_decision(r, r["day"], bool(leave))
                atts = r.get("attachments") or []
                photos = len([a for a in atts if a["kind"] == "image"]) + (1 if r.get("photo_path") else 0)
                r["hint"] = dispute_hint.suggest(r, emp_punches, bool(leave), by_emp.get(r["employee_id"], []), photos, len([a for a in atts if a["kind"] == "cctv"]))
    except Exception:
        logging.getLogger("jade_hr.disputes").exception("could not attach day details to disputes")


class DisputeEdit(BaseModel):
    reason: str | None = None
    claimed_in: str | None = None    # HH:MM or HH:MM:SS
    claimed_out: str | None = None


@router.delete("/me/disputes/{dispute_id}")
def withdraw_dispute(dispute_id: str, user: dict = Depends(get_current_user)):
    """The employee takes back their own PENDING dispute. Nothing was decided, so it is removed (kept in the audit log)."""
    d = maybe_single_data(supabase.table("hr_attendance_disputes").select("*").eq("id", dispute_id).eq("employee_id", user["id"]).maybe_single().execute())
    if not d:
        raise HTTPException(status_code=404, detail="Dispute not found")
    if d["status"] != "pending":
        raise HTTPException(status_code=409, detail="This dispute has already been decided, so it can no longer be withdrawn")
    gone = supabase.table("hr_attendance_disputes").delete().eq("id", dispute_id).eq("status", "pending").execute().data
    if not gone:
        raise HTTPException(status_code=409, detail="This dispute has already been decided, so it can no longer be withdrawn")
    record_step("dispute", dispute_id, "withdrawn", user, employee_id=user["id"],
                basis={"date": str(d["date"])[:10], "issue_type": d.get("issue_type")}, note="Withdrawn by the employee")
    return {"ok": True}


@router.put("/me/disputes/{dispute_id}")
def edit_dispute(dispute_id: str, body: DisputeEdit, user: dict = Depends(get_current_user)):
    """Fix the reason or the claimed times of a pending dispute. The day and type are fixed: withdraw and file a new one to change them."""
    ensure_applications_open(user)
    updates = {}
    if body.reason is not None:
        if len(body.reason.strip()) < 3:
            raise HTTPException(status_code=400, detail="Please write a reason")
        updates["reason"] = body.reason.strip()
    for key in ("claimed_in", "claimed_out"):
        v = getattr(body, key)
        if v:
            try:
                updates[key] = (datetime.strptime(v[:5], "%H:%M").time()).isoformat()
            except ValueError:
                raise HTTPException(status_code=400, detail="Times must look like 09:30")
    if not updates:
        raise HTTPException(status_code=400, detail="Nothing to change")
    done = (supabase.table("hr_attendance_disputes").update(updates)
            .eq("id", dispute_id).eq("employee_id", user["id"]).eq("status", "pending").execute().data)
    if not done:
        raise HTTPException(status_code=409, detail="Only your own pending disputes can be edited")
    return {"ok": True}


@router.post("/me/disputes")
def create_dispute(body: DisputeCreate, user: dict = Depends(get_current_user)):
    ensure_applications_open(user)
    if body.issue_type not in ISSUE_TYPES:
        raise HTTPException(status_code=400, detail=f"issue_type must be one of {sorted(ISSUE_TYPES)}")
    problem = dispute_rules.reason_problem(body.reason)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    problem = dispute_rules.leave_outcome_problem(body.issue_type, body.leave_outcome)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    if dispute_rules.needs_proof(body.issue_type, body.leave_outcome):
        from routers.market_visits import movement_for
        atts = body.attachments or []
        problem = dispute_rules.proof_problem(
            body.issue_type, body.proof_kind, leave_outcome=body.leave_outcome,
            has_image=bool(body.photo_path) or any(getattr(a, "kind", "") == "image" for a in atts),
            has_cctv=any(getattr(a, "kind", "") == "cctv" for a in atts),
            has_geotag=bool(movement_for([user["id"]], [body.date.isoformat()]).get((user["id"], body.date.isoformat()))),
        )
        if problem:
            raise HTTPException(status_code=400, detail=problem)
    row = {
        "employee_id": user["id"],
        "date": body.date.isoformat(),
        "issue_type": body.issue_type,
        "claimed_in": body.claimed_in.isoformat() if body.claimed_in else None,
        "claimed_out": body.claimed_out.isoformat() if body.claimed_out else None,
        "reason": body.reason,
        "photo_path": body.photo_path or None,
        "photo_filename": body.photo_filename,
    }
    if body.issue_type == "leave":
        row["leave_outcome"] = body.leave_outcome
    if body.claimed_out_date:
        if body.claimed_out_date < body.date or (body.claimed_out_date - body.date).days > 1:
            raise HTTPException(status_code=400, detail="Clock-out date must be the same day as the clock-in or the next day")
        if body.claimed_out_date != body.date:
            row["claimed_out_date"] = body.claimed_out_date.isoformat()
    dup = find_recent_duplicate("hr_attendance_disputes", {
        "employee_id": row["employee_id"], "date": row["date"],
        "issue_type": row["issue_type"], "reason": row["reason"],
    })
    if dup:
        return dup
    # First-pass policy check (dispute_policy.py): a dispute that plainly breaks a
    # written rule is filed already rejected, with the reason in its note. It still
    # shows in the employee's list and can be appealed once like any rejection.
    delay_reason = (body.delay_reason or "").strip()
    geotag_on = bool(user.get("market_visit_checkin_enabled") or user.get("market_visit_checkout_enabled"))
    verdict = _policy_verdict({**row, "created_at": None, "delay_reason": delay_reason}, user["id"], geotag_on) if AUTO_REJECT_ENABLED else None
    if verdict:
        row.update(_auto_reject_fields(verdict))
    else:
        # Filed late but still inside the window: it must say, in detail, why.
        problem = dispute_policy.delay_reason_problem(dispute_policy.days_late(row["date"]), delay_reason)
        if problem:
            raise HTTPException(status_code=400, detail=problem)
    if delay_reason:
        row["delay_reason"] = delay_reason
    # Check the files before saving anything, so a bad one never leaves a dispute without its evidence.
    checked = [_validate_attachment(a, user) for a in body.attachments or []]
    try:
        inserted = supabase.table("hr_attendance_disputes").insert(row).execute()
    except Exception as e:
        # sql/095 not applied yet: keep the delay reason by folding it into the reason text.
        if "delay_reason" not in str(e) and "claimed_out_date" not in str(e):
            raise
        row.pop("delay_reason", None)
        if row.pop("claimed_out_date", None):
            row["reason"] = f"{row['reason']}\n\nClock-out was on {body.claimed_out_date.isoformat()}"
        if delay_reason:
            row["reason"] = f"{row['reason']}\n\nReason for delay: {delay_reason}"
        inserted = supabase.table("hr_attendance_disputes").insert(row).execute()
    created = inserted.data[0]
    if checked:
        extra = [{"dispute_id": created["id"], **a} for a in checked]
        try:
            _check_attachment_room(created["id"], extra)
            supabase.table("hr_dispute_attachments").insert(extra).execute()
        except HTTPException:
            supabase.table("hr_attendance_disputes").delete().eq("id", created["id"]).execute()  # never file half a dispute
            raise
    if verdict:
        _log_auto_reject(created, verdict)
        created["auto_rejected"] = True
        created["auto_reject_reason"] = verdict["reason"]
    return created


def _policy_verdict(dispute: dict, employee_id: str, geotag_enabled: bool = False) -> dict | None:
    others = (
        supabase.table("hr_attendance_disputes").select("id,date,status,appeal_of")
        .eq("employee_id", employee_id).eq("date", str(dispute["date"])[:10]).execute().data
    )
    day = str(dispute["date"])[:10]
    movement = []
    if geotag_enabled:
        from routers.market_visits import movement_for
        movement = movement_for([employee_id], [day]).get((employee_id, day), [])
    return dispute_policy.evaluate(dispute, others, movement=movement, geotag_enabled=geotag_enabled)


def _auto_reject_fields(verdict: dict) -> dict:
    return {
        "status": "rejected",
        "admin_note": f"Auto-rejected by attendance policy: {verdict['reason']}",
        "resolved_by_role": "policy",
        "resolved_at": datetime.now(timezone.utc).isoformat(),
    }


def _log_auto_reject(dispute: dict, verdict: dict) -> None:
    record_step("dispute", dispute["id"], "auto_rejected", None, employee_id=dispute["employee_id"],
                basis={"date": str(dispute["date"])[:10], "rule": verdict["rule"], "issue_type": dispute.get("issue_type")},
                note=verdict["reason"])


@router.get("/disputes/policy")
def dispute_policy_info(user: dict = Depends(get_current_user)):
    """What the dispute form needs to warn people before they submit."""
    return {**dispute_policy.cutoff_hint(), "rules": dispute_policy.RULES}


@router.post("/disputes/policy-sweep")
def policy_sweep(dry_run: bool = Query(True), admin: dict = Depends(require_permission("disputes.manage"))):
    """Runs the first-pass policy check over every PENDING dispute and rejects
    the ones that break a rule (late filing is judged against when each was
    filed, not today). dry_run=true (the default) only lists what would go."""
    if not AUTO_REJECT_ENABLED:
        return {"dry_run": dry_run, "pending_checked": 0, "rejected": 0, "items": [], "disabled": True}
    pending = supabase.table("hr_attendance_disputes").select("*").eq("status", "pending").execute().data
    by_emp: dict[str, list[dict]] = {}
    for r in pending:
        by_emp.setdefault(r["employee_id"], []).append(r)
    from routers.market_visits import movement_for
    emp_flags = {
        e["id"]: bool(e.get("market_visit_checkin_enabled") or e.get("market_visit_checkout_enabled"))
        for e in supabase.table("hr_employees").select("id,market_visit_checkin_enabled,market_visit_checkout_enabled")
        .in_("id", list(by_emp)).execute().data
    } if by_emp else {}
    moves = movement_for([i for i, on in emp_flags.items() if on], [str(r["date"])[:10] for r in pending])
    hits = []
    for r in pending:
        # Only an EARLIER pending dispute for the same day makes this one a duplicate.
        earlier = [o for o in by_emp[r["employee_id"]] if o["id"] != r["id"] and o["created_at"] < r["created_at"]]
        on = emp_flags.get(r["employee_id"], False)
        verdict = dispute_policy.evaluate(r, earlier, movement=moves.get((r["employee_id"], str(r["date"])[:10]), []), geotag_enabled=on)
        if verdict:
            hits.append((r, verdict))
    if not dry_run:
        for r, verdict in hits:
            claimed = (
                supabase.table("hr_attendance_disputes").update(_auto_reject_fields(verdict))
                .eq("id", r["id"]).eq("status", "pending").execute()
            )
            if claimed.data:
                _log_auto_reject(r, verdict)
    return {
        "dry_run": dry_run, "pending_checked": len(pending), "rejected": len(hits),
        "items": [{"id": r["id"], "employee_id": r["employee_id"], "date": r["date"], "rule": v["rule"], "reason": v["reason"]} for r, v in hits],
    }


class AppealCreate(BaseModel):
    reason: str


@router.post("/me/disputes/{dispute_id}/appeal")
def appeal_dispute(dispute_id: str, body: AppealCreate, user: dict = Depends(get_current_user)):
    """One appeal per rejected dispute, raised by the employee who filed it —
    available to every login (employee, manager, HR, accounts). It becomes a
    new pending dispute for the same day, linked by appeal_of, and must be
    settled by someone other than whoever rejected the original (see _settle)."""
    ensure_applications_open(user)
    if not body.reason.strip():
        raise HTTPException(status_code=400, detail="Please explain why you are appealing")
    original = maybe_single_data(
        supabase.table("hr_attendance_disputes").select("*").eq("id", dispute_id).maybe_single().execute()
    )
    if not original or original["employee_id"] != user["id"]:
        raise HTTPException(status_code=404, detail="Dispute not found")
    if original.get("appeal_of"):
        raise HTTPException(status_code=400, detail="An appeal cannot itself be appealed")
    if original["status"] != "rejected":
        raise HTTPException(status_code=400, detail="Only a rejected dispute can be appealed")
    existing = supabase.table("hr_attendance_disputes").select("id").eq("appeal_of", dispute_id).limit(1).execute().data
    if existing:
        raise HTTPException(status_code=409, detail="You have already appealed this dispute")
    inserted = supabase.table("hr_attendance_disputes").insert({
        "employee_id": user["id"],
        "date": original["date"],
        "issue_type": original["issue_type"],
        "claimed_in": original.get("claimed_in"),
        "claimed_out": original.get("claimed_out"),
        "reason": body.reason.strip(),
        "photo_path": original.get("photo_path"),
        "photo_filename": original.get("photo_filename"),
        "appeal_of": dispute_id,
    }).execute()
    record_step("dispute", inserted.data[0]["id"], "appealed", user, employee_id=user["id"],
                basis={"date": original["date"], "appeal_of": dispute_id}, note=body.reason.strip())
    return inserted.data[0]


def _attach_appeal_context(rows: list[dict]) -> None:
    """For appeal rows, attach the original rejection's note and who rejected it."""
    ids = list({r["appeal_of"] for r in rows if r.get("appeal_of")})
    if not ids:
        return
    originals = supabase.table("hr_attendance_disputes").select("id,admin_note,resolved_by_role,reason").in_("id", ids).execute().data
    by_id = {o["id"]: o for o in originals}
    for r in rows:
        o = by_id.get(r.get("appeal_of"))
        if o:
            r["appeal_original_note"] = o.get("admin_note")
            r["appeal_original_by"] = o.get("resolved_by_role")
            r["appeal_original_reason"] = o.get("reason")


class SeenBody(BaseModel):
    ids: list[str]


@router.post("/me/disputes/mark-seen")
def mark_my_disputes_seen(body: SeenBody, user: dict = Depends(get_current_user)):
    """The dashboard shows "your dispute was approved/rejected" once, then calls
    this so the same notice doesn't come back on every visit. Only the caller's
    own resolved disputes are touched."""
    ids = [i for i in body.ids if i][:200]
    if not ids:
        return {"updated": 0}
    resp = (
        supabase.table("hr_attendance_disputes")
        .update({"seen_by_employee": True})
        .eq("employee_id", user["id"])
        .neq("status", "pending")
        .in_("id", ids)
        .execute()
    )
    return {"updated": len(resp.data or [])}


@router.get("/me/disputes")
def my_disputes(user: dict = Depends(get_current_user)):
    resp = (
        supabase.table("hr_attendance_disputes")
        .select("*")
        .eq("employee_id", user["id"])
        .order("created_at", desc=True)
        .execute()
    )
    urls = _signed_urls([r.get("photo_path") for r in resp.data])
    for r in resp.data:
        r["photo_url"] = urls.get(r.get("photo_path"))
    _attach_files(resp.data, include_cctv=False)
    for r in resp.data:
        r["timeline"] = request_timeline.build(r, "dispute", None, "HR or your reporting manager")
    return resp.data


@router.get("/disputes")
def list_disputes(status: str | None = Query(None), admin: dict = Depends(require_permission("disputes.manage"))):
    query = supabase.table("hr_attendance_disputes").select(
        "*, hr_employees!hr_attendance_disputes_employee_id_fkey(first_name,last_name,employee_code,location,department,is_active)"
    )
    if status:
        query = query.eq("status", status)
    resp = query.order("created_at", desc=True).execute()
    resp.data = drop_inactive(resp.data)
    urls = _signed_urls([r.get("photo_path") for r in resp.data])
    for r in resp.data:
        r["photo_url"] = urls.get(r.get("photo_path"))
    _attach_files(resp.data, include_cctv=True, with_ai=True)
    _attach_hints(resp.data)
    _attach_appeal_context(resp.data)
    attach_movement(resp.data)
    return resp.data


# --- Late disputes are paid as arrears ---------------------------------------------------------------
# A pay cycle runs 23rd to 22nd. A dispute FILED after the 22nd that closes the cycle its day belongs to cannot change
# that closed month: when it is approved, the extra pay is raised as an arrear (pending, for Accounts to approve) in the
# pay period that is open now, and the closed month's attendance is left as it was.
OUTCOMES_WITHOUT_ATTENDANCE_EDIT = ("manager_approved", "comp_off", "worked_half")


def _employee_row(employee_id: str) -> dict:
    emp = maybe_single_data(supabase.table("hr_employees").select("*").eq("id", employee_id).maybe_single().execute())
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    return emp


def _precheck_leave_outcome(dispute: dict) -> None:
    """Everything that can refuse a leave dispute is checked BEFORE it is marked settled, so a refusal changes nothing."""
    outcome = dispute.get("leave_outcome") or ""
    if dispute.get("issue_type") != "leave" or not outcome:
        return
    day = date_type.fromisoformat(str(dispute["date"])[:10])
    if outcome == "holiday":
        from routers.leave import _comp_off_holidays
        from payroll import DIWALI_ALL_STAFF_HOLIDAYS
        employee = _employee_row(dispute["employee_id"])
        if day not in DIWALI_ALL_STAFF_HOLIDAYS and day not in _comp_off_holidays(employee):
            raise HTTPException(status_code=400, detail=f"{day.isoformat()} is not on the holiday list for this employee, so it cannot be approved as a holiday. Reject it or ask for a different outcome.")
    elif outcome == "worked_half":
        cover = _covering_leave(dispute["employee_id"], day)
        if not cover:
            raise HTTPException(status_code=400, detail=f"{day.isoformat()} has no approved leave to turn into a half day. Reject it, or ask for a different outcome.")
        if cover["leave_type"] != "paid":
            raise HTTPException(status_code=400, detail=f"The leave on {day.isoformat()} is {cover['leave_type']}, not Paid Leave, so it cannot be changed to a half day here. A person needs to handle it.")
    elif outcome == "comp_off":
        from routers.leave import _comp_off_available, _validate_comp_off_dates
        employee = _employee_row(dispute["employee_id"])
        _validate_comp_off_dates(employee, day, day)
        if _comp_off_available(employee["id"], day) < 1:
            raise HTTPException(status_code=400, detail="This employee has no available Comp-Off balance for that day, so it cannot be approved as comp-off.")


def _leave_already_covers(employee_id: str, day: date_type) -> bool:
    rows = (supabase.table("hr_leave_requests").select("id").eq("employee_id", employee_id).eq("status", "approved")
            .lte("start_date", day.isoformat()).gte("end_date", day.isoformat()).execute().data) or []
    return bool(rows)


def _covering_leave(employee_id: str, day: date_type) -> dict | None:
    rows = (supabase.table("hr_leave_requests").select("*").eq("employee_id", employee_id).eq("status", "approved")
            .lte("start_date", day.isoformat()).gte("end_date", day.isoformat()).execute().data) or []
    return rows[0] if rows else None


def split_leave_range(start: date_type, end: date_type, day: date_type) -> tuple[tuple | None, tuple | None]:
    """The parts of an approved leave range [start, end] left before and after `day` once that day is taken out of it."""
    before = (start, day - timedelta(days=1)) if start < day else None
    after = (day + timedelta(days=1), end) if end > day else None
    return before, after


def _convert_day_to_half_leave(dispute: dict, day: date_type, actor: dict, who: str, note: str) -> dict:
    """The employee worked half of a day that was approved as Paid Leave: that day becomes a Half Day leave (0.5 Paid Leave,
    half worked) and the rest of the original leave stays as it was. New rows are written first and the original is trimmed
    last, so a failure part-way leaves the original leave intact."""
    cover = _covering_leave(dispute["employee_id"], day)
    if not cover or cover["leave_type"] != "paid":
        raise HTTPException(status_code=409, detail="The approved Paid Leave for this day changed; open the dispute again")
    start, end = date_type.fromisoformat(str(cover["start_date"])[:10]), date_type.fromisoformat(str(cover["end_date"])[:10])
    before, after = split_leave_range(start, end, day)
    stamp = datetime.now(timezone.utc).isoformat()
    common = {"employee_id": dispute["employee_id"], "status": "approved", "resolved_by": cover.get("resolved_by") or actor["id"],
              "resolved_at": cover.get("resolved_at") or stamp, "seen_by_employee": True}
    half_row = {**common, "leave_type": "half_day", "half_day_session": "first", "start_date": day.isoformat(), "end_date": day.isoformat(),
                "resolved_by": actor["id"], "resolved_at": stamp,
                "admin_note": f"Recorded from an approved leave dispute ({who}): worked half the day. Was Paid Leave request {cover['id']} ({start} to {end}). {note}",
                "reason": f"[From dispute] {dispute.get('reason') or ''}"}
    created = []
    try:
        made = supabase.table("hr_leave_requests").insert(half_row).execute().data
        created.append(made[0]["id"])
        if before and after:       # the day was in the middle: the original keeps the earlier part, a copy takes the later part
            tail = {**common, "leave_type": "paid", "start_date": after[0].isoformat(), "end_date": after[1].isoformat(),
                    "admin_note": f"Split from request {cover['id']} after a half-day dispute", "reason": cover.get("reason") or ""}
            created.append(supabase.table("hr_leave_requests").insert(tail).execute().data[0]["id"])
        if before:
            supabase.table("hr_leave_requests").update({"end_date": before[1].isoformat()}).eq("id", cover["id"]).execute()
        elif after:
            supabase.table("hr_leave_requests").update({"start_date": after[0].isoformat()}).eq("id", cover["id"]).execute()
        else:
            supabase.table("hr_leave_requests").delete().eq("id", cover["id"]).execute()
    except Exception:
        for rid in created:
            try:
                supabase.table("hr_leave_requests").delete().eq("id", rid).execute()
            except Exception:
                pass
        raise
    supabase.table("hr_attendance_disputes").update({"leave_request_id": created[0]}).eq("id", dispute["id"]).execute()
    return {"leave": "Half Day recorded (0.5 Paid Leave); the rest of the leave is unchanged", "leave_request_id": created[0]}


def _apply_leave_outcome(dispute: dict, actor: dict, role: str, note: str) -> dict:
    """Approved leave dispute -> the real record that moves attendance and the Leave Ledger.
    manager_approved: an approved Paid Leave request for that day (charged to the ledger like any leave, or counted absent
    when there is no balance). comp_off: an approved comp-off request, consuming one credit. Returns what happened."""
    outcome = dispute.get("leave_outcome") or ""
    day = date_type.fromisoformat(str(dispute["date"])[:10])
    who = "manager" if role == "manager" else "HR"
    base = {
        "employee_id": dispute["employee_id"], "start_date": day.isoformat(), "end_date": day.isoformat(),
        "status": "approved", "resolved_by": actor["id"], "resolved_at": datetime.now(timezone.utc).isoformat(),
        "admin_note": f"Recorded from an approved leave dispute ({who}): {note}",
        "reason": f"[From dispute] {dispute.get('reason') or ''}",
    }
    if outcome == "worked_half":
        return _convert_day_to_half_leave(dispute, day, actor, who, note)
    if outcome == "manager_approved":
        if _leave_already_covers(dispute["employee_id"], day):
            return {"leave": "already covered by an approved leave; nothing added"}
        made = supabase.table("hr_leave_requests").insert({**base, "leave_type": "paid"}).execute().data
        supabase.table("hr_attendance_disputes").update({"leave_request_id": made[0]["id"]}).eq("id", dispute["id"]).execute()
        return {"leave": "Paid Leave recorded for the day", "leave_request_id": made[0]["id"]}
    if outcome == "comp_off":
        from routers.leave import _consume_comp_off
        made = supabase.table("hr_leave_requests").insert({**base, "leave_type": "comp_off"}).execute().data
        rid = made[0]["id"]
        if not _consume_comp_off(dispute["employee_id"], 1, rid, day):
            supabase.table("hr_leave_requests").delete().eq("id", rid).execute()
            raise HTTPException(status_code=409, detail="Comp-Off balance no longer covers this day")
        supabase.table("hr_attendance_disputes").update({"leave_request_id": rid}).eq("id", dispute["id"]).execute()
        return {"leave": "Comp-Off recorded and one credit used", "leave_request_id": rid}
    return {}


def dispute_goes_to_arrears(dispute: dict) -> bool:
    day = date_type.fromisoformat(str(dispute["date"])[:10])
    cycle_end = period_bounds(*pay_period_for_date(day))[1]
    return dispute_policy.filed_on(dispute.get("created_at")) > cycle_end


_CREDIT = {"present": 1.0, "half_day": 0.5, "absent": 0.0}


def _late_dispute_arrear(dispute: dict, status_override: str, actor: dict) -> dict:
    """Raises the arrear for one approved late dispute. Returns what was done, e.g. {"created": True, "amount": 1234.5, ...}
    or {"created": False, "note": "..."} when no money is due or it needs a person to work out (never guesses)."""
    day = date_type.fromisoformat(str(dispute["date"])[:10])
    from routers.payroll import _attendance_for_range, _get_active_employee
    from payroll import days_in_month
    employee = _get_active_employee(dispute["employee_id"])
    py, pm = pay_period_for_date(day)
    new_credit = _CREDIT.get(status_override)
    rows = _attendance_for_range(employee, day, day)
    old_status = (rows[0].get("status") if rows else None) or "absent"
    old_credit = _CREDIT.get(old_status)
    if new_credit is None or old_credit is None:
        return {"created": False, "note": f"{day}: {old_status} to {status_override} needs Accounts to work out by hand"}
    gross = sum(float(employee.get(k) or 0) for k in ("basic", "hra", "conveyance", "other_allowance", "monthly_bonus", "retention", "incentive"))
    if gross <= 0:
        return {"created": False, "note": f"{day}: no salary on file, so no arrear amount can be worked out"}
    per_day = gross / days_in_month(py, pm)
    amount = round(per_day * (new_credit - old_credit), 2)
    if amount <= 0:
        return {"created": False, "note": f"{day}: {old_status} to {status_override} adds no pay"}
    today = datetime.now(timezone.utc).astimezone(dispute_policy.IST).date()
    pay_year, pay_month = max(pay_period_for_date(today), ARREAR_NET_PAY_FROM)
    row = {
        "employee_id": dispute["employee_id"], "pay_year": pay_year, "pay_month": pay_month, "effective_date": day.isoformat(),
        "arrear_amount": amount, "tds_amount": 0, "reason": "attendance_correction",
        "period_from": day.isoformat(), "period_to": day.isoformat(),
        "remarks": f"Late attendance dispute for {day.strftime('%d %b %Y')} approved: {old_status} to {status_override} at {per_day:.2f} per day. "
                   "Closed pay cycle left unchanged; paid here instead.",
        "status": "pending", "created_by": actor["id"],
    }
    dup = (supabase.table("hr_arrears").select("id").eq("employee_id", row["employee_id"]).eq("effective_date", row["effective_date"])
           .eq("reason", "attendance_correction").neq("status", "cancelled").execute().data)
    if dup:
        return {"created": False, "note": f"{day}: an attendance arrear for this day already exists"}
    supabase.table("hr_arrears").insert(row).execute()
    return {"created": True, "amount": amount, "pay_year": pay_year, "pay_month": pay_month, "date": day.isoformat()}



def _settle(dispute_id: str, body: DisputeResolve, actor: dict, role: str, allowed_employee_ids: set[str] | None = None) -> dict:
    """The single settle path for BOTH HR and reporting managers, so the two
    can never behave differently or overlap. The conditional update only
    succeeds while the dispute is still pending, so whoever acts first wins and
    the other gets a 409 naming who settled it; hr_dispute_actions has a
    unique(dispute_id) as a second, database-level guard."""
    dispute = maybe_single_data(supabase.table("hr_attendance_disputes").select("*").eq("id", dispute_id).maybe_single().execute())
    if not dispute:
        raise HTTPException(status_code=404, detail="Dispute not found")
    if dispute["employee_id"] == actor["id"]:
        raise HTTPException(status_code=403, detail="You cannot settle your own dispute — another reviewer must")
    if dispute.get("appeal_of"):
        original = maybe_single_data(
            supabase.table("hr_attendance_disputes").select("resolved_by").eq("id", dispute["appeal_of"]).maybe_single().execute()
        ) or {}
        if original.get("resolved_by") == actor["id"]:
            raise HTTPException(status_code=403, detail="An appeal must be reviewed by someone other than who rejected the original")
    if allowed_employee_ids is not None and (dispute["employee_id"] not in allowed_employee_ids or dispute["employee_id"] == actor["id"]):
        raise HTTPException(status_code=403, detail="This dispute is not from someone who reports to you")
    if body.action not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'")
    if body.action in ("approve", "reject") and len((body.admin_note or "").strip()) < 5:
        body.admin_note = "Approved by HR" if body.action == "approve" else "Rejected by HR"
    if len((body.admin_note or "").strip()) < 5:
        raise HTTPException(status_code=400, detail="A remark is required: write why you are approving or rejecting this dispute")
    if body.status_override not in ("present", "absent", "half_day", "weekoff"):
        raise HTTPException(status_code=400, detail="status_override must be present, absent, half_day or weekoff")

    arrear_info = None
    if body.action == "approve":
        if dispute.get("issue_type") == "leave":
            # The outcome the employee asked for decides the attendance status, whatever the review screen sent.
            body.status_override = {"holiday": "weekoff", "worked": "present"}.get(dispute.get("leave_outcome") or "", body.status_override)
        _precheck_leave_outcome(dispute)
    shadow = _shadow_for(dispute) if dispute.get("status") == "pending" else None    # before settling changes the day
    now = datetime.now(timezone.utc).isoformat()
    claimed = (
        supabase.table("hr_attendance_disputes")
        .update({
            "status": "approved" if body.action == "approve" else "rejected",
            "admin_note": body.admin_note,
            "resolved_by": actor["id"],
            "resolved_by_role": role,
            "resolved_at": now,
        })
        .eq("id", dispute_id).eq("status", "pending")
        .execute()
    )
    if not claimed.data:
        latest = maybe_single_data(
            supabase.table("hr_attendance_disputes").select("resolved_by_role,resolved_at").eq("id", dispute_id).maybe_single().execute()
        ) or {}
        who = {"manager": "the reporting manager", "hr": "HR"}.get(latest.get("resolved_by_role"), "someone else")
        raise HTTPException(status_code=409, detail=f"Already settled by {who}")

    if shadow:      # trial record: best effort, never affects the decision
        try:
            supabase.table("hr_attendance_disputes").update(
                {"shadow_would": shadow["would"], "shadow_reason": shadow["reason"], "shadow_at": now}).eq("id", dispute_id).execute()
        except Exception:
            logging.getLogger("jade_hr.disputes").exception("could not save the auto-approve trial record")

    first_in = body.first_in or dispute.get("claimed_in")
    last_out = body.last_out or dispute.get("claimed_out")
    iso = lambda t: t.isoformat() if hasattr(t, "isoformat") else t
    try:
        supabase.table("hr_dispute_actions").insert({
            "dispute_id": dispute_id, "actor_id": actor["id"], "actor_role": role, "action": body.action,
            "note": body.admin_note, "first_in": iso(first_in), "last_out": iso(last_out),
            "status_override": body.status_override if body.action == "approve" else None,
        }).execute()
        if body.action == "approve" and dispute.get("issue_type") == "leave" and dispute.get("leave_outcome") in OUTCOMES_WITHOUT_ATTENDANCE_EDIT:
            arrear_info = _apply_leave_outcome(dispute, actor, role, body.admin_note)
        elif body.action == "approve" and dispute_goes_to_arrears(dispute):
            arrear_info = _late_dispute_arrear(dispute, body.status_override, actor)
        elif body.action == "approve":
            override_row = {
                "employee_id": dispute["employee_id"],
                "date": dispute["date"],
                "status_override": body.status_override,
                "first_in": iso(first_in),
                "last_out": iso(last_out),
                "note": f"Approved dispute ({'manager' if role == 'manager' else 'HR'}): {dispute['reason']}",
                "created_by": actor["id"],
            }
            out_date = body.last_out_date.isoformat() if body.last_out_date else dispute.get("claimed_out_date")
            if out_date and str(out_date)[:10] != str(dispute["date"])[:10]:
                override_row["last_out_date"] = str(out_date)[:10]
            try:
                supabase.table("hr_attendance_overrides").upsert(override_row, on_conflict="employee_id,date").execute()
            except Exception as e:
                if "last_out_date" not in str(e):
                    raise
                override_row.pop("last_out_date", None)  # sql/097 not applied: same-day times only
                supabase.table("hr_attendance_overrides").upsert(override_row, on_conflict="employee_id,date").execute()
    except Exception:
        # Put it back in the queue rather than leave a settled-looking dispute with no effect.
        supabase.table("hr_dispute_actions").delete().eq("dispute_id", dispute_id).execute()
        supabase.table("hr_attendance_disputes").update(
            {"status": "pending", "resolved_by": None, "resolved_by_role": None, "resolved_at": None}
        ).eq("id", dispute_id).execute()
        raise
    record_step(
        "dispute", dispute_id, body.action, {"id": actor["id"], "role": role}, employee_id=dispute["employee_id"],
        basis={"date": dispute["date"], "issue_type": dispute.get("issue_type"),
               "status_override": body.status_override if body.action == "approve" else None},
        note=body.admin_note or "",
    )
    return {"ok": True, "arrear": arrear_info}


@router.put("/disputes/{dispute_id}")
def resolve_dispute(dispute_id: str, body: DisputeResolve, admin: dict = Depends(require_permission("disputes.manage"))):
    return _settle(dispute_id, body, admin, "hr")


class HrResponse(BaseModel):
    note: str
    reopen: bool = False  # send a rejected dispute back to Pending for a fresh decision


@router.post("/disputes/{dispute_id}/respond")
def hr_respond(dispute_id: str, body: HrResponse, admin: dict = Depends(require_permission("disputes.manage"))):
    """HR can answer ANY dispute, whatever its status (pending, approved, or rejected by
    a manager, by HR or by the policy check). The employee sees the response next to the
    decision. With reopen=true a rejected dispute goes back to Pending so it can be
    decided again; an approved one cannot be reopened (its attendance correction exists)."""
    note = body.note.strip()
    if len(note) < 3:
        raise HTTPException(status_code=400, detail="Write a response")
    dispute = maybe_single_data(supabase.table("hr_attendance_disputes").select("*").eq("id", dispute_id).maybe_single().execute())
    if not dispute:
        raise HTTPException(status_code=404, detail="Dispute not found")
    if dispute["employee_id"] == admin["id"]:
        raise HTTPException(status_code=403, detail="You cannot respond to your own dispute — another reviewer must")
    if body.reopen and dispute["status"] != "rejected":
        raise HTTPException(status_code=400, detail="Only a rejected dispute can be reopened")
    now = datetime.now(timezone.utc).isoformat()
    updates = {"hr_response": note, "hr_response_by": admin["id"], "hr_response_at": now}
    if body.reopen:
        updates.update({"status": "pending", "resolved_by": None, "resolved_by_role": None, "resolved_at": None})
    try:
        supabase.table("hr_attendance_disputes").update(updates).eq("id", dispute_id).execute()
    except Exception as e:
        if "hr_response" not in str(e):
            raise
        # sql/095 not applied yet: append the response to the decision note.
        fallback = {"admin_note": f"{dispute.get('admin_note') or ''}\nHR response: {note}".strip()}
        if body.reopen:
            fallback.update({"status": "pending", "resolved_by": None, "resolved_by_role": None, "resolved_at": None})
        supabase.table("hr_attendance_disputes").update(fallback).eq("id", dispute_id).execute()
    if body.reopen:
        supabase.table("hr_dispute_actions").delete().eq("dispute_id", dispute_id).execute()
    record_step("dispute", dispute_id, "hr_reopened" if body.reopen else "hr_responded", admin,
                employee_id=dispute["employee_id"], basis={"date": str(dispute["date"])[:10], "was": dispute["status"]}, note=note)
    return {"ok": True, "reopened": body.reopen}


def _shadow_for(dispute: dict) -> dict | None:
    """What the trial would have suggested for this PENDING leave dispute right now (from the same day facts the reviewer sees).
    Must run BEFORE it is settled, because settling changes the day. Never raises."""
    try:
        if dispute.get("issue_type") != "leave":
            return None
        emp = supabase.table("hr_employees").select("employee_code").eq("id", dispute["employee_id"]).execute().data or []
        row = {**dispute, "status": "pending", "hr_employees": {"employee_code": (emp[0] if emp else {}).get("employee_code")}}
        _attach_hints([row], with_hint=True)
        return row.get("shadow_decision")
    except Exception:
        logging.getLogger("jade_hr.disputes").exception("could not work out the auto-approve trial suggestion")
        return None


@router.get("/disputes/shadow-report")
def shadow_report(admin: dict = Depends(require_permission("disputes.manage"))):
    """The auto-approve trial: suggestion versus what people decided. Read-only."""
    try:
        rows = (supabase.table("hr_attendance_disputes").select("id,date,status,shadow_would,shadow_reason,resolved_by_role,resolved_at,leave_outcome")
                .eq("issue_type", "leave").not_.is_("shadow_would", "null").order("resolved_at", desc=True).limit(500).execute().data) or []
    except Exception:
        return {**dispute_auto.trial_summary([]), "recent": [], "started": False}
    recent = [{"date": str(r["date"])[:10], "suggested": r["shadow_would"], "decided": r["status"], "by": r.get("resolved_by_role"),
               "outcome": r.get("leave_outcome") or "", "reason": r.get("shadow_reason") or ""} for r in rows[:25]]
    return {**dispute_auto.trial_summary(rows), "recent": recent, "started": True}


@router.get("/disputes/ai-photo-queue")
def ai_photo_queue(limit: int = Query(20, le=50), admin: dict = Depends(require_permission("disputes.manage"))):
    """Photos on PENDING disputes that have not been read yet, for dispute_photo_reader.py on the server. Read-only."""
    try:
        atts = (supabase.table("hr_dispute_attachments").select("id,dispute_id,path,content_type")
                .eq("kind", "image").is_("ai_read", "null").order("created_at", desc=True).limit(limit * 3).execute().data) or []
    except Exception:
        return []   # sql/116 not applied yet
    ids = list({a["dispute_id"] for a in atts})
    if not ids:
        return []
    disputes_ = (supabase.table("hr_attendance_disputes").select("id,date,claimed_in,claimed_out,issue_type,status,reason").in_("id", ids).execute().data) or []
    pending = {d["id"]: d for d in disputes_ if d["status"] == "pending"}
    atts = [a for a in atts if a["dispute_id"] in pending][:limit]
    urls = _signed_urls([a["path"] for a in atts])
    return [{"attachment_id": a["id"], "url": urls.get(a["path"]), "content_type": a.get("content_type"),
             "date": str(pending[a["dispute_id"]]["date"])[:10], "claimed_in": pending[a["dispute_id"]].get("claimed_in"),
             "claimed_out": pending[a["dispute_id"]].get("claimed_out"), "context": f"Attendance dispute ({pending[a['dispute_id']].get('issue_type')}) for {str(pending[a['dispute_id']]['date'])[:10]}. Employee's reason: {str(pending[a['dispute_id']].get('reason') or '')[:400]}"}
            for a in atts if urls.get(a["path"])]


class AiPhotoRead(BaseModel):
    time: str | None = None
    date: str | None = None
    source: str | None = None
    confidence: float = 0.0
    note: str = ""
    kind: str | None = None
    summary: str = ""
    people: list[str] | None = None
    approved: bool | None = None
    recommendation: str | None = None
    recommendation_reason: str = ""


@router.post("/disputes/attachments/{attachment_id}/ai-read")
def ai_photo_read(attachment_id: str, body: AiPhotoRead, admin: dict = Depends(require_permission("disputes.manage"))):
    """Stores what the AI read from one dispute photo. Advice for the reviewer; changes nothing else."""
    att = maybe_single_data(supabase.table("hr_dispute_attachments").select("id,kind,dispute_id").eq("id", attachment_id).maybe_single().execute())
    if not att or att["kind"] != "image":
        raise HTTPException(status_code=404, detail="Photo not found")
    read = dispute_photo.clean_read(body.model_dump())
    supabase.table("hr_dispute_attachments").update({"ai_read": read, "ai_read_at": datetime.now(timezone.utc).isoformat()}).eq("id", attachment_id).execute()
    return {"ok": True, "read": read}


@router.get("/disputes/ai-queue")
def ai_queue(limit: int = Query(40, le=100), admin: dict = Depends(require_permission("disputes.manage"))):
    """Pending, first-time disputes with what the system already shows for that day, for the
    AI policy review job (dispute_ai_review.py on the server). Read-only."""
    from routers.payroll import _attendance_for_range, _get_active_employee
    rows = (
        supabase.table("hr_attendance_disputes")
        .select("*, hr_employees!hr_attendance_disputes_employee_id_fkey(first_name,last_name,employee_code,location,employee_category)")
        .eq("status", "pending").is_("appeal_of", "null").order("created_at").limit(limit).execute().data
    )
    out = []
    for r in rows:
        day = None
        try:
            emp = _get_active_employee(r["employee_id"])
            d = datetime.fromisoformat(str(r["date"])[:10]).date()
            att = _attendance_for_range(emp, d, d)
            if att:
                a = att[0]
                day = {k: a.get(k) for k in ("status", "first_in", "last_out", "leave_type", "weekoff_forfeited", "worked_on_weekly_off", "late_band_v3")}
        except Exception:
            day = None
        e = r.get("hr_employees") or {}
        out.append({
            "id": r["id"], "name": f"{e.get('first_name', '')} {e.get('last_name') or ''}".strip(), "code": e.get("employee_code"),
            "category": e.get("employee_category"), "date": str(r["date"])[:10], "issue_type": r["issue_type"],
            "claimed_in": r.get("claimed_in"), "claimed_out": r.get("claimed_out"), "reason": r.get("reason"),
            "delay_reason": r.get("delay_reason"), "filed_on": str(r.get("created_at"))[:10], "system_record_for_that_day": day,
        })
    attach_movement(rows)
    for o, r in zip(out, rows):
        o["geotag_checkins_that_day"] = r.get("movement", [])
        o["claims_store_visit"] = r.get("claims_store_visit", False)
    return out


class AiReject(BaseModel):
    reason: str
    confidence: float = 0.0


@router.post("/disputes/{dispute_id}/ai-reject")
def ai_reject(dispute_id: str, body: AiReject, admin: dict = Depends(require_permission("disputes.manage"))):
    """The AI policy review can only REJECT, and only a dispute still pending and not an appeal. The
    reason is written into the rejection note; the employee can appeal once and a person decides that."""
    if not AUTO_REJECT_ENABLED:
        raise HTTPException(status_code=409, detail="Automatic AI rejection is switched off")
    reason = body.reason.strip()
    if len(reason) < 10:
        raise HTTPException(status_code=400, detail="A rejection needs a clear reason")
    d = maybe_single_data(supabase.table("hr_attendance_disputes").select("*").eq("id", dispute_id).maybe_single().execute())
    if not d:
        raise HTTPException(status_code=404, detail="Dispute not found")
    if d.get("appeal_of"):
        raise HTTPException(status_code=400, detail="Appeals are decided by a person")
    claimed = (
        supabase.table("hr_attendance_disputes")
        .update({"status": "rejected", "admin_note": f"Auto-rejected by AI policy review: {reason}",
                 "resolved_by_role": "ai", "resolved_at": datetime.now(timezone.utc).isoformat()})
        .eq("id", dispute_id).eq("status", "pending").execute()
    )
    if not claimed.data:
        raise HTTPException(status_code=409, detail="Already settled")
    record_step("dispute", dispute_id, "ai_rejected", None, employee_id=d["employee_id"],
                basis={"date": str(d["date"])[:10], "confidence": body.confidence}, note=reason)
    return {"ok": True}


NOTE_WINDOW_DAYS = 70  # about two pay cycles back


class EmployeeNote(BaseModel):
    date: date_type
    note: str = ""


@router.put("/me/attendance-note")
def set_my_attendance_note(body: EmployeeNote, user: dict = Depends(get_current_user)):
    """An employee's own note on one of THEIR attendance days (for example why a punch looks off), up to
    about two pay cycles back. It is separate from HR's numeric Remark on the sheet, which employees never
    touch. An empty note removes it."""
    today = datetime.now(timezone.utc).astimezone(dispute_policy.IST).date()
    if body.date > today:
        raise HTTPException(status_code=400, detail="You cannot add a note to a future day")
    if (today - body.date).days > NOTE_WINDOW_DAYS:
        raise HTTPException(status_code=400, detail="That day is too old for a note. Raise it with HR.")
    note = (body.note or "").strip()[:300]
    try:
        if note:
            supabase.table("hr_attendance_employee_notes").upsert(
                {"employee_id": user["id"], "date": body.date.isoformat(), "note": note, "updated_at": datetime.now(timezone.utc).isoformat()},
                on_conflict="employee_id,date").execute()
        else:
            supabase.table("hr_attendance_employee_notes").delete().eq("employee_id", user["id"]).eq("date", body.date.isoformat()).execute()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Notes are not set up yet (sql/098 must be applied)") from exc
    return {"date": body.date.isoformat(), "note": note}


@router.get("/me/attendance-notes")
def my_attendance_notes(from_date: date_type = Query(..., alias="from"), to_date: date_type = Query(..., alias="to"), user: dict = Depends(get_current_user)):
    try:
        rows = (supabase.table("hr_attendance_employee_notes").select("date,note").eq("employee_id", user["id"])
                .gte("date", from_date.isoformat()).lte("date", to_date.isoformat()).execute().data)
    except Exception:
        return {}
    return {r["date"]: r["note"] for r in rows}


@router.get("/me/attendance-remarks")
def my_attendance_remarks(from_date: date_type = Query(..., alias="from"), to_date: date_type = Query(..., alias="to"), user: dict = Depends(get_current_user)):
    """The day-earned Remarks (0 to 1) HR typed for the caller's own days, so every employee can see where a deduction sits."""
    try:
        rows = (supabase.table("hr_attendance_remarks").select("date,remark").eq("employee_id", user["id"])
                .gte("date", from_date.isoformat()).lte("date", to_date.isoformat()).execute().data)
    except Exception:
        return {}
    return {str(r["date"])[:10]: r["remark"] for r in rows if r.get("remark")}


@router.get("/me/team-disputes")
def team_disputes(status: str | None = Query(None), user: dict = Depends(get_current_user)):
    """Disputes raised by MY reportees only (same team definition as every
    other /me/team-* endpoint). Managers settle them through PUT below; HR sees
    the same disputes on its own queue and the first decision stands."""
    report_ids = [i for i in my_report_ids(user) if i != user["id"]]
    if not report_ids:
        return []
    query = supabase.table("hr_attendance_disputes").select(
        "*, hr_employees!hr_attendance_disputes_employee_id_fkey(first_name,last_name,employee_code,location,department)"
    ).in_("employee_id", report_ids)
    if status:
        query = query.eq("status", status)
    rows = query.order("created_at", desc=True).limit(300).execute().data
    urls = _signed_urls([r.get("photo_path") for r in rows])
    for r in rows:
        r["photo_url"] = urls.get(r.get("photo_path"))
    _attach_files(rows, include_cctv=False, with_ai=True)
    _attach_hints(rows, with_hint=False)
    _attach_appeal_context(rows)
    attach_movement(rows)
    return rows


@router.put("/me/team-disputes/{dispute_id}")
def settle_team_dispute(dispute_id: str, body: DisputeResolve, user: dict = Depends(get_current_user)):
    return _settle(dispute_id, body, user, "manager", set(my_report_ids(user)))


def require_attendance_editor(admin: dict = Depends(get_current_user)):
    # The named list is the whole rule; disputes.manage is not also needed (Rushikesh is listed without it).
    if not is_attendance_editor(admin):
        raise HTTPException(status_code=403, detail="Only Rushikesh, Nimit, Laki, Jagdish, the jadehr account and Nehal can edit attendance.")
    return admin


@router.put("/attendance-overrides/{employee_id}")
def upsert_attendance_override(
    employee_id: str, body: AttendanceOverrideUpsert, admin: dict = Depends(require_attendance_editor)
):
    """Direct attendance correction from the Attendance Report grid — same
    hr_attendance_overrides row a dispute approval writes (_apply_override in
    payroll.py reads both the same way), just without requiring the employee
    to have filed a dispute first."""
    if body.status_override not in ("present", "absent", "half_day"):
        raise HTTPException(status_code=400, detail="status_override must be 'present', 'absent', or 'half_day'")
    before = (supabase.table("hr_attendance_overrides").select("status_override,first_in,last_out,last_out_date,note")
              .eq("employee_id", employee_id).eq("date", body.date.isoformat()).limit(1).execute().data or [None])[0]
    override_row = {
        "employee_id": employee_id,
        "date": body.date.isoformat(),
        "status_override": body.status_override,
        "first_in": body.first_in.isoformat() if body.first_in else None,
        "last_out": body.last_out.isoformat() if body.last_out else None,
        # Past-midnight finish: the out time belongs to the next calendar day. Always written
        # (None clears a stale value when the correction is re-saved as a same-day out).
        "last_out_date": (body.date + timedelta(days=1)).isoformat() if (body.last_out and body.last_out_next_day) else None,
        "note": body.note or "Manual correction",
        "verification_source": body.verification_source,
        "created_by": admin["id"],
        # last-edited stamp: lets a correction made after an attendance register was loaded outrank that register
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        supabase.table("hr_attendance_overrides").upsert(override_row, on_conflict="employee_id,date").execute()
    except Exception as e:
        if "last_out_date" not in str(e) or body.last_out_next_day:
            raise
        override_row.pop("last_out_date", None)  # sql/097 not applied: a same-day correction still saves
        supabase.table("hr_attendance_overrides").upsert(override_row, on_conflict="employee_id,date").execute()
    record_step(
        "attendance_override", f"{employee_id}:{override_row['date']}", "corrected", admin, employee_id=employee_id,
        basis={"date": override_row["date"], "status_override": body.status_override,
               "source": body.verification_source,
               "before": before or "no earlier correction (biometric data applied)",
               "after": {"status_override": body.status_override, "first_in": override_row["first_in"],
                         "last_out": override_row["last_out"], "last_out_date": override_row.get("last_out_date")}},
        note=body.note or "",
    )
    return {"ok": True}


@router.delete("/attendance-overrides/{employee_id}/{day}")
def delete_attendance_override(
    employee_id: str, day: str, admin: dict = Depends(require_attendance_editor)
):
    """Clears a manual correction so the day reverts to biometric/leave data —
    used when HR applies a Comp-Off from the Attendance Sheet (an override
    would otherwise outrank the approved leave)."""
    before = (supabase.table("hr_attendance_overrides").select("status_override,first_in,last_out,last_out_date,note")
              .eq("employee_id", employee_id).eq("date", day).limit(1).execute().data or [None])[0]
    supabase.table("hr_attendance_overrides").delete().eq("employee_id", employee_id).eq("date", day).execute()
    record_step(
        "attendance_override", f"{employee_id}:{day}", "cleared", admin, employee_id=employee_id,
        basis={"date": day, "before": before}, note="Correction cleared to apply Comp-Off",
    )
    return {"ok": True}


@router.post("/attendance-overrides/bulk-import")
def bulk_import_attendance(
    body: AttendanceImportRequest, admin: dict = Depends(require_attendance_editor)
):
    """Mass-correct/backfill many employees' daily attendance at once — e.g.
    for a unit/date range not covered by biometric sync, or a bulk
    reconciliation against a manual register — writing to the same
    hr_attendance_overrides row (on_conflict="employee_id,date") the
    single-cell edit above and dispute approvals write, so payroll/OT/leave
    recompute correctly off it afterward rather than needing a separate
    read path."""
    if not body.rows:
        raise HTTPException(status_code=400, detail="No rows to import")

    existing = supabase.table("hr_employees").select("id,employee_code").execute().data
    id_by_code = {e["employee_code"]: e["id"] for e in existing}

    imported, not_found, invalid_status = [], [], []
    rows_to_upsert = []
    for row in body.rows:
        emp_id = id_by_code.get(row.employee_code)
        if not emp_id:
            not_found.append(row.employee_code)
            continue
        if row.status_override not in ("present", "absent", "half_day"):
            invalid_status.append(f"{row.employee_code} ({row.date})")
            continue
        rows_to_upsert.append({
            "employee_id": emp_id,
            "date": row.date.isoformat(),
            "status_override": row.status_override,
            "first_in": row.first_in.isoformat() if row.first_in else None,
            "last_out": row.last_out.isoformat() if row.last_out else None,
            "note": row.note or "Bulk import",
            "created_by": admin["id"],
        })
        imported.append(f"{row.employee_code} ({row.date})")

    if rows_to_upsert:
        supabase.table("hr_attendance_overrides").upsert(rows_to_upsert, on_conflict="employee_id,date").execute()

    return {
        "imported": len(imported),
        "not_found": sorted(set(not_found)),
        "invalid_status": invalid_status,
    }


@router.post("/disputes/file-for-employee")
def file_disputes_for_employee(body: HrFileDisputes, admin: dict = Depends(require_permission("disputes.manage"))):
    """HR files attendance disputes for an employee from a manual register or notes. The disputes are ordinary pending
    disputes (no auto-rejection); the employee's reporting manager gets one email listing them for approval.
    Days already disputed (pending or approved) are skipped, so running this twice does not double up."""
    emp = maybe_single_data(supabase.table("hr_employees").select("id,employee_code,first_name,last_name,is_active,leave_approver_id").eq("employee_code", body.employee_code).maybe_single().execute())
    if not emp or not emp.get("is_active"):
        raise HTTPException(status_code=404, detail="No active employee with that code")
    if not body.entries:
        raise HTTPException(status_code=400, detail="No days to file")
    if not body.reason.strip() or len(body.delay_reason.strip()) < 40:
        raise HTTPException(status_code=400, detail="A reason and a delay reason (at least 40 characters) are required")
    existing = {
        str(r["date"])[:10] for r in (
            supabase.table("hr_attendance_disputes").select("date,status,appeal_of").eq("employee_id", emp["id"]).in_("status", ["pending", "approved"]).execute().data or []
        ) if not r.get("appeal_of")
    }
    created, skipped, lines = [], [], []
    for e in sorted(body.entries, key=lambda x: x.date):
        iso = e.date.isoformat()
        if e.issue_type not in ISSUE_TYPES:
            raise HTTPException(status_code=400, detail=f"{iso}: issue_type must be one of {sorted(ISSUE_TYPES)}")
        if iso in existing:
            skipped.append(iso)
            continue
        reason = body.reason.strip() + (f" Register note: {e.note.strip()}" if e.note.strip() else "")
        row = {
            "employee_id": emp["id"], "date": iso, "issue_type": e.issue_type,
            "claimed_in": e.claimed_in.isoformat() if e.claimed_in else None,
            "claimed_out": e.claimed_out.isoformat() if e.claimed_out else None,
            "reason": reason, "delay_reason": body.delay_reason.strip(),
        }
        if e.claimed_out_date and e.claimed_out_date != e.date:
            row["claimed_out_date"] = e.claimed_out_date.isoformat()
        try:
            supabase.table("hr_attendance_disputes").insert(row).execute()
        except Exception as exc:
            if "delay_reason" not in str(exc) and "claimed_out_date" not in str(exc) and "photo" not in str(exc):
                raise
            row.pop("delay_reason", None)
            row.pop("claimed_out_date", None)
            row["reason"] = f"{reason}\n\nReason for delay: {body.delay_reason.strip()}"
            supabase.table("hr_attendance_disputes").insert(row).execute()
        created.append(iso)
        t = lambda v: v.strftime("%I:%M %p").lstrip("0") if v else "no time"
        lines.append(f"{e.date.strftime('%a %d %b %Y')}: in {t(e.claimed_in)}, out {t(e.claimed_out)}" + (f" ({e.note.strip()})" if e.note.strip() else ""))
        existing.add(iso)
    record_step("dispute_batch", emp["id"], "filed_by_hr", admin, employee_id=emp["id"], basis={"created": len(created), "skipped": len(skipped)}, note=body.reason[:200])

    manager = None
    if created and body.notify_manager:
        prof = maybe_single_data(supabase.table("hr_employee_profile").select("reporting_to_id").eq("employee_id", emp["id"]).maybe_single().execute()) or {}
        mid = prof.get("reporting_to_id") or emp.get("leave_approver_id")
        m = maybe_single_data(supabase.table("hr_employees").select("first_name,last_name,email,is_active").eq("id", mid).maybe_single().execute()) if mid else None
        if m and m.get("is_active") and (m.get("email") or "").strip():
            ok, err = email_service.notify_manager_disputes_filed(
                m["email"].strip(), f"{m['first_name']} {m.get('last_name') or ''}".strip(),
                f"{emp['first_name']} {emp.get('last_name') or ''}".strip(), emp["employee_code"], lines,
            )
            manager = {"name": f"{m['first_name']} {m.get('last_name') or ''}".strip(), "emailed": ok, "error": err}
        else:
            manager = {"name": None, "emailed": False, "error": "no active reporting manager with an email on file"}
    return {"created": len(created), "skipped": skipped, "manager": manager}

