import base64
import os
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

import email_service
from idempotency import find_recent_duplicate
from auth import get_current_user, my_report_ids, require_permission, user_can, ensure_applications_open
from database import drop_inactive, maybe_single_data, supabase
from paging import fetch_all_paged
from edit_access import is_attendance_editor
from workflow_log import record_step
from config import IST
from models import AbsenceUpload, CompOffGrant, LeaveRequestCreate, LeaveResolve
import dispute_photo
import pl_engine
import comp_off_rules
import leave_insight
import request_timeline
from pydantic import BaseModel
from payroll import WEEKOFF_LOOKBACK_DAYS, _holidays_for_employee, apply_late_coming_policy, compute_daily_attendance, pay_period_bounds

router = APIRouter(prefix="/api", tags=["leave"])
logger = logging.getLogger(__name__)

# Jul 2026 policy: Casual/Sick/Earned are discontinued as separate leave
# types, replaced company-wide (corporate and factory/retail alike) by one
# unified Paid Leave pool — 24/yr, accrued 2/mo same as the old 'earned'
# formula (_pl_accrued_to_date), gated for the first 3 months of employment.
# Unused balance carries into the next calendar year up to a location cap;
# anything beyond the cap expires (see _carry_forward_cap/get_carried_forward
# below). 'casual'/'sick'/'earned' remain valid historical leave_type values
# (old requests still display correctly) but are no longer offered for new
# requests — DEPRECATED_LEAVE_TYPES / MERGED_PAID_LEAVE_TYPES below exist so
# a transition-year employee's usage already booked under an old type label
# still draws down the same unified pool, rather than getting a second,
# double-counted allocation under 'paid'.
PAID_LEAVE_ANNUAL_CAP = 24
PAID_LEAVE_POLICY_START_YEAR = 2026  # first leave_year the carry-forward pool exists; no prior pool to carry in
CARRY_FORWARD_CAP_HQ = 15
CARRY_FORWARD_CAP_RETAIL = 7
HQ_LOCATION = "Madhu Estate, Mumbai"  # exact-match convention already used for holidays (payroll.py's _holiday_applies)
PATERNITY_ALLOCATION = 3
DEPRECATED_LEAVE_TYPES = ("casual", "sick", "earned")
MERGED_PAID_LEAVE_TYPES = ("paid",) + DEPRECATED_LEAVE_TYPES
# comp_off deliberately NOT in here: both policy documents grant comp-off —
# the Retail tab ("1 day comp-off for working a Saturday/Sunday/public
# holiday") as well as the Corporate one — and the accrual scan credits the
# whole roster, so restricting it to corporate left factory_retail staff
# earning days they were then refused when they tried to spend them.
# Empty since 2026-12-09: the Retail policy ("Statutory & special leave") grants maternity, paternity and
# compassionate leave to retail staff exactly as the Corporate policy does, so nobody is refused by category.
CORPORATE_ONLY_TYPES: set[str] = set()
# Statutory & special leave (both policy documents):
MATERNITY_MAX_DAYS = 182            # 26 weeks (Maternity Benefit Act 1961), over and above other leave
MATERNITY_MIN_SERVICE_DAYS = 365    # 1+ year of uninterrupted service; exceptions = HR files it (senior-management approval)
COMPASSIONATE_MAX_DAYS = 2          # within 14 days of the death of an immediate family member; draws on PL (pl_engine)
PL_PROBATION_DAYS = 91  # ~3 months
# Late-coming policy: a Red Card month (Policy v3: 7 Yellow Cards)
# blocks new PL/Comp-Off requests entirely, not just the leave-day-becomes-
# LOP consequence in payroll.py's apply_late_coming_policy. Management's
# documented-exception override is the employee_id-on-behalf-of path below.
RED_CARD_BLOCKED_TYPES = {"paid", "comp_off"}
COMP_OFF_MAX_DAYS_PER_REQUEST = 2
COMP_OFF_VALIDITY_DAYS = 120  # Revised SOP, effective 1 November 2025.


def _gender(employee_id: str) -> str:
    """'female' | 'male' | '' (not recorded). Read from the profile the employee fills in at first login."""
    try:
        rows = supabase.table("hr_employee_profile").select("gender").eq("employee_id", employee_id).execute().data or []
    except Exception:
        return ""
    g = ((rows[0].get("gender") if rows else "") or "").strip().lower()
    if g in ("f", "female", "woman"):
        return "female"
    if g in ("m", "male", "man"):
        return "male"
    return ""


def _validate_special_leave(target: dict, leave_type: str, start: date, end: date, requested_days: float,
                            filed_by_hr: bool, has_attachment: bool) -> None:
    """Policy rules for maternity / paternity / compassionate. HR filing on someone's behalf is the documented
    route for senior-management exceptions, so it skips the service-length and document checks."""
    gender = _gender(target["id"])
    if leave_type == "maternity":
        if gender == "male":
            raise HTTPException(status_code=400, detail="Maternity leave is for female employees. For a new child, apply for Paternity leave.")
        if requested_days > MATERNITY_MAX_DAYS:
            raise HTTPException(status_code=400, detail=f"Maternity leave is up to 26 weeks ({MATERNITY_MAX_DAYS} days) in one request")
        doj = target.get("date_of_joining")
        if not filed_by_hr and doj and (start - date.fromisoformat(doj)).days < MATERNITY_MIN_SERVICE_DAYS:
            raise HTTPException(
                status_code=400,
                detail="Maternity leave needs 1 year of service by the first day of leave. For an exception, HR can file it with senior-management approval.",
            )
    elif leave_type == "paternity":
        if gender == "female":
            raise HTTPException(status_code=400, detail="Paternity leave is for male employees. Apply for Maternity leave instead.")
        used = sum(
            _days_in_range(r["start_date"], r["end_date"])
            for r in supabase.table("hr_leave_requests").select("start_date,end_date")
            .eq("employee_id", target["id"]).eq("leave_type", "paternity").in_("status", ["pending", "approved"])
            .gte("start_date", f"{start.year}-01-01").lte("start_date", f"{start.year}-12-31").execute().data or []
        )
        if used + requested_days > PATERNITY_ALLOCATION:
            left = max(0, PATERNITY_ALLOCATION - used)
            raise HTTPException(status_code=400, detail=f"Paternity leave is {PATERNITY_ALLOCATION} days; {left} day(s) left this year")
        if not filed_by_hr and not has_attachment:
            raise HTTPException(status_code=400, detail="Attach a supporting document for paternity leave (for example the birth certificate or hospital discharge note)")
    elif leave_type == "compassionate":
        if requested_days > COMPASSIONATE_MAX_DAYS:
            raise HTTPException(status_code=400, detail=f"Compassionate leave is up to {COMPASSIONATE_MAX_DAYS} days")


def _comp_off_holidays(employee: dict) -> dict:
    rows = supabase.table("hr_holidays").select("holiday_date,day_type,location").execute().data or []
    return _holidays_for_employee([h for h in rows if h.get("day_type") != "anniversary"], employee.get("location"))


def _validate_comp_off_dates(employee: dict, start: date, end: date, request_id: str | None = None,
                             also_taken: tuple[date, ...] = ()):
    """Check the whole adjacent block, so splitting requests cannot bypass the cap.
    `also_taken`: comp-off days being booked in the same batch but not saved yet (Accounts' sheet settle)."""
    holidays = _comp_off_holidays(employee)
    weekly_off = employee.get("weekly_off_day")
    weekly_off = 6 if weekly_off is None else int(weekly_off)
    requests = (supabase.table("hr_leave_requests").select("id,start_date,end_date,status")
                .eq("employee_id", employee["id"]).eq("leave_type", "comp_off")
                .in_("status", ["pending", "approved"]).execute().data or [])
    requests = list(requests) + [{"id": None, "start_date": d.isoformat(), "end_date": d.isoformat()} for d in also_taken]
    left, right = start, end
    changed = True
    while changed:
        changed = False
        for r in requests:
            if request_id and r["id"] == request_id:
                continue
            a, b = date.fromisoformat(r["start_date"]), date.fromisoformat(r["end_date"])
            if a <= right + timedelta(days=1) and b >= left - timedelta(days=1):
                new_left, new_right = min(left, a), max(right, b)
                changed |= (new_left, new_right) != (left, right)
                left, right = new_left, new_right
    if (right - left).days + 1 > COMP_OFF_MAX_DAYS_PER_REQUEST:
        raise HTTPException(status_code=400, detail="A maximum of 2 Comp-Off days can be clubbed, including adjacent requests")
    d = left - timedelta(days=1)
    while d <= right + timedelta(days=1):
        if d.weekday() == weekly_off or d in holidays:
            raise HTTPException(status_code=400, detail="Comp-Off cannot be clubbed with weekly offs, public holidays or festival breaks. Choose separate working days.")
        d += timedelta(days=1)
    _check_comp_off_not_on_worked_day(employee, start, end)


def _check_comp_off_not_on_worked_day(employee: dict, start: date, end: date) -> None:
    """Comp-Off replaces a full day OFF. If the biometric punches show the person worked part of a requested day, refuse
    (it used to turn half a day of work into a full paid day). If the punch lookup itself fails we do not block anyone."""
    code = employee.get("employee_code")
    if not code:
        return
    try:
        lo = datetime.combine(start, datetime.min.time(), tzinfo=IST).astimezone(timezone.utc)
        hi = datetime.combine(end + timedelta(days=1), datetime.min.time(), tzinfo=IST).astimezone(timezone.utc) + timedelta(hours=6)
        rows = (supabase.table("hr_biometric_punches").select("punch_time").eq("employee_code", code)
                .gte("punch_time", lo.isoformat()).lt("punch_time", hi.isoformat()).execute().data) or []
        punches = [datetime.fromisoformat(str(r["punch_time"]).replace("Z", "+00:00")) for r in rows]
    except Exception:
        logging.getLogger("jade_hr.leave").exception("could not check punches for a comp-off request")
        return
    problem = comp_off_rules.worked_day_problem(comp_off_rules.worked_days(punches, start, end))
    if problem:
        raise HTTPException(status_code=400, detail=problem)


