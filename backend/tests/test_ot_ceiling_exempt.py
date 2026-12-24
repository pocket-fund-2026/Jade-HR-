from datetime import timedelta
"""Switching OT on for one person above the Rs 25,000 gross ceiling (2026-12-20)."""
from datetime import date, datetime, timezone

from config import IST
from payroll import _is_ot_eligible, compute_daily_attendance


def emp(**kw):
    base = {"employee_code": "99999", "ot_applicable": True, "basic": 20000, "hra": 8000, "conveyance": 2000}  # gross 30,000
    base.update(kw)
    return base


def test_above_the_ceiling_gets_no_ot_by_default():
    assert _is_ot_eligible(emp()) is False


def test_explicit_override_pays_ot_above_the_ceiling():
    assert _is_ot_eligible(emp(ot_ceiling_exempt=True)) is True


def test_override_does_nothing_if_ot_is_switched_off():
    assert _is_ot_eligible(emp(ot_ceiling_exempt=True, ot_applicable=False)) is False


def test_under_the_ceiling_unchanged_and_the_flag_is_off_by_default():
    assert _is_ot_eligible(emp(basic=15000, hra=5000, conveyance=1000)) is True
    assert _is_ot_eligible(emp(basic=15000, hra=5000, conveyance=1000, ot_applicable=False)) is False
    assert _is_ot_eligible(emp(ot_ceiling_exempt=None)) is False and _is_ot_eligible(emp(ot_ceiling_exempt=False)) is False


def test_employee_form_sends_the_pay_ot_above_25k_box_on_save():
    # 2026-12-24: the box ticked but was never saved because the form only sends the keys in EMPTY_CORE.
    import re
    from pathlib import Path
    from models import EmployeeUpdate
    src = (Path(__file__).resolve().parents[2] / "frontend/src/pages/admin/EmployeeDetails.jsx").read_text()
    core = re.search(r"const EMPTY_CORE = \{(.*?)\};", src, re.S).group(1)
    assert "ot_ceiling_exempt:" in core
    assert EmployeeUpdate(ot_ceiling_exempt=True).model_dump(exclude_unset=True) == {"ot_ceiling_exempt": True}


def test_the_named_exception_still_works():
    assert _is_ot_eligible(emp(employee_code="14025")) is True


def test_ot_hours_actually_flow_into_the_day_rows_when_overridden():
    d = date(2026, 12, 10)  # Thursday
    punches = [datetime(2026, 12, 10, 10, 0, tzinfo=IST).astimezone(timezone.utc),
               datetime(2026, 12, 10, 20, 30, tzinfo=IST).astimezone(timezone.utc)]
    def ot(eligible):
        return compute_daily_attendance(2026, 12, punches, 8.0, weekly_off_day=6, date_range=(d, d), ot_eligible=eligible)[0]["ot_hours"]
    assert ot(False) == 0.0 and ot(True) > 0


def test_ot_versus_comp_off_is_off_until_switched_on_and_then_exclusive(monkeypatch):
    import payroll as pr
    sunday = date(2026, 12, 6)   # a weekly off worked by someone
    punches = [datetime(2026, 12, 6, 10, 0, tzinfo=IST).astimezone(timezone.utc), datetime(2026, 12, 6, 18, 0, tzinfo=IST).astimezone(timezone.utc)]
    def row(eligible):
        return [r for r in pr.compute_daily_attendance(2026, 12, punches, 8.0, weekly_off_day=6, date_range=(sunday, sunday), ot_eligible=eligible,
                                                       is_corporate=True) if r["date"] == sunday.isoformat()][0]
    monkeypatch.setattr(pr, "OT_EXCLUDES_COMP_OFF_FROM", None)
    assert row(True).get("comp_off_eligible") and row(False).get("comp_off_eligible")          # flag off: nobody changes
    monkeypatch.setattr(pr, "OT_EXCLUDES_COMP_OFF_FROM", date(2026, 12, 1))
    assert not row(True).get("comp_off_eligible") and row(False).get("comp_off_eligible")      # OT people earn none, others still do
    monkeypatch.setattr(pr, "OT_EXCLUDES_COMP_OFF_FROM", date(2026, 12, 20))
    assert row(True).get("comp_off_eligible")                                                  # not before the effective date


def test_ot_versus_comp_off_is_on_from_20_dec_2026():
    import payroll as pr
    assert pr.OT_EXCLUDES_COMP_OFF_FROM == date(2026, 12, 20)
    assert pr._comp_off_blocked_by_ot(date(2026, 12, 20), True) and not pr._comp_off_blocked_by_ot(date(2026, 12, 19), True)
    assert not pr._comp_off_blocked_by_ot(date(2026, 12, 25), False)


def test_stay_back_grace_not_for_ot_eligible_from_20_dec():
    import payroll as pr
    # worked until 11 PM on Mon 21 Dec, arrives 11:30 next morning
    def late(ot, day):
        prev = day - timedelta(days=1)
        ps = [datetime(prev.year, prev.month, prev.day, 10, 0, tzinfo=IST), datetime(prev.year, prev.month, prev.day, 23, 0, tzinfo=IST),
              datetime(day.year, day.month, day.day, 11, 30, tzinfo=IST), datetime(day.year, day.month, day.day, 19, 0, tzinfo=IST)]
        ps = [p.astimezone(timezone.utc) for p in ps]
        r = [x for x in pr.compute_daily_attendance(2026, 12, ps, 8.0, weekly_off_day=6, date_range=(prev, day), ot_eligible=ot, is_corporate=True)
             if x["date"] == day.isoformat()][0]
        return r["late"]
    assert late(True, date(2026, 12, 22)) is True      # OT-eligible: no extension, 11:30 is late
    assert late(False, date(2026, 12, 22)) is False    # non-OT: 10:30 PM tier gives 12:00 PM grace
    assert late(True, date(2026, 12, 15)) is False     # before the effective date nothing changes
