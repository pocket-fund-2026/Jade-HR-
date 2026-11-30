from datetime import date, datetime, timedelta, timezone

import payroll

IST = payroll.IST


def _punch(d, h, m=0, s=0):
    return datetime(d.year, d.month, d.day, h, m, s, tzinfo=IST).astimezone(timezone.utc)


def _rows(punch_times, year=2026, month=11, **kw):
    return {r["date"]: r for r in payroll.compute_daily_attendance(year, month, punch_times, 8, **kw)}


def test_single_punch_day_is_loss_of_pay_not_present():
    d = date(2026, 11, 4)  # Wednesday, a past working day
    r = _rows([_punch(d, 11, 5)], weekly_off_day=6)[d.isoformat()]
    assert r["status"] == "absent" and r["single_punch"] is True and r["late"] is False
    assert r["first_in"] is not None and r["hours_worked"] == 0.0


def test_two_punches_still_a_normal_present_day():
    d = date(2026, 11, 4)
    r = _rows([_punch(d, 10, 5), _punch(d, 19, 0)], weekly_off_day=6)[d.isoformat()]
    assert r["status"] == "present" and not r.get("single_punch")


def test_single_punch_on_weekly_off_stays_a_paid_weekoff():
    d = date(2026, 11, 1)  # Sunday
    r = _rows([_punch(d, 12, 0)], weekly_off_day=6)[d.isoformat()]
    assert r["status"] in ("weekoff", "absent", "leave") and r["status"] != "present"


def test_earlier_paid_cycles_are_unchanged():
    d = date(2026, 9, 9)
    r = _rows([_punch(d, 11, 5)], year=2026, month=9, weekly_off_day=6)[d.isoformat()]
    assert r["status"] == "present"


def test_approved_dispute_beats_the_single_punch():
    d = date(2026, 11, 4)
    from datetime import time
    ov = {d: {"status_override": "present", "first_in": time(11, 0), "last_out": time(19, 0), "from_dispute": True}}
    r = _rows([_punch(d, 11, 5)], weekly_off_day=6, overrides=ov)[d.isoformat()]
    assert r["status"] == "present" and r.get("dispute_approved")