def _carry_forward_cap(location: str | None) -> float:
    return CARRY_FORWARD_CAP_HQ if location == HQ_LOCATION else CARRY_FORWARD_CAP_RETAIL


def _compute_carry_forward(
    prior_carried_forward: float, prior_accrued: float, prior_used: float, cap: float, prior_manual: float = 0.0,
) -> float:
    """Pure math for how much of a prior leave-year's unused Paid Leave
    carries into the next year: whatever's left (never negative), capped by
    location. Split out from get_carried_forward's DB read/write so this —
    the actual money-relevant formula — is unit-testable without a live
    Supabase connection, matching this codebase's existing test style.
    prior_manual folds in HR's manual Leave Ledger credits/debits for that
    year (see _manual_ledger_net) so an adjustment actually carries forward."""
    prior_remaining = max(0.0, prior_carried_forward + prior_accrued + prior_manual - prior_used)
    return round(min(prior_remaining, cap), 2)


def _manual_ledger_net(employee_id: str, year: int, as_of: date | None = None) -> float:
    """Net of every manual Leave Entry (credit/debit/adjustment) posted to
    the Paid Leave pool for this leave_year, up to an optional as-of date.
    hr_leave_ledger is written by POST /api/leave-ledger (the "Leave Entry"
    admin page) but, until this function, was never read back into the
    balance that actually gates new leave requests — see
    paid_leave_allocated_to_date / get_carried_forward callers."""
    query = (
        supabase.table("hr_leave_ledger")
        .select("amount,entry_date")
        .eq("employee_id", employee_id)
        .eq("leave_type", "paid")
        .gte("entry_date", f"{year}-01-01")
        .lte("entry_date", (as_of or date(year, 12, 31)).isoformat())
    )
    resp = query.execute()
    return sum(float(r["amount"]) for r in resp.data)


def _manual_ledger_net_between(employee_id: str, start: date, end: date) -> float:
    """Net manual Paid-Leave ledger entries (see _manual_ledger_net) posted
    within [start, end] inclusive, not bound to a single calendar leave_year
    — used by _pl_ledger_from_rows to fold HR's Leave Entry adjustments into
    the payslip's own PL ledger row (opening/credit/debit), which unlike
    paid_leave_allocated_to_date's balance never read these back before this
    fix — a mid-year manual adjustment updated the dashboard balance/request-
    gating check immediately but didn't reach any pay period's payslip ledger
    until the following year's carry-forward absorbed it."""
    resp = (
        supabase.table("hr_leave_ledger")
        .select("amount")
        .eq("employee_id", employee_id)
        .eq("leave_type", "paid")
        .gte("entry_date", start.isoformat())
        .lte("entry_date", end.isoformat())
        .execute()
    )
    return sum(float(r["amount"]) for r in resp.data)


def _manual_ledger_net_bulk_between(employee_ids: list[str], start: date, end: date) -> dict[str, float]:
    """Bulk equivalent of _manual_ledger_net_between — one query for the
    whole roster instead of one per employee."""
    if not employee_ids:
        return {}
    # No employee_id IN (...): the long URL 414s at the DB proxy.
    rows = fetch_all_paged(
        "hr_leave_ledger", "employee_id,amount", ("id",),
        lambda q: q.eq("leave_type", "paid")
        .gte("entry_date", start.isoformat())
        .lte("entry_date", end.isoformat()),
    )
    wanted = set(employee_ids)
    result: dict[str, float] = defaultdict(float)
    for r in rows:
        if r["employee_id"] in wanted:
            result[r["employee_id"]] += float(r["amount"])
    return dict(result)


def _paid_leave_used(employee_id: str, year: int, as_of: date | None = None) -> float:
    """Approved-leave days this calendar year across every merged paid-leave
    type label (see MERGED_PAID_LEAVE_TYPES) — not just 'paid' — so a
    transition-year employee's casual/sick/earned usage still draws down the
    same unified pool instead of getting counted twice."""
    resp = (
        supabase.table("hr_leave_requests")
        .select("start_date,end_date")
        .eq("employee_id", employee_id)
        .in_("leave_type", list(MERGED_PAID_LEAVE_TYPES))
        .eq("status", "approved")
        .gte("start_date", f"{year}-01-01")
        .lte("start_date", (as_of or date(year, 12, 31)).isoformat())
        .execute()
    )
    return sum(_days_in_range(r["start_date"], r["end_date"]) for r in resp.data)


def get_carried_forward(employee: dict, year: int) -> float:
    """Locked opening carry-forward for one employee's leave_year, persisted
    in hr_leave_balances the first time this year is ever read (so it can't
    silently drift later if an old year's requests are edited). Recurses one
    year at a time back to PAID_LEAVE_POLICY_START_YEAR, the base case with
    no prior pool to carry from."""
    if year <= PAID_LEAVE_POLICY_START_YEAR:
        return 0.0

    existing = (
        supabase.table("hr_leave_balances")
        .select("carried_forward")
        .eq("employee_id", employee["id"])
        .eq("leave_year", year)
        .maybe_single()
        .execute()
    )
    row = maybe_single_data(existing)
    if row is not None:
        return float(row["carried_forward"])

    prior_carried_forward = get_carried_forward(employee, year - 1)
    prior_accrued = _pl_accrued_to_date(employee.get("date_of_joining"), date(year - 1, 12, 31), year - 1)
    prior_used = _paid_leave_used(employee["id"], year - 1)
    prior_manual = _manual_ledger_net(employee["id"], year - 1)
    carried_forward = _compute_carry_forward(
        prior_carried_forward, prior_accrued, prior_used, _carry_forward_cap(employee.get("location")), prior_manual,
    )

    # Don't lock this in until the prior leave-year has actually finished —
    # e.g. a Full & Final settlement for someone with a 2027 scheduled exit
    # date, computed today in mid-2026, must not freeze a carry-forward
    # derived from an incomplete 2026 (still-accruing, still-usable) balance.
    # Keep recomputing live on every call until the year is genuinely over,
    # then lock it exactly once.
    if date.today() <= date(year - 1, 12, 31):
        return carried_forward

    inserted = (
        supabase.table("hr_leave_balances")
        .upsert(
            {"employee_id": employee["id"], "leave_year": year, "carried_forward": carried_forward},
            on_conflict="employee_id,leave_year",
        )
        .execute()
    )
    return float(inserted.data[0]["carried_forward"]) if inserted.data else carried_forward


def paid_leave_allocated_to_date(employee: dict, as_of: date) -> float:
    """This leave-year's running Paid Leave entitlement as of a date: last
    year's locked carry-forward, plus this year's accrual to date (2/mo,
    capped 24/yr — same formula the old corporate-only 'earned' policy used,
    now applied company-wide), plus any manual Leave Entry credit/debit
    posted this year up to that date (see _manual_ledger_net)."""
    return (
        get_carried_forward(employee, as_of.year)
        + _pl_accrued_to_date(employee.get("date_of_joining"), as_of, as_of.year)
        + _manual_ledger_net(employee["id"], as_of.year, as_of)
    )


def paid_leave_balance_as_of(employee: dict, as_of: date) -> float:
    """Unused Paid Leave balance as of a specific date — used for Full &
    Final leave encashment and the Leave Ledger Report's opening balance.
    Replaces the old earned-only calculation now that Casual/Sick/Earned
    are merged into this one pool."""
    if pl_engine.engine_active():
        return round(pl_engine.balance_as_of(employee["id"], as_of), 2)
    allocated = paid_leave_allocated_to_date(employee, as_of)
    used = _paid_leave_used(employee["id"], as_of.year, as_of)
    return max(0.0, round(allocated - used, 2))


