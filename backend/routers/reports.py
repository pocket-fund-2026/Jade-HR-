import re
from collections import defaultdict
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from auth import require_permission
from bonus import BONUS_MIN_RATE, compute_bonus
from database import maybe_single_data, supabase
from paging import ContextThreadPoolExecutor, fetch_all_paged
from gratuity import compute_gratuity
from pay_checks import drop_dummy_accounts
from payroll import compute_attendance_for_range, compute_monthly_summary, fy_month_labels, pay_period_bounds
from routers.leave import fetch_all_approved_leaves_by_employee, fetch_approved_leaves, paid_leave_balance_as_of
from routers.payroll import (
    _all_summaries_for_month, _fetch_all_compliance_profiles, _fetch_all_overrides_by_employee,
    _fetch_all_overrides_by_employee_range, _fetch_all_punches_by_employee, _fetch_all_punches_by_employee_range,
    _fetch_holidays, _fetch_overrides, _fetch_punch_times, drop_left_before_cycle,
)
from routers.wfh import fetch_all_confirmed_wfh_by_employee, fetch_confirmed_wfh
from tds import DEFAULT_DECLARATION, project_annual_tax

import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/reports", tags=["reports"])


def _attach_disputes(results: list[dict], start: date, end: date) -> None:
    """Adds `dispute` ({status, issue_type, claimed_in, claimed_out}) to each
    daily row that has an attendance dispute, so the sheet can show and count
    raised / approved / rejected / pending disputes. The latest one wins when
    a day was disputed more than once (an appeal). Best-effort."""
    try:
        rows = fetch_all_paged(
            "hr_attendance_disputes", "id,employee_id,date,status,issue_type,claimed_in,claimed_out,created_at",
            ("employee_id", "date", "created_at", "id"),
            lambda q: q.gte("date", start.isoformat()).lte("date", end.isoformat()),
        )
    except Exception:
        logger.exception("could not read hr_attendance_disputes")
        return
    by_key: dict[tuple, dict] = {}
    for r in sorted(rows, key=lambda r: r.get("created_at") or ""):
        by_key[(r["employee_id"], str(r["date"])[:10])] = {
            "status": r["status"], "issue_type": r.get("issue_type"),
            "claimed_in": r.get("claimed_in"), "claimed_out": r.get("claimed_out"), "created_at": r.get("created_at"),
        }
    for res in results:
        for d in res.get("daily") or []:
            disp = by_key.get((res["employee_id"], d["date"]))
            if disp:
                d["dispute"] = disp
                _show_approved_times(d, disp)


def _show_approved_times(d: dict, disp: dict) -> None:
    """DISPLAY ONLY. An approved dispute filed after its pay cycle closed is paid as an arrear and never writes
    attendance, so the sheet showed the wrong punch or none. Show the approved in/out times and the hours they give.
    Status, late marks and paid-day counts are untouched (the arrear already pays the day)."""
    try:
        if disp.get("status") != "approved":
            return
        from routers.disputes import dispute_goes_to_arrears
        from routers.payroll import _dispute_iso, _hours_between
        if not dispute_goes_to_arrears({"date": d["date"], "created_at": disp.get("created_at")}):
            return
        fi = _dispute_iso(d["date"], disp.get("claimed_in"))
        lo = _dispute_iso(d["date"], disp.get("claimed_out"))
        if fi:
            d["first_in"] = fi
        if lo:
            d["last_out"] = lo
        if fi and lo:
            d["hours_worked"] = _hours_between(fi, lo)
    except Exception:
        logger.exception("could not show approved dispute times")


def _attach_manual_remarks(results: list[dict], start: date, end: date) -> None:
    """Adds `remark_manual` (HR's typed Remarks, hr_attendance_remarks) to the
    matching daily rows. Best-effort: until sql/088 is applied the table is
    missing and the sheet simply has no typed remarks."""
    try:
        rows = fetch_all_paged(
            "hr_attendance_remarks", "employee_id,date,remark", ("employee_id", "date"),
            lambda q: q.gte("date", start.isoformat()).lte("date", end.isoformat()),
        )
    except Exception:
        logger.exception("could not read hr_attendance_remarks")
        return
    by_key = {(r["employee_id"], r["date"]): r["remark"] for r in rows}
    try:
        notes = fetch_all_paged(
            "hr_attendance_employee_notes", "employee_id,date,note", ("employee_id", "date"),
            lambda q: q.gte("date", start.isoformat()).lte("date", end.isoformat()),
        )
    except Exception:
        notes = []  # sql/098 not applied yet
    note_by_key = {(r["employee_id"], r["date"]): r["note"] for r in notes if r.get("note")}
    for res in results:
        for d in res.get("daily") or []:
            n = note_by_key.get((res["employee_id"], d["date"]))
            if n:
                d["employee_note"] = n
    if not by_key:
        return
    for res in results:
        for d in res.get("daily") or []:
            remark = by_key.get((res["employee_id"], d["date"]))
            if remark:
                d["remark_manual"] = remark


