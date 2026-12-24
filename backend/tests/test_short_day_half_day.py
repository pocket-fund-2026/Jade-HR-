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


def _sat(d, in_h, in_m, out_h, out_m, **kw):
    return compute_daily_attendance(2026, d.month, [_p(d, in_h, in_m), _p(d, out_h, out_m)], 8.0, weekly_off_day=6,
                                    date_range=(d, d), ot_eligible=False, **kw)


def test_saturday_5h_is_full_day_for_non_ot_staff_from_23_oct():
    """Vikas Rane 24 Oct 2026: 9:46-15:08 (5h22m) on a 10-3 Saturday is a full day, in every cycle from 23 Oct."""
    for d, h in ((date(2026, 10, 24), 15), (date(2026, 10, 31), 15), (date(2026, 11, 7), 15), (date(2026, 11, 14), 15),
                 (date(2026, 11, 21), 15), (date(2026, 11, 28), 15)):
        r = _day(_sat(d, 9, 46, h, 8), d.isoformat())
        assert r["status"] == "present" and not r.get("short_hours_half_day"), d


def test_saturday_under_5h_is_still_half_day():
    d = date(2026, 10, 24)
    r = _day(_sat(d, 10, 0, 14, 40), d.isoformat())
    assert r["status"] == "half_day" and r["short_hours_half_day"]


def test_saturday_5h_on_the_clock_is_full_day_even_if_seconds_short():
    """Laki Gupta 24 Oct 2026: 11:13:51-16:13:42 shows as 5h on the sheet; 9 seconds must not make it a half day."""
    d = date(2026, 10, 24)
    punches = [datetime(2026, 10, 24, 11, 13, 51, tzinfo=IST), datetime(2026, 10, 24, 16, 13, 42, tzinfo=IST)]
    for slot in (None, "Flexible"):
        r = _day(compute_daily_attendance(2026, 10, punches, 8.0, weekly_off_day=6, date_range=(d, d),
                                          ot_eligible=False, time_slot=slot), d.isoformat())
        assert r["status"] == "present" and not r.get("short_hours_half_day"), slot
    short = [punches[0], datetime(2026, 10, 24, 16, 12, 0, tzinfo=IST)]  # 4h58m is still a half day
    r = _day(compute_daily_attendance(2026, 10, short, 8.0, weekly_off_day=6, date_range=(d, d), ot_eligible=False),
             d.isoformat())
    assert r["status"] == "half_day"


def test_saturday_before_23_oct_untouched():
    d = date(2026, 10, 17)
    assert _day(_sat(d, 10, 0, 14, 0), d.isoformat())["status"] == "present"  # no short-day rule before 23 Oct


def test_saturday_ot_eligible_keeps_6h_rule():
    d = date(2026, 10, 24)
    r = _day(compute_daily_attendance(2026, 10, [_p(d, 9, 46), _p(d, 15, 8)], 8.0, weekly_off_day=6,
                                      date_range=(d, d), ot_eligible=True), d.isoformat())
    assert r["status"] == "half_day"


# Saturday, non-OT: 10:00-3:00. Hours are counted from the first punch, so a 10:05 arrival who stays to 3:00 clocks 4h55 and
# used to be a half day although on time and present the whole shift (HR, 20 Dec 2026: "even if they worked the full day").
SAT = date(2026, 12, 12)


def test_saturday_arriving_inside_grace_and_staying_to_3pm_is_a_full_day():
    for in_h, in_m in ((10, 5), (10, 11), (10, 20)):
        r = _day(_sat(SAT, in_h, in_m, 15, 0), SAT.isoformat())
        assert r["status"] == "present" and not r.get("short_hours_half_day"), (in_h, in_m)


def test_saturday_arriving_after_grace_is_still_a_half_day_if_under_5h():
    r = _day(_sat(SAT, 10, 21, 15, 0), SAT.isoformat())
    assert r["status"] == "half_day" and r["short_hours_half_day"]


def test_saturday_on_time_but_leaving_before_3pm_is_still_a_half_day():
    for out_h, out_m in ((14, 40), (14, 59)):
        assert _day(_sat(SAT, 10, 0, out_h, out_m), SAT.isoformat())["status"] == "half_day", (out_h, out_m)


def test_saturday_late_arrival_who_stays_to_the_end_is_not_also_penalised_by_hours_on_other_slots():
    r = _day(_sat(SAT, 10, 10, 15, 0, time_slot="11:00 AM – 8:00 PM"), SAT.isoformat())
    assert r["status"] == "present"


def test_saturday_ot_eligible_staff_keep_the_6h_rule():
    r = _day(compute_daily_attendance(2026, 12, [_p(SAT, 10, 5), _p(SAT, 15, 0)], 8.0, weekly_off_day=6,
                                      date_range=(SAT, SAT), ot_eligible=True), SAT.isoformat())
    assert r["status"] == "half_day"


def test_weekday_rule_is_untouched_by_the_saturday_fix():
    fri = date(2026, 12, 11)
    r = _day(compute_daily_attendance(2026, 12, [_p(fri, 10, 5), _p(fri, 15, 0)], 8.0, weekly_off_day=6,
                                      date_range=(fri, fri), ot_eligible=False), fri.isoformat())
    assert r["status"] == "half_day"