def _days_in_range(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days + 1


def _pl_accrued_to_date(date_of_joining: str | None, today: date, year: int) -> int:
    """2 days/month, capped at 24/yr, pro-rated from date of joining (or Jan 1
    if joined in an earlier year). Fully accrued once the year is in the past."""
    accrual_start = date(year, 1, 1)
    if date_of_joining:
        doj = date.fromisoformat(date_of_joining)
        if doj.year == year:
            accrual_start = doj
        elif doj.year > year:
            return 0
    reference = date(year, 12, 31) if year < today.year else min(today, date(year, 12, 31))
    if reference < accrual_start:
        return 0
    months_elapsed = (reference.year - accrual_start.year) * 12 + reference.month - accrual_start.month + 1
    return min(24, max(0, months_elapsed) * 2)


def _comp_off_available(employee_id: str, usable_on: date | None = None) -> float:
    # Validity is judged on the day being taken: a day off inside the 120 days still counts when it is filed or
    # approved after the credit's expiry date.
    today_iso = (usable_on or datetime.now(IST).date()).isoformat()
    resp = (
        supabase.table("hr_comp_off_ledger")
        .select("units")
        .eq("employee_id", employee_id)
        .eq("status", "available")
        .gte("expiry_date", today_iso)
        .execute()
    )
    return sum(float(r["units"]) for r in resp.data)


def _consume_comp_off(employee_id: str, days_needed: float, leave_request_id: str, usable_on: date | None = None) -> bool:
    """FIFO by expiry date. Returns False (consuming nothing) if the balance
    isn't actually there any more — caller must not approve in that case."""
    # Validity is judged on the day being taken: a day off inside the 120 days still counts when it is filed or
    # approved after the credit's expiry date.
    today_iso = (usable_on or datetime.now(IST).date()).isoformat()
    resp = (
        supabase.table("hr_comp_off_ledger")
        .select("id,units")
        .eq("employee_id", employee_id)
        .eq("status", "available")
        .gte("expiry_date", today_iso)
        .order("expiry_date")
        .execute()
    )
    if sum(float(r["units"]) for r in resp.data) < days_needed - 1e-9:
        return False
    # Choose exact half-day units; a half-day plus a full-day row must not
    # both be marked used for a one-day request (silently losing half a day).
    target = round(days_needed * 2)
    choices = {0: []}
    for entry in resp.data:
        for amount, ids in list(choices.items()):
            next_amount = amount + round(float(entry["units"]) * 2)
            if next_amount <= target and next_amount not in choices:
                choices[next_amount] = ids + [entry["id"]]
        if target in choices:
            break
    consumed_ids = choices.get(target)
    if consumed_ids is None:
        return False
    # Every consumed row gets the identical update — one batched call
    # instead of one round-trip per ledger entry.
    if consumed_ids:
        supabase.table("hr_comp_off_ledger").update({
            "status": "used", "used_in_leave_request_id": leave_request_id,
        }).in_("id", consumed_ids).execute()
    return True


def _current_pay_period(today: date) -> tuple[int, int]:
    """Which (year, month) pay-period label today's date falls in — periods
    run 23rd(prev month) to 22nd(this month). Kept local (rather than shared
    with routers/reports.py's identical _pay_period_for_date) to avoid a
    circular import — routers/payroll.py already imports from this module."""
    if today.day <= 22:
        return today.year, today.month
    month, year = today.month + 1, today.year
    if month > 12:
        month, year = 1, year + 1
    return year, month


# Backdated leave is allowed (HR request 25 Nov 2026, while the system is being updated and people
# regularise earlier dates). Set LEAVE_CUTOFF_ENABLED=on to close each pay cycle to self-service again.
LEAVE_CUTOFF_ENABLED = os.environ.get("LEAVE_CUTOFF_ENABLED", "").strip().lower() in ("on", "1", "true", "yes")


def current_cycle_start(today: date) -> date:
    """First day (a 23rd) of the pay cycle `today` is in. Leave for any day
    BEFORE this belongs to a cycle that has already closed and been paid."""
    if today.day >= 23:
        return date(today.year, today.month, 23)
    year, month = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    return date(year, month, 23)


@router.get("/me/leave-cutoff")
def leave_cutoff(user: dict = Depends(get_current_user)):
    """What the leave forms need: the earliest date an employee can still apply
    for themselves. After each pay cycle closes (the 22nd) only HR can file for
    days inside it, on the employee's behalf."""
    today = datetime.now(IST).date()
    start = current_cycle_start(today)
    nxt = date(start.year + (start.month == 12), start.month % 12 + 1, 23)
    if not LEAVE_CUTOFF_ENABLED:
        return {"earliest_date": None, "next_cutoff": nxt.isoformat(), "days_to_cutoff": (nxt - today).days, "backdating": True}
    return {"earliest_date": start.isoformat(), "next_cutoff": nxt.isoformat(),
            "days_to_cutoff": (nxt - today).days}


def _is_red_carded_current_cycle(employee: dict) -> bool:
    """Whether `employee` already holds a Red Card in the pay period in
    progress. Runs the exact payslip computation (compute_monthly_summary with
    the same punches, HR corrections, approved leave, holidays and WFH the
    payslip uses), so the leave block always matches the card the employee
    sees on their payslip: under Policy v3 that is 7 Yellow Cards; a late mark
    HR has corrected away no longer counts. Days after today are "future" and
    never count."""
    if employee.get("employee_category") != "corporate":
        return False
    # Imported here: routers.payroll imports this module at load time.
    from routers.payroll import _fetch_compliance_profile, _fetch_holidays, _fetch_overrides, _fetch_punch_times
    from routers.wfh import fetch_confirmed_wfh
    from payroll import compute_monthly_summary

    year, month = _current_pay_period(datetime.now(IST).date())
    full = {**employee, **_fetch_compliance_profile(employee["id"])}
    summary = compute_monthly_summary(
        full, year, month,
        _fetch_punch_times(full["employee_code"], year, month),
        _fetch_overrides(full["id"], year, month),
        fetch_approved_leaves(full["id"], year, month),
        _fetch_holidays(),
        wfh_days=fetch_confirmed_wfh(full["id"], year, month),
    )
    return bool(summary.get("red_card"))


def _resolve_manager_id(name: str | None, email: str | None) -> str | None:
    """Best-effort link from a free-text manager (email, else an exact unique full name) to an active employee."""
    q = supabase.table("hr_employees").select("id,first_name,last_name,email").eq("is_active", True)
    if email:
        hits = q.ilike("email", email.strip()).execute().data or []
        if len(hits) == 1:
            return hits[0]["id"]
    if name:
        want = " ".join(name.lower().split())
        hits = [
            m for m in (supabase.table("hr_employees").select("id,first_name,last_name").eq("is_active", True).execute().data or [])
            if " ".join(f"{m['first_name']} {m.get('last_name') or ''}".lower().split()) == want
        ]
        if len(hits) == 1:
            return hits[0]["id"]
    return None


# Proof-of-approval attachments reuse the existing private "absence-attachments"
# bucket (under a leave/ prefix) so no new bucket is needed on either database.
LEAVE_ATTACH_BUCKET = "absence-attachments"
LEAVE_ATTACH_MAX_BYTES = 4 * 1024 * 1024


@router.post("/leave-requests/upload")
def upload_leave_proof(body: AbsenceUpload, user: dict = Depends(get_current_user)):
    ensure_applications_open(user)
    try:
        file_bytes = base64.b64decode(body.content_base64.split(",", 1)[-1])
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid file data")
    if len(file_bytes) > LEAVE_ATTACH_MAX_BYTES:
        raise HTTPException(status_code=400, detail="File too large — please use a file under 4MB")
    now = datetime.now(timezone.utc)
    safe_name = body.filename.replace("/", "_").replace("\\", "_") or "file"
    path = f"leave/{user['id']}/{now.strftime('%Y%m%d_%H%M%S')}_{now.microsecond}_{safe_name}"
    try:
        supabase.storage.from_(LEAVE_ATTACH_BUCKET).upload(path, file_bytes, {"content-type": body.content_type})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Upload failed: {e}")
    return {"path": path, "filename": body.filename}


def _attach_proof_urls(rows: list[dict], with_ai: bool = False) -> list[dict]:
    """Adds attachment_url (1h signed link) to rows that have a proof file —
    one batched Storage call; a failure just leaves the link off."""
    paths = [r["attachment_path"] for r in rows if r.get("attachment_path")]
    if not paths:
        return rows
    try:
        signed = {
            x["path"]: (x.get("signedURL") or x.get("signedUrl"))
            for x in supabase.storage.from_(LEAVE_ATTACH_BUCKET).create_signed_urls(list(dict.fromkeys(paths)), 3600)
            if not x.get("error")
        }
    except Exception:
        signed = {}
    for r in rows:
        if r.get("attachment_path"):
            r["attachment_url"] = signed.get(r["attachment_path"])
            read = r.get("ai_read") if with_ai else None   # reviewers only; the employee never sees it
            if read and read.get("summary"):
                r["attachment_ai_text"] = dispute_photo.chat_text(read)   # advice for the approver; a machine reading
                r["attachment_ai_recommendation"] = dispute_photo.chat_recommendation(read)
                r["attachment_ai_reason"] = read.get("recommendation_reason") or ""
        r.pop("ai_read", None)
        r.pop("ai_read_at", None)
    return rows


@router.get("/leave-requests/ai-proof-queue")
def ai_proof_queue(limit: int = Query(20, le=50), admin: dict = Depends(require_permission("leave.manage"))):
    """Proof files on PENDING leave requests that have not been read yet, for dispute_photo_reader.py. Read-only."""
    try:
        rows = (supabase.table("hr_leave_requests").select("id,start_date,end_date,leave_type,reason,attachment_path,attachment_filename")
                .eq("status", "pending").not_.is_("attachment_path", "null").is_("ai_read", "null").limit(limit).execute().data) or []
    except Exception:
        return []   # sql/120 not applied yet
    rows = [r for r in rows if not str(r.get("attachment_filename") or "").lower().endswith(".pdf")]
    try:
        signed = {x["path"]: (x.get("signedURL") or x.get("signedUrl"))
                  for x in supabase.storage.from_(LEAVE_ATTACH_BUCKET).create_signed_urls([r["attachment_path"] for r in rows], 3600) if not x.get("error")}
    except Exception:
        return []
    ext = {"png": "image/png", "webp": "image/webp"}
    return [{"leave_id": r["id"], "url": signed[r["attachment_path"]],
             "content_type": ext.get(str(r.get("attachment_filename") or "").lower().rsplit(".", 1)[-1], "image/jpeg"),
             "context": f"Leave request ({r.get('leave_type')}) from {r.get('start_date')} to {r.get('end_date')}. Employee's reason: {str(r.get('reason') or '')[:400]}"}
            for r in rows if signed.get(r["attachment_path"])]


class AiProofRead(BaseModel):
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


@router.post("/leave-requests/{request_id}/ai-read")
def ai_proof_read(request_id: str, body: AiProofRead, admin: dict = Depends(require_permission("leave.manage"))):
    """Stores what the AI read from a leave proof screenshot. Advice for the approver; changes nothing else."""
    read = dispute_photo.clean_read(body.model_dump())
    supabase.table("hr_leave_requests").update({"ai_read": read, "ai_read_at": datetime.now(timezone.utc).isoformat()}).eq("id", request_id).execute()
    return {"ok": True, "read": read}


@router.post("/me/leave-requests")
def create_leave_request(body: LeaveRequestCreate, user: dict = Depends(get_current_user)):
    ensure_applications_open(user)
    if body.end_date < body.start_date:
        raise HTTPException(status_code=400, detail="End date must be on or after start date")

    filed_by_hr = body.employee_id is not None and body.employee_id != user["id"]
    if filed_by_hr:
        if not (user_can(user, "leave.manage") or is_attendance_editor(user)):
            raise HTTPException(status_code=403, detail="Not authorized to file a leave request for another employee")
        target_resp = supabase.table("hr_employees").select("*").eq("id", body.employee_id).maybe_single().execute()
        target = maybe_single_data(target_resp)
        if not target or not target["is_active"]:
            raise HTTPException(status_code=404, detail="Employee not found")
    else:
        target = user

    # Leave applications close with the pay cycle: once the cycle has ended on the
    # 22nd, days inside it can no longer be applied for by the employee. HR can
    # still file on their behalf (filed_by_hr), which is the documented exception.
    if not filed_by_hr and LEAVE_CUTOFF_ENABLED:
        cycle_start = current_cycle_start(datetime.now(IST).date())
        if body.start_date < cycle_start:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Leave for days before {cycle_start.strftime('%d %b %Y')} can no longer be applied for — that pay cycle "
                    "closed on the 22nd. Please ask HR to submit it on your behalf."
                ),
            )

    is_corporate = target.get("employee_category") == "corporate"
    requested_days = _days_in_range(body.start_date.isoformat(), body.end_date.isoformat())

    if body.leave_type in DEPRECATED_LEAVE_TYPES:
        raise HTTPException(status_code=400, detail="This leave type is no longer offered — use Paid Leave instead")

    if body.leave_type in CORPORATE_ONLY_TYPES and not is_corporate:
        raise HTTPException(status_code=403, detail="This leave type is only available to corporate staff")

    # Red Card block only applies to the employee's own self-service
    # submission — HR filing on their behalf (filed_by_hr) IS the documented
    # management exception the policy allows for, so it bypasses this check.
    if not filed_by_hr and body.leave_type in RED_CARD_BLOCKED_TYPES and _is_red_carded_current_cycle(target):
        raise HTTPException(
            status_code=400,
            detail=(
                "You have a Red Card this pay cycle (7 Yellow Cards for late arrival) — Paid Leave and Comp-Off "
                "requests are blocked until the cycle resets on the 23rd. For a documented medical emergency "
                "or an approved management exception, contact HR."
            ),
        )

    if body.leave_type == "half_day":
        # Half Day: one date only, paid 0.5 day, the other half is without pay
        # (payroll turns the approved day into a "half_day" status). Does not
        # draw down the Paid Leave pool.
        if body.start_date != body.end_date:
            raise HTTPException(status_code=400, detail="Half Day leave covers a single date — set From and To to the same day")
        if body.half_day_session not in ("first", "second"):
            raise HTTPException(status_code=400, detail="Choose which half of the day: first half or second half")
        requested_days = 0.5

    # Paid Leave is never refused for balance, probation or a missing confirmation date (owner, 23 Dec 2026): that left
    # 81 people with no way to apply for a day off at all. The approver sees the shortfall on the request
    # (leave_insight), and payroll pays only the days the ledger covers; the rest are unpaid leave
    # (pl_engine.strip_uncovered_leave).

    if body.leave_type in ("maternity", "paternity", "compassionate"):
        _validate_special_leave(target, body.leave_type, body.start_date, body.end_date, requested_days,
                                filed_by_hr, bool(body.attachment_path))

    if body.leave_type == "comp_off":
        _validate_comp_off_dates(target, body.start_date, body.end_date)
        if requested_days > COMP_OFF_MAX_DAYS_PER_REQUEST:
            raise HTTPException(status_code=400, detail=f"Comp-Off requests can cover at most {COMP_OFF_MAX_DAYS_PER_REQUEST} days")
        if _comp_off_available(target["id"], body.end_date) < requested_days:
            raise HTTPException(status_code=400, detail="Not enough available Comp-Off balance")

    reason = body.reason
    if filed_by_hr:
        filer_name = f"{user['first_name']} {user.get('last_name', '')}".strip()
        reason = f"[Filed by {filer_name} (HR) — Red Card exception] {reason}"

    row = {
        "employee_id": target["id"],
        "leave_type": body.leave_type,
        "start_date": body.start_date.isoformat(),
        "end_date": body.end_date.isoformat(),
        "reason": reason,
    }
    if body.leave_type == "half_day":
        row["half_day_session"] = body.half_day_session
    if body.attachment_path:
        # Only the uploader's own leave/<id>/ folder is accepted — a request
        # can't point at someone else's file. Columns are only written when a
        # proof was attached, so requests without one never touch them.
        if not body.attachment_path.startswith(f"leave/{user['id']}/"):
            raise HTTPException(status_code=400, detail="Invalid attachment")
        row["attachment_path"] = body.attachment_path
        row["attachment_filename"] = body.attachment_filename
    match = {
        "employee_id": row["employee_id"], "leave_type": row["leave_type"],
        "start_date": row["start_date"], "end_date": row["end_date"], "reason": row["reason"],
    }
    if body.leave_type == "half_day":
        match["half_day_session"] = row["half_day_session"]  # the other half is a different request, not a re-send
    dup = find_recent_duplicate("hr_leave_requests", match)
    if dup:
        return dup  # double-submit: already filed (and approvers already emailed)
    # A half day is refused over any pending or approved request. Refusing overlaps for every leave type is a new
    # filing rule, so it stays off until the owner asks for it (LEAVE_BLOCK_OVERLAP=on). Runs after the duplicate
    # check so a double-click still gets the original request back instead of an error.
    block_overlap = os.environ.get("LEAVE_BLOCK_OVERLAP", "").strip().lower() in ("on", "1", "true", "yes")
    clash = (block_overlap or body.leave_type == "half_day") and (
        supabase.table("hr_leave_requests").select("id,start_date,end_date")
        .eq("employee_id", target["id"]).in_("status", ["pending", "approved"])
        .lte("start_date", row["end_date"]).gte("end_date", row["start_date"])
        .execute().data
    )
    dates = ", ".join(sorted(f"{c['start_date']} to {c['end_date']}" for c in clash or [] if c.get("start_date")))
    if dates:
        raise HTTPException(status_code=400, detail=f"You already have a leave request covering that date ({dates})")
    inserted = supabase.table("hr_leave_requests").insert(row).execute()

    # Notification is best-effort: the request is already saved, so a failure
    # walking the chain or sending mail must never surface as an error to the
    # employee (they would retry or think it was not filed).
    try:
        approver_ids = set()
        if target.get("leave_approver_id"):
            approver_ids.add(target["leave_approver_id"])
        # Walk the whole reporting chain (manager, their manager, ...) so every
        # level above the employee is notified. Cycle-guarded and depth-capped.
        seen = {target["id"]}
        current_id = target["id"]
        approver_emails = set()
        for _ in range(6):
            profile_resp = supabase.table("hr_employee_profile").select("reporting_to_id,reporting_to,reporting_to_email").eq("employee_id", current_id).maybe_single().execute()
            profile = maybe_single_data(profile_resp) or {}
            next_id = profile.get("reporting_to_id")
            if not next_id:
                # No linked manager: many people only have a free-text name and/or email on file.
                # Use the email directly, and follow the name to a person when it is unambiguous so
                # the chain above them is still notified.
                if profile.get("reporting_to_email"):
                    approver_emails.add(profile["reporting_to_email"].strip())
                next_id = _resolve_manager_id(profile.get("reporting_to"), profile.get("reporting_to_email"))
            if not next_id or next_id in seen:
                break
            approver_ids.add(next_id)
            seen.add(next_id)
            current_id = next_id
        if approver_ids:
            approvers_resp = supabase.table("hr_employees").select("email").in_("id", list(approver_ids)).execute()
            approver_emails |= {a["email"] for a in approvers_resp.data if a.get("email")}
        employee_name = f"{target['first_name']} {target.get('last_name', '')}".strip()
        email_service.notify_leave_submitted(
            employee_name, body.leave_type, body.start_date.isoformat(), body.end_date.isoformat(), reason,
            approver_emails, email_service.HR_NOTIFY_EMAIL,
        )
    except Exception:
        logger.exception("leave request notification failed (request %s)", inserted.data[0].get("id"))

    return inserted.data[0]


