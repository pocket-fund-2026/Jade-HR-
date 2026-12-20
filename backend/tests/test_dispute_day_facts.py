"""Dispute reviewers see the day's records on the dispute itself (2026-12-20)."""
from datetime import datetime, timezone, timedelta

from config import IST
from routers import disputes


def _p(h, m, day="2026-12-10"):
    y, mo, d = map(int, day.split("-"))
    return datetime(y, mo, d, h, m, tzinfo=IST)


def test_punches_in_and_out_hours_and_late_flag():
    f = disputes._day_facts([_p(10, 42), _p(18, 10)], "2026-12-10", None, None)
    assert f["punches"] == ["10:42", "18:10"] and f["first_in"] == "10:42" and f["last_out"] == "18:10"
    assert f["worked_hours"] == 7.47 and f["late"] is True and f["leave"] is None and f["override"] is None


def test_single_punch_has_no_out_and_no_hours():
    f = disputes._day_facts([_p(9, 30)], "2026-12-10", None, None)
    assert f["punch_count"] == 1 and f["last_out"] is None and f["worked_hours"] is None and f["late"] is False


def test_no_punches_at_all():
    f = disputes._day_facts([], "2026-12-10", None, None)
    assert f["punch_count"] == 0 and f["punches"] == [] and f["first_in"] is None and f["late"] is False


def test_other_days_punches_are_ignored_but_after_midnight_tail_belongs_to_the_day():
    punches = [_p(18, 0, "2026-12-09"), _p(9, 40), _p(22, 0), _p(1, 15, "2026-12-11"), _p(9, 0, "2026-12-11")]
    f = disputes._day_facts(punches, "2026-12-10", None, None)
    assert f["punches"] == ["09:40", "22:00", "01:15"] and f["punch_count"] == 3


def test_leave_and_existing_correction_are_reported():
    leave = {"leave_type": "paid", "start_date": "2026-12-09", "end_date": "2026-12-11", "employee_id": "x"}
    override = {"status_override": "present", "first_in": "09:30:00", "last_out": "18:00:00", "note": "Approved dispute"}
    f = disputes._day_facts([], "2026-12-10", leave, override)
    assert f["leave"] == {"leave_type": "paid", "start_date": "2026-12-09", "end_date": "2026-12-11"}
    assert f["override"]["status_override"] == "present" and f["override"]["first_in"] == "09:30:00"


def test_many_punches_are_capped_but_counted():
    f = disputes._day_facts([_p(9, i) for i in range(30)], "2026-12-10", None, None)
    assert len(f["punches"]) == 12 and f["punch_count"] == 30


def _lv(status, s, e, t="paid", emp="E1"):
    return {"employee_id": emp, "status": status, "start_date": s, "end_date": e, "leave_type": t}


def test_leave_context_covering_pending_and_nearby():
    L = [_lv("approved", "2026-12-10", "2026-12-10"), _lv("pending", "2026-12-11", "2026-12-12"), _lv("approved", "2026-11-01", "2026-11-02"), _lv("approved", "2026-12-11", "2026-12-11", emp="OTHER")]
    on_10 = disputes._leave_context(L, "E1", "2026-12-10")
    assert on_10["covering"]["leave_type"] == "paid" and on_10["nearby"] == []
    on_11 = disputes._leave_context(L, "E1", "2026-12-11")
    assert on_11["covering"] is None and on_11["pending"]["end_date"] == "2026-12-12"
    assert [n["start_date"] for n in on_11["nearby"]] == ["2026-12-10"]          # the day before their approved leave; the other person's leave is ignored
    assert disputes._leave_context(L, "E1", "2026-12-25")["nearby"] == []          # too far away to be relevant


def test_day_facts_carries_the_leave_context():
    ctx = {"covering": None, "pending": {"leave_type": "paid", "start_date": "2026-12-11", "end_date": "2026-12-11"}, "nearby": [{"leave_type": "paid", "start_date": "2026-12-10", "end_date": "2026-12-10"}]}
    f = disputes._day_facts([], "2026-12-11", None, None, ctx)
    assert f["leave"] is None and f["leave_pending"]["start_date"] == "2026-12-11" and f["leave_nearby"][0]["start_date"] == "2026-12-10"
    assert disputes._day_facts([], "2026-12-11", None, None)["leave_nearby"] == []   # old callers unchanged
