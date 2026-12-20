from datetime import date

import pytest
from fastapi import HTTPException

import dispute_rules as r
from routers import disputes
from tests.fakedb import FakeDb

D = date


def test_split_leave_range_around_the_day():
    assert disputes.split_leave_range(D(2026, 12, 1), D(2026, 12, 1), D(2026, 12, 1)) == (None, None)
    assert disputes.split_leave_range(D(2026, 12, 1), D(2026, 12, 3), D(2026, 12, 1)) == (None, (D(2026, 12, 2), D(2026, 12, 3)))
    assert disputes.split_leave_range(D(2026, 12, 1), D(2026, 12, 3), D(2026, 12, 3)) == ((D(2026, 12, 1), D(2026, 12, 2)), None)
    assert disputes.split_leave_range(D(2026, 12, 1), D(2026, 12, 5), D(2026, 12, 3)) == ((D(2026, 12, 1), D(2026, 12, 2)), (D(2026, 12, 4), D(2026, 12, 5)))


def test_worked_half_is_an_outcome_and_needs_proof():
    assert "worked_half" in r.LEAVE_OUTCOMES and r.leave_outcome_problem("leave", "worked_half") is None
    assert r.needs_proof("leave", "worked_half")
    assert "worked_half" in disputes.OUTCOMES_WITHOUT_ATTENDANCE_EDIT      # no present override: the leave itself changes


def _setup(monkeypatch, start, end, leave_type="paid"):
    cover = {"id": "L1", "employee_id": "e1", "leave_type": leave_type, "start_date": start, "end_date": end, "status": "approved",
             "reason": "fever", "resolved_by": "m1", "resolved_at": "2026-12-01T00:00:00+00:00"}
    db = FakeDb(hr_leave_requests=[cover], hr_attendance_disputes=[{"id": "d1"}])
    monkeypatch.setattr(disputes, "supabase", db)
    monkeypatch.setattr(disputes, "_covering_leave", lambda eid, day: dict(cover) if db.tables["hr_leave_requests"] else None)
    return db


DISPUTE = {"id": "d1", "employee_id": "e1", "date": "2026-12-03", "reason": "worked till lunch", "issue_type": "leave", "leave_outcome": "worked_half"}


def test_single_day_leave_becomes_one_half_day(monkeypatch):
    db = _setup(monkeypatch, "2026-12-03", "2026-12-03")
    out = disputes._apply_leave_outcome(DISPUTE, {"id": "hr1"}, "hr", "ok")
    rows = db.tables["hr_leave_requests"]
    assert [x["leave_type"] for x in rows] == ["half_day"] and rows[0]["start_date"] == "2026-12-03"
    assert rows[0]["half_day_session"] == "first" and out["leave_request_id"] == rows[0]["id"]
    assert db.tables["hr_attendance_disputes"][0]["leave_request_id"] == rows[0]["id"]


def test_middle_of_a_multi_day_leave_splits_it(monkeypatch):
    db = _setup(monkeypatch, "2026-12-01", "2026-12-05")
    disputes._apply_leave_outcome(DISPUTE, {"id": "hr1"}, "hr", "ok")
    spans = sorted((x["leave_type"], x["start_date"], x["end_date"]) for x in db.tables["hr_leave_requests"])
    assert spans == [("half_day", "2026-12-03", "2026-12-03"), ("paid", "2026-12-01", "2026-12-02"), ("paid", "2026-12-04", "2026-12-05")]


def test_first_day_of_a_range_trims_the_start(monkeypatch):
    db = _setup(monkeypatch, "2026-12-03", "2026-12-05")
    disputes._apply_leave_outcome(DISPUTE, {"id": "hr1"}, "hr", "ok")
    spans = sorted((x["leave_type"], x["start_date"], x["end_date"]) for x in db.tables["hr_leave_requests"])
    assert spans == [("half_day", "2026-12-03", "2026-12-03"), ("paid", "2026-12-04", "2026-12-05")]


def test_precheck_refuses_without_paid_leave(monkeypatch):
    monkeypatch.setattr(disputes, "_covering_leave", lambda eid, day: None)
    with pytest.raises(HTTPException) as e:
        disputes._precheck_leave_outcome(DISPUTE)
    assert "no approved leave" in e.value.detail
    monkeypatch.setattr(disputes, "_covering_leave", lambda eid, day: {"leave_type": "comp_off"})
    with pytest.raises(HTTPException):
        disputes._precheck_leave_outcome(DISPUTE)
    monkeypatch.setattr(disputes, "_covering_leave", lambda eid, day: {"leave_type": "paid"})
    disputes._precheck_leave_outcome(DISPUTE)


def test_failure_midway_leaves_the_original_leave_alone(monkeypatch):
    db = _setup(monkeypatch, "2026-12-01", "2026-12-05")
    real = db.table
    def table(name):
        q = real(name)
        if name == "hr_leave_requests":
            orig = q.update
            q.update = lambda row: (_ for _ in ()).throw(RuntimeError("db down"))
        return q
    monkeypatch.setattr(db, "table", table)
    with pytest.raises(RuntimeError):
        disputes._apply_leave_outcome(DISPUTE, {"id": "hr1"}, "hr", "ok")
    rows = db.tables["hr_leave_requests"]
    assert [(x["id"], x["start_date"], x["end_date"]) for x in rows] == [("L1", "2026-12-01", "2026-12-05")]