@router.get("/me/leave-requests")
def my_leave_requests(user: dict = Depends(get_current_user)):
    resp = (
        supabase.table("hr_leave_requests")
        .select("*")
        .eq("employee_id", user["id"])
        .order("created_at", desc=True)
        .execute()
    )
    # Mark resolved requests as seen the moment the employee views this list.
    unseen_resolved = [r["id"] for r in resp.data if r["status"] != "pending" and not r["seen_by_employee"]]
    if unseen_resolved:
        supabase.table("hr_leave_requests").update({"seen_by_employee": True}).in_("id", unseen_resolved).execute()
    _attach_timeline(resp.data, user)
    return _attach_proof_urls(resp.data)


def _attach_timeline(rows: list[dict], user: dict) -> None:
    """`timeline` on each of the employee's own requests: Sent, then Waiting for <approver> or Approved/Not approved by <name>."""
    try:
        resolver_ids = list({r["resolved_by"] for r in rows if r.get("resolved_by")})
        names = {}
        if resolver_ids:
            names = {e["id"]: f"{e['first_name']} {e.get('last_name') or ''}".strip()
                     for e in supabase.table("hr_employees").select("id,first_name,last_name").in_("id", resolver_ids).execute().data or []}
        waiting = None
        if any(r.get("status") == "pending" for r in rows):
            approver_id = user.get("leave_approver_id")
            if not approver_id:
                prof = maybe_single_data(supabase.table("hr_employee_profile").select("reporting_to_id,reporting_to").eq("employee_id", user["id"]).maybe_single().execute()) or {}
                approver_id = prof.get("reporting_to_id")
                waiting = (prof.get("reporting_to") or "").strip() or None
            if approver_id:
                a = maybe_single_data(supabase.table("hr_employees").select("first_name,last_name").eq("id", approver_id).maybe_single().execute())
                if a:
                    waiting = f"{a['first_name']} {a.get('last_name') or ''}".strip()
            waiting = waiting or "HR"
        for r in rows:
            r["timeline"] = request_timeline.build(r, "leave", names.get(r.get("resolved_by")), waiting)
    except Exception:
        logger.exception("leave timeline failed")


