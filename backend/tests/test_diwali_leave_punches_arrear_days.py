from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from config import IST
from models import ArrearCreate, AttendanceOverrideUpsert
from payroll import compute_daily_attendance
from routers import arrears, disputes


def _day(rows, d):
    return next(r for r in rows if r["date"] == d)


def _punch(d, h, m=0):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=IST).astimezone(timezone.utc)


def test_diwali_9_and_10_nov_is_a_paid_holiday_for_retail_and_factory_staff():
    # Not corporate, no store-holiday row for them: used to come out Absent.
    rows = compute_daily_attendance(2026, 11, [], 8.0, is_corporate=False, weekly_off_day=6, date_range=(date(2026, 11, 9), date(2026, 11, 10)))
    for d in ("2026-11-09", "2026-11-10"):
        assert _day(rows, d)["status"] == "holiday"
    assert "Diwali" in _day(rows, "2026-11-10")["holiday_description"]


def test_diwali_holiday_keeps_real_punches_as_present():
    punches = [_punch(date(2026, 11, 10), 10), _punch(date(2026, 11, 10), 18)]
    rows = compute_daily_attendance(2026, 11, punches, 8.0, date_range=(date(2026, 11, 10), date(2026, 11, 10)))
    assert _day(rows, "2026-11-10")["status"] == "present"


def test_approved_leave_still_shows_in_and_out_when_the_employee_punched():
    d = date(2026, 11, 12)
    punches = [_punch(d, 10, 5), _punch(d, 18, 30)]
    rows = compute_daily_attendance(2026, 11, punches, 8.0, leaves={d: "paid"}, date_range=(d, d))
    r = _day(rows, "2026-11-12")
    assert r["status"] == "leave" and r["leave_type"] == "paid"
    assert r["first_in"] and r["last_out"] and r["hours_worked"] == 0.0 and r["punched_on_leave"] is True


def test_leave_day_without_punches_is_unchanged():
    d = date(2026, 11, 12)
    r = _day(compute_daily_attendance(2026, 11, [], 8.0, leaves={d: "paid"}, date_range=(d, d)), "2026-11-12")
    assert r["status"] == "leave" and r["first_in"] is None and "punched_on_leave" not in r


def test_manual_correction_out_after_midnight_is_stored_on_the_next_day(monkeypatch):
    saved = {}

    class Q:
        def __getattr__(self, n):
            return lambda *a, **k: self

        def upsert(self, row, **k):
            saved.update(row)
            return self

        def execute(self):
            return SimpleNamespace(data=[])

    monkeypatch.setattr(disputes, "supabase", SimpleNamespace(table=lambda n: Q()))
    monkeypatch.setattr(disputes, "record_step", lambda *a, **k: None)
    body = AttendanceOverrideUpsert(date="2026-11-12", status_override="present", first_in="10:00:00", last_out="00:30:00", last_out_next_day=True)
    disputes.upsert_attendance_override("e1", body, {"id": "a1"})
    assert saved["last_out_date"] == "2026-11-13" and saved["last_out"] == "00:30:00"
    body = AttendanceOverrideUpsert(date="2026-11-12", status_override="present", first_in="10:00:00", last_out="19:00:00")
    disputes.upsert_attendance_override("e1", body, {"id": "a1"})
    assert saved["last_out_date"] is None


def test_arrear_days_become_an_amount_from_the_employees_own_pay():
    emp = {"basic": 15000, "hra": 6000, "conveyance": 3000, "other_allowance": 6000}  # 30,000 a month
    rate = arrears.day_rate(emp, 2026, 11)  # 23 Oct-22 Nov = 31 days
    assert rate == pytest.approx(30000 / 31)
    assert arrears.day_rate({**emp, "standard_working_days_per_month": 26}, 2026, 11) == pytest.approx(30000 / 26)


def test_days_tag_round_trips_and_plain_remarks_pass_through():
    assert arrears.split_days("[ARREAR_DAYS=2.5] covered Diwali") == (2.5, "covered Diwali")
    assert arrears.split_days("just a note") == (None, "just a note")


class _Q:
    def __init__(self, data):
        self.data = data

    def __getattr__(self, n):
        return lambda *a, **k: self

    def execute(self):
        return SimpleNamespace(data=self.data)