class AttendanceRemarkSet(BaseModel):
    date: date
    remark: str = ""


@router.put("/attendance-remark/{employee_id}")
def set_attendance_remark(
    employee_id: str,
    body: AttendanceRemarkSet,
    user: dict = Depends(require_permission("attendance.restricted_reports", "disputes.manage")),
):
    """HR types (or clears) the Remarks for one employee-day on the Attendance
    Sheet. An empty remark removes it."""
    remark = (body.remark or "").strip()[:500]
    if remark:
        # Remarks are the day earned and HR sums them in Excel, so only a
        # number from 0 to 1 is accepted (HR, 21 Nov 2026).
        normalised = remark.replace(",", ".")
        try:
            value = float(normalised)
        except ValueError:
            value = None
        if value is None or not (0 <= value <= 1) or not re.fullmatch(r"\d*\.?\d+", normalised):
            raise HTTPException(status_code=422, detail="Remark must be the day earned as a number from 0 to 1, e.g. 1, 0.75, 0.5, 0.25 or 0")
        remark = normalised
    try:
        if remark:
            supabase.table("hr_attendance_remarks").upsert(
                {"employee_id": employee_id, "date": body.date.isoformat(), "remark": remark,
                 "updated_by": user["id"], "updated_at": datetime.now(timezone.utc).isoformat()},
                on_conflict="employee_id,date",
            ).execute()
        else:
            supabase.table("hr_attendance_remarks").delete().eq("employee_id", employee_id).eq("date", body.date.isoformat()).execute()
    except Exception as exc:
        logger.exception("could not write hr_attendance_remarks")
        raise HTTPException(status_code=503, detail="Remarks storage is not set up yet — sql/088_attendance_remarks.sql must be applied") from exc
    # Read it straight back: a save that did not stick must never look saved.
    try:
        stored = supabase.table("hr_attendance_remarks").select("remark").eq("employee_id", employee_id).eq("date", body.date.isoformat()).limit(1).execute().data
    except Exception as exc:
        logger.exception("could not verify hr_attendance_remarks write")
        raise HTTPException(status_code=503, detail="Could not confirm the remark was saved — please check and try again") from exc
    if bool(remark) != bool(stored) or (remark and stored[0]["remark"] != remark):
        logger.error("hr_attendance_remarks write did not persist for %s %s", employee_id, body.date)
        raise HTTPException(status_code=500, detail="The remark was not saved — please try again or tell IT")
    return {"date": body.date.isoformat(), "remark": remark}


@router.get("/ctc-as-per-salary")
def ctc_as_per_salary(
    as_of: date | None = Query(default=None),
    user: dict = Depends(require_permission("payroll.view")),
):
    """Each active employee's most recent hr_salary_structure row as of a
    given date — the CTC the Salary Structure editor already computed and
    snapshotted, not a recomputation. Contrast with the payslip-driven CTC
    (basic+hra+conveyance+other+bonus+retention+incentive+OT, annualized,
    plus employer PF/ESIC/LWF) that the "CTC As Per Payslip" report derives
    from actual monthly figures via /api/payroll/range."""
    as_of = as_of or date.today()
    with ContextThreadPoolExecutor(max_workers=2) as pool:
        employees_future = pool.submit(
            lambda: supabase.table("hr_employees")
            .select("id,employee_code,first_name,last_name,location").eq("is_active", True).execute().data
        )
        structures_future = pool.submit(
            lambda: supabase.table("hr_salary_structure")
            .select("employee_id,effective_date,ctc_monthly,ctc_yearly,net_salary,total_earnings")
            .lte("effective_date", as_of.isoformat())
            .order("effective_date", desc=True)
            .execute()
            .data
        )
        employees = drop_dummy_accounts(employees_future.result())
        structures = structures_future.result()
    latest_by_employee = {}
    for s in structures:
        latest_by_employee.setdefault(s["employee_id"], s)

    rows = []
    for e in employees:
        latest = latest_by_employee.get(e["id"])
        rows.append({
            "employee_id": e["id"],
            "employee_code": e["employee_code"],
            "name": f"{e['first_name']} {e.get('last_name', '')}".strip(),
            "location": e.get("location", ""),
            "effective_date": latest["effective_date"] if latest else None,
            "ctc_monthly": latest["ctc_monthly"] if latest else 0,
            "ctc_yearly": latest["ctc_yearly"] if latest else 0,
            "net_salary": latest["net_salary"] if latest else 0,
            "total_earnings": latest["total_earnings"] if latest else 0,
            "has_structure": latest is not None,
        })
    return rows