class LeaveBulkApprove(BaseModel):
    ids: list[str]
    admin_note: str = ""


class LeaveReasonEdit(BaseModel):
    reason: str


@router.post("/leave-requests/bulk-approve")
def bulk_approve_leave(body: LeaveBulkApprove, user: dict = Depends(require_permission("leave.manage"))):
    """Approve many CLEAN requests at once. Each request is re-checked on the server (balance and team clashes); anything that
    is not clean is skipped and reported, never approved. Every approval goes through the normal single-request path, so
    comp-off consumption, emails and the audit trail are identical."""
    ids = list(dict.fromkeys(body.ids))[:50]
    if not ids:
        raise HTTPException(status_code=400, detail="Select at least one request")
    rows = (supabase.table("hr_leave_requests")
            .select("*, hr_employees!hr_leave_requests_employee_id_fkey(first_name,last_name,employee_code,location,department,is_active)")
            .in_("id", ids).execute().data) or []
    rows = [r for r in rows if r.get("status") == "pending"]
    _attach_insights(rows)
    note = (body.admin_note or "").strip() or "Approved by HR (bulk)"
    approved, skipped = [], []
    found = {r["id"] for r in rows}
    skipped += [{"id": i, "why": "Not found or no longer pending"} for i in ids if i not in found]
    for r in rows:
        ins = r.get("insight")
        if not ins or not ins["clean"]:
            skipped.append({"id": r["id"], "why": "; ".join((ins or {}).get("flags") or ["Could not check this request"])})
            continue
        try:
            resolve_leave_request(r["id"], LeaveResolve(action="approve", admin_note=note), user)
            approved.append(r["id"])
        except HTTPException as e:
            skipped.append({"id": r["id"], "why": str(e.detail)})
    return {"approved": approved, "skipped": skipped}


@router.get("/leave-calendar")
def leave_calendar(year: int = Query(...), month: int = Query(..., ge=1, le=12),
                   user: dict = Depends(require_permission("leave.manage", "payroll.view"))):
    """Approved and pending leave overlapping one month, with each person's store and department, for the Leave calendar."""
    start = date(year, month, 1)
    end = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1))
    rows = (supabase.table("hr_leave_requests")
            .select("id,employee_id,leave_type,status,start_date,end_date,half_day_session,hr_employees!hr_leave_requests_employee_id_fkey(first_name,last_name,employee_code,location,department,is_active)")
            .in_("status", ["approved", "pending"]).lte("start_date", end.isoformat()).gte("end_date", start.isoformat())
            .order("start_date").execute().data) or []
    return {"start": start.isoformat(), "end": end.isoformat(), "rows": drop_inactive(rows)}


@router.delete("/me/leave-requests/{request_id}")
def withdraw_leave_request(request_id: str, user: dict = Depends(get_current_user)):
    """The employee takes back their own PENDING request. Nothing was decided, so it is removed (the step is kept in the audit log)."""
    r = maybe_single_data(supabase.table("hr_leave_requests").select("*").eq("id", request_id).eq("employee_id", user["id"]).maybe_single().execute())
    if not r:
        raise HTTPException(status_code=404, detail="Leave request not found")
    if r["status"] != "pending":
        raise HTTPException(status_code=409, detail="This request has already been decided, so it can no longer be withdrawn")
    gone = supabase.table("hr_leave_requests").delete().eq("id", request_id).eq("status", "pending").execute().data
    if not gone:
        raise HTTPException(status_code=409, detail="This request has already been decided, so it can no longer be withdrawn")
    record_step("leave", request_id, "withdrawn", user, employee_id=user["id"],
                basis={"leave_type": r["leave_type"], "start": r["start_date"], "end": r["end_date"]}, note="Withdrawn by the employee")
    return {"ok": True}


@router.put("/me/leave-requests/{request_id}")
def edit_leave_reason(request_id: str, body: LeaveReasonEdit, user: dict = Depends(get_current_user)):
    """Fix the wording of a pending request. Dates and type are fixed once sent: withdraw and send a new one to change them."""
    reason = (body.reason or "").strip()
    if len(reason) < 3:
        raise HTTPException(status_code=400, detail="Please write a reason")
    done = (supabase.table("hr_leave_requests").update({"reason": reason})
            .eq("id", request_id).eq("employee_id", user["id"]).eq("status", "pending").execute().data)
    if not done:
        raise HTTPException(status_code=409, detail="Only your own pending requests can be edited")
    return {"ok": True}


def _carried_forward_bulk(employees: list[dict], year: int) -> dict[str, float]:
    """Bulk equivalent of get_carried_forward: one query for the whole
    roster's already-locked carry-forward for `year`, falling back to the
    single-employee path (still its own query, but only for whichever
    employees haven't had this year locked in yet — a one-time cost per
    employee per year, not a steady-state N+1)."""
    if year <= PAID_LEAVE_POLICY_START_YEAR:
        return {e["id"]: 0.0 for e in employees}

    employee_ids = [e["id"] for e in employees]
    rows = fetch_all_paged(
        "hr_leave_balances", "employee_id,carried_forward", ("employee_id", "leave_year"),
        lambda q: q.eq("leave_year", year),
    )
    wanted = set(employee_ids)
    result = {r["employee_id"]: float(r["carried_forward"]) for r in rows if r["employee_id"] in wanted}
    for e in employees:
        if e["id"] not in result:
            result[e["id"]] = get_carried_forward(e, year)
    return result


def _pl_ledger_from_rows(
    employee: dict,
    year: int,
    month: int,
    leave_rows: list[dict],
    carry_at_start: float | None = None,
    carry_at_end: float | None = None,
    manual_before: float | None = None,
    manual_within: float | None = None,
) -> dict:
    """Pure computation half of the Paid Leave ledger, given this employee's
    already-fetched approved leave rows (start_date/end_date, any merged
    type — see MERGED_PAID_LEAVE_TYPES) covering at least day-before-period-
    start through period-end. Split out so the bulk path
    (pl_ledger_for_period_bulk) can fetch once for every employee instead of
    once per employee.

    carry_at_start/carry_at_end let the bulk path pass in pre-fetched
    (_carried_forward_bulk) values instead of each employee hitting
    get_carried_forward individually; leave both None for the
    single-employee path (pl_ledger_for_period). manual_before/manual_within
    are the same pre-fetch pattern for _manual_ledger_net_between — HR's
    Leave Entry adjustments (hr_leave_ledger), which carry_at_start/end only
    ever capture for a PRIOR completed leave-year (via get_carried_forward's
    prior_manual), never for the current, still-open one. Without folding
    these in here too, a mid-year manual adjustment would silently vanish
    from every payslip's PL ledger until next year's carry-forward absorbs
    it — even though it already updates the dashboard balance/leave-request
    gating check immediately (paid_leave_allocated_to_date)."""
    doj = employee.get("date_of_joining")
    location = employee.get("location")
    period_start, period_end = pay_period_bounds(year, month)
    day_before_start = period_start - timedelta(days=1)

    accrued_at_start = _pl_accrued_to_date(doj, day_before_start, day_before_start.year)
    accrued_at_end = _pl_accrued_to_date(doj, period_end, period_end.year)
    if carry_at_start is None:
        carry_at_start = get_carried_forward(employee, day_before_start.year) if day_before_start.year > PAID_LEAVE_POLICY_START_YEAR else 0.0
    if carry_at_end is None:
        carry_at_end = get_carried_forward(employee, period_end.year) if period_end.year > PAID_LEAVE_POLICY_START_YEAR else 0.0
    if manual_before is None:
        manual_before = _manual_ledger_net_between(employee["id"], date(day_before_start.year, 1, 1), day_before_start)
    if manual_within is None:
        manual_within = _manual_ledger_net_between(employee["id"], period_start, period_end)

    credit = max(0, (accrued_at_end + carry_at_end) - (accrued_at_start + carry_at_start))
    # A manual credit adds to Cr; a manual debit (negative amount) adds to Dr
    # instead of going negative through the Cr column.
    credit += max(0.0, manual_within)
    manual_within_debit = max(0.0, -manual_within)

    used_before = used_within = 0
    for r in leave_rows:
        days = _days_in_range(r["start_date"], r["end_date"])
        if r["start_date"] < period_start.isoformat():
            used_before += days
        else:
            used_within += days

    opening = accrued_at_start + carry_at_start - used_before + manual_before
    debit = used_within + manual_within_debit
    closing = opening + credit - debit
    return {"opening": opening, "debit": debit, "credit": credit, "closing": closing}


