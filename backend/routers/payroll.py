import logging
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

import email_service
from arrears_calc import apply_arrears
from auth import CONSOLE_ROLES, get_current_user, my_report_ids, require_accounts, require_console, require_permission, user_can
from config import IST
from database import absconded_ids, maybe_single_data, supabase
from paging import ContextThreadPoolExecutor, fetch_all_paged
from models import SalaryHoldUpdate
from pay_checks import drop_dummy_accounts, pay_check_flags
from payroll import (
    DISPUTE_FULL_DAY_EFFECTIVE,
    FLEXIBLE_TIME_SLOT, WEEKOFF_LOOKBACK_DAYS, compute_attendance_for_range, compute_monthly_summary,
    fy_label_for_month, pay_period_bounds,
    MIDNIGHT_TAIL_CUTOFF, group_punches_by_day,
)
import pl_engine
from routers.arrears import fetch_approved_arrears
from routers.leave import (
    fetch_all_approved_leaves_by_employee, fetch_approved_leaves, pl_ledger_for_period, pl_ledger_for_period_bulk,
)
from routers.wfh import fetch_all_confirmed_wfh_by_employee, fetch_confirmed_wfh
from tds import DEFAULT_DECLARATION, project_annual_tax

router = APIRouter(prefix="/api", tags=["payroll"])
logger = logging.getLogger("jade_hr.payroll")
LATE_DIGEST_HR_EMAIL = "team.hr@jadecouture.com"
LATE_DIGEST_OLD_HR_EMAIL = "nimit.b@jadecouture.com"


def _reporting_manager_emails(employee_ids: set[str]) -> dict[str, list[str]]:
    """Resolves late_digest's late employees to their actual reporting
    manager's email(s), keyed by employee_id — the real per-employee
    reporting line (hr_employee_profile.reporting_to_id / .reporting_to_email,
    the same fields leave.py uses for approver notifications). Previously this
    was keyed off hr_employee_profile.head_of_department, but in practice
    nobody was ever flagged as a HOD so that path never sent a single email —
    reporting_to_id is already populated (it's what drives leave-approval
    routing) so it actually works."""
    employee_ids = {e for e in employee_ids if e}
    if not employee_ids:
        return {}
    profile_resp = (
        supabase.table("hr_employee_profile")
        .select("employee_id,reporting_to_id,reporting_to_email")
        .in_("employee_id", list(employee_ids))
        .execute()
    )
    profiles = profile_resp.data or []
    manager_ids = {p["reporting_to_id"] for p in profiles if p.get("reporting_to_id")}
    manager_email_by_id: dict[str, str] = {}
    if manager_ids:
        mgr_resp = supabase.table("hr_employees").select("id,email,is_active").in_("id", list(manager_ids)).execute()
        manager_email_by_id = {
            m["id"]: m["email"] for m in (mgr_resp.data or []) if m.get("email") and m.get("is_active", True)
        }
    # The address typed on the profile can outlive the manager: never mail someone who has left (their mailbox bounces).
    typed = [p["reporting_to_email"].strip() for p in profiles if p.get("reporting_to_email")]
    gone: set[str] = set()
    if typed:
        left = supabase.table("hr_employees").select("email").in_("email", typed).eq("is_active", False).execute().data or []
        gone = {r["email"].lower() for r in left if r.get("email")}
    result: dict[str, list[str]] = {}
    for p in profiles:
        emails = list(dict.fromkeys(e for e in [
            manager_email_by_id.get(p.get("reporting_to_id")), p.get("reporting_to_email"),
        ] if e and e.strip().lower() not in gone))
        if emails:
            result[p["employee_id"]] = emails
    missing = employee_ids - result.keys()
    if missing:
        logger.warning("late_digest: no reporting-manager email found for employee_ids %r", missing)
    return result


def _month_bounds(year: int, month: int, calendar_month: bool = False) -> tuple[str, str]:
    """Pay-period bounds (23rd of prior month - 22nd of this month), as UTC
    instants — the period is defined in IST wall-clock time, so midnight IST
    on each boundary date is what actually delimits it. calendar_month=True
    spans the true calendar month instead (ESIC report).

    Widened WEEKOFF_LOOKBACK_DAYS earlier at the start so the punch fetchers
    below always pull enough prior-period data for compute_daily_attendance's
    weekly-off earning-rule lookback (see WEEKOFF_LOOKBACK_DAYS in payroll.py)
    — compute_daily_attendance trims the extra lead-in days itself before
    returning, so callers never see them in the final result."""
    start, end = pay_period_bounds(year, month, calendar_month)
    start -= timedelta(days=WEEKOFF_LOOKBACK_DAYS)
    from_dt = datetime.combine(start, datetime.min.time(), tzinfo=IST).isoformat()
    to_dt = datetime.combine(end + timedelta(days=1), datetime.min.time(), tzinfo=IST).isoformat()
    return from_dt, to_dt


def _parse_time(t: str | None) -> time | None:
    return time.fromisoformat(t) if t else None


def _fetch_punch_times(employee_code: str, year: int, month: int) -> list[datetime]:
    from_dt, to_dt = _month_bounds(year, month)
    resp = (
        supabase.table("hr_biometric_punches")
        .select("punch_time")
        .eq("employee_code", employee_code)
        .gte("punch_time", from_dt)
        .lte("punch_time", to_dt)
        .execute()
    )
    return [datetime.fromisoformat(r["punch_time"]) for r in resp.data]


def _fetch_punch_times_range(employee_code: str, start: date, end: date) -> list[datetime]:
    """`start`/`end` are the range actually requested by the caller — widened
    by WEEKOFF_LOOKBACK_DAYS at the front here for the same reason as
    _month_bounds; compute_attendance_for_range trims the lead-in days."""
    start -= timedelta(days=WEEKOFF_LOOKBACK_DAYS)
    from_dt = datetime.combine(start, datetime.min.time(), tzinfo=IST).isoformat()
    to_dt = datetime.combine(end + timedelta(days=1), datetime.min.time(), tzinfo=IST).isoformat()
    resp = (
        supabase.table("hr_biometric_punches")
        .select("punch_time")
        .eq("employee_code", employee_code)
        .gte("punch_time", from_dt)
        .lte("punch_time", to_dt)
        .execute()
    )
    return [datetime.fromisoformat(r["punch_time"]) for r in resp.data]


def _fetch_punch_rows(from_dt: str, to_dt: str) -> list[dict]:
    """Every punch in [from_dt, to_dt] for the whole roster. (employee_code,
    punch_time) is unique, so it is a total order for the pages."""
    return fetch_all_paged(
        "hr_biometric_punches", "employee_code,punch_time", ("employee_code", "punch_time"),
        lambda q: q.gte("punch_time", from_dt).lte("punch_time", to_dt),
    )


def _fetch_all_punches_by_employee(year: int, month: int, calendar_month: bool = False) -> dict[str, list[datetime]]:
    """One (paginated) query for the whole month instead of one query per employee."""
    from_dt, to_dt = _month_bounds(year, month, calendar_month)
    by_employee: dict[str, list[datetime]] = {}
    for r in _fetch_punch_rows(from_dt, to_dt):
        by_employee.setdefault(r["employee_code"], []).append(datetime.fromisoformat(r["punch_time"]))
    return by_employee


def _fetch_all_punches_by_employee_range(start: date, end: date) -> dict[str, list[datetime]]:
    """Range equivalent of _fetch_all_punches_by_employee — one (paginated)
    query for an arbitrary [start, end] span across the whole roster,
    instead of one query per employee. `start` widened by WEEKOFF_LOOKBACK_DAYS
    at the front for the same reason as _fetch_punch_times_range."""
    start -= timedelta(days=WEEKOFF_LOOKBACK_DAYS)
    from_dt = datetime.combine(start, datetime.min.time(), tzinfo=IST).isoformat()
    to_dt = datetime.combine(end + timedelta(days=1), datetime.min.time(), tzinfo=IST).isoformat()
    by_employee: dict[str, list[datetime]] = {}
    for r in _fetch_punch_rows(from_dt, to_dt):
        by_employee.setdefault(r["employee_code"], []).append(datetime.fromisoformat(r["punch_time"]))
    return by_employee


