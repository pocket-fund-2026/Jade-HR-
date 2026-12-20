from datetime import date

import pytest
from fastapi import HTTPException

import dispute_rules as r
import pl_engine
from routers import disputes


def test_leave_dispute_must_name_an_outcome():
    assert r.leave_outcome_problem("leave", "")
    assert r.leave_outcome_problem("leave", "free_money")
    for o in r.LEAVE_OUTCOMES:
        assert r.leave_outcome_problem("leave", o) is None
    assert r.leave_outcome_problem("both", "") is None


def test_only_the_worked_outcome_needs_proof():
    assert r.needs_proof("leave", "worked")
    assert not r.needs_proof("leave", "holiday") and not r.needs_proof("leave", "comp_off") and not r.needs_proof("leave", "manager_approved")
    assert r.proof_problem("leave", "", has_image=False, has_cctv=False, has_geotag=False, leave_outcome="worked")
    assert r.proof_problem("leave", "cctv", has_image=False, has_cctv=True, has_geotag=False, leave_outcome="worked") is None
    assert r.proof_problem("leave", "", has_image=False, has_cctv=False, has_geotag=False, leave_outcome="holiday") is None


def test_holiday_outcome_refused_when_not_on_the_holiday_list(monkeypatch):
    from routers import leave
    monkeypatch.setattr(disputes, "_employee_row", lambda eid: {"id": eid, "location": "x"})
    monkeypatch.setattr(leave, "_comp_off_holidays", lambda e: {})
    d = {"issue_type": "leave", "leave_outcome": "holiday", "employee_id": "e1", "date": "2026-12-04"}
    with pytest.raises(HTTPException) as e:
        disputes._precheck_leave_outcome(d)
    assert "holiday list" in e.value.detail
    disputes._precheck_leave_outcome({**d, "date": "2026-11-10"})                       # all-staff Diwali is fine
    monkeypatch.setattr(leave, "_comp_off_holidays", lambda e: {date(2026, 12, 4): "x"})
    disputes._precheck_leave_outcome(d)                                                 # on the list: fine
    disputes._precheck_leave_outcome({**d, "leave_outcome": ""})                        # old disputes: no check


def test_comp_off_outcome_refused_without_balance(monkeypatch):
    from routers import leave
    monkeypatch.setattr(disputes, "_employee_row", lambda eid: {"id": eid})
    monkeypatch.setattr(leave, "_validate_comp_off_dates", lambda emp, a, b, rid=None: None)
    monkeypatch.setattr(leave, "_comp_off_available", lambda eid, on=None: 0.5)
    d = {"issue_type": "leave", "leave_outcome": "comp_off", "employee_id": "e1", "date": "2026-12-04"}
    with pytest.raises(HTTPException) as e:
        disputes._precheck_leave_outcome(d)
    assert "no available Comp-Off" in e.value.detail
    monkeypatch.setattr(leave, "_comp_off_available", lambda eid, on=None: 1.0)
    disputes._precheck_leave_outcome(d)


def test_waived_leave_day_gets_its_own_ledger_line_and_no_charge():
    info = {"confirmation_date": "2026-01-01", "date_of_joining": "2025-01-01", "location": "Mumbai"}
    ledger = [{"entry_date": "2026-12-01", "amount": 5, "remarks": "opening", "transaction_type": "credit"}]
    day = date(2026, 12, 11)
    with_waiver = pl_engine.simulate(info, ledger, [("2026-12-11", "2026-12-11")], date(2026, 12, 20), waived_days=frozenset({day}), exempt_days=frozenset({day}))
    without = pl_engine.simulate(info, ledger, [("2026-12-11", "2026-12-11")], date(2026, 12, 20))
    line = [e for e in with_waiver["events"] if e["kind"] == "dispute_waiver"]
    assert len(line) == 1 and line[0]["amount"] == 0.0 and "not charged" in line[0]["desc"]
    assert round(without["balance"] - with_waiver["balance"], 2) == -1.0     # without the ruling the day costs 1.0 PL
    assert not [e for e in with_waiver["events"] if e["kind"] == "leave"]