def pl_ledger_for_period(employee: dict, year: int, month: int) -> dict:
    """Opening/Debit/Credit/Closing for Paid Leave over one pay period — the
    leave-ledger row on the printed payslip. Company-wide since the Jul 2026
    merge (previously corporate-roster only).

    Known limitation: like my_leave_balance, this doesn't perfectly reconcile
    across the Dec23-Jan22 pay period specifically (the one period that
    straddles Jan 1 — both the accrual-year AND the leave-year carry-forward
    roll over mid-period) — an employee's ledger is fully accurate every
    month except that one, same caveat as before the merge.

    Single-employee path — does its own query. For a list of employees, use
    pl_ledger_for_period_bulk instead (one query for everyone, not N)."""
    period_start, period_end = pay_period_bounds(year, month)
    if pl_engine.engine_active():
        return pl_engine.ledger_for_period(employee["id"], period_start, period_end)
    day_before_start = period_start - timedelta(days=1)
    resp = (
        supabase.table("hr_leave_requests")
        .select("start_date,end_date")
        .eq("employee_id", employee["id"])
        .in_("leave_type", list(MERGED_PAID_LEAVE_TYPES))
        .eq("status", "approved")
        .gte("start_date", f"{day_before_start.year}-01-01")
        .lte("start_date", period_end.isoformat())
        .execute()
    )
    return _pl_ledger_from_rows(employee, year, month, resp.data)


def pl_ledger_for_period_bulk(employees: list[dict], year: int, month: int) -> dict[str, dict]:
    """Same as pl_ledger_for_period, for every employee in one request — one
    bulk query instead of one-per-employee (this is what /api/payroll, which
    already bulk-fetches punches/overrides/leaves the same way, must use;
    N sequential per-employee queries here was the dominant cost of that
    endpoint for a 200+ employee roster)."""
    if not employees:
        return {}

    period_start, period_end = pay_period_bounds(year, month)
    if pl_engine.engine_active():
        return pl_engine.ledger_for_period_bulk([e["id"] for e in employees], period_start, period_end)
    day_before_start = period_start - timedelta(days=1)
    employee_ids = [e["id"] for e in employees]
    # No employee_id IN (...) filter: with ~230 UUIDs the URL exceeded the office
    # DB proxy's limit (414) and broke /api/payroll. Rows are bucketed by
    # employee below anyway, so filter by lookup, and page to avoid the row cap.
    rows = fetch_all_paged(
        "hr_leave_requests", "employee_id,start_date,end_date", ("id",),
        lambda q: q.in_("leave_type", list(MERGED_PAID_LEAVE_TYPES))
        .eq("status", "approved")
        .gte("start_date", f"{day_before_start.year}-01-01")
        .lte("start_date", period_end.isoformat()),
    )
    wanted = set(employee_ids)
    rows_by_employee: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["employee_id"] in wanted:
            rows_by_employee[r["employee_id"]].append(r)

    day_before_start = period_start - timedelta(days=1)
    carry_at_start_by_year = _carried_forward_bulk(employees, day_before_start.year)
    carry_at_end_by_year = (
        carry_at_start_by_year if period_end.year == day_before_start.year else _carried_forward_bulk(employees, period_end.year)
    )
    manual_before_by_employee = _manual_ledger_net_bulk_between(
        employee_ids, date(day_before_start.year, 1, 1), day_before_start,
    )
    manual_within_by_employee = _manual_ledger_net_bulk_between(employee_ids, period_start, period_end)

    return {
        e["id"]: _pl_ledger_from_rows(
            e, year, month, rows_by_employee.get(e["id"], []),
            carry_at_start=carry_at_start_by_year[e["id"]],
            carry_at_end=carry_at_end_by_year[e["id"]],
            manual_before=manual_before_by_employee.get(e["id"], 0.0),
            manual_within=manual_within_by_employee.get(e["id"], 0.0),
        )
        for e in employees
    }


@router.get("/me/leave-balance")
def my_leave_balance(user: dict = Depends(get_current_user)):
    today = datetime.now(timezone.utc).date()
    year = today.year

    if pl_engine.engine_active():
        sim = pl_engine.simulate_for([user["id"]], today)[user["id"]]
        in_year = [e for e in sim["events"] if e["date"].year == year and e["kind"] != "leave_uncovered"]
        carried = sum(e["amount"] for e in in_year if e["kind"] == "opening")
        credits = sum(e["amount"] for e in in_year if e["amount"] > 0)
        used_paid = round(sum(-e["amount"] for e in in_year if e["amount"] < 0), 2)
        balances = [{
            "leave_type": "paid",
            "allocated": round(credits, 2),
            "carried_forward": round(carried, 2),
            "used": used_paid,
            "remaining": round(max(0.0, sim["balance"]), 2),
        }]
    else:
        allocated = paid_leave_allocated_to_date(user, today)
        carried_forward = get_carried_forward(user, year)
        used_paid = _paid_leave_used(user["id"], year, today)
        balances = [{
            "leave_type": "paid",
            "allocated": round(allocated, 2),
            "carried_forward": round(carried_forward, 2),
            "used": used_paid,
            "remaining": round(max(0.0, allocated - used_paid), 2),
        }]

    resp = (
        supabase.table("hr_leave_requests")
        .select("leave_type,start_date,end_date")
        .eq("employee_id", user["id"])
        .eq("status", "approved")
        .gte("start_date", f"{year}-01-01")
        .lte("start_date", f"{year}-12-31")
        .execute()
    )
    used = defaultdict(int)
    for r in resp.data:
        used[r["leave_type"]] += _days_in_range(r["start_date"], r["end_date"])

    # Statutory & special leave applies to everyone (both policies). The form offers maternity / paternity from
    # these rows, so they follow the gender on the profile; not recorded -> both are offered.
    gender = _gender(user["id"])
    if gender != "female":
        pat_used = used.get("paternity", 0)
        balances.append({
            "leave_type": "paternity", "allocated": PATERNITY_ALLOCATION,
            "used": pat_used, "remaining": PATERNITY_ALLOCATION - pat_used,
        })
    if gender != "male":
        balances.append({"leave_type": "maternity", "allocated": MATERNITY_MAX_DAYS, "used": used.get("maternity", 0), "remaining": None})

    uncapped = ["unpaid", "other", "compassionate"]
    balances += [{"leave_type": t, "allocated": None, "used": used.get(t, 0), "remaining": None} for t in uncapped]

    # Everyone, not just corporate — both policy documents grant comp-off and
    # the accrual credits the whole roster, so hiding the balance from
    # factory_retail staff meant days they had genuinely earned were invisible
    # to them (see CORPORATE_ONLY_TYPES above).
    available = _comp_off_available(user["id"])
    balances.append({
        "leave_type": "comp_off",
        "allocated": round(available + used.get("comp_off", 0), 1),
        "used": used.get("comp_off", 0),
        "remaining": round(available, 1),
    })

    return balances


@router.get("/leave-requests")
def list_leave_requests(status: str | None = Query(None), admin: dict = Depends(require_permission("leave.manage"))):
    query = supabase.table("hr_leave_requests").select(
        "*, hr_employees!hr_leave_requests_employee_id_fkey(first_name,last_name,employee_code,location,department,is_active)"
    )
    if status:
        query = query.eq("status", status)
    resp = query.order("created_at", desc=True).execute()
    # Deactivated employees stay off every screen until their access is switched back on.
    rows = drop_inactive(resp.data or [])
    _attach_insights(rows)
    return _attach_proof_urls(_attach_reporting_manager(rows), with_ai=True)


def _attach_insights(rows: list[dict]) -> None:
    """`insight` on every PENDING request: days, balance after, team clashes, and whether it is clean enough for bulk approval.
    Best effort: a failure here must never stop the list from loading."""
    pending = [r for r in rows if r.get("status") == "pending"]
    if not pending:
        return
    try:
        ids = list({r["employee_id"] for r in pending})
        paid_bal: dict[str, float] = {}
        if any(r["leave_type"] in MERGED_PAID_LEAVE_TYPES or r["leave_type"] == "half_day" for r in pending):
            if pl_engine.engine_active():
                sims = pl_engine.simulate_for(ids, datetime.now(IST).date())
                paid_bal = {eid: float(sims[eid]["balance"]) for eid in ids}
            else:
                emps = {e["id"]: e for e in supabase.table("hr_employees").select("*").in_("id", ids).execute().data or []}
                paid_bal = {eid: paid_leave_balance_as_of(emps[eid], datetime.now(IST).date()) for eid in ids if eid in emps}
        lo, hi = min(r["start_date"] for r in pending), max(r["end_date"] for r in pending)
        others = (supabase.table("hr_leave_requests")
                  .select("id,employee_id,status,start_date,end_date,hr_employees!hr_leave_requests_employee_id_fkey(first_name,last_name,location,department,is_active)")
                  .in_("status", ["approved", "pending"]).lte("start_date", hi).gte("end_date", lo).execute().data) or []
        for r in pending:
            comp = _comp_off_available(r["employee_id"], date.fromisoformat(r["end_date"])) if r["leave_type"] == "comp_off" else None
            r["insight"] = leave_insight.build(r, others, paid_bal.get(r["employee_id"]), comp, MERGED_PAID_LEAVE_TYPES)
    except Exception:
        logger.exception("leave insight failed")


