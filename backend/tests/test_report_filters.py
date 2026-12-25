"""What the payroll and report screens list: structure vs approved arrears, salary hold, leavers, arrears in the range."""
import pytest

import routers.payroll as rp
import routers.reports as reports
import routers.salary_paid as salary_paid
from arrears_calc import apply_arrears
from payroll import compute_monthly_summary


class _Table:
    count = None
    def __init__(self, rows): self.data = rows
    def __getattr__(self, name): return lambda *a, **k: self
    def execute(self): return self


def _emp(code, **extra):
    return {"id": code, "employee_code": code, "first_name": code, "location": "Madhu Estate, Mumbai",
            "is_active": True, "basic": 15000, "date_of_joining": "2020-01-01", **extra}


def _payroll(monkeypatch, profile, structure_arrear=0.0, approved=()):
    monkeypatch.setattr(rp.supabase, "table", lambda name: _Table([_emp("e1")] if name == "hr_employees" else []))
    monkeypatch.setattr(rp, "_fetch_all_compliance_profiles", lambda: {"e1": profile})
    monkeypatch.setattr(rp, "_fetch_holidays", lambda: [])
    monkeypatch.setattr(rp, "pl_ledger_for_period_bulk", lambda *a: {})
    items = {f: 0.0 for f in rp.SALARY_STRUCTURE_PERIOD_FIELDS}
    items["earn_arrear"] = structure_arrear
    monkeypatch.setattr(rp, "_fetch_all_arrears_by_employee", lambda *a: {"e1": items})
    monkeypatch.setattr(rp, "_all_summaries_for_month", lambda employees, profiles, holidays, y, m: [
        apply_arrears(compute_monthly_summary({**employees[0], **profile}, y, m, [], {}, {}, {}), list(approved), y, m)])
    return rp.payroll_for_month(2026, 12, False, user={})[0]


def test_structure_arrear_is_reported_apart_from_approved_arrears(monkeypatch):
    row = _payroll(monkeypatch, {}, structure_arrear=200, approved=[{"arrear_amount": 1000}])
    assert (row["arrear"], row["structure_arrear"]) == (1200, 200)


def test_salary_hold_is_reported_and_changes_no_amount(monkeypatch):
    assert "salary_hold" in rp.COMPLIANCE_COLUMNS.split(",")
    free = _payroll(monkeypatch, {"salary_hold": False}, approved=[{"arrear_amount": 1000}])
    held = _payroll(monkeypatch, {"salary_hold": True}, approved=[{"arrear_amount": 1000}])
    assert (free["salary_hold"], held["salary_hold"]) == (False, True)
    assert held["total_payable"] == free["total_payable"]


# December 2026 cycle: 23 Nov - 22 Dec.
PEOPLE = [_emp("gone"), _emp("midway"), _emp("here")]
PROFILES = [{"employee_id": "gone", "exit_date": "2026-11-22"},
            {"employee_id": "midway", "exit_date": "2026-12-01", "salary_hold": True}]


def test_salary_paid_leaves_out_people_who_left_before_the_cycle(monkeypatch):
    tables = {"hr_employees": PEOPLE, "hr_employee_profile": PROFILES}
    monkeypatch.setattr(salary_paid.supabase, "table", lambda name: _Table(tables.get(name, [])))
    rows = salary_paid.salary_paid_status(2026, 12, user={})
    assert {r["employee_id"]: r["salary_hold"] for r in rows} == {"midway": True, "here": False}


def test_attendance_reports_leave_out_people_who_left_before_the_cycle(monkeypatch):
    monkeypatch.setattr(reports.supabase, "table", lambda name: _Table(PEOPLE if name == "hr_employees" else []))
    monkeypatch.setattr(reports, "_fetch_all_compliance_profiles", lambda: {p["employee_id"]: p for p in PROFILES})
    monkeypatch.setattr(reports, "_fetch_holidays", lambda: [])
    monkeypatch.setattr(reports, "_all_summaries_for_month", lambda employees, *a, **k: [
        {**{f: "" for f in rp.RANGE_CARRY_FIELDS}, "employee_id": e["id"], "employee_code": e["employee_code"],
         "name": e["first_name"], "daily": []} for e in employees])
    daily = reports.attendance_report(2026, 12, user={})
    assert {r["employee_id"] for r in daily} == {"midway", "here"}
    final = reports.attendance_final_sheet(2026, 12, user={})["rows"]
    assert {r["employee_code"] for r in final} == {"midway", "here"}


@pytest.mark.parametrize("to_month,arrear,tds", [(11, 0, 0), (12, 1000, 100)])
def test_range_arrears_balance_gross_deductions_and_net(monkeypatch, to_month, arrear, tds):
    """An arrear only counts in months where it is part of net pay (from December 2026)."""
    monkeypatch.setattr(rp.supabase, "table", lambda name: _Table([_emp("e1")] if name == "hr_employees" else []))
    monkeypatch.setattr(rp, "_fetch_all_compliance_profiles", lambda: {})
    monkeypatch.setattr(rp, "_fetch_holidays", lambda: [])
    base = {f: 0 for f in rp.RANGE_SUM_FIELDS}
    base.update(basic=20000, hra=5000, ot_amount=300, ded_pf=1800, ded_esic=100, ded_pt=200, ded_lwf=25,
                ded_tds=500, ded_standing_loan=1000, total_payable=20000 + 5000 + 300 - 3625)
    monkeypatch.setattr(rp, "_all_summaries_for_month", lambda employees, p, h, y, m: [apply_arrears(
        {**base, **{f: "" for f in rp.RANGE_CARRY_FIELDS}, "employee_id": "e1"},
        [{"arrear_amount": 1000, "tds_amount": 100}], y, m)])
    r = rp.payroll_for_range(2026, to_month, 2026, to_month, user={})[0]
    assert (r["arrear_paid"], r["arrear_paid_tds"]) == (arrear, tds)
    gross = sum(r[f] for f in ("basic", "hra", "conveyance", "other_allowance", "monthly_bonus", "retention",
                               "incentive", "ot_amount")) + r["arrear_paid"]
    deductions = sum(r[f] for f in ("ded_pf", "ded_esic", "ded_pt", "ded_lwf", "ded_tds", "ded_standing_loan",
                                    "arrear_paid_tds"))
    assert gross - deductions == r["total_payable"]
