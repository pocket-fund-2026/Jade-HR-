from datetime import datetime

import dispute_hint as h
from config import IST


def at(hh, mm, day=9):
    return datetime(2026, 12, day, hh, mm, tzinfo=IST)


D = {"id": "d1", "date": "2026-12-09", "status": "pending"}


def hint(kind, punches, **kw):
    return h.suggest({**D, "issue_type": kind, **kw.pop("fields", {})}, punches, kw.pop("leave", False), kw.pop("others", []), kw.pop("photos", 0), kw.pop("cctv", 0))


def test_missed_out_single_punch_supports():
    r = hint("missed_clock_out", [at(9, 58)], fields={"claimed_out": "19:00:00"}, photos=2)
    assert r["verdict"] == "supports" and "Only one punch" in r["reasons"][0] and "2 photos" in r["reasons"][-1]


def test_missed_out_no_punches_needs_a_look():
    assert hint("missed_clock_out", [])["verdict"] == "check"


def test_late_claim_contradicted_by_punch():
    assert hint("late_coming", [at(10, 34)])["verdict"] == "against"
    assert hint("late_coming", [at(9, 55)])["verdict"] == "supports"
    assert hint("late_coming", [at(10, 10)])["verdict"] == "check"


def test_night_punch_after_midnight_counts_for_the_day():
    r = hint("missed_clock_out", [at(21, 0), at(0, 30, day=10)], fields={"claimed_out": "23:50:00"})
    assert "last punch 12:30 AM" in r["reasons"][0] and r["verdict"] == "supports"


def test_leave_and_duplicate_downgrade_to_check():
    assert hint("missed_clock_in", [at(12, 30)], fields={"claimed_in": "10:00:00"}, leave=True)["verdict"] == "check"
    assert hint("both", [at(10, 0), at(18, 0)], others=[{"id": "d2", "date": "2026-12-09", "status": "approved"}])["verdict"] == "check"


def test_proof_line():
    assert hint("other", [at(10, 0)])["reasons"][-1] == "No proof files attached"
    assert "1 CCTV clip" in hint("other", [at(10, 0)], cctv=1)["reasons"][-1]