def _register_override(r: dict) -> dict:
    """An hr_attendance_register row, shaped like an override (see
    payroll._apply_override's `register` branch)."""
    shift = r["shift_code"]
    status = {"P": "present", "WOP": "present", "WO": "weekoff", "H": "holiday", "PL": "leave", "CO": "leave"}.get(shift, "absent")
    return {
        "status_override": status,
        "first_in": _parse_time(r["first_in"]),
        "last_out": _parse_time(r["last_out"]),
        "reg_created_at": r.get("created_at"),
        "register": {
            "credit": float(r["credit"]), "late_count": r["late_count"], "shift_code": shift,
            "work_hours": float(r["work_hours"]), "ot_hours": float(r["ot_hours"]),
            # PL / CO days show as that leave (still paid by the register credit; balances live in the ledgers)
            "leave_type": {"PL": "paid", "CO": "comp_off"}.get(shift),
        },
    }


def _strip_overdrawn_register_pl(days_by_employee: dict[str, dict[date, dict]], end: date) -> None:
    """A register PL day the ledger cannot cover (balance below zero after the sheet's own debits) is absent
    and unpaid, like any other Paid Leave without balance. The last N register PL days (N = the overdraft,
    never more than the PL days present) lose their credit; earlier days stay paid."""
    if not pl_engine.engine_active():
        return
    pl_days = {
        eid: sorted(d for d, o in days.items() if (o.get("register") or {}).get("shift_code") == "PL"
                    and d > pl_engine.ADJUSTED_THROUGH and d <= end)
        for eid, days in days_by_employee.items()
    }
    pl_days = {eid: ds for eid, ds in pl_days.items() if ds}
    if not pl_days:
        return
    ids = list(pl_days)
    sims = pl_engine.simulate_for(None if len(ids) > 5 else ids, end)
    for eid, ds in pl_days.items():
        sim = sims.get(eid)
        over = int(-sim["balance"] + 1e-9) if sim and sim["balance"] < 0 else 0
        for d in ds[len(ds) - min(over, len(ds)):]:
            o = days_by_employee[eid][d]
            o["status_override"] = "absent"
            o["register"] = {**o["register"], "credit": 0.0, "leave_type": None}


def _edited_after_register_load(existing: dict | None, reg_override: dict) -> bool:
    """A manual correction (not a dispute approval, not a bulk import) saved after the register row was loaded.
    The PUT /attendance-overrides endpoint stamps created_at on every save, so it reads as "last edited"; older
    corrections that predate the load keep losing to the register, so nothing already settled moves."""
    if not existing or existing.get("from_dispute"):
        return False
    note = str(existing.get("note") or "")
    if note.startswith(("Approved dispute", "Bulk import")):
        return False
    edited, loaded = existing.get("created_at"), reg_override.get("reg_created_at")
    return bool(edited and loaded and str(edited) > str(loaded))


def _layer_register(existing: dict | None, d: date, reg_override: dict) -> dict:
    """The imported register is authoritative for its days, with one exception: from the Nov 2026 cycle an
    APPROVED dispute lifts that day to a full paid day (the policy for approved disputes) and its times show."""
    if _edited_after_register_load(existing, reg_override):
        return existing  # HR corrected this day on the Attendance Sheet after the register was loaded: the correction stands
    if (
        existing and existing.get("from_dispute") and existing.get("status_override") == "present"
        and d >= DISPUTE_FULL_DAY_EFFECTIVE
    ):
        reg = dict(reg_override["register"])
        reg["credit"] = max(reg["credit"], 1.0)
        out = {**reg_override, "register": reg, "status_override": "present", "from_dispute": True}
        if existing.get("first_in"):
            out["first_in"] = existing["first_in"]
        if existing.get("last_out"):
            out["last_out"] = existing["last_out"]
        return out
    return reg_override


def _fetch_register_rows(start: date, end: date, employee_id: str | None = None) -> list[dict]:
    """Paged: Supabase caps a single response at 1000 rows, and a full
    register is ~89 employees x 31 days = 2759 rows."""
    def window(q):
        q = q.gte("date", start.isoformat()).lte("date", end.isoformat())
        return q.eq("employee_id", employee_id) if employee_id else q

    return fetch_all_paged("hr_attendance_register", "*", ("employee_id", "date"), window)


def _fetch_override_rows(start: date, end: date) -> list[dict]:
    """Every manual attendance override in [start, end] for the whole roster
    ((employee_id, date) is unique, so it is a total order for the pages)."""
    return fetch_all_paged(
        "hr_attendance_overrides", "*", ("employee_id", "date"),
        lambda q: q.gte("date", start.isoformat()).lte("date", end.isoformat()),
    )


def _fetch_all_overrides_by_employee_range(start: date, end: date) -> dict[str, dict[date, dict]]:
    """`start` widened by WEEKOFF_LOOKBACK_DAYS at the front for the same
    reason as _fetch_punch_times_range."""
    start -= timedelta(days=WEEKOFF_LOOKBACK_DAYS)
    by_employee: dict[str, dict[date, dict]] = {}
    for r in _fetch_override_rows(start, end):
        by_employee.setdefault(r["employee_id"], {})[date.fromisoformat(r["date"])] = {
            "status_override": r["status_override"],
            "first_in": _parse_time(r["first_in"]),
            "last_out": _parse_time(r["last_out"]),
            "last_out_date": r.get("last_out_date"),
            "from_dispute": str(r.get("note") or "").startswith("Approved dispute"),
            "created_at": r.get("created_at"),
        "note": r.get("note") or "",
            "note": r.get("note") or "",
        }
    for r in _fetch_register_rows(start, end):
        d_ = date.fromisoformat(r["date"])
        emp_days = by_employee.setdefault(r["employee_id"], {})
        emp_days[d_] = _layer_register(emp_days.get(d_), d_, _register_override(r))
    _strip_overdrawn_register_pl(by_employee, end)
    return by_employee


def _fetch_overrides(employee_id: str, year: int, month: int) -> dict[date, dict]:
    start, end = pay_period_bounds(year, month)
    start -= timedelta(days=WEEKOFF_LOOKBACK_DAYS)
    from_d, to_d = start.isoformat(), end.isoformat()
    resp = (
        supabase.table("hr_attendance_overrides")
        .select("*")
        .eq("employee_id", employee_id)
        .gte("date", from_d)
        .lte("date", to_d)
        .execute()
    )
    out = {
        date.fromisoformat(r["date"]): {
            "status_override": r["status_override"],
            "first_in": _parse_time(r["first_in"]),
            "last_out": _parse_time(r["last_out"]),
            "last_out_date": r.get("last_out_date"),
            "from_dispute": str(r.get("note") or "").startswith("Approved dispute"),
            "created_at": r.get("created_at"),
        "note": r.get("note") or "",
            "note": r.get("note") or "",
        }
        for r in resp.data
    }
    for r in _fetch_register_rows(start, end, employee_id):
        d_ = date.fromisoformat(r["date"])
        out[d_] = _layer_register(out.get(d_), d_, _register_override(r))
    _strip_overdrawn_register_pl({employee_id: out}, end)
    return out


def _fetch_overrides_range(employee_id: str, start: date, end: date) -> dict[date, dict]:
    """`start` widened by WEEKOFF_LOOKBACK_DAYS at the front for the same
    reason as _fetch_punch_times_range."""
    start -= timedelta(days=WEEKOFF_LOOKBACK_DAYS)
    resp = (
        supabase.table("hr_attendance_overrides")
        .select("*")
        .eq("employee_id", employee_id)
        .gte("date", start.isoformat())
        .lte("date", end.isoformat())
        .execute()
    )
    out = {
        date.fromisoformat(r["date"]): {
            "status_override": r["status_override"],
            "first_in": _parse_time(r["first_in"]),
            "last_out": _parse_time(r["last_out"]),
            "last_out_date": r.get("last_out_date"),
            "from_dispute": str(r.get("note") or "").startswith("Approved dispute"),
            "created_at": r.get("created_at"),
        "note": r.get("note") or "",
            "note": r.get("note") or "",
        }
        for r in resp.data
    }
    for r in _fetch_register_rows(start, end, employee_id):
        d_ = date.fromisoformat(r["date"])
        out[d_] = _layer_register(out.get(d_), d_, _register_override(r))
    _strip_overdrawn_register_pl({employee_id: out}, end)
    return out


