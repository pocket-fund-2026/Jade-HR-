"""No LWF without earnings, dummy accounts kept out of payroll reports, and the check-before-paying flags."""
from datetime import datetime

import pytest

import pay_checks
import routers.payroll as rp
import routers.reports as reports
import routers.salary_paid as salary_paid
from arrears_calc import apply_arrears
from config import IST
from payroll import compute_monthly_summary


def _emp(**extra):
    return {"id": "e1", "employee_code": "E1", "first_name": "A", "location": "Madhu Estate, Mumbai",
            "lwf_applicable": True, "basic": 15000, **extra}


def _summary(year, month, **extra):
    return compute_monthly_summary(_emp(**extra), year, month, [], {}, {}, {})


def test_no_lwf_and_no_negative_pay_without_earnings_from_december():
    s = _summary(2026, 12)
    assert (s["paid_days"], s["ded_lwf"], s["lwf_employer"], s["total_payable"]) == (0, 0, 0, 0)


def test_paid_cycles_before_december_are_unchanged():
    s = _summary(2026, 6)
    assert (s["ded_lwf"], s["lwf_employer"], s["total_payable"]) == (25, 75, -25)
    assert "lwf_skipped" not in s


def test_lwf_still_charged_when_there_are_earnings():
    s = _summary(2026, 12, incentive=8550)
    assert (s["ded_lwf"], s["lwf_employer"], s["total_payable"]) == (25, 75, 8525)


def test_an_arrear_counts_as_an_earning():
    s = apply_arrears(_summary(2026, 12), [{"arrear_amount": 1000}], 2026, 12)
    assert (s["ded_lwf"], s["lwf_employer"], s["total_payable"]) == (25, 75, 975)
    none = apply_arrears(_summary(2026, 12), [], 2026, 12)
    assert (none["ded_lwf"], none["total_payable"]) == (0, 0)


def _keys(**row):
    base = {"basic_rate": 15000, "paid_days": 20, "total_payable": 100, "payment_mode": "Bank Transfer",
            "bank_account_no": "123456789012", "bank_ifsc": "HDFC0001234"}
    return [f["key"] for f in pay_checks.pay_check_flags({**base, **row})]


def test_check_before_paying_flags():
    assert _keys() == []
    assert _keys(paid_days=0) == ["zero_paid_days"]
    assert _keys(basic_rate=0, total_payable=0, punch_days=3) == ["punches_no_salary"]
    assert _keys(basic_rate=0, total_payable=-25, punch_days=0) == ["negative_pay"]
    assert _keys(bank_account_no="") == ["bank_details"]
    assert _keys(payment_mode="Cash", bank_account_no="") == []
    assert _keys(basic_rate=0, total_payable=0, bank_account_no="") == []
    assert _keys(calc_error="boom", paid_days=0) == []


@pytest.mark.parametrize("account,ifsc", [("NA", "HDFC0001234"), ("000000000", "HDFC0001234"),
                                          ("123456789012", "HDFC1234"), ("-", "-")])
def test_bad_bank_details_are_flagged_without_echoing_them(account, ifsc):
    problems = pay_checks.bank_problems(account, ifsc)
    assert problems and all(v not in " ".join(problems) for v in (account, ifsc) if len(v) > 2)


def test_punch_days_counts_only_this_cycle(monkeypatch):
    monkeypatch.setattr(rp, "compute_monthly_summary", lambda *a, **k: {})
    monkeypatch.setattr(rp, "_monthly_tds", lambda *a, **k: 0)
    punches = [datetime(2026, 11, 20, 10, tzinfo=IST), datetime(2026, 11, 23, 10, tzinfo=IST),
               datetime(2026, 11, 23, 19, tzinfo=IST)]
    s = rp._summary_for_employee({"id": "e1", "employee_code": "E1"}, {}, {}, 2026, 12, False,
                                 {"E1": punches}, {}, {}, {}, {})
    assert s["punch_days"] == 1


class _Table:
    def __init__(self, rows): self.data = rows
    def __getattr__(self, name): return lambda *a, **k: self
    def execute(self): return self


PEOPLE = [{"id": c, "employee_code": c, "first_name": c, "location": "", "is_active": True, "basic": 15000,
           "date_of_joining": "2020-01-01"} for c in ("14001", "99001", "99002")]


@pytest.fixture
def db(monkeypatch):
    tables = {"hr_employees": PEOPLE}
    for module in (rp, reports, salary_paid):
        monkeypatch.setattr(module.supabase, "table", lambda name: _Table(tables.get(name, [])))
    for module in (rp, reports):
        monkeypatch.setattr(module, "_fetch_all_compliance_profiles", lambda: {})
        monkeypatch.setattr(module, "_fetch_holidays", lambda: [])
        monkeypatch.setattr(module, "_all_summaries_for_month", lambda employees, *a, **k: [
            {"employee_id": e["id"], "employee_code": e["employee_code"], "daily": [],
             **{f: 0 for f in rp.RANGE_SUM_FIELDS}, **{f: "" for f in rp.RANGE_CARRY_FIELDS},
             "name": e["first_name"], "esic_wages": 1}
            for e in employees])
    monkeypatch.setattr(rp, "pl_ledger_for_period_bulk", lambda *a: {})
    monkeypatch.setattr(rp, "_fetch_all_arrears_by_employee", lambda *a: {})
    monkeypatch.setattr(reports, "_month_bonus_contributions",
                        lambda y, m, employees, holidays: {e["id"]: (20, 15000) for e in employees})


def test_dummy_accounts_are_left_out_of_payroll_and_reports(db):
    outputs = {
        "payroll": rp.payroll_for_month(2026, 12, False, user={}),
        "range": rp.payroll_for_range(2026, 12, 2026, 12, user={}),
        "esic": rp.esic_report(2026, 12, user={}),
        "ctc": reports.ctc_as_per_salary(None, user={}),
        "tds": reports.tds_projection_report("2026-27", user={}),
        "bonus": reports.bonus_report("2026-27", 0.0833, user={}),
        "gratuity": reports.gratuity_report(None, user={}),
        "final": reports.attendance_final_sheet(2026, 12, user={})["rows"],
        "paid": salary_paid.salary_paid_status(2026, 12, user={}),
    }
    for name, rows in outputs.items():
        assert len(rows) == 1, name