@router.get("/arrears")
def arrear_details(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    user: dict = Depends(require_permission("payroll.view")),
):
    """Every arrear on file, from two sources:
    - hr_salary_structure revisions that carry a non-zero earn_arrear (a
      one-off line item on a specific versioned CTC structure), and
    - hr_arrears (see sql/051) — standalone quick-entry arrears that don't
      require a full salary structure to exist first, added from this
      report's "Add Arrear" button or the Salary Paid Report."""
    structure_query = (
        supabase.table("hr_salary_structure")
        .select("id,employee_id,effective_date,earn_arrear,earn_total_arr,salary_remarks")
        .neq("earn_arrear", 0)
    )
    standalone_query = (
        supabase.table("hr_arrears")
        .select("id,employee_id,effective_date,arrear_amount,remarks")
    )
    if from_date:
        structure_query = structure_query.gte("effective_date", from_date.isoformat())
        standalone_query = standalone_query.gte("effective_date", from_date.isoformat())
    if to_date:
        structure_query = structure_query.lte("effective_date", to_date.isoformat())
        standalone_query = standalone_query.lte("effective_date", to_date.isoformat())
    structure_rows = structure_query.execute().data
    standalone_rows = standalone_query.execute().data
    if not structure_rows and not standalone_rows:
        return []

    employee_ids = {r["employee_id"] for r in structure_rows} | {r["employee_id"] for r in standalone_rows}
    employees = (
        supabase.table("hr_employees")
        .select("id,employee_code,first_name,last_name,location")
        .in_("id", list(employee_ids))
        .eq("is_active", True)  # deactivated employees stay off every screen
        .execute()
        .data
    )
    employee_by_id = {e["id"]: e for e in employees}

    def listed(row: dict) -> dict | None:
        e = employee_by_id.get(row["employee_id"])
        if e and drop_dummy_accounts([e], _pay_period_for_date(date.fromisoformat(row["effective_date"][:10]))):
            return e
        return None

    result = []
    for r in structure_rows:
        e = listed(r)
        if not e:
            continue
        result.append({
            "id": r["id"],
            "source": "salary_structure",
            "employee_id": r["employee_id"],
            "employee_code": e["employee_code"],
            "name": f"{e['first_name']} {e.get('last_name', '')}".strip(),
            "location": e.get("location", ""),
            "effective_date": r["effective_date"],
            "arrear_amount": r["earn_arrear"],
            "total_arrear": r["earn_total_arr"],
            "remarks": r.get("salary_remarks", ""),
        })
    for r in standalone_rows:
        e = listed(r)
        if not e:
            continue
        result.append({
            "id": r["id"],
            "source": "arrear_entry",
            "employee_id": r["employee_id"],
            "employee_code": e["employee_code"],
            "name": f"{e['first_name']} {e.get('last_name', '')}".strip(),
            "location": e.get("location", ""),
            "effective_date": r["effective_date"],
            "arrear_amount": r["arrear_amount"],
            "total_arrear": r["arrear_amount"],
            "remarks": r.get("remarks", ""),
        })
    result.sort(key=lambda r: r["effective_date"], reverse=True)
    return result


@router.get("/full-and-final/employees")
def full_and_final_employees(user: dict = Depends(require_permission("payroll.view"))):
    """Every ACTIVE employee (deactivated people stay off every screen) so a settlement
    can be previewed for anyone, not just those already marked as leaving. Exit-related
    fields are included so the picker can show status at a glance."""
    with ContextThreadPoolExecutor(max_workers=2) as pool:
        employees_future = pool.submit(
            lambda: supabase.table("hr_employees")
            .select("id,employee_code,first_name,last_name,location,is_active").eq("is_active", True).execute().data
        )
        profiles_future = pool.submit(
            lambda: supabase.table("hr_employee_profile")
            .select("employee_id,exit_date,scheduled_exit_date,employee_status").execute().data
        )
        employees = employees_future.result()
        profiles = profiles_future.result()
    profile_by_id = {p["employee_id"]: p for p in profiles}
    rows = []
    for e in employees:
        p = profile_by_id.get(e["id"], {})
        rows.append({
            "employee_id": e["id"],
            "employee_code": e["employee_code"],
            "name": f"{e['first_name']} {e.get('last_name', '')}".strip(),
            "location": e.get("location", ""),
            "is_active": e.get("is_active"),
            "exit_date": p.get("exit_date"),
            "scheduled_exit_date": p.get("scheduled_exit_date"),
            "employee_status": p.get("employee_status"),
        })
    rows.sort(key=lambda r: r["name"])
    return rows