def _fetch_all_overrides_by_employee(year: int, month: int, calendar_month: bool = False) -> dict[str, dict[date, dict]]:
    start, end = pay_period_bounds(year, month, calendar_month)
    start -= timedelta(days=WEEKOFF_LOOKBACK_DAYS)
    by_employee: dict[str, dict[date, dict]] = {}
    for r in _fetch_override_rows(start, end):
        by_employee.setdefault(r["employee_id"], {})[date.fromisoformat(r["date"])] = {
            "status_override": r["status_override"],
            "first_in": _parse_time(r["first_in"]),
            "last_out": _parse_time(r["last_out"]),
            "last_out_date": r.get("last_out_date"),
            "from_dispute": str(r.get("note") or "").startswith("Approved dispute"),
            "created_at": r.get("created_at"),
        "note": r.get("note") or "",
            "note": r.get("note") or "",
        }
    for r in _fetch_register_rows(start, end):
        d_ = date.fromisoformat(r["date"])
        emp_days = by_employee.setdefault(r["employee_id"], {})
        emp_days[d_] = _layer_register(emp_days.get(d_), d_, _register_override(r))
    _strip_overdrawn_register_pl(by_employee, end)
    return by_employee


def _get_active_employee(employee_id: str) -> dict:
    resp = supabase.table("hr_employees").select("*").eq("id", employee_id).maybe_single().execute()
    data = maybe_single_data(resp)
    if not data:
        raise HTTPException(status_code=404, detail="Employee not found")
    return {**data, **_fetch_compliance_profile(employee_id)}


# PF/ESIC/PT/LWF applicability, PF wage ceiling, gender (for Maharashtra's PT
# women's exemption), the payslip-header identity fields (PAN/UAN/Aadhar/
# PF No/ESIC No/Payment Mode), and time_slot (Saturday-shift-hours lookup —
# see payroll.py's SATURDAY_SHIFT_HOURS) all live on hr_employee_profile,
# not hr_employees — merge them in so compute_monthly_summary can see them.
COMPLIANCE_COLUMNS = (
    "employee_id,pf_applicable,eps_applicable,pf_gross_limit,esic_applicable,"
    "pt_applicable,pt_monthly_amount,lwf_applicable,gender,pan_no,uan_no,aadhar_no,pf_no,esic_no,payment_mode,"
    "bank_name,bank_account_no,bank_ifsc,exit_date,date_of_birth,grade,cost_center,time_slot,"
    "flexible_reference_time_slot,employee_status,salary_hold"
)


def _fetch_compliance_profile(employee_id: str) -> dict:
    resp = (
        supabase.table("hr_employee_profile")
        .select(COMPLIANCE_COLUMNS)
        .eq("employee_id", employee_id)
        .maybe_single()
        .execute()
    )
    return maybe_single_data(resp) or {}


def _fetch_all_compliance_profiles() -> dict[str, dict]:
    rows = fetch_all_paged("hr_employee_profile", COMPLIANCE_COLUMNS, ("employee_id",))
    return {r["employee_id"]: r for r in rows}


def drop_left_before_cycle(employees: list[dict], profiles_by_employee: dict, year: int, month: int) -> list[dict]:
    """The payroll register for a cycle leaves out anyone whose recorded exit date is before the cycle starts.
    Leavers whose hr_employees row was never deactivated (Souti Samantha, Vipasha Modi, Fakruddin Khan, Dec 2026)
    otherwise sat on every later month's register at 0 pay. Someone who leaves during the cycle stays on it."""
    start, _ = pay_period_bounds(year, month)
    kept = []
    for e in employees:
        exit_raw = (profiles_by_employee.get(e["id"]) or {}).get("exit_date")
        if exit_raw:
            try:
                if date.fromisoformat(str(exit_raw)[:10]) < start:
                    continue
            except ValueError:
                pass
        kept.append(e)
    return kept


def _fetch_holidays() -> list[dict]:
    """Small, mostly-static table — one unfiltered fetch per request is fine.
    Returns every location's rows; compute_monthly_summary resolves which
    ones apply to a given employee (see payroll.py's _holidays_for_employee)."""
    resp = supabase.table("hr_holidays").select("holiday_date,description,day_type,location,close_time").execute()
    return resp.data


SALARY_STRUCTURE_PERIOD_FIELDS = (
    "earn_arrear", "earn_bonus", "earn_leave_encash", "earn_performance_linked_pay",
    "ded_vpf", "ded_loan", "ded_loan_int", "ded_other_ded", "ded_salary_advance", "ded_pf_arrear",
)


def _fetch_all_arrears_by_employee(year: int, month: int) -> dict[str, dict]:
    """Salary Sheet/Lumpsum Report's one-off manual line items — Arrear,
    Bonus, Leave Encash, Performance Linked Pay, VPF, Loan, Loan Interest,
    Other Deduction, Salary Advance, PF Arrear — from any hr_salary_structure
    revision effective within this pay period (the same figures
    /api/reports/arrears reports on for Arrear specifically), summed per
    employee in the rare case of more than one revision in a single period."""
    start, end = pay_period_bounds(year, month)
    resp = (
        supabase.table("hr_salary_structure")
        .select("employee_id," + ",".join(SALARY_STRUCTURE_PERIOD_FIELDS))
        .gte("effective_date", start.isoformat())
        .lte("effective_date", end.isoformat())
        .execute()
    )
    by_employee: dict[str, dict] = {}
    for r in resp.data:
        agg = by_employee.setdefault(r["employee_id"], {f: 0.0 for f in SALARY_STRUCTURE_PERIOD_FIELDS})
        for f in SALARY_STRUCTURE_PERIOD_FIELDS:
            agg[f] += float(r[f] or 0)

    return by_employee


def _fetch_all_tax_declarations(financial_year: str) -> dict[str, dict]:
    rows = fetch_all_paged("hr_tax_declarations", "*", ("id",), lambda q: q.eq("financial_year", financial_year))
    return {r["employee_id"]: r for r in rows}


def _tds_override_state(year: int, month: int, employee_id: str | None = None) -> dict[str, dict]:
    """Manual TDS set by Accounts for this pay period. Kept as 'tds_override' entries in the workflow log (an append-only
    table both databases already have): the latest entry per employee wins, and a 'cleared' entry returns to the
    projection. Never blocks payroll: if the read fails, the projected TDS is used exactly as before."""
    try:
        rows = fetch_all_paged(
            "hr_workflow_events", "id,employee_id,action,basis,note", ("id",),
            lambda q: (q.eq("workflow", "tds_override").eq("employee_id", employee_id) if employee_id else q.eq("workflow", "tds_override")),
        )
    except Exception:
        logger.warning("TDS overrides unavailable; using projected TDS", exc_info=True)
        return {}
    state: dict[str, dict] = {}
    for r in sorted(rows, key=lambda r: r["id"]):
        b = r.get("basis") or {}
        if b.get("year") != year or b.get("month") != month or not r.get("employee_id"):
            continue
        if r["action"] == "set":
            state[r["employee_id"]] = {"amount": float(b.get("amount") or 0), "note": r.get("note") or ""}
        elif r["action"] == "cleared":
            state.pop(r["employee_id"], None)
    return state


def _fetch_tds_overrides(year: int, month: int, employee_id: str | None = None) -> dict[str, float]:
    return {eid: v["amount"] for eid, v in _tds_override_state(year, month, employee_id).items()}


