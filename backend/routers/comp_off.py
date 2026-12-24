"""Comp-Off accrual — turns the attendance engine's existing eligibility
flags into actual hr_comp_off_ledger credits.

The revised SOP (effective 1 November 2025) credits only weekly-off or
public-holiday work: up to 4 hours earns half a day, above 4 hours earns a
full day, with 120-day validity. Since 25 Nov 2026, corporate staff whose shift
runs to 12:30 AM or later also earn one full day (credited to the day it started).

Idempotent by construction: hr_comp_off_ledger has a UNIQUE (employee_id,
earned_date), so a re-run — or a cron retry — can never double-credit a day.
Deliberately never REVOKES a credit: if attendance is later corrected, HR
adjusts the ledger by hand rather than having a nightly job silently take
back leave someone may already have booked against.
"""

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auth import get_current_user, require_accounts, require_console
from config import IST
from database import supabase
from workflow_log import record_step
from paging import ContextThreadPoolExecutor
from routers.leave import COMP_OFF_VALIDITY_DAYS, _comp_off_available, _validate_comp_off_dates
from routers.payroll import (
    _all_summaries_for_month, _fetch_all_compliance_profiles, _fetch_holidays, _pay_period_label_for,
)

router = APIRouter(prefix="/api/comp-off", tags=["comp-off"])
me_router = APIRouter(prefix="/api/me/comp-off", tags=["comp-off"])


def _revised_credit_expiry(row: dict, today: date) -> dict | None:
    """Equivalent to sql/076: preserve used credits and restore valid unused ones."""
    if row["earned_date"] < "2025-11-01":
        return None
    expiry = date.fromisoformat(row["earned_date"]) + timedelta(days=COMP_OFF_VALIDITY_DAYS)
    if row["expiry_date"] == expiry.isoformat():
        return None
    return {
        "expiry_date": expiry.isoformat(),
        "status": "used" if row["status"] == "used" or row.get("used_in_leave_request_id") else
                  "expired" if expiry < today else "available",
    }


@router.post("/reconcile-validity")
def reconcile_comp_off_validity(
    dry_run: bool = Query(default=True),
    user: dict = Depends(require_accounts),
):
    """Accounts-only, idempotent application of migration 076 via the app's DB connection.

    Dry-run by default. Conditional writes protect concurrent leave approvals;
    a conflicting change stops the operation and can safely be retried.
    """
    rows, offset = [], 0
    while True:
        batch = (supabase.table("hr_comp_off_ledger")
                 .select("id,earned_date,expiry_date,status,used_in_leave_request_id")
                 .gte("earned_date", "2025-11-01").order("id").range(offset, offset + 999).execute().data or [])
        rows.extend(batch)
        if len(batch) < 1000:
            break
        offset += len(batch)
    today = datetime.now(IST).date()
    changes = [(r, patch) for r in rows if (patch := _revised_credit_expiry(r, today))]
    if not dry_run:
        for row, patch in changes:
            query = (supabase.table("hr_comp_off_ledger").update(patch)
                     .eq("id", row["id"]).eq("expiry_date", row["expiry_date"]).eq("status", row["status"]))
            query = query.eq("used_in_leave_request_id", row["used_in_leave_request_id"]) if row.get("used_in_leave_request_id") else query.is_("used_in_leave_request_id", "null")
            if len(query.execute().data or []) != 1:
                raise HTTPException(status_code=409, detail="Ledger changed during reconciliation. Retry to preserve concurrent leave activity.")
    return {"dry_run": dry_run, "reviewed": len(rows), "expiry_updates": len(changes),
            "restored_unused_credits": sum(r["status"] == "expired" and patch["status"] == "available" for r, patch in changes)}


def _accrual_rows_for(summary: dict) -> list[dict]:
    """Every comp-off a single employee's daily attendance says they earned,
    as (earned_date, units, reason) — weekly-off or declared-public-holiday work only."""
    earned = []
    for row in summary.get("daily") or []:
        if row.get("comp_off_eligible"):
            earned.append({
                "earned_date": row["date"],
                "units": float(row.get("comp_off_units") or 1.0),
                "reason": "Worked a weekly off / declared holiday",
            })
        elif row.get("midnight_comp_off"):
            earned.append({
                "earned_date": row["date"],
                "units": 1.0,
                "reason": f"Worked past 12:30 AM (clocked out {str(row.get('midnight_comp_off_clock_out'))[:5]})",
            })
    return earned