def _pay_period_for_date(d: date) -> tuple[int, int]:
    """Which (year, month) pay-period label a calendar date falls in —
    periods run 23rd(prev month) to 22nd(this month)."""
    if d.day <= 22:
        return d.year, d.month
    month, year = d.month + 1, d.year
    if month > 12:
        month, year = 1, year + 1
    return year, month


@router.get("/full-and-final/{employee_id}")
def full_and_final(employee_id: str, user: dict = Depends(require_permission("payroll.view"))):
    """Exit settlement: the employee's last pay-period payslip (pro-rated
    for whatever attendance/OT/deductions actually happened), unused
    earned-leave encashment, and gratuity (Payment of Gratuity Act, 1972 —
    see gratuity.py). Someone with no Exit Date or Scheduled Exit Date
    recorded gets an 'as of today' estimate (is_estimate=True) instead of a
    400 — mirrors how /api/reports/gratuity already treats active
    employees, and lets this be previewed before anyone has actually
    resigned."""
    with ContextThreadPoolExecutor(max_workers=2) as pool:
        employee_future = pool.submit(
            lambda: supabase.table("hr_employees").select("*").eq("id", employee_id).maybe_single().execute()
        )
        profile_future = pool.submit(
            lambda: supabase.table("hr_employee_profile")
            .select("*").eq("employee_id", employee_id).maybe_single().execute()
        )
        employee = maybe_single_data(employee_future.result())
        profile = maybe_single_data(profile_future.result()) or {}
    if not employee:
        raise HTTPException(status_code=404, detail="Employee not found")
    merged = {**employee, **profile}

    exit_date_str = profile.get("exit_date") or profile.get("scheduled_exit_date")
    is_estimate = exit_date_str is None
    reference_date = date.fromisoformat(exit_date_str) if exit_date_str else date.today()
    period_year, period_month = _pay_period_for_date(reference_date)

    with ContextThreadPoolExecutor(max_workers=5) as pool:
        punches_future = pool.submit(_fetch_punch_times, employee["employee_code"], period_year, period_month)
        overrides_future = pool.submit(_fetch_overrides, employee_id, period_year, period_month)
        leaves_future = pool.submit(fetch_approved_leaves, employee_id, period_year, period_month)
        wfh_future = pool.submit(fetch_confirmed_wfh, employee_id, period_year, period_month)
        holidays_future = pool.submit(_fetch_holidays)
        punches = punches_future.result()
        overrides = overrides_future.result()
        leaves = leaves_future.result()
        wfh_days = wfh_future.result()
        holidays = holidays_future.result()
    last_payslip = compute_monthly_summary(
        merged, period_year, period_month, punches, overrides, leaves, holidays, wfh_days=wfh_days,
    )

    leave_balance = paid_leave_balance_as_of(merged, reference_date)
    leave_encashment = round(leave_balance * last_payslip["per_day_salary"], 2)

    service_start_str = profile.get("gratuity_date") or employee.get("date_of_joining")
    gratuity = (
        compute_gratuity(
            float(employee.get("basic") or 0), date.fromisoformat(service_start_str), reference_date,
            waived_5yr_rule=profile.get("reason_of_leaving") in ("Death", "Disablement"),
        )
        if service_start_str
        else {"eligible": False, "years_of_service": 0, "gratuity_amount": 0.0, "capped": False}
    )

    total_settlement = round(last_payslip["total_payable"] + leave_encashment + gratuity["gratuity_amount"], 2)

    return {
        "employee_id": employee_id,
        "employee_code": employee["employee_code"],
        "name": f"{employee['first_name']} {employee.get('last_name', '')}".strip(),
        "location": employee.get("location", ""),
        "exit_date": exit_date_str,
        "reference_date": reference_date.isoformat(),
        "is_estimate": is_estimate,
        "employee_status": profile.get("employee_status"),
        "reason_of_leaving": profile.get("reason_of_leaving"),
        "period_year": period_year,
        "period_month": period_month,
        "last_payslip_net": last_payslip["total_payable"],
        "per_day_salary": last_payslip["per_day_salary"],
        "leave_balance_days": leave_balance,
        "leave_encashment": leave_encashment,
        "gratuity": gratuity,
        "total_settlement": total_settlement,
    }