def test_days_only_user_cannot_enter_an_amount(monkeypatch):
    monkeypatch.setattr(arrears, "user_can", lambda u, *k: False)
    with pytest.raises(HTTPException) as e:
        arrears.create_arrear(ArrearCreate(employee_id="e", pay_year=2026, pay_month=12, arrear_amount=500), {"id": "laki", "role": "hr"})
    assert e.value.status_code == 403


def test_days_only_user_saves_pending_and_never_gets_money_back(monkeypatch):
    inserted = {}
    monkeypatch.setattr(arrears, "user_can", lambda u, *k: False)

    class DB:
        def table(self, name):
            q = _Q([{"id": "e", "basic": 31000}])
            if name == "hr_arrears":
                orig = q.__getattr__

                def insert(row):
                    inserted.update(row)
                    return _Q([{**row, "id": "a1"}])
                q.insert = insert
                q.select = lambda *a, **k: _Q([])  # duplicate guard finds nothing
            return q

    monkeypatch.setattr(arrears, "supabase", DB())
    monkeypatch.setattr(arrears, "maybe_single_data", lambda r: {"id": "e", "basic": 31000})
    out = arrears.create_arrear(ArrearCreate(employee_id="e", pay_year=2026, pay_month=11, arrear_days=2, approve_now=True), {"id": "laki", "role": "hr"})
    assert inserted["status"] == "pending"            # cannot self-approve
    assert inserted["arrear_amount"] == pytest.approx(2000.0)  # 31000/31*2
    assert inserted["remarks"].startswith("[ARREAR_DAYS=2]")
    assert out["arrear_amount"] is None


def test_leave_booked_on_diwali_is_a_holiday_not_leave():
    d = date(2026, 11, 10)
    rows = compute_daily_attendance(2026, 11, [], 8.0, leaves={d: "paid"}, date_range=(d, d))
    assert _day(rows, "2026-11-10")["status"] == "holiday"


def test_leave_on_diwali_with_a_punch_is_present_not_leave():
    d = date(2026, 11, 10)
    rows = compute_daily_attendance(2026, 11, [_punch(d, 10), _punch(d, 18)], 8.0, leaves={d: "half_day"}, date_range=(d, d))
    assert _day(rows, "2026-11-10")["status"] == "present"


def test_manual_override_beats_diwali_holiday():
    d = date(2026, 11, 10)
    ov = {d: {"status_override": "absent", "first_in": None, "last_out": None}}
    rows = compute_daily_attendance(2026, 11, [], 8.0, overrides=ov, date_range=(d, d))
    assert _day(rows, "2026-11-10")["status"] == "absent"


def test_override_save_survives_missing_last_out_date_column(monkeypatch):
    calls = []

    class Q:
        def __getattr__(self, n):
            return lambda *a, **k: self

        def upsert(self, row, **k):
            calls.append(dict(row))
            if len(calls) == 1:
                raise Exception("column last_out_date does not exist")
            return self

        def execute(self):
            return SimpleNamespace(data=[])

    monkeypatch.setattr(disputes, "supabase", SimpleNamespace(table=lambda n: Q()))
    monkeypatch.setattr(disputes, "record_step", lambda *a, **k: None)
    body = AttendanceOverrideUpsert(date="2026-11-12", status_override="present", first_in="10:00:00", last_out="19:00:00")
    disputes.upsert_attendance_override("e1", body, {"id": "a1"})
    assert len(calls) == 2 and "last_out_date" not in calls[1]


def test_tds_ignored_not_rejected_when_entering_days(monkeypatch):
    monkeypatch.setattr(arrears, "user_can", lambda u, *k: True)

    class DB:
        def table(self, name):
            q = _Q([{"id": "e", "basic": 31000}])
            q.select = lambda *a, **k: _Q([])
            q.insert = lambda row: _Q([{**row, "id": "a1"}])
            return q

    monkeypatch.setattr(arrears, "supabase", DB())
    monkeypatch.setattr(arrears, "maybe_single_data", lambda r: {"id": "e", "basic": 31000})
    out = arrears.create_arrear(ArrearCreate(employee_id="e", pay_year=2026, pay_month=11, arrear_days=1, tds_amount=50), {"id": "a", "role": "accounts"})
    assert out["arrear_amount"] == pytest.approx(1000.0) and out["tds_amount"] == 0