@router.post("/accrual-scan")
def comp_off_accrual_scan(
    year: int | None = Query(default=None),
    month: int | None = Query(default=None),
    dry_run: bool = Query(default=False),
    only_date: date | None = Query(default=None, description="Credit just this day worked"),
    user: dict = Depends(require_accounts),
):
    """Credits every comp-off earned in the given pay period (default: the
    current one). Safe to run repeatedly — the ledger's unique constraint on
    (employee_id, earned_date) means an already-credited day is skipped, not
    duplicated.

    Gated on require_console so the existing sync account can drive it from
    cron, same as the late digest and absence scan.
    """
    today = datetime.now(IST).date()
    if year is None or month is None:
        year, month = _pay_period_label_for(today)

    with ContextThreadPoolExecutor(max_workers=3) as pool:
        employees_future = pool.submit(
            lambda: supabase.table("hr_employees").select("*").eq("is_active", True).execute().data
        )
        profiles_future = pool.submit(_fetch_all_compliance_profiles)
        holidays_future = pool.submit(_fetch_holidays)
        employees = employees_future.result()
        profiles_by_employee = profiles_future.result()
        holidays = holidays_future.result()

    summaries = _all_summaries_for_month(
        employees, profiles_by_employee, holidays, year, month, keep_daily=True,
    )

    existing = (
        supabase.table("hr_comp_off_ledger").select("employee_id,earned_date").execute().data
    ) or []
    already = {(r["employee_id"], r["earned_date"]) for r in existing}

    credited, skipped = [], 0
    for summary in summaries:
        for entry in _accrual_rows_for(summary):
            if only_date and entry["earned_date"] != only_date.isoformat():
                continue
            key = (summary["employee_id"], entry["earned_date"])
            if key in already:
                skipped += 1
                continue
            already.add(key)
            credited.append({
                "employee_id": summary["employee_id"],
                "employee_code": summary["employee_code"],
                "name": summary["name"],
                **entry,
            })

    if credited and not dry_run:
        supabase.table("hr_comp_off_ledger").insert([
            {
                "employee_id": c["employee_id"],
                "earned_date": c["earned_date"],
                "units": c["units"],
                "expiry_date": (
                    date.fromisoformat(c["earned_date"]) + timedelta(days=COMP_OFF_VALIDITY_DAYS)
                ).isoformat(),
            }
            for c in credited
        ]).execute()

    return {
        "period": {"year": year, "month": month},
        "credited_count": len(credited),
        "already_credited_skipped": skipped,
        "credited": [{k: v for k, v in c.items() if k != "employee_id"} for c in credited],
        "dry_run": dry_run,
    }


@router.post("/remove-day")
def remove_comp_off_day(
    earned_date: date = Query(..., description="Day worked whose credits to withdraw"),
    dry_run: bool = Query(default=True),
    user: dict = Depends(require_accounts),
):
    """Accounts-only: withdraw every UNUSED credit for a day that earns no
    Comp-Off (e.g. a declared half day). Credits already used against an
    approved leave are never deleted: they are returned for HR to settle."""
    rows = (supabase.table("hr_comp_off_ledger").select("id,employee_id,units,status,used_in_leave_request_id")
            .eq("earned_date", earned_date.isoformat()).execute().data) or []
    used = [r for r in rows if r["status"] == "used" or r.get("used_in_leave_request_id")]
    unused = [r for r in rows if r not in used]
    if not dry_run and unused:
        (supabase.table("hr_comp_off_ledger").delete()
         .eq("earned_date", earned_date.isoformat()).neq("status", "used")
         .is_("used_in_leave_request_id", "null").execute())
    return {
        "earned_date": earned_date.isoformat(), "dry_run": dry_run,
        "rows_for_day": len(rows), "withdrawn": len(unused),
        "kept_because_used": [{"id": r["id"], "employee_id": r["employee_id"],
                               "leave_request_id": r.get("used_in_leave_request_id")} for r in used],
        "changed_by": user.get("email") or user.get("id"),
    }