@router.get("/tds-projection")
def tds_projection_report(financial_year: str = Query(...), user: dict = Depends(require_permission("payroll.view"))):
    with ContextThreadPoolExecutor(max_workers=2) as pool:
        employees_future = pool.submit(
            lambda: supabase.table("hr_employees").select("*").eq("is_active", True).execute().data
        )
        decl_future = pool.submit(
            lambda: supabase.table("hr_tax_declarations").select("*").eq("financial_year", financial_year).execute()
        )
        employees = drop_dummy_accounts(employees_future.result(), fy_month_labels(financial_year)[-1])
        decl_resp = decl_future.result()
    declarations = {d["employee_id"]: d for d in decl_resp.data}
    today = date.today()
    results = []
    for emp in employees:
        declaration = declarations.get(emp["id"]) or DEFAULT_DECLARATION
        projection = project_annual_tax(emp, financial_year, declaration, today.year, today.month)
        results.append({
            "employee_id": emp["id"], "employee_code": emp["employee_code"],
            "name": f"{emp['first_name']} {emp.get('last_name', '')}".strip(),
            "location": emp.get("location"), "department": emp.get("department"),
            **projection,
        })
    return results


def _month_bonus_contributions(y: int, m: int, employees: list[dict], holidays: dict[date, dict]) -> dict[str, tuple[float, float]]:
    """One FY month's (paid_days, basic_wage) contribution per eligible
    employee — the 3 bulk fetches below are independent (different tables),
    same pattern as _all_summaries_for_month."""
    with ContextThreadPoolExecutor(max_workers=4) as pool:
        punches_future = pool.submit(_fetch_all_punches_by_employee, y, m)
        overrides_future = pool.submit(_fetch_all_overrides_by_employee, y, m)
        leaves_future = pool.submit(fetch_all_approved_leaves_by_employee, y, m)
        wfh_future = pool.submit(fetch_all_confirmed_wfh_by_employee, y, m)
        punches_by_employee = punches_future.result()
        overrides_by_employee = overrides_future.result()
        leaves_by_employee = leaves_future.result()
        wfh_by_employee = wfh_future.result()

    _, period_end = pay_period_bounds(y, m)
    contributions: dict[str, tuple[float, float]] = {}
    for emp in employees:
        doj = emp.get("date_of_joining")
        if doj and period_end < date.fromisoformat(doj):
            continue
        punches = punches_by_employee.get(emp["employee_code"], [])
        overrides = overrides_by_employee.get(emp["id"], {})
        leaves = leaves_by_employee.get(emp["id"], {})
        wfh_days = wfh_by_employee.get(emp["id"], {})
        summary = compute_monthly_summary(emp, y, m, punches, overrides, leaves, holidays, wfh_days=wfh_days)
        contributions[emp["id"]] = (summary["paid_days"], summary["basic"])
    return contributions