def _monthly_tds(employee: dict, year: int, month: int, declaration: dict | None = None) -> float:
    """TDS to deduct on this specific payslip — projects the employee's
    annual tax under their declared regime and divides by the FY months
    remaining from this one. See tds.py for the projection methodology and
    its documented simplifications."""
    financial_year = fy_label_for_month(year, month)
    if declaration is None:
        manual = _fetch_tds_overrides(year, month, employee["id"]).get(employee["id"])
        if manual is not None:
            return round(manual, 2)
        resp = (
            supabase.table("hr_tax_declarations")
            .select("*")
            .eq("employee_id", employee["id"])
            .eq("financial_year", financial_year)
            .maybe_single()
            .execute()
        )
        declaration = maybe_single_data(resp) or DEFAULT_DECLARATION
    if declaration.get("_tds_override") is not None:
        return round(float(declaration["_tds_override"]), 2)  # set by Accounts for this period
    return project_annual_tax(employee, financial_year, declaration, year, month)["monthly_tds"]


def _summary_for_employee(
    employee: dict, profiles_by_employee: dict[str, dict], holidays: dict[date, dict],
    year: int, month: int, calendar_month: bool,
    punches_by_employee: dict, overrides_by_employee: dict, leaves_by_employee: dict,
    wfh_by_employee: dict, declarations_by_employee: dict,
) -> dict:
    employee = {**employee, **profiles_by_employee.get(employee["id"], {})}
    punches = punches_by_employee.get(employee["employee_code"], [])
    overrides = overrides_by_employee.get(employee["id"], {})
    leaves = leaves_by_employee.get(employee["id"], {})
    wfh_days = wfh_by_employee.get(employee["id"], {})
    # Bulk path: a missing entry means "no declaration saved", not "go
    # fetch it individually" — must never fall through to _monthly_tds's
    # per-employee DB query, or this reintroduces an N+1 for every
    # employee who hasn't filled in a declaration yet.
    declaration = declarations_by_employee.get(employee["id"]) or DEFAULT_DECLARATION
    monthly_tds = _monthly_tds(employee, year, month, declaration)
    summary = compute_monthly_summary(
        employee, year, month, punches, overrides, leaves, holidays, monthly_tds,
        calendar_month=calendar_month, wfh_days=wfh_days,
    )
    start, end = pay_period_bounds(year, month, calendar_month)
    summary["punch_days"] = sum(  # for the "punches but no salary" check; `punches` also holds lookback days
        1 for d, day in group_punches_by_day(punches).items()
        if start <= d <= end and any(p.astimezone(IST).time() >= MIDNIGHT_TAIL_CUTOFF for p in day)
    )
    return summary


def _failed_summary(employee: dict, year: int, month: int, exc: Exception) -> dict:
    """Placeholder row for an employee whose payroll could not be computed:
    same numeric shape as a real summary (so reports/range sums don't crash)
    but all zeros and flagged `calc_error` — HR must fix and recompute, never
    pay from this row."""
    row = {f: 0 for f in RANGE_SUM_FIELDS}
    row.update({
        "employee_id": employee.get("id"),
        "employee_code": employee.get("employee_code", ""),
        "name": f"{employee.get('first_name', '')} {employee.get('last_name') or ''}".strip(),
        "location": employee.get("location", ""),
        "designation": employee.get("designation", ""),
        "department": employee.get("department", ""),
        "employee_category": employee.get("employee_category", ""),
        "year": year, "month": month,
        "calc_error": f"{type(exc).__name__}: {exc}"[:300],
        "daily": [],
    })
    return row


def _all_summaries_for_month(
    employees: list[dict], profiles_by_employee: dict[str, dict], holidays: dict[date, dict],
    year: int, month: int, keep_daily: bool = False, calendar_month: bool = False,
) -> list[dict]:
    """Shared by payroll_for_month and payroll_for_range — one bulk fetch of
    punches/overrides/leaves/tax-declarations for the month, then
    compute_monthly_summary per employee (employees/profiles/holidays are
    passed in so callers spanning multiple months don't refetch the
    roster/compliance data every time). `keep_daily` keeps each summary's
    per-day breakdown instead of dropping it — the bulk payroll views don't
    need it (223 employees x ~30 days adds up), but the Attendance Sheet
    report is exactly that daily breakdown, all employees at once.

    The 4 bulk fetches below are independent reads (different tables, no
    data dependency on each other) — running them concurrently instead of
    one after another cuts this function's network-wait time roughly 4x,
    since each one is pure I/O wait on the same shared httpx client."""
    with ContextThreadPoolExecutor(max_workers=5) as pool:
        punches_future = pool.submit(_fetch_all_punches_by_employee, year, month, calendar_month)
        overrides_future = pool.submit(_fetch_all_overrides_by_employee, year, month, calendar_month)
        leaves_future = pool.submit(fetch_all_approved_leaves_by_employee, year, month, calendar_month)
        wfh_future = pool.submit(fetch_all_confirmed_wfh_by_employee, year, month, calendar_month)
        declarations_future = pool.submit(_fetch_all_tax_declarations, fy_label_for_month(year, month))
        tds_overrides_future = pool.submit(_fetch_tds_overrides, year, month)
        # Approved arrears paid this period. Pay-period only: the calendar-month
        # (ESIC) view must not see them. Money: failure propagates, never skipped.
        arrears_future = None if calendar_month else pool.submit(fetch_approved_arrears, year, month)
        punches_by_employee = punches_future.result()
        overrides_by_employee = overrides_future.result()
        leaves_by_employee = leaves_future.result()
        wfh_by_employee = wfh_future.result()
        declarations_by_employee = declarations_future.result()
        for eid, amount in tds_overrides_future.result().items():  # Accounts' manual TDS wins over the projection
            declarations_by_employee[eid] = {**(declarations_by_employee.get(eid) or DEFAULT_DECLARATION), "_tds_override": amount}
        approved_arrears = arrears_future.result() if arrears_future else {}
    summaries = []
    for employee in employees:
        try:
            summary = _summary_for_employee(
                employee, profiles_by_employee, holidays, year, month, calendar_month,
                punches_by_employee, overrides_by_employee, leaves_by_employee,
                wfh_by_employee, declarations_by_employee,
            )
        except Exception as exc:
            # One employee's bad data must never take down everyone's payroll.
            # Surface a clearly-flagged zero row instead of a 500 for all.
            logger.exception("payroll calc failed for %s (%s-%02d)", employee.get("employee_code"), year, month)
            summary = _failed_summary(employee, year, month, exc)
        if not calendar_month:
            apply_arrears(summary, approved_arrears.get(employee["id"], []), year, month)
        if not keep_daily:
            summary.pop("daily", None)
        summaries.append(summary)
    return summaries