def _reg(code, credit=0.0):
    return {"status_override": "absent" if code == "A" else "present", "first_in": None, "last_out": None,
            "register": {"credit": credit, "late_count": None, "shift_code": code, "work_hours": 0.0, "ot_hours": 0.0}}


def test_register_absent_on_diwali_shows_as_holiday_but_other_register_codes_stay():
    d9, d10 = date(2026, 11, 9), date(2026, 11, 10)
    rows = compute_daily_attendance(2026, 11, [], 8.0, overrides={d9: _reg("A"), d10: _reg("PL")}, date_range=(d9, d10))
    assert _day(rows, "2026-11-09")["status"] == "holiday"
    assert _day(rows, "2026-11-10")["status"] != "holiday"  # PL entered by HR is left exactly as loaded


def test_register_absent_on_a_normal_day_is_still_absent():
    d = date(2026, 11, 12)
    rows = compute_daily_attendance(2026, 11, [], 8.0, overrides={d: _reg("A")}, date_range=(d, d))
    assert _day(rows, "2026-11-12")["status"] == "absent"


def test_hr_with_salary_edit_default_but_days_only_grant_is_held_to_days(monkeypatch):
    # Live setup for Laki: HR role default has salary.edit ON, payroll.view OFF, plus the arrears.add_days override.
    held = {"salary.edit", "arrears.add_days"}
    monkeypatch.setattr(arrears, "user_can", lambda u, *k: any(x in held for x in k))
    laki = {"id": "laki", "role": "hr"}
    assert arrears.can_enter_amounts(laki) is False
    with pytest.raises(HTTPException) as e:
        arrears.create_arrear(ArrearCreate(employee_id="e", pay_year=2026, pay_month=12, arrear_amount=500), laki)
    assert e.value.status_code == 403
    for fn, args in ((arrears.approve_arrear, ("a1",)), (arrears.cancel_arrear, ("a1", SimpleNamespace(reason="x")))):
        with pytest.raises(HTTPException) as e:
            fn(*args, laki)
        assert e.value.status_code == 403


def test_accounts_and_payroll_viewing_hr_can_still_enter_amounts(monkeypatch):
    monkeypatch.setattr(arrears, "user_can", lambda u, *k: True)  # accounts: everything
    assert arrears.can_enter_amounts({"id": "a", "role": "accounts"}) is True
    held = {"salary.edit", "payroll.view", "arrears.add_days"}  # e.g. Nimit: payroll.view override
    monkeypatch.setattr(arrears, "user_can", lambda u, *k: any(x in held for x in k))
    assert arrears.can_enter_amounts({"id": "n", "role": "hr"}) is True
    monkeypatch.setattr(arrears, "user_can", lambda u, *k: any(x in {"salary.edit"} for x in k))  # plain HR, no days grant
    assert arrears.can_enter_amounts({"id": "h", "role": "hr"}) is True


def test_lone_punch_on_diwali_is_the_paid_holiday_not_absent():
    # A single punch cannot show a worked day; the single-punch rule used to make it Absent on a paid holiday.
    d = date(2026, 11, 10)
    rows = compute_daily_attendance(2026, 11, [_punch(d, 10, 56)], 8.0, is_corporate=False, weekly_off_day=6, date_range=(d, d))
    assert _day(rows, "2026-11-10")["status"] == "holiday"


def test_kolkata_does_not_get_the_company_wide_9_and_10_nov_holiday():
    """HR meeting 16 Dec 2026: Kolkata has its own calendar (6 and 7 Nov holidays); 9 and 10 Nov follow the biometric."""
    from payroll import diwali_all_staff_applies
    assert diwali_all_staff_applies("Madhu Estate, Mumbai") and diwali_all_staff_applies(None)
    assert not diwali_all_staff_applies("Kolkata") and not diwali_all_staff_applies("Park Street, Kolkata")
    span = (date(2026, 11, 9), date(2026, 11, 10))
    everyone = compute_daily_attendance(2026, 11, [], 8.0, is_corporate=False, weekly_off_day=6, date_range=span)
    assert [r["status"] for r in everyone] == ["holiday", "holiday"]
    kolkata = compute_daily_attendance(2026, 11, [], 8.0, is_corporate=False, weekly_off_day=6, date_range=span, diwali_all_staff=False)
    assert [r["status"] for r in kolkata] == ["absent", "absent"]          # no punches: biometric decides, not a blanket holiday