@router.get("/bonus")
def bonus_report(
    financial_year: str = Query(...),
    rate: float = Query(BONUS_MIN_RATE),
    user: dict = Depends(require_permission("payroll.view")),
):
    """Payment of Bonus Act, 1965 — one row per active employee for the given
    accounting year (treated as JADE's April-March financial year). 'Days
    worked' sums the same paid_days figure the payslip itself uses (present +
    weekoff + holiday + privilege leave), per Sec 14's broad definition of a
    working day, over only the FY months the employee was actually employed
    (bounded by Date of Joining) — bulk-fetched one month at a time, mirroring
    /api/payroll's own bulk-fetch pattern, rather than one query per employee.

    `monthly_wages` (keyed by calendar month number 1-12, each appearing
    exactly once across an Apr-Mar FY) is each month's actual prorated Basic
    — the per-month columns on the Bonus sheet — and their sum is the
    uncapped calculation base compute_bonus uses (see bonus.py docstring)."""
    month_labels = fy_month_labels(financial_year)
    employees = drop_dummy_accounts(
        supabase.table("hr_employees").select("*").eq("is_active", True).execute().data, month_labels[-1]
    )
    holidays = _fetch_holidays()
    paid_days_by_employee: dict[str, float] = defaultdict(float)
    months_by_employee: dict[str, int] = defaultdict(int)
    monthly_wage_by_employee: dict[str, dict[int, float]] = defaultdict(lambda: {m: 0.0 for (_, m) in month_labels})

    # Each FY month is an independent bulk fetch+compute — was previously one
    # month at a time, so a full-year report paid ~12x a single month's wait.
    # Capped at 4 concurrent months since each month itself opens its own
    # 3-way pool above, mirroring payroll_for_range's identical tradeoff.
    with ContextThreadPoolExecutor(max_workers=4) as pool:
        month_contributions = list(
            pool.map(lambda ym: _month_bonus_contributions(ym[0], ym[1], employees, holidays), month_labels)
        )
    for (y, m), contributions in zip(month_labels, month_contributions):
        for emp_id, (paid_days, basic_wage) in contributions.items():
            paid_days_by_employee[emp_id] += paid_days
            months_by_employee[emp_id] += 1
            monthly_wage_by_employee[emp_id][m] += basic_wage

    results = []
    for emp in employees:
        months = months_by_employee.get(emp["id"], 0)
        if months == 0:
            continue
        wage_by_month = monthly_wage_by_employee[emp["id"]]
        basic_wage_sum = sum(wage_by_month.values())
        bonus = compute_bonus(float(emp.get("basic") or 0), basic_wage_sum, paid_days_by_employee[emp["id"]], rate)
        results.append({
            "employee_id": emp["id"], "employee_code": emp["employee_code"],
            "name": f"{emp['first_name']} {emp.get('last_name', '')}".strip(),
            "location": emp.get("location"), "department": emp.get("department"),
            "months_employed": months, "days_worked": round(paid_days_by_employee[emp["id"]], 1),
            "monthly_wages": {m: round(w, 2) for m, w in wage_by_month.items()},
            "salary_amount": round(basic_wage_sum, 2),
            # Ex-gratia — a discretionary goodwill payment (typically for
            # employees above the eligibility ceiling), with no statutory
            # formula. Always 0 here; not yet an editable/persisted figure.
            "exgratia_amount": 0,
            **bonus,
        })
    return results


@router.get("/attendance")
def attendance_report(
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    # Restricted to a dedicated permission (see sql/036, sql/037) — the whole
    # HR team has it by default, but it's still NOT the general
    # 'attendance.view'/'payroll.view' that gate every other report.
    user: dict = Depends(require_permission("attendance.restricted_reports")),
):
    """Full pay-period daily attendance grid, every active employee — the
    same per-day rows the payslip's own daily breakdown uses (see
    payroll.py's compute_daily_attendance), just not dropped before return
    the way the bulk /api/payroll response is (keep_daily=True)."""
    with ContextThreadPoolExecutor(max_workers=3) as pool:
        employees_future = pool.submit(
            lambda: supabase.table("hr_employees").select("*").eq("is_active", True).execute().data
        )
        profiles_future = pool.submit(_fetch_all_compliance_profiles)
        holidays_future = pool.submit(_fetch_holidays)
        employees = drop_dummy_accounts(employees_future.result(), (year, month))
        profiles_by_employee = profiles_future.result()
        holidays = holidays_future.result()
    employees = drop_left_before_cycle(employees, profiles_by_employee, year, month)
    summaries = _all_summaries_for_month(employees, profiles_by_employee, holidays, year, month, keep_daily=True)
    out = [
        {
            "employee_id": s["employee_id"],
            "employee_code": s["employee_code"],
            "name": s["name"],
            "location": s["location"],
            "department": s["department"],
            "time_slot": s.get("time_slot"),
            "flexible_reference_time_slot": s.get("flexible_reference_time_slot"),
            "daily": s["daily"],
        }
        for s in summaries
    ]
    dates = [d["date"] for r in out for d in (r["daily"] or [])]
    if dates:
        _attach_manual_remarks(out, date.fromisoformat(min(dates)), date.fromisoformat(max(dates)))
        _attach_disputes(out, date.fromisoformat(min(dates)), date.fromisoformat(max(dates)))
    return out