@router.get("/payroll")
def payroll_for_month(
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    only_active: bool = Query(default=False),  # Salary Sheet: leave out anyone marked Inactive/Exited (they stay in the master sheet)
    user: dict = Depends(require_permission("payroll.view")),
):
    with ContextThreadPoolExecutor(max_workers=3) as pool:
        employees_future = pool.submit(
            lambda: supabase.table("hr_employees").select("*").eq("is_active", True).execute().data
        )
        profiles_future = pool.submit(_fetch_all_compliance_profiles)
        holidays_future = pool.submit(_fetch_holidays)
        employees = employees_future.result()
        profiles_by_employee = profiles_future.result()
        holidays = holidays_future.result()

    employees = drop_dummy_accounts(drop_left_before_cycle(employees, profiles_by_employee, year, month), (year, month))
    if only_active:
        gone = {"inactive", "exited", "resigned", "terminated", "absconded", "left"}
        employees = [e for e in employees if str((profiles_by_employee.get(e["id"]) or {}).get("employee_status") or "").strip().lower() not in gone]
    merged_employees = [{**employee, **profiles_by_employee.get(employee["id"], {})} for employee in employees]
    # summaries/ledgers/arrears are independent of each other — only the
    # zip() below needs all three, so compute them concurrently too.
    with ContextThreadPoolExecutor(max_workers=3) as pool:
        summaries_future = pool.submit(_all_summaries_for_month, employees, profiles_by_employee, holidays, year, month)
        ledgers_future = pool.submit(pl_ledger_for_period_bulk, merged_employees, year, month)
        arrears_future = pool.submit(_fetch_all_arrears_by_employee, year, month)
        summaries = summaries_future.result()
        try:
            ledgers_by_employee = ledgers_future.result()
        except Exception:
            # Informational only (not part of pay) — never block payroll on it.
            logger.exception("pl ledger bulk read failed; payroll continues without it")
            ledgers_by_employee = {}
        arrears_by_employee = arrears_future.result()  # money: must fail loudly, never skip
    for employee, summary in zip(employees, summaries):
        summary["pl_ledger"] = ledgers_by_employee.get(employee["id"])
        period_items = arrears_by_employee.get(employee["id"], {})
        # approved hr_arrears already folded in by apply_arrears; add the
        # legacy salary-structure revision arrear on top.
        summary["arrear"] = round(summary.get("arrear", 0) + period_items.get("earn_arrear", 0), 2)
        # The structure's own share, the only part the Lumpsum report may edit: saving `arrear` back into the
        # structure would count the approved hr_arrears a second time.
        summary["structure_arrear"] = round(period_items.get("earn_arrear", 0), 2)
        summary["salary_hold"] = bool((profiles_by_employee.get(employee["id"]) or {}).get("salary_hold"))
        for field in SALARY_STRUCTURE_PERIOD_FIELDS:
            if field != "earn_arrear":
                summary[field] = round(period_items.get(field, 0), 2)
        summary["pay_checks"] = pay_check_flags(summary)
    return summaries


@router.get("/esic-report")
def esic_report(
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    user: dict = Depends(require_permission("payroll.view")),
):
    """ESIC Sheet/Challan rows for the CALENDAR month (1st-last), not the
    23rd-22nd payroll cycle — ESIC is a calendar-month statutory return.
    Returns only ESIC-applicable employees who accrued wages in the month
    (esic_wages > 0). ESIC contributions come already rounded up to whole
    rupees from statutory.compute_esic; the report layer adds no rounding."""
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
        drop_dummy_accounts(employees, (year, month)), profiles_by_employee, holidays, year, month, calendar_month=True
    )
    return [s for s in summaries if (s.get("esic_wages") or 0) > 0]


def _pay_period_label_for(d: date) -> tuple[int, int]:
    """The (year, month) pay-period label whose 23rd-of-prior-month → 22nd
    window contains date `d`. Mirrors leave.py's _current_pay_period."""
    if d.day <= 22:
        return d.year, d.month
    month, year = d.month + 1, d.year
    if month > 12:
        month, year = 1, year + 1
    return year, month


def _late_arrivals(target: date) -> list[dict]:
    """Everyone on the corporate roster whose first punch on `target` was
    late by the payslip's own rules — the single source for both the daily
    digest email and the dashboard's Late Today panel, so they can never
    disagree. See late_digest's docstring for the rules applied."""
    target_iso = target.isoformat()
    year, month = _pay_period_label_for(target)

    with ContextThreadPoolExecutor(max_workers=3) as pool:
        employees_future = pool.submit(
            lambda: supabase.table("hr_employees").select("*").eq("is_active", True).execute().data
        )
        profiles_future = pool.submit(_fetch_all_compliance_profiles)
        holidays_future = pool.submit(_fetch_holidays)
        employees = employees_future.result()
        profiles_by_employee = profiles_future.result()
        holidays = holidays_future.result()

    corporate = [e for e in employees if e.get("employee_category") == "corporate"]
    summaries = _all_summaries_for_month(
        corporate, profiles_by_employee, holidays, year, month, keep_daily=True,
    )

    late = []
    for summary in summaries:
        # Flexible-time-slot employees are judged on completed hours, not
        # arrival time (see FLEXIBLE_TIME_SLOT) — compute_daily_attendance
        # still sets `late` for them whenever hours_worked falls short of
        # standard, which has nothing to do with what time they clocked in.
        # Without this guard the digest read that flag literally, emailing
        # HR/their manager an "arrived late" alert stamped with their actual
        # (often perfectly on-time) first-in time — reported live 2026-09-25
        # for a Flexible employee whose first punch was 9:30 AM.
        if summary.get("time_slot") == FLEXIBLE_TIME_SLOT:
            continue
        row = next((r for r in summary["daily"] if r["date"] == target_iso), None)
        if row and row["status"] == "present" and row.get("late"):
            first_in = row.get("first_in")
            in_time = (
                datetime.fromisoformat(first_in).astimezone(IST).strftime("%I:%M %p").lstrip("0")
                if first_in else "—"
            )
            late.append({
                "employee_id": summary["employee_id"],
                "employee_code": summary["employee_code"],
                "name": summary["name"],
                "location": summary["location"],
                "department": summary.get("department"),
                "time": in_time,
                "sort_key": first_in or "",
                # Pay-period-to-date standing, for the dashboard panel; the
                # digest email ignores these.
                "late_mark_count": summary.get("late_mark_count"),
                "late_card": summary.get("late_card"),
            })
    late.sort(key=lambda x: x["sort_key"])
    for e in late:
        e.pop("sort_key", None)

    return late


@router.get("/attendance/late-today")
def late_today(for_date: date | None = Query(default=None), user: dict = Depends(require_permission("attendance.view"))):
    """Read-only list for the dashboard's Late Today panel. Sends nothing.
    Punch data is only as fresh as the last biometric sync."""
    target = for_date or datetime.now(IST).date()
    late = _late_arrivals(target)
    last_sync = (
        supabase.table("hr_sync_log").select("run_at").order("run_at", desc=True).limit(1).execute().data
    )
    return {
        "date": target.isoformat(), "count": len(late), "late": late,
        "last_sync_at": last_sync[0]["run_at"] if last_sync else None,
    }


@router.get("/me/team-late")
def team_late(for_date: date | None = Query(default=None), user: dict = Depends(get_current_user)):
    """Who in MY team (reporting manager / leave approver, same definition as
    my_report_ids) arrived after their cutoff on a day. Only that manager's own
    reportees, never the company-wide list, and the same attendance engine as
    the payslip and HR's late digest, so the three can never disagree."""
    target = for_date or datetime.now(IST).date()
    report_ids = set(my_report_ids(user))
    late = [
        {k: v for k, v in e.items() if k != "employee_id"}
        for e in (_late_arrivals(target) if report_ids else [])
        if e["employee_id"] in report_ids
    ]
    return {"date": target.isoformat(), "count": len(late), "late": late}


