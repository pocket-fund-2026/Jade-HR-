from datetime import date, datetime, timezone

from config import IST
from payroll import compute_daily_attendance


def _p(d, h, m=0):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=IST).astimezone(timezone.utc)


def _day(rows, d):
    return next(r for r in rows if r["date"] == d)


def _run(d, out_h, out_m, **kw):
    return compute_daily_attendance(2026, 11, [_p(d, 11, 17), _p(d, out_h, out_m)], 8.0, weekly_off_day=6,
                                    date_range=(d, d), **kw)


def test_komal_7_nov_4h40_is_half_day_not_full():
    r = _day(_run(date(2026, 11, 7), 15, 57), "2026-11-07")
    assert r["status"] == "half_day" and r["short_hours_half_day"] and r["hours_worked"] < 6


def test_full_shift_stays_present():
    assert _day(_run(date(2026, 11, 6), 19, 30), "2026-11-06")["status"] == "present"


def test_short_day_before_effective_date_unchanged():
    assert _day(_run(date(2026, 10, 20), 15, 57), "2026-10-20")["status"] == "present"


def test_worked_weekly_off_not_downgraded():
    assert _day(_run(date(2026, 11, 8), 15, 0), "2026-11-08")["status"] == "present"


def test_choti_diwali_open_till_4pm_is_full_day_for_everyone_who_worked():
    """7 Nov 2026 was a company-policy half day (store open till 4pm): whoever worked it is paid a full day at every store."""
    d = date(2026, 11, 7)
    hol = {d: {"description": "(Choti Diwali)", "day_type": "open_till_4pm"}}
    assert _day(_run(d, 15, 57, holidays=hol), "2026-11-07")["status"] == "present"
    assert _day(_run(d, 15, 57, holidays=hol, holiday_all_staff=True), "2026-11-07")["status"] == "present"


def test_closed_holiday_work_not_downgraded():
    d = date(2026, 11, 9)
    hol = {d: {"description": "Diwali", "day_type": "closed"}}
    assert _day(_run(d, 15, 0, holidays=hol), "2026-11-09")["status"] != "half_day"