@router.post("/adjust-units")
def adjust_comp_off_units(
    earned_date: date = Query(..., description="Day worked whose credits to correct"),
    units: float = Query(..., description="0.5 or 1"),
    dry_run: bool = Query(default=True),
    user: dict = Depends(require_accounts),
):
    """Accounts-only correction of the units credited for one day worked, e.g.
    when the day was declared a half day but accrual credited a full day.
    Dry-run by default. Used credits are corrected too (their leave requests
    are untouched). Returns the before/after so the change is auditable."""
    if units not in (0.5, 1.0):
        raise HTTPException(status_code=400, detail="units must be 0.5 or 1")
    rows = (supabase.table("hr_comp_off_ledger").select("id,employee_id,units,status")
            .eq("earned_date", earned_date.isoformat()).execute().data) or []
    changes = [r for r in rows if float(r["units"]) != units]
    if not dry_run and changes:
        (supabase.table("hr_comp_off_ledger").update({"units": units})
         .eq("earned_date", earned_date.isoformat()).neq("units", units).execute())
    return {
        "earned_date": earned_date.isoformat(), "new_units": units, "dry_run": dry_run,
        "rows_for_day": len(rows), "rows_changed": len(changes),
        "used_rows_changed": sum(r["status"] == "used" for r in changes),
        "changed_by": user.get("email") or user.get("id"),
        "before": [{"id": r["id"], "units": float(r["units"]), "status": r["status"]} for r in changes],
    }


@me_router.get("")
def my_comp_off(user: dict = Depends(get_current_user)):
    """The signed-in employee's own comp-off balance and where it came from —
    so "I worked that Sunday, where's my day?" is answerable without asking
    HR. Expired and used entries are returned too, since the usual question
    is about one that has already gone."""
    rows = (
        supabase.table("hr_comp_off_ledger")
        .select("*")
        .eq("employee_id", user["id"])
        .order("earned_date", desc=True)
        .execute()
        .data
    ) or []
    today = datetime.now(IST).date()
    entries = []
    for r in rows:
        expiry = date.fromisoformat(r["expiry_date"])
        entries.append({
            **r,
            # A row can be 'available' in the table but already past its
            # expiry date if no sweep has run — show it as expired rather
            # than promising a day they can't actually take.
            "effective_status": "expired" if r["status"] == "available" and expiry < today else r["status"],
            "days_to_expiry": (expiry - today).days,
        })
    return {
        "balance": _comp_off_available(user["id"]),
        "validity_days": COMP_OFF_VALIDITY_DAYS,
        "entries": entries,
    }


@router.get("/ledger/all")
def list_all_comp_off(
    status: str | None = Query(default=None, description="available | used | expired"),
    user: dict = Depends(require_console),
):
    """Roster-wide ledger for the HR Comp-Off screen — who has what, where it
    came from, and when it lapses. Per-employee detail stays on the existing
    GET /api/comp-off/{employee_id}."""
    query = supabase.table("hr_comp_off_ledger").select("*").order("earned_date", desc=True)
    rows = query.execute().data or []
    employees = {
        e["id"]: e for e in (
            supabase.table("hr_employees")
            .select("id,employee_code,first_name,last_name,department,location")
            .in_("id", list({r["employee_id"] for r in rows}))
            .eq("is_active", True)  # deactivated employees stay off every screen until reactivated
            .execute()
            .data
        ) or []
    } if rows else {}
    rows = [r for r in rows if r["employee_id"] in employees]
    leave_ids = list({r["used_in_leave_request_id"] for r in rows if r.get("used_in_leave_request_id")})
    leaves = {
        l["id"]: l for l in (
            supabase.table("hr_leave_requests")
            .select("id,start_date,end_date,status")
            .in_("id", leave_ids)
            .execute()
            .data
        ) or []
    } if leave_ids else {}
    today = datetime.now(IST).date()
    out = []
    for r in rows:
        e = employees.get(r["employee_id"], {})
        expiry = date.fromisoformat(r["expiry_date"])
        lv = leaves.get(r.get("used_in_leave_request_id")) or {}
        out.append({
            **r,
            "used_start_date": lv.get("start_date"),
            "used_end_date": lv.get("end_date"),
            "used_leave_status": lv.get("status"),
            "employee_code": e.get("employee_code"),
            "name": f"{e.get('first_name', '')} {e.get('last_name') or ''}".strip(),
            "department": e.get("department"),
            "location": e.get("location"),
            "effective_status": "expired" if r["status"] == "available" and expiry < today else r["status"],
            "days_to_expiry": (expiry - today).days,
        })
    return [r for r in out if not status or r["effective_status"] == status]


