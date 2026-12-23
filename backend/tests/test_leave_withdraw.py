import pytest
from datetime import date, timedelta
from fastapi import HTTPException

from tests.fakedb import FakeDb
from routers import leave
from models import LeaveResolve

HR = {"id": "hr1", "role": "hr"}


def mk(status="approved", typ="paid", start=None):
    start = start or (date.today() + timedelta(days=3)).isoformat()
    return FakeDb(hr_leave_requests=[{"id": "L1", "employee_id": "e1", "leave_type": typ, "start_date": start, "end_date": start, "status": status}])


@pytest.fixture(autouse=True)
def patch(monkeypatch):
    monkeypatch.setattr(leave, "record_step", lambda *a, **k: None)


def run(db, monkeypatch, note="applied by mistake"):
    monkeypatch.setattr(leave, "supabase", db)
    return leave.withdraw_approved_leave("L1", LeaveResolve(action="withdraw", admin_note=note), HR)


def test_withdraw_approved_becomes_rejected_with_reason(monkeypatch):
    db = mk()
    out = run(db, monkeypatch)
    row = db.tables["hr_leave_requests"][0]
    assert out["ok"] and row["status"] == "rejected" and row["admin_note"] == "Withdrawn by HR: applied by mistake" and row["resolved_by"] == "hr1"


def test_reason_required_and_only_approved(monkeypatch):
    with pytest.raises(HTTPException) as e:
        run(mk(), monkeypatch, note="x")
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        run(mk(status="pending"), monkeypatch)
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:
        run(mk(status="rejected"), monkeypatch)
    assert e.value.status_code == 409


def test_comp_off_withdraw_restores_the_credit(monkeypatch):
    db = mk(typ="comp_off")
    db.tables["hr_comp_off_ledger"] = [
        {"id": "C1", "employee_id": "e1", "units": 1.0, "status": "used", "used_in_leave_request_id": "L1",
         "expiry_date": (date.today() + timedelta(days=30)).isoformat()},
        {"id": "C2", "employee_id": "e1", "units": 1.0, "status": "used", "used_in_leave_request_id": "OTHER",
         "expiry_date": (date.today() + timedelta(days=30)).isoformat()},
    ]
    out = run(db, monkeypatch)
    c1, c2 = db.tables["hr_comp_off_ledger"]
    assert out["comp_off_restored"] == 1
    assert c1["status"] == "available" and c1["used_in_leave_request_id"] is None
    assert c2["status"] == "used" and c2["used_in_leave_request_id"] == "OTHER"


def test_closed_cycle_is_reported(monkeypatch):
    out = run(mk(start="2026-10-28"), monkeypatch)
    assert out["closed_cycle"] is True and "arrear" in out["note"]


def test_pl_warning_names_uncovered_days(monkeypatch):
    d = date.today()
    monkeypatch.setattr(leave.pl_engine, "simulate_for", lambda ids, h: {"e1": {"uncovered": {d}}})
    msg = leave._pl_coverage_warning({"id": "L1", "employee_id": "e1", "leave_type": "paid", "start_date": d.isoformat(), "end_date": d.isoformat()})
    assert "unpaid leave" in msg and d.strftime("%d %b") in msg
    monkeypatch.setattr(leave.pl_engine, "simulate_for", lambda ids, h: {"e1": {"uncovered": set()}})
    assert leave._pl_coverage_warning({"id": "L1", "employee_id": "e1", "leave_type": "paid", "start_date": d.isoformat(), "end_date": d.isoformat()}) is None
    assert leave._pl_coverage_warning({"id": "L1", "employee_id": "e1", "leave_type": "half_day", "start_date": d.isoformat(), "end_date": d.isoformat()}) is None