def _attach_reporting_manager(requests: list[dict]) -> list[dict]:
    """Adds hr_employees.reporting_manager (a display name) to each request so
    the admin Leave page can show who the employee reports to under their
    name, with their email. The linked manager (reporting_to_id) wins; the free-text
    reporting_to name on file is the fallback. Two batched reads, not one
    per row."""
    emp_ids = list({r["employee_id"] for r in requests if r.get("employee_id")})
    if not emp_ids:
        return requests
    profiles = {
        p["employee_id"]: p for p in (
            supabase.table("hr_employee_profile").select("employee_id,reporting_to,reporting_to_id,reporting_to_email")
            .in_("employee_id", emp_ids).execute().data
        ) or []
    }
    manager_ids = list({p["reporting_to_id"] for p in profiles.values() if p.get("reporting_to_id")})
    managers = {
        m["id"]: m for m in (
            supabase.table("hr_employees").select("id,first_name,last_name,email").in_("id", manager_ids).execute().data
            if manager_ids else []
        ) or []
    }
    # A free-text name that is exactly one active person's full name ("Valery
    # massey") resolves to that person, so their requests group under one
    # team. First names alone ("akshay") stay as written: they can be ambiguous.
    by_full_name: dict[str, list[dict]] = {}
    if any(not p.get("reporting_to_id") and p.get("reporting_to") for p in profiles.values()):
        for m in supabase.table("hr_employees").select("id,first_name,last_name,email").eq("is_active", True).execute().data or []:
            key = " ".join(f"{m['first_name']} {m.get('last_name') or ''}".lower().split())
            by_full_name.setdefault(key, []).append(m)
    for r in requests:
        p = profiles.get(r.get("employee_id"), {})
        m = managers.get(p.get("reporting_to_id"))
        if not m and p.get("reporting_to"):
            hits = by_full_name.get(" ".join(p["reporting_to"].lower().split()), [])
            m = hits[0] if len(hits) == 1 else None
        name = (f"{m['first_name']} {m.get('last_name') or ''}".strip() if m else None) or (p.get("reporting_to") or "").strip() or None
        email = (m.get("email") if m else None) or p.get("reporting_to_email") or None
        if isinstance(r.get("hr_employees"), dict):
            r["hr_employees"]["reporting_manager"] = name
            r["hr_employees"]["reporting_manager_email"] = email
    return requests


@router.get("/me/team-leave-requests")
def my_team_leave_requests(status: str | None = Query(None), user: dict = Depends(get_current_user)):
    """Leave requests from anyone who lists this user as their leave
    approver OR their reporting manager — a scoped view, not a role. Any
    employee can hit this; it's naturally empty for someone nobody reports to."""
    report_ids = my_report_ids(user)
    if not report_ids:
        return []

    query = (
        supabase.table("hr_leave_requests")
        .select("*, hr_employees!hr_leave_requests_employee_id_fkey(first_name,last_name,employee_code,location,is_active)")
        .in_("employee_id", report_ids)
    )
    if status:
        query = query.eq("status", status)
    resp = query.order("created_at", desc=True).execute()
    return _attach_proof_urls(drop_inactive(resp.data), with_ai=True)


@router.get("/me/team-members")
def my_team_members(user: dict = Depends(get_current_user)):
    """The actual roster of people who report to this user — not a request
    queue like the endpoints above, just who's on the team. Scoped strictly
    to this user's own direct reports (same definition as my_report_ids),
    never the wider org — a manager should see their own team here, not
    everyone HR/Accounts can see via Employees."""
    report_ids = my_report_ids(user)
    if not report_ids:
        return []
    resp = (
        supabase.table("hr_employees")
        .select("id,employee_code,first_name,last_name,designation,department,location,role,is_active,avatar_path")
        .in_("id", report_ids)
        .eq("is_active", True)
        .order("first_name")
        .execute()
    )
    from avatars import attach_avatar_urls
    return attach_avatar_urls(resp.data)


def _is_leave_approver(user: dict, leave_request: dict) -> bool:
    if user_can(user, "leave.manage") or is_attendance_editor(user):
        return True
    employee_resp = (
        supabase.table("hr_employees").select("leave_approver_id").eq("id", leave_request["employee_id"]).maybe_single().execute()
    )
    employee = maybe_single_data(employee_resp)
    if employee and employee.get("leave_approver_id") == user["id"]:
        return True
    profile_resp = (
        supabase.table("hr_employee_profile")
        .select("reporting_to_id")
        .eq("employee_id", leave_request["employee_id"])
        .maybe_single()
        .execute()
    )
    profile = maybe_single_data(profile_resp)
    return bool(profile and profile.get("reporting_to_id") == user["id"])