@router.post("/attendance/late-digest")
def late_digest(
    for_date: date | None = Query(default=None),
    dry_run: bool = Query(default=False),
    user: dict = Depends(require_accounts),
):
    """Daily late-marking digest: one email to HR listing every corporate
    employee whose first punch on `for_date` (default: today, IST) was after
    their applicable on-time cutoff (10:00 AM under Policy v3, banded from
    there — or the pre-v3 10:11 AM grace for a date before v3 took effect;
    either way, extended by the stay-back grace to 11 AM / noon when it
    applies). Separately, each late employee's actual reporting manager gets
    their OWN email listing ONLY their reportees' late entries that day —
    never the full company-wide list HR gets (see _reporting_manager_emails).

    'Late' here is exactly the payslip's own late flag: it runs the same
    attendance engine (overrides, approved leave, holidays, weekly-off and
    stay-back grace all honoured), then reads out that one day's row — so the
    digest and the month-end payslip can never disagree. Only corporate-roster
    staff are included, since the late policy only governs them.

    Triggered once a day by the cron in /etc/cron.d/jade-hr-sync, after the
    morning punch sync has landed the day's clock-ins. Note the punch data is
    only as fresh as that last sync (arrivals after it show up the next run).
    `dry_run` returns the list WITHOUT sending, for safe verification; the
    real run sends nothing on a day with no late arrivals (no empty emails).
    Gated on require_console so the sync account (already console-capable for
    /api/biometric/ingest) can call it — no new credential needed.
    """
    target = for_date or datetime.now(IST).date()
    target_iso = target.isoformat()
    late = [e for e in _late_arrivals(target) if e.get("employee_id") not in absconded_ids()]

    public_late = [{k: v for k, v in e.items() if k != "employee_id"} for e in late]
    emailed, email_error = False, None
    hod_digests: list[dict] = []
    if not dry_run:
        emailed, email_error = email_service.notify_late_digest(target_iso, public_late, LATE_DIGEST_HR_EMAIL)
        # Each reporting manager gets their OWN reportees' late list only —
        # never the full company-wide one HR gets above. Grouped by manager
        # email (not department/HOD flag — see _reporting_manager_emails).
        manager_emails_by_employee = _reporting_manager_emails({e["employee_id"] for e in late})
        late_by_manager_email: dict[str, list[dict]] = {}
        for e in late:
            for manager_email in manager_emails_by_employee.get(e["employee_id"], []):
                late_by_manager_email.setdefault(manager_email, []).append(
                    {k: v for k, v in e.items() if k != "employee_id"}
                )
        for manager_email, mgr_late in late_by_manager_email.items():
            # HR receives the full digest above; do not also send Nimit the
            # former HR copy through his reporting-manager assignment.
            if manager_email.casefold() == LATE_DIGEST_OLD_HR_EMAIL:
                continue
            ok, err = email_service.notify_late_digest(target_iso, mgr_late, manager_email, include_report_link=False)
            hod_digests.append({"recipient": manager_email, "count": len(mgr_late), "emailed": ok, "email_error": err})
    return {
        "date": target_iso, "count": len(late), "late": public_late,
        "emailed": emailed, "email_error": email_error, "hod_digests": hod_digests,
    }


# More than this many CONSECUTIVE unapproved absent days puts salary on hold
# (HR instruction, 10 Sept 2026). Consecutive, not cumulative — it mirrors
# the offer letter's own continuous-absence clause, so scattered odd days
# off through the month never trip it.
SALARY_HOLD_ABSENCE_DAYS = 5

# A genuine absence has punches running right up to the day it starts. A
# never-enrolled account, a non-punching staff member, or a long-dormant
# record has none — and since the scan can only see the current pay period,
# those all look like a full-period absence starting on day one of it.
# Requiring a punch within this many days BEFORE the run starts is what
# separates "was coming in, then stopped" from "has no biometric data".
# Without it the very first dry run flagged 78 of ~223 active employees;
# with it, only the ~16 who actually stopped showing up.
SALARY_HOLD_EVIDENCE_DAYS = 14


# Non-working days don't count AS absence, but they don't interrupt it
# either — someone absent Mon-Fri, off Saturday, then absent again Sun-Mon
# has been gone 8 days, and letting the weekly-off reset the counter would
# hide exactly the long absences this scan exists to catch.
_ABSENCE_RUN_PASSTHROUGH = ("weekoff", "holiday")


def _longest_trailing_absence_run(daily: list[dict], today_iso: str) -> tuple[int, str, str] | None:
    """The run of unapproved absent days still in progress as of today —
    counting only 'absent' days, but reading THROUGH weekly-offs and closed
    holidays (see above). Returns (absent_days, start_iso, end_iso), or None
    if the most recent working day wasn't an absence.

    payroll.py resolves approved leave to 'leave' and WFH to 'wfh', so an
    'absent' row is by construction an UNAPPROVED absence. Because the walk
    starts at the most recent day and stops dead on the first present/leave/
    wfh day, anything it returns is necessarily still ongoing — a run they
    already came back from can never reach the end of the list."""
    past = [r for r in daily if r["date"] <= today_iso and r["status"] != "future"]
    absent_dates: list[str] = []
    for row in reversed(past):
        if row["status"] in _ABSENCE_RUN_PASSTHROUGH:
            continue
        if row["status"] != "absent":
            break
        absent_dates.append(row["date"])
    if not absent_dates:
        return None
    absent_dates.reverse()
    return len(absent_dates), absent_dates[0], absent_dates[-1]


@router.post("/attendance/absence-hold-scan")
def absence_hold_scan(
    dry_run: bool = Query(default=False),
    user: dict = Depends(require_permission("salary.edit")),
):
    """Flags anyone currently on a run of MORE than SALARY_HOLD_ABSENCE_DAYS
    consecutive unapproved absent days, sets salary_hold on their profile,
    and alerts Rushikesh (Accounts) + HR in one email.

    Only counts a run that is still ongoing (ends today or yesterday) — an
    absence someone has already returned from is water under the bridge as
    far as holding the current salary goes. Idempotent: an employee already
    on hold is skipped, so re-running (or a cron retry) never re-alerts or
    overwrites the original hold reason. The hold is never lifted here —
    only HR/Accounts clears it (see set_salary_hold), so returning to work
    doesn't silently release it.

    Gated on require_console so the existing sync account can drive it from
    cron, same as the late digest above.
    """
    today = datetime.now(IST).date()
    today_iso = today.isoformat()
    year, month = _pay_period_label_for(today)

    with ContextThreadPoolExecutor(max_workers=3) as pool:
        employees_future = pool.submit(
            lambda: supabase.table("hr_employees").select("*").eq("is_active", True).execute().data
        )
        profiles_future = pool.submit(_fetch_all_compliance_profiles)
        holidays_future = pool.submit(_fetch_holidays)
        employees = [e for e in employees_future.result() if e["id"] not in absconded_ids()]
        profiles_by_employee = profiles_future.result()
        holidays = holidays_future.result()

    summaries = _all_summaries_for_month(
        employees, profiles_by_employee, holidays, year, month, keep_daily=True,
    )

    # Last punch per employee, looking back far enough to tell a real
    # stopped-coming-in absence from someone who simply has no biometric
    # data at all (see SALARY_HOLD_EVIDENCE_DAYS).
    period_start, _ = pay_period_bounds(year, month)
    lookback_start = period_start.date() if hasattr(period_start, "date") else period_start
    punches_by_code = _fetch_all_punches_by_employee_range(
        lookback_start - timedelta(days=SALARY_HOLD_EVIDENCE_DAYS + 7), today,
    )
    last_punch_date = {
        code: max(p.astimezone(IST).date() for p in punches)
        for code, punches in punches_by_code.items() if punches
    }

    hold_state = (
        supabase.table("hr_employee_profile")
        .select("employee_id,salary_hold,employee_status,exit_date")
        .execute()
        .data
    ) or []
    already_held = {p["employee_id"] for p in hold_state if p.get("salary_hold")}
    # Someone who has already left can't be "absent" — holding their salary
    # is noise, and the F&F is its own process. hr_employees.is_active often
    # still reads true for a recent leaver, so the profile is the authority.
    departed = {
        p["employee_id"] for p in hold_state
        if p.get("employee_status") == "Exited"
        or (p.get("exit_date") and p["exit_date"] <= today_iso)
    }

    flagged, skipped_already_held = [], []
    for summary in summaries:
        if summary["employee_id"] in departed:
            continue
        run = _longest_trailing_absence_run(summary.get("daily") or [], today_iso)
        if not run:
            continue
        days, start_iso, end_iso = run
        if days <= SALARY_HOLD_ABSENCE_DAYS:
            continue
        # Were they actually coming in before this run started? No recent
        # punch means no biometric trail to be absent FROM — that's a data/
        # enrolment gap for HR to chase, not grounds to hold a salary.
        last_seen = last_punch_date.get(summary["employee_code"])
        if not last_seen or (date.fromisoformat(start_iso) - last_seen).days > SALARY_HOLD_EVIDENCE_DAYS:
            continue
        entry = {
            "employee_id": summary["employee_id"],
            "employee_code": summary["employee_code"],
            "name": summary["name"],
            "days": days,
            "start": start_iso,
            "end": end_iso,
        }
        if summary["employee_id"] in already_held:
            skipped_already_held.append(entry)
            continue
        flagged.append(entry)

    emailed, email_error = False, None
    if flagged and not dry_run:
        now_iso = datetime.now(timezone.utc).isoformat()
        for f in flagged:
            supabase.table("hr_employee_profile").upsert(
                {
                    "employee_id": f["employee_id"],
                    "salary_hold": True,
                    "salary_hold_reason": (
                        f"{f['days']} consecutive unapproved absent days ({f['start']} to {f['end']}) — "
                        f"auto-flagged by the absence scan"
                    ),
                    "salary_hold_since": today_iso,
                    "updated_at": now_iso,
                },
                on_conflict="employee_id",
            ).execute()
        emailed, email_error = email_service.notify_salary_hold(
            [{k: v for k, v in f.items() if k != "employee_id"} for f in flagged],
            [email_service.SALARY_HOLD_NOTIFY_EMAIL, email_service.HR_NOTIFY_EMAIL],
        )

    return {
        "date": today_iso,
        "threshold_days": SALARY_HOLD_ABSENCE_DAYS,
        "newly_held": [{k: v for k, v in f.items() if k != "employee_id"} for f in flagged],
        "already_on_hold": [{k: v for k, v in f.items() if k != "employee_id"} for f in skipped_already_held],
        "emailed": emailed,
        "email_error": email_error,
    }