class CompOffSettleItem(BaseModel):
    employee_code: str
    earned_date: date
    taken_date: date | None = None  # day the comp-off was taken; None = earned and still to be used
    note: str = Field(default="", max_length=300)


class CompOffSettle(BaseModel):
    items: list[CompOffSettleItem] = Field(max_length=300)
    dry_run: bool = True


@router.post("/settle")
def settle_comp_off(body: CompOffSettle, user: dict = Depends(require_accounts)):
    """Accounts-only: record comp-off that Accounts/HR already track outside the app (e.g. the Pedder Road sheet
    notes 'Com Off Taken Of 25th Oct').  Each item credits the day worked (1 unit, normal 120-day validity) and,
    when `taken_date` is given, books an APPROVED comp-off leave for that day and marks the credit used, so the
    balance, the ledger and the leave record agree.  Idempotent: an earned day already in the ledger is reused,
    an already-used one is skipped, and an existing comp-off leave for the day is not duplicated.  Dry-run by default."""
    codes = sorted({i.employee_code for i in body.items})
    emp_rows = {
        str(e["employee_code"]): e
        for e in (supabase.table("hr_employees").select("id,employee_code,location,weekly_off_day")
                  .in_("employee_code", codes).execute().data or [])
    }
    emps = {code: e["id"] for code, e in emp_rows.items()}
    booked_in_batch: dict[str, list[date]] = {}
    out = []
    for it in body.items:
        eid = emps.get(it.employee_code)
        if not eid:
            out.append({"employee_code": it.employee_code, "earned": it.earned_date.isoformat(), "result": "unknown employee, skipped"})
            continue
        led = (supabase.table("hr_comp_off_ledger").select("*").eq("employee_id", eid).eq("earned_date", it.earned_date.isoformat())
               .maybe_single().execute())
        row = led.data if led else None
        if row and row["status"] == "used":
            out.append({"employee_code": it.employee_code, "earned": it.earned_date.isoformat(), "result": "already used, skipped"})
            continue
        leave = None
        if it.taken_date:
            ex = (supabase.table("hr_leave_requests").select("id,status").eq("employee_id", eid).eq("leave_type", "comp_off")
                  .eq("start_date", it.taken_date.isoformat()).execute().data) or []
            leave = next((x for x in ex if x["status"] in ("approved", "pending")), None)
            if not leave:
                # Same rules as a normal comp-off request: at most 2 days clubbed (counting days already booked and
                # earlier rows of this sheet), never next to a weekly off / holiday, never on a worked day.
                try:
                    _validate_comp_off_dates(emp_rows[it.employee_code], it.taken_date, it.taken_date,
                                             also_taken=tuple(booked_in_batch.get(eid, ())))
                except HTTPException as e:
                    out.append({"employee_code": it.employee_code, "earned": it.earned_date.isoformat(),
                                "taken": it.taken_date.isoformat(), "result": f"not booked, skipped: {e.detail}"})
                    continue
                booked_in_batch.setdefault(eid, []).append(it.taken_date)
        result = {
            "employee_code": it.employee_code, "earned": it.earned_date.isoformat(),
            "taken": it.taken_date.isoformat() if it.taken_date else None,
            "result": ("use existing credit" if row else "credit") + (" and book leave" if it.taken_date and not leave else ""),
        }
        if not body.dry_run:
            if it.taken_date and not leave:
                leave = supabase.table("hr_leave_requests").insert({
                    "employee_id": eid, "leave_type": "comp_off", "start_date": it.taken_date.isoformat(),
                    "end_date": it.taken_date.isoformat(), "status": "approved", "seen_by_employee": True,
                    "reason": it.note or "Comp-Off taken (settled from the attendance sheet)",
                    "admin_note": "Settled by Accounts from the Nov 2026 attendance sheet",
                    "resolved_by": user["id"], "resolved_at": datetime.now().astimezone().isoformat(),
                }).execute().data[0]
            payload = {"status": "used" if it.taken_date else "available",
                       "used_in_leave_request_id": leave["id"] if leave else None}
            if row:
                supabase.table("hr_comp_off_ledger").update(payload).eq("id", row["id"]).execute()
            else:
                supabase.table("hr_comp_off_ledger").insert({
                    "employee_id": eid, "earned_date": it.earned_date.isoformat(), "units": 1.0,
                    "expiry_date": (it.earned_date + timedelta(days=COMP_OFF_VALIDITY_DAYS)).isoformat(),
                    "granted_by": user["id"], **payload,
                }).execute()
            try:
                record_step("comp_off", leave["id"] if leave else it.employee_code, "settled", user, employee_id=eid,
                            basis={"earned": it.earned_date.isoformat(), "taken": it.taken_date.isoformat() if it.taken_date else None},
                            note=it.note)
            except Exception:  # the log is best-effort, never blocks the settlement
                pass
        out.append(result)
    return {"dry_run": body.dry_run, "items": len(out), "results": out}