@router.put("/leave-requests/{request_id}")
def resolve_leave_request(request_id: str, body: LeaveResolve, user: dict = Depends(get_current_user)):
    existing = supabase.table("hr_leave_requests").select("*").eq("id", request_id).maybe_single().execute()
    leave_request = maybe_single_data(existing)
    if not leave_request:
        raise HTTPException(status_code=404, detail="Leave request not found")
    if not _is_leave_approver(user, leave_request):
        raise HTTPException(status_code=403, detail="Not authorized to resolve this leave request")
    if leave_request["status"] != "pending":
        raise HTTPException(status_code=409, detail="Leave request already resolved")
    if body.action not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'")
    if body.action in ("approve", "reject") and len((body.admin_note or "").strip()) < 5:
        body.admin_note = "Approved by HR" if body.action == "approve" else "Rejected by HR"
    if len((body.admin_note or "").strip()) < 5:
        raise HTTPException(status_code=400, detail="A remark is required: write why you are approving or rejecting this leave")

    # Claim the request first, only if it is still pending: two approvers (or a double click) can no longer both succeed,
    # consume the comp-off twice and send two emails. A failed comp-off check below puts it back to pending.
    claimed = supabase.table("hr_leave_requests").update({
        "status": "approved" if body.action == "approve" else "rejected",
        "admin_note": body.admin_note,
        "resolved_by": user["id"],
        "resolved_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", request_id).eq("status", "pending").execute()
    if not claimed.data:
        raise HTTPException(status_code=409, detail="Leave request already resolved")

    if body.action == "approve" and leave_request["leave_type"] == "comp_off":
        try:
            employee = maybe_single_data(supabase.table("hr_employees").select("*").eq("id", leave_request["employee_id"]).maybe_single().execute())
            if not employee:
                raise HTTPException(status_code=404, detail="Employee not found")
            end = date.fromisoformat(leave_request["end_date"])
            _validate_comp_off_dates(employee, date.fromisoformat(leave_request["start_date"]), end, request_id)
            days_needed = _days_in_range(leave_request["start_date"], leave_request["end_date"])
            if not _consume_comp_off(leave_request["employee_id"], days_needed, request_id, end):
                raise HTTPException(status_code=409, detail="Comp-Off balance no longer covers this request")
        except Exception:
            supabase.table("hr_leave_requests").update(
                {"status": "pending", "admin_note": None, "resolved_by": None, "resolved_at": None}
            ).eq("id", request_id).execute()
            raise
    record_step(
        "leave", request_id, body.action, user, employee_id=leave_request["employee_id"],
        basis={"leave_type": leave_request["leave_type"], "start": leave_request["start_date"], "end": leave_request["end_date"]},
        note=body.admin_note or "",
    )

    # Both outcomes are mailed — a rejection used to send nothing at all, so
    # the employee only found out by checking the console.
    employee_resp = (
        supabase.table("hr_employees").select("email,first_name,last_name").eq("id", leave_request["employee_id"]).maybe_single().execute()
    )
    employee = maybe_single_data(employee_resp) or {}
    employee_name = f"{employee.get('first_name', '')} {employee.get('last_name', '')}".strip()
    # Work email first, then the personal email from their profile. 100+ people have no work mailbox.
    recipient = (employee.get("email") or "").strip()
    if not recipient:
        try:
            prof = maybe_single_data(
                supabase.table("hr_employee_profile").select("personal_email_id").eq("employee_id", leave_request["employee_id"]).maybe_single().execute()
            ) or {}
            recipient = (prof.get("personal_email_id") or "").strip()
        except Exception:
            logger.exception("personal email lookup failed for %s", leave_request["employee_id"])
    outcome = "approved" if body.action == "approve" else "not approved"
    if body.action == "approve":
        email_service.notify_leave_approved(
            recipient, employee_name, leave_request["leave_type"],
            leave_request["start_date"], leave_request["end_date"],
        )
    else:
        email_service.notify_leave_rejected(
            recipient, employee_name, leave_request["leave_type"],
            leave_request["start_date"], leave_request["end_date"], body.admin_note or "",
        )
    if not recipient:
        # Nobody to mail: tell HR so the employee still hears the outcome from a person.
        email_service.send_email(
            email_service.HR_NOTIFY_EMAIL,
            f"Please tell {employee_name}: leave {outcome}",
            f"{employee_name}'s {leave_request['leave_type']} leave for {leave_request['start_date']} to "
            f"{leave_request['end_date']} was {outcome}, but they have no email address on file, so they could not be "
            f"notified. Please let them know." + (f"\n\nApprover's note: {body.admin_note}" if body.admin_note else ""),
            kind="leave_resolved_no_email",
        )

    return {"ok": True, "pl_warning": _pl_coverage_warning(leave_request) if body.action == "approve" else None}


def _pl_coverage_warning(leave_request: dict) -> str | None:
    """Right after a Paid Leave is approved: tell the approver if the Paid Leave ledger cannot cover any of its days.
    An uncovered day is unpaid leave (pl_engine.strip_uncovered_leave), which used to surprise HR weeks later."""
    if leave_request.get("leave_type") not in pl_engine.MERGED_TYPES:
        return None
    try:
        sim = pl_engine.simulate_for([leave_request["employee_id"]], date.today()).get(leave_request["employee_id"]) or {}
        start, end = date.fromisoformat(leave_request["start_date"]), date.fromisoformat(leave_request["end_date"])
        bad = sorted(d for d in sim.get("uncovered", ()) if start <= d <= end)
        if bad:
            days = ", ".join(d.strftime("%d %b") for d in bad)
            return (f"Approved, but the Paid Leave balance does not cover {days}: those days will be unpaid leave. "
                    "Add a Leave Ledger credit first if they should be paid.")
    except Exception:
        logger.exception("PL coverage check failed for leave %s", leave_request.get("id"))
    return None


@router.put("/leave-requests/{request_id}/withdraw")
def withdraw_approved_leave(request_id: str, body: LeaveResolve, user: dict = Depends(require_permission("leave.manage"))):
    """HR takes back an APPROVED leave (applied by mistake, wrong date, wrong type) without a developer. It becomes
    'rejected' with the reason, the Paid Leave ledger and attendance recompute from it, and the step is logged. A withdrawn Comp-Off leave puts its credit back. If the pay cycle has already closed, the response says so: the
    difference is settled as an arrear by Accounts."""
    reason = (body.admin_note or "").strip()
    if len(reason) < 5:
        raise HTTPException(status_code=400, detail="A reason is required to withdraw an approved leave")
    leave_request = maybe_single_data(supabase.table("hr_leave_requests").select("*").eq("id", request_id).maybe_single().execute())
    if not leave_request:
        raise HTTPException(status_code=404, detail="Leave request not found")
    if leave_request["status"] != "approved":
        raise HTTPException(status_code=409, detail="Only an approved leave can be withdrawn")
    done = supabase.table("hr_leave_requests").update({
        "status": "rejected", "admin_note": f"Withdrawn by HR: {reason}", "resolved_by": user["id"],
        "resolved_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", request_id).eq("status", "approved").execute()
    if not done.data:
        raise HTTPException(status_code=409, detail="Leave request was changed by someone else; reload and retry")
    restored = 0
    if leave_request["leave_type"] == "comp_off":
        # The employee worked the day after all (Laki Gupta, 1 Dec 2026): the Comp-Off credit it consumed goes back to
        # their balance with its original earned/expiry dates. An already-expired credit is marked expired, not revived.
        used = (supabase.table("hr_comp_off_ledger").select("id,expiry_date")
                .eq("used_in_leave_request_id", request_id).execute().data) or []
        today_iso = datetime.now(IST).date().isoformat()
        for row in used:
            supabase.table("hr_comp_off_ledger").update({
                "status": "available" if row["expiry_date"] >= today_iso else "expired",
                "used_in_leave_request_id": None,
            }).eq("id", row["id"]).execute()
            restored += 1
    record_step(
        "leave", request_id, "withdraw", user, employee_id=leave_request["employee_id"],
        basis={"leave_type": leave_request["leave_type"], "start": leave_request["start_date"], "end": leave_request["end_date"]},
        note=reason,
    )
    from arrears_calc import pay_period_for_date, period_bounds
    closed = period_bounds(*pay_period_for_date(date.fromisoformat(leave_request["start_date"])))[1] < date.today()
    return {"ok": True, "closed_cycle": closed, "comp_off_restored": restored,
            "note": "That pay cycle has already closed: if salary was paid on the old leave, Accounts settles the difference as an arrear." if closed else None}


@router.get("/comp-off/employees")
def comp_off_employees(user: dict = Depends(require_permission("employees.manage", "policy.manage", "comp_off.manage"))):
    return (supabase.table("hr_employees")
            .select("id,employee_code,first_name,last_name,department,location,is_active")
            .eq("is_active", True).order("first_name").execute().data or [])


@router.get("/comp-off/{employee_id}")
def list_comp_off_ledger(employee_id: str, user: dict = Depends(require_permission("employees.manage", "policy.manage", "comp_off.manage"))):
    resp = (
        supabase.table("hr_comp_off_ledger")
        .select("*")
        .eq("employee_id", employee_id)
        .order("earned_date", desc=True)
        .execute()
    )
    return resp.data


def require_comp_off_granter(user: dict = Depends(get_current_user)) -> dict:
    """Comp-Off permission holders, plus the named attendance editors (the Attendance Sheet popup grants it)."""
    if not (user_can(user, "employees.manage", "policy.manage", "comp_off.manage") or is_attendance_editor(user)):
        raise HTTPException(status_code=403, detail="Not authorized to grant Comp-Off")
    return user


@router.post("/comp-off/grant")
def grant_comp_off(body: CompOffGrant, user: dict = Depends(require_comp_off_granter)):
    """HR granting a Comp-Off by hand — for the cases the punch data can't
    see on its own (a holiday worked from home, an HOD-confirmed day, a
    correction). Automatic issuance off the punch data now also exists
    alongside this, in routers/comp_off.py's accrual scan; both write the
    same ledger and the UNIQUE (employee_id, earned_date) keeps them from
    ever double-crediting the same day."""
    if body.units not in (0.5, 1.0):
        raise HTTPException(status_code=400, detail="units must be 0.5 or 1.0")
    if body.units != (0.5 if body.hours_worked <= 4 else 1.0):
        raise HTTPException(status_code=400, detail="Up to 4 hours earns half a day; more than 4 hours earns one full day")
    today = datetime.now(IST).date()
    if body.earned_date > today:
        raise HTTPException(status_code=400, detail="Day worked cannot be in the future")
    if body.earned_date + timedelta(days=COMP_OFF_VALIDITY_DAYS) < today:
        raise HTTPException(status_code=400, detail="This Comp-Off is already outside the 120-day validity window")
    employee = maybe_single_data(supabase.table("hr_employees").select("*").eq("id", body.employee_id).maybe_single().execute())
    if not employee or not employee.get("is_active"):
        raise HTTPException(status_code=404, detail="Active employee not found")
    from payroll import _comp_off_blocked_by_ot, _is_ot_eligible
    if _comp_off_blocked_by_ot(body.earned_date, _is_ot_eligible(employee)):
        raise HTTPException(status_code=400, detail="This employee is paid OT, so they do not earn Comp-Off (OT or Comp-Off, never both). Turn OT off for them first if Comp-Off is what they should get.")
    weekly_off = employee.get("weekly_off_day")
    weekly_off = 6 if weekly_off is None else int(weekly_off)
    if body.earned_date.weekday() != weekly_off and body.earned_date not in _comp_off_holidays(employee):
        raise HTTPException(status_code=400, detail="Comp-Off can only be earned on a declared public holiday or the employee's weekly off")
    row = {
        "employee_id": body.employee_id,
        "earned_date": body.earned_date.isoformat(),
        "units": body.units,
        "expiry_date": (body.earned_date + timedelta(days=COMP_OFF_VALIDITY_DAYS)).isoformat(),
        "granted_by": user["id"],
    }
    existing = (
        supabase.table("hr_comp_off_ledger")
        .select("id")
        .eq("employee_id", body.employee_id)
        .eq("earned_date", row["earned_date"])
        .execute()
    )
    if existing.data:
        raise HTTPException(status_code=409, detail="A Comp-Off has already been granted for that date")
    inserted = supabase.table("hr_comp_off_ledger").insert(row).execute()
    record_step(
        "comp_off", inserted.data[0].get("id"), "granted_by_hand", user, employee_id=body.employee_id,
        basis={"earned_date": row["earned_date"], "units": body.units, "hours_worked": body.hours_worked},
    )
    return inserted.data[0]


def fetch_approved_leaves(
    employee_id: str, year: int, month: int, date_range: tuple[date, date] | None = None
) -> dict[date, str]:
    """Used by the payroll engine — maps each day in an approved leave range to its leave_type.
    `date_range` overrides the year/month-derived pay-period bounds for arbitrary-span lookups.

    `from_d` is widened by WEEKOFF_LOOKBACK_DAYS at the front — compute_daily_attendance's
    weekly-off earning-rule lookback needs to see leave days from just before the
    requested range too (see WEEKOFF_LOOKBACK_DAYS in payroll.py); it trims the
    extra lead-in days itself before returning."""
    from_d, to_d = date_range if date_range else pay_period_bounds(year, month)
    from_d -= timedelta(days=WEEKOFF_LOOKBACK_DAYS)

    resp = (
        supabase.table("hr_leave_requests")
        .select("leave_type,start_date,end_date")
        .eq("employee_id", employee_id)
        .eq("status", "approved")
        .lte("start_date", to_d.isoformat())
        .gte("end_date", from_d.isoformat())
        .execute()
    )
    by_day = {}
    for r in resp.data:
        d = max(date.fromisoformat(r["start_date"]), from_d)
        end = min(date.fromisoformat(r["end_date"]), to_d)
        while d <= end:
            by_day[d] = r["leave_type"]
            d = date.fromordinal(d.toordinal() + 1)
    if by_day and pl_engine.engine_active():
        # Paid Leave the ledger can't cover (no balance / still on probation) is absent.
        pl_engine.strip_uncovered_leave({employee_id: by_day}, to_d, [employee_id])
    return by_day


def fetch_all_approved_leaves_by_employee(
    year: int, month: int, calendar_month: bool = False, date_range: tuple[date, date] | None = None,
) -> dict[str, dict[date, str]]:
    """One query for the whole month instead of one per employee (mirrors payroll.py's punch fetcher).
    `date_range` overrides the year/month-derived pay-period bounds with an arbitrary [start, end] span.
    `from_d` widened by WEEKOFF_LOOKBACK_DAYS at the front — see fetch_approved_leaves above."""
    from_d, to_d = date_range if date_range else pay_period_bounds(year, month, calendar_month)
    from_d -= timedelta(days=WEEKOFF_LOOKBACK_DAYS)

    rows = fetch_all_paged(
        "hr_leave_requests", "employee_id,leave_type,start_date,end_date", ("id",),
        lambda q: q.eq("status", "approved").lte("start_date", to_d.isoformat()).gte("end_date", from_d.isoformat()),
    )
    by_employee: dict[str, dict[date, str]] = defaultdict(dict)
    for r in rows:
        d = max(date.fromisoformat(r["start_date"]), from_d)
        end = min(date.fromisoformat(r["end_date"]), to_d)
        while d <= end:
            by_employee[r["employee_id"]][d] = r["leave_type"]
            d = date.fromordinal(d.toordinal() + 1)
    if by_employee and pl_engine.engine_active():
        pl_engine.strip_uncovered_leave(by_employee, to_d, None)
    return by_employee