@router.put("/employees/{employee_id}/salary-hold")
def set_salary_hold(
    employee_id: str,
    body: SalaryHoldUpdate,
    user: dict = Depends(require_permission("salary.edit")),
):
    """HR/Accounts setting or (more usually) clearing a salary hold. Kept on
    salary.edit rather than employees.manage — it's a pay decision, so it
    belongs with whoever can already change pay."""
    updates = {
        "employee_id": employee_id,
        "salary_hold": body.salary_hold,
        "salary_hold_reason": body.reason,
        "salary_hold_since": datetime.now(IST).date().isoformat() if body.salary_hold else None,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    supabase.table("hr_employee_profile").upsert(updates, on_conflict="employee_id").execute()
    return {"ok": True, "salary_hold": body.salary_hold}


MAX_RANGE_MONTHS = 12  # each month re-fetches punches/overrides/leaves/declarations
# and recomputes attendance for every employee (~3-4s/month for 200 active
# employees) — keep bounded so a serverless request doesn't approach the
# Vercel function timeout (see vercel.json's maxDuration).


def _months_in_range(from_year: int, from_month: int, to_year: int, to_month: int) -> list[tuple[int, int]]:
    months = []
    y, m = from_year, from_month
    while (y, m) <= (to_year, to_month):
        months.append((y, m))
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return months


# Fields summed across the range in payroll_for_range — everything else
# (name/location/designation/etc.) is taken from whichever month's summary
# happens to be seen first, since those don't vary month to month in practice.
RANGE_SUM_FIELDS = (
    "basic", "hra", "conveyance", "other_allowance", "monthly_bonus", "retention", "incentive",
    "ot_amount", "lop_amount", "ded_pf", "ded_esic", "ded_pt", "ded_lwf", "ded_tds", "ded_standing_loan",
    "pf_wages", "pf_employer_eps", "pf_employer_epf", "pf_edli_charges", "pf_admin_charges",
    "esic_wages", "esic_employer", "lwf_employer",
    "present_days", "paid_days", "without_pay_days", "total_hours_worked", "total_ot_hours",
    "gross_salary", "total_payable",
)
RANGE_CARRY_FIELDS = ("employee_code", "name", "location", "designation", "department", "employee_category")


@router.get("/payroll/range")
def payroll_for_range(
    from_year: int = Query(...),
    from_month: int = Query(..., ge=1, le=12),
    to_year: int = Query(...),
    to_month: int = Query(..., ge=1, le=12),
    user: dict = Depends(require_permission("payroll.view")),
):
    """Sums each employee's payslip figures across a From-To range of pay
    periods — for the Yearly/Cumulative Salary Details and CTC-As-Per-Payslip
    reports. Recomputes compute_monthly_summary for every month in the range
    (attendance/OT/statutory deductions are only ever computed per pay
    period), so it's capped at MAX_RANGE_MONTHS to keep this from becoming an
    unbounded, slow request."""
    if (to_year, to_month) < (from_year, from_month):
        raise HTTPException(status_code=400, detail="'To' period must be on or after 'From' period")
    months = _months_in_range(from_year, from_month, to_year, to_month)
    if len(months) > MAX_RANGE_MONTHS:
        raise HTTPException(status_code=400, detail=f"Range too large — max {MAX_RANGE_MONTHS} months")

    with ContextThreadPoolExecutor(max_workers=3) as pool:
        employees_future = pool.submit(
            lambda: supabase.table("hr_employees").select("*").eq("is_active", True).execute().data
        )
        profiles_future = pool.submit(_fetch_all_compliance_profiles)
        holidays_future = pool.submit(_fetch_holidays)
        employees = employees_future.result()
        profiles_by_employee = profiles_future.result()
        holidays = holidays_future.result()

    # Each month is a fully independent computation (same employees/profiles/
    # holidays, different attendance data) — was previously one month at a
    # time, so a 12-month report paid ~12x a single month's latency in pure
    # sequential wait. max_workers is capped below MAX_RANGE_MONTHS because
    # _all_summaries_for_month already opens its own 4-way pool per month;
    # running all 12 at once would mean up to 48 concurrent Supabase requests.
    with ContextThreadPoolExecutor(max_workers=4) as pool:
        month_summaries = list(
            pool.map(
                lambda ym: _all_summaries_for_month(
                    drop_dummy_accounts(employees, ym), profiles_by_employee, holidays, ym[0], ym[1]
                ),
                months,
            )
        )

    aggregated: dict[str, dict] = {}
    for summaries in month_summaries:
        for summary in summaries:
            agg = aggregated.get(summary["employee_id"])
            if agg is None:
                agg = {f: summary[f] for f in RANGE_CARRY_FIELDS}
                agg["employee_id"] = summary["employee_id"]
                agg["months_included"] = 0
                agg["arrear_paid"] = agg["arrear_paid_tds"] = 0
                for f in RANGE_SUM_FIELDS:
                    agg[f] = 0
                aggregated[summary["employee_id"]] = agg
            agg["months_included"] += 1
            if summary.get("calc_error"):
                agg["calc_error"] = summary["calc_error"]  # totals are incomplete for this employee
            for f in RANGE_SUM_FIELDS:
                agg[f] = round(agg[f] + summary[f], 2)
            # Only arrears that are part of that month's total_payable, so gross - deductions still equals net.
            if summary.get("arrear_in_net") and not summary.get("calc_error"):
                agg["arrear_paid"] = round(agg["arrear_paid"] + summary.get("arrear", 0), 2)
                agg["arrear_paid_tds"] = round(agg["arrear_paid_tds"] + summary.get("arrear_tds", 0), 2)

    return list(aggregated.values())


@router.get("/payroll/{employee_id}")
def payroll_for_employee(
    employee_id: str,
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    user: dict = Depends(get_current_user),
):
    if user["id"] != employee_id:
        if user["role"] not in CONSOLE_ROLES or not user_can(user, "payroll.view"):
            raise HTTPException(status_code=403, detail="Not authorized")
    employee = _get_active_employee(employee_id)
    with ContextThreadPoolExecutor(max_workers=7) as pool:
        punches_future = pool.submit(_fetch_punch_times, employee["employee_code"], year, month)
        overrides_future = pool.submit(_fetch_overrides, employee_id, year, month)
        leaves_future = pool.submit(fetch_approved_leaves, employee_id, year, month)
        wfh_future = pool.submit(fetch_confirmed_wfh, employee_id, year, month)
        holidays_future = pool.submit(_fetch_holidays)
        pl_ledger_future = pool.submit(pl_ledger_for_period, employee, year, month)
        monthly_tds_future = pool.submit(_monthly_tds, employee, year, month)
        punches = punches_future.result()
        overrides = overrides_future.result()
        leaves = leaves_future.result()
        wfh_days = wfh_future.result()
        holidays = holidays_future.result()
        pl_ledger = pl_ledger_future.result()
        monthly_tds = monthly_tds_future.result()
    summary = compute_monthly_summary(
        employee, year, month, punches, overrides, leaves, holidays, monthly_tds, wfh_days=wfh_days,
    )
    apply_arrears(summary, fetch_approved_arrears(year, month, employee["id"]).get(employee["id"], []), year, month)
    summary["pl_ledger"] = pl_ledger
    return summary


MAX_ATTENDANCE_RANGE_DAYS = 366


def _attendance_for_range(employee: dict, from_date: date, to_date: date) -> list[dict]:
    if to_date < from_date:
        raise HTTPException(status_code=400, detail="'to' must be on or after 'from'")
    if (to_date - from_date).days + 1 > MAX_ATTENDANCE_RANGE_DAYS:
        raise HTTPException(status_code=400, detail=f"Range cannot exceed {MAX_ATTENDANCE_RANGE_DAYS} days")
    with ContextThreadPoolExecutor(max_workers=5) as pool:
        punches_future = pool.submit(_fetch_punch_times_range, employee["employee_code"], from_date, to_date)
        overrides_future = pool.submit(_fetch_overrides_range, employee["id"], from_date, to_date)
        leaves_future = pool.submit(fetch_approved_leaves, employee["id"], from_date.year, from_date.month, (from_date, to_date))
        wfh_future = pool.submit(fetch_confirmed_wfh, employee["id"], from_date.year, from_date.month, (from_date, to_date))
        holidays_future = pool.submit(_fetch_holidays)
        punches = punches_future.result()
        overrides = overrides_future.result()
        leaves = leaves_future.result()
        wfh_days = wfh_future.result()
        holidays = holidays_future.result()
    return compute_attendance_for_range(employee, from_date, to_date, punches, overrides, leaves, holidays, wfh_days=wfh_days)


def _dispute_iso(day: str, t, next_day: bool = False) -> str | None:
    """'10:08:00' on a date -> ISO with the IST offset, which is what every screen's time formatter reads."""
    if not t:
        return None
    t = str(t)
    if "T" in t:
        return t
    from datetime import date as _d, timedelta as _td
    dd = _d.fromisoformat(day[:10]) + (_td(days=1) if next_day else _td(0))
    return f"{dd.isoformat()}T{t[:8]}+05:30"


def _hours_between(a_iso: str | None, b_iso: str | None) -> float:
    if not a_iso or not b_iso:
        return 0.0
    from datetime import datetime as _dt
    h = (_dt.fromisoformat(b_iso) - _dt.fromisoformat(a_iso)).total_seconds() / 3600
    return round(h, 2) if h > 0 else 0.0


def _overlay_late_dispute_days(employee_id: str, daily: list[dict]) -> list[dict]:
    """DISPLAY ONLY. A dispute filed after its pay cycle closed is paid as an arrear and writes no attendance
    override (the closed cycle stays untouched), so the day kept reading "absent" / with the wrong punch and no
    times. For the attendance view, show such an approved day as it was approved: the approved in/out times
    (they replace a missing or wrong punch), the hours they give, and Present / Half day as approved.
    Payroll and the arrear maths never go through here."""
    if not daily:
        return daily
    try:
        from routers.disputes import dispute_goes_to_arrears
        def _fetch(cols):
            return (supabase.table("hr_attendance_disputes").select(cols)
                    .eq("employee_id", employee_id).eq("status", "approved")
                    .gte("date", daily[0]["date"]).lte("date", daily[-1]["date"]).execute().data or [])
        try:
            rows = _fetch("id,date,claimed_in,claimed_out,claimed_out_date,created_at,reason")
        except Exception:  # claimed_out_date column not on this database yet
            rows = _fetch("id,date,claimed_in,claimed_out,created_at,reason")
        rows = [r for r in rows if dispute_goes_to_arrears(r)]
        if not rows:
            return daily
        acts = (supabase.table("hr_dispute_actions").select("dispute_id,status_override,first_in,last_out,created_at")
                .in_("dispute_id", [r["id"] for r in rows]).eq("action", "approve").order("created_at").execute().data or [])
        act_by = {a["dispute_id"]: a for a in acts}
        by_day = {str(r["date"])[:10]: r for r in rows}
        out = []
        for d in daily:
            r = by_day.get(str(d["date"])[:10])
            a = act_by.get(r["id"]) if r else None
            if r:
                day = str(d["date"])[:10]
                so = (a or {}).get("status_override")
                new = dict(d)
                fi = _dispute_iso(day, (a or {}).get("first_in") or r.get("claimed_in"))
                lo_raw = (a or {}).get("last_out") or r.get("claimed_out")
                nxt = bool(r.get("claimed_out_date")) and str(r["claimed_out_date"])[:10] > day
                lo = _dispute_iso(day, lo_raw, nxt)
                if so in ("present", "half_day", "weekoff") and d.get("status") in ("absent", "half_day", "present"):
                    note = ("Approved as a weekly off after the pay cycle closed; no arrear is raised for this, Accounts to check by hand"
                            if so == "weekoff" else "Approved after the pay cycle closed; paid as an arrear")
                    new.update({"status": so, "late_dispute_approved": True, "late_dispute_note": note})
                if so != "weekoff":
                    # The approved times win over a missing or wrong punch.
                    if fi:
                        new["first_in"] = fi
                    if lo:
                        new["last_out"] = lo
                    if fi and lo:
                        new["hours_worked"] = _hours_between(fi, lo)
                        new["late"] = False
                    new["late_dispute_approved"] = True
                d = new
            out.append(d)
        return out
    except Exception:
        logging.exception("late-dispute overlay failed; showing raw attendance")
        return daily


@router.get("/attendance/{employee_id}")
def attendance_for_employee(
    employee_id: str,
    from_date: date = Query(..., alias="from"),
    to_date: date = Query(..., alias="to"),
    user: dict = Depends(get_current_user),
):
    if user["id"] != employee_id:
        if user["role"] not in CONSOLE_ROLES or not user_can(user, "payroll.view"):
            raise HTTPException(status_code=403, detail="Not authorized")
    employee = _get_active_employee(employee_id)
    return {"daily": _overlay_late_dispute_days(employee_id, _attendance_for_range(employee, from_date, to_date))}


@router.get("/me/attendance")
def my_attendance(
    from_date: date = Query(..., alias="from"),
    to_date: date = Query(..., alias="to"),
    user: dict = Depends(get_current_user),
):
    employee = {**user, **_fetch_compliance_profile(user["id"])}
    return {"daily": _overlay_late_dispute_days(user["id"], _attendance_for_range(employee, from_date, to_date))}


@router.get("/me/payroll")
def my_payroll(
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    user: dict = Depends(get_current_user),
):
    employee = {**user, **_fetch_compliance_profile(user["id"])}
    with ContextThreadPoolExecutor(max_workers=7) as pool:
        punches_future = pool.submit(_fetch_punch_times, employee["employee_code"], year, month)
        overrides_future = pool.submit(_fetch_overrides, employee["id"], year, month)
        leaves_future = pool.submit(fetch_approved_leaves, employee["id"], year, month)
        wfh_future = pool.submit(fetch_confirmed_wfh, employee["id"], year, month)
        holidays_future = pool.submit(_fetch_holidays)
        pl_ledger_future = pool.submit(pl_ledger_for_period, employee, year, month)
        monthly_tds_future = pool.submit(_monthly_tds, employee, year, month)
        punches = punches_future.result()
        overrides = overrides_future.result()
        leaves = leaves_future.result()
        wfh_days = wfh_future.result()
        holidays = holidays_future.result()
        pl_ledger = pl_ledger_future.result()
        monthly_tds = monthly_tds_future.result()
    summary = compute_monthly_summary(
        employee, year, month, punches, overrides, leaves, holidays, monthly_tds, wfh_days=wfh_days,
    )
    apply_arrears(summary, fetch_approved_arrears(year, month, employee["id"]).get(employee["id"], []), year, month)
    summary["pl_ledger"] = pl_ledger
    return summary
