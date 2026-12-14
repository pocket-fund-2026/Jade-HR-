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
