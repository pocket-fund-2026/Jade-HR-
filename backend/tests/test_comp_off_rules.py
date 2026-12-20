from datetime import date, datetime, timedelta, timezone

import comp_off_rules as c
from config import IST


def at(d, h, m=0): return datetime(d.year, d.month, d.day, h, m, tzinfo=IST).astimezone(timezone.utc)


D = date(2026, 12, 8)


def test_a_half_day_of_work_blocks_comp_off_that_day():
    w = c.worked_days([at(D, 10), at(D, 14)], D, D)
    assert w == {D: 4.0} and "Comp-Off covers a full day off only" in c.worked_day_problem(w)


def test_no_punches_means_comp_off_is_fine():
    assert c.worked_days([], D, D) == {} and c.worked_day_problem({}) is None


def test_a_single_stray_punch_or_under_an_hour_is_not_work():
    assert c.worked_days([at(D, 10)], D, D) == {}
    assert c.worked_days([at(D, 10), at(D, 10, 30)], D, D) == {}


def test_only_days_inside_the_requested_range_count():
    other = D + timedelta(days=3)
    assert c.worked_days([at(other, 10), at(other, 18)], D, D) == {}


def test_after_midnight_finish_belongs_to_the_previous_day():
    assert c.worked_days([at(D, 18), at(D + timedelta(days=1), 1)], D, D) == {D: 7.0}


def test_message_lists_each_worked_day():
    msg = c.worked_day_problem({D: 4.0, D + timedelta(days=1): 8.0})
    assert "08 Dec (4 h)" in msg and "09 Dec (8 h)" in msg
