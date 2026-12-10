"""Absconding: a case process that is separate from deactivating an employee.

Marking a case (HR, employees.manage) does four things, all reversible and logged on the case row:
  1. hr_employees.absconded_at is set     -> login and every existing token stop working (see auth.py / routers/auth.py)
  2. profile.employee_status = 'Absconded' -> org chart / reports show the person as Absconded, still in headcount
  3. salary hold is switched on             -> pending salary and final dues wait for HR (existing salary-hold mechanism)
  4. an open hr_abscond_cases row           -> daily lists (late digest, reminders, greetings...) skip the person (database.absconded_ids)
Reversing restores the earlier status and salary-hold state. Notices (show-cause, abandonment) are written through the
normal Letters feature; recording one here keeps the date trail on the case.
Needs sql/101_absconding_attachments_selfie.sql.
"""
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import database
from auth import CONSOLE_ROLES, require_permission
from database import maybe_single_data, supabase

router = APIRouter(prefix="/api/absconding", tags=["absconding"])

NOTICE_KINDS = {"absence_show_cause", "abandonment_notice"}


class MarkAbsconded(BaseModel):
    employee_id: str
    reason: str
    last_working_date: date | None = None


class ReverseCase(BaseModel):
    reason: str


class RecordNotice(BaseModel):
    kind: str  # absence_show_cause | abandonment_notice
    note: str = ""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _require_table_ready(exc: Exception):
    raise HTTPException(status_code=503, detail="Absconding needs the latest database update (sql/101) before it can be used") from exc


@router.get("")
def list_cases(status: str = "open", user: dict = Depends(require_permission("employees.manage"))):
    q = supabase.table("hr_abscond_cases").select(
        "*, hr_employees!hr_abscond_cases_employee_id_fkey(employee_code,first_name,last_name,department,location)"
    )
    if status in ("open", "reversed"):
        q = q.eq("status", status)
    try:
        return q.order("marked_at", desc=True).execute().data or []
    except Exception as e:
        _require_table_ready(e)


@router.get("/suggestions")
def suggestions(user: dict = Depends(require_permission("employees.manage"))):
    """People who may have absconded: an ongoing run of unapproved absent days past the salary-hold threshold, with a recent
    punch trail before it started. A read-only preview of the absence scan: nothing is applied, HR decides."""
    from routers import payroll
    res = payroll.absence_hold_scan(dry_run=True, user=user)
    people = [{**p, "salary_on_hold": False} for p in res["newly_held"]] + [{**p, "salary_on_hold": True} for p in res["already_on_hold"]]
    return {"as_of": res["date"], "threshold_days": res["threshold_days"], "people": sorted(people, key=lambda p: -p["days"])}


@router.post("")
def mark_absconded(body: MarkAbsconded, user: dict = Depends(require_permission("employees.manage"))):
    reason = (body.reason or "").strip()
    if len(reason) < 10:
        raise HTTPException(status_code=400, detail="Give the reason in a sentence (at least 10 characters): what was tried and when")
    emp = maybe_single_data(supabase.table("hr_employees").select("id,role,is_active,absconded_at,employee_code")
                            .eq("id", body.employee_id).maybe_single().execute())
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    if emp["id"] == user["id"]:
        raise HTTPException(status_code=400, detail="You cannot mark yourself")
    if emp.get("role") in CONSOLE_ROLES:
        raise HTTPException(status_code=403, detail="Console logins cannot be marked absconded; ask Accounts to change the role first")
    if not emp.get("is_active"):
        raise HTTPException(status_code=400, detail="This employee is already deactivated")
    if emp.get("absconded_at"):
        raise HTTPException(status_code=409, detail="Already marked absconded")

    prof = maybe_single_data(supabase.table("hr_employee_profile").select("employee_status,salary_hold")
                             .eq("employee_id", emp["id"]).maybe_single().execute()) or {}
    case_row = {
        "employee_id": emp["id"], "marked_by": user["id"], "reason": reason,
        "last_working_date": body.last_working_date.isoformat() if body.last_working_date else None,
        "prior_employee_status": prof.get("employee_status"), "prior_salary_hold": bool(prof.get("salary_hold")),
    }
    try:
        case = supabase.table("hr_abscond_cases").insert(case_row).execute().data[0]
    except Exception as e:
        if "duplicate" in str(e).lower() or "unique" in str(e).lower():
            raise HTTPException(status_code=409, detail="Already marked absconded")
        _require_table_ready(e)
    try:
        supabase.table("hr_employees").update({"absconded_at": _now()}).eq("id", emp["id"]).execute()
        supabase.table("hr_employee_profile").upsert({
            "employee_id": emp["id"], "employee_status": "Absconded", "salary_hold": True,
            "salary_hold_reason": f"Absconding: {reason}"[:500],
            "salary_hold_since": date.today().isoformat(), "updated_at": _now(),
        }, on_conflict="employee_id").execute()
    except Exception as e:  # leave nothing half-applied
        supabase.table("hr_employees").update({"absconded_at": None}).eq("id", emp["id"]).execute()
        supabase.table("hr_abscond_cases").delete().eq("id", case["id"]).execute()
        raise HTTPException(status_code=500, detail=f"Could not complete the change, nothing was applied: {e}")
    database.absconded_ids(force=True)
    return case


@router.post("/{case_id}/reverse")
def reverse_case(case_id: str, body: ReverseCase, user: dict = Depends(require_permission("employees.manage"))):
    reason = (body.reason or "").strip()
    if len(reason) < 5:
        raise HTTPException(status_code=400, detail="A reason is required to reverse a case")
    case = maybe_single_data(supabase.table("hr_abscond_cases").select("*").eq("id", case_id).maybe_single().execute())
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    if case["status"] != "open":
        raise HTTPException(status_code=409, detail="This case is already reversed")
    # Claim first so two people reversing at once cannot both restore.
    claimed = supabase.table("hr_abscond_cases").update({
        "status": "reversed", "reversed_by": user["id"], "reversed_at": _now(), "reverse_reason": reason,
    }).eq("id", case_id).eq("status", "open").execute().data
    if not claimed:
        raise HTTPException(status_code=409, detail="This case is already reversed")
    supabase.table("hr_employees").update({"absconded_at": None}).eq("id", case["employee_id"]).execute()
    held = bool(case.get("prior_salary_hold"))
    supabase.table("hr_employee_profile").upsert({
        "employee_id": case["employee_id"], "employee_status": case.get("prior_employee_status") or "Active",
        "salary_hold": held, "salary_hold_reason": None if not held else "Restored to the hold in place before the absconding case",
        "salary_hold_since": date.today().isoformat() if held else None, "updated_at": _now(),
    }, on_conflict="employee_id").execute()
    database.absconded_ids(force=True)
    return {"ok": True, "salary_hold": held}


@router.post("/{case_id}/notices")
def record_notice(case_id: str, body: RecordNotice, user: dict = Depends(require_permission("employees.manage"))):
    """Date trail for notices sent from Letters (templates absence_show_cause / abandonment_notice)."""
    if body.kind not in NOTICE_KINDS:
        raise HTTPException(status_code=400, detail=f"kind must be one of {sorted(NOTICE_KINDS)}")
    case = maybe_single_data(supabase.table("hr_abscond_cases").select("id,notices,status").eq("id", case_id).maybe_single().execute())
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    notices = list(case.get("notices") or []) + [{"kind": body.kind, "at": _now(), "by": user["id"], "note": body.note.strip()}]
    supabase.table("hr_abscond_cases").update({"notices": notices}).eq("id", case_id).execute()
    return {"notices": notices}