def attendance_final_counts(daily: list[dict]) -> dict:
    """Day columns for the Attendance Final Sheet, built so they add up to Total attendance (the payslip's paid days):

        Total = Present + Week off + Holiday + PL + Comp-off + ½ × Half day

    Present is shown AFTER the late-coming deduction (Present 6 with 0.5 deducted shows 5.5), and Deductions shows what
    was taken off.  For a day paid from a loaded attendance sheet the day's credit is used, so a day credited 0.75
    shows 0.75 present and 0.25 deducted.  Half day counts the half days (WFH days are paid half, so they sit here);
    Absent counts absent days and unpaid leave.  PL holds every PAID leave type except comp-off."""
    c = {"present": 0.0, "weekoff": 0.0, "pl": 0.0, "holiday": 0.0, "comp_off": 0.0, "half_day": 0, "absent": 0, "deductions": 0.0}
    for d in daily or []:
        st = d.get("status")
        credit = d.get("register_credit")
        if st == "weekoff" and credit is not None and float(credit) <= 0:
            c["absent"] += 1        # a weekly off a loaded sheet does not pay (not earned) is an unpaid day
            continue
        if st in ("present", "weekoff", "holiday", "leave"):
            if credit is not None:
                paid = max(0.0, min(1.0, float(credit)))
                cut = round(1.0 - paid, 2)
            elif st == "leave" and d.get("leave_type") == "unpaid":
                paid, cut = 0.0, 0.0
                c["absent"] += 1
                continue
            else:
                cut = round(float(d.get("lop_days") or 0), 2) if st == "present" else 0.0
                paid = 1.0 - cut
            key = "present" if st == "present" else st if st in ("weekoff", "holiday") else ("comp_off" if d.get("leave_type") == "comp_off" else "pl")
            c[key] += paid
            c["deductions"] += cut
        elif st == "absent":
            credit_a = float(credit) if credit is not None else 0.0
            if credit_a > 0:
                # A day a loaded attendance sheet pays although the machine label says absent: the credit is paid attendance
                paid = min(1.0, credit_a)
                c["present"] += paid
                c["deductions"] += round(1.0 - paid, 2)
            else:
                c["absent"] += 1
        elif st in ("half_day", "wfh"):
            c["half_day"] += 1      # paid half: counted in Total at ½
            c["absent"] += 0.5      # the unpaid half is absence
    for k in ("present", "weekoff", "pl", "holiday", "comp_off", "deductions", "absent"):
        c[k] = round(c[k], 2)
    return c


@router.get("/attendance-final")
def attendance_final_sheet(
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    user: dict = Depends(require_permission("attendance.restricted_reports")),
):
    """Attendance Final Sheet: one row per active employee with the day counts and the paid days (Total attendance) the
    payslip uses.  Same engine and same pay-period as the payslip and the Attendance Sheet."""
    with ContextThreadPoolExecutor(max_workers=3) as pool:
        employees_future = pool.submit(lambda: supabase.table("hr_employees").select("*").eq("is_active", True).execute().data)
        profiles_future = pool.submit(_fetch_all_compliance_profiles)
        holidays_future = pool.submit(_fetch_holidays)
        employees, profiles, holidays = employees_future.result(), profiles_future.result(), holidays_future.result()
    employees = drop_dummy_accounts(drop_left_before_cycle(employees, profiles, year, month), (year, month))
    summaries = _all_summaries_for_month(employees, profiles, holidays, year, month, keep_daily=True)
    rows = []
    for sm in summaries:
        counts = attendance_final_counts(sm.get("daily"))
        rows.append({
            "employee_code": sm["employee_code"], "name": sm["name"], "location": sm.get("location"),
            "department": sm.get("department"), **counts, "total_attendance": float(sm.get("paid_days") or 0),
            # OT is reported on its own: it is not a day count and is not part of Total attendance (paid days).
            "ot_hours": round(float(sm.get("total_ot_hours") or 0), 2),
        })
    rows.sort(key=lambda r: (r["name"] or "").lower())
    start, end = pay_period_bounds(year, month)
    return {"year": year, "month": month, "period_start": start.isoformat(), "period_end": end.isoformat(), "rows": rows}


MAX_ATTENDANCE_RANGE_DAYS = 366