class CompOffUnsettleItem(BaseModel):
    employee_code: str
    taken_date: date


class CompOffUnsettle(BaseModel):
    items: list[CompOffUnsettleItem] = Field(max_length=100)
    dry_run: bool = True


@router.post("/unsettle")
def unsettle_comp_off(body: CompOffUnsettle, user: dict = Depends(require_accounts)):
    """Accounts-only reversal of a comp-off leave booked by /settle (e.g. one that sat on a weekly off, which the
    rules do not allow): the credit goes back to available and the leave record is removed.  Dry-run by default."""
    emps = {
        str(e["employee_code"]): e["id"]
        for e in (supabase.table("hr_employees").select("id,employee_code").in_("employee_code", sorted({i.employee_code for i in body.items})).execute().data or [])
    }
    out = []
    for it in body.items:
        eid = emps.get(it.employee_code)
        if not eid:
            out.append({"employee_code": it.employee_code, "taken": it.taken_date.isoformat(), "result": "unknown employee, skipped"})
            continue
        leaves = (supabase.table("hr_leave_requests").select("id,status").eq("employee_id", eid).eq("leave_type", "comp_off")
                  .eq("start_date", it.taken_date.isoformat()).execute().data) or []
        if not leaves:
            out.append({"employee_code": it.employee_code, "taken": it.taken_date.isoformat(), "result": "no comp-off leave on that day, nothing to undo"})
            continue
        freed = 0
        for lv in leaves:
            rows = supabase.table("hr_comp_off_ledger").select("id").eq("used_in_leave_request_id", lv["id"]).execute().data or []
            if not body.dry_run:
                for r in rows:
                    supabase.table("hr_comp_off_ledger").update({"status": "available", "used_in_leave_request_id": None}).eq("id", r["id"]).execute()
                supabase.table("hr_leave_requests").delete().eq("id", lv["id"]).execute()
                try:
                    record_step("comp_off", lv["id"], "unsettled", user, employee_id=eid,
                                basis={"taken": it.taken_date.isoformat()}, note="Comp-off cannot sit on a weekly off or holiday")
                except Exception:
                    pass
            freed += len(rows)
        out.append({"employee_code": it.employee_code, "taken": it.taken_date.isoformat(), "result": f"leave removed, {freed} credit(s) available again"})
    return {"dry_run": body.dry_run, "results": out}