@router.get("/attendance-range")
def attendance_report_range(
    from_date: date = Query(..., alias="from"),
    to_date: date = Query(..., alias="to"),
    # Restricted to a dedicated permission (see sql/036, sql/037) — the whole
    # HR team has it by default, but it's still NOT the general
    # 'attendance.view'/'payroll.view' that gate every other report.
    user: dict = Depends(require_permission("attendance.restricted_reports")),
):
    """Same per-employee daily attendance grid as /attendance, but for an
    arbitrary [from, to] span rather than one pay period — lets the
    Attendance Sheet export cover exactly the days HR needs (e.g. a custom
    reconciliation window spanning parts of two months) in a single file
    instead of stitching together multiple monthly exports. Uses
    compute_attendance_for_range (no payroll/OT/PL-ledger machinery) rather
    than the full compute_monthly_summary per employee /attendance runs,
    since a plain attendance lookup doesn't need any of that."""
    if to_date < from_date:
        raise HTTPException(status_code=400, detail="'to' must be on or after 'from'")
    if (to_date - from_date).days + 1 > MAX_ATTENDANCE_RANGE_DAYS:
        raise HTTPException(status_code=400, detail=f"Range cannot exceed {MAX_ATTENDANCE_RANGE_DAYS} days")
    with ContextThreadPoolExecutor(max_workers=7) as pool:
        employees_future = pool.submit(
            lambda: supabase.table("hr_employees").select("*").eq("is_active", True).execute().data
        )
        profiles_future = pool.submit(_fetch_all_compliance_profiles)
        holidays_future = pool.submit(_fetch_holidays)
        punches_future = pool.submit(_fetch_all_punches_by_employee_range, from_date, to_date)
        overrides_future = pool.submit(_fetch_all_overrides_by_employee_range, from_date, to_date)
        leaves_future = pool.submit(fetch_all_approved_leaves_by_employee, 0, 0, date_range=(from_date, to_date))
        wfh_future = pool.submit(fetch_all_confirmed_wfh_by_employee, 0, 0, date_range=(from_date, to_date))
        employees = drop_dummy_accounts(employees_future.result(), _pay_period_for_date(to_date))
        profiles_by_employee = profiles_future.result()
        holidays = holidays_future.result()
        punches_by_employee = punches_future.result()
        overrides_by_employee = overrides_future.result()
        leaves_by_employee = leaves_future.result()
        wfh_by_employee = wfh_future.result()

    results = []
    for e in employees:
        employee = {**e, **profiles_by_employee.get(e["id"], {})}
        daily = compute_attendance_for_range(
            employee, from_date, to_date,
            punches_by_employee.get(e["employee_code"], []),
            overrides_by_employee.get(e["id"], {}),
            leaves_by_employee.get(e["id"], {}),
            holidays,
            wfh_days=wfh_by_employee.get(e["id"], {}),
        )
        results.append({
            "employee_id": e["id"],
            "employee_code": e["employee_code"],
            "name": f"{e['first_name']} {e.get('last_name', '')}".strip(),
            "location": e.get("location"),
            "department": e.get("department"),
            "time_slot": employee.get("time_slot"),
            "flexible_reference_time_slot": employee.get("flexible_reference_time_slot"),
            "daily": daily,
        })
    _attach_manual_remarks(results, from_date, to_date)
    _attach_disputes(results, from_date, to_date)
    return results


@router.get("/gratuity")
def gratuity_report(as_of: date | None = Query(None), user: dict = Depends(require_permission("payroll.view"))):
    """Payment of Gratuity Act, 1972. Active employees only (deactivated people stay off every screen) —
    for an active employee this is an 'if they left today' provisioning
    estimate off their CURRENT Basic; for someone with an exit_date recorded,
    it's evaluated as of that date instead. Death/Disablement in
    reason_of_leaving waives the 5-year rule per Sec 4(1)'s proviso."""
    as_of = as_of or date.today()
    with ContextThreadPoolExecutor(max_workers=2) as pool:
        employees_future = pool.submit(lambda: supabase.table("hr_employees").select("*").eq("is_active", True).execute().data)
        profile_future = pool.submit(
            lambda: supabase.table("hr_employee_profile")
            .select("employee_id,gratuity_date,exit_date,reason_of_leaving,employee_status").execute()
        )
        employees = drop_dummy_accounts(employees_future.result(), _pay_period_for_date(as_of))
        profile_resp = profile_future.result()
    profiles = {p["employee_id"]: p for p in profile_resp.data}

    results = []
    for emp in employees:
        profile = profiles.get(emp["id"], {})
        service_start_str = profile.get("gratuity_date") or emp.get("date_of_joining")
        if not service_start_str:
            continue
        service_start = date.fromisoformat(service_start_str)
        reference_date = date.fromisoformat(profile["exit_date"]) if profile.get("exit_date") else as_of
        waived = profile.get("reason_of_leaving") in ("Death", "Disablement")
        gratuity = compute_gratuity(float(emp.get("basic") or 0), service_start, reference_date, waived)
        results.append({
            "employee_id": emp["id"], "employee_code": emp["employee_code"],
            "name": f"{emp['first_name']} {emp.get('last_name', '')}".strip(),
            "location": emp.get("location"), "department": emp.get("department"),
            "is_active": emp.get("is_active"), "service_start": service_start.isoformat(),
            "reference_date": reference_date.isoformat(),
            **gratuity,
        })
    return results
