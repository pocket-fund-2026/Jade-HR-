from datetime import date

import pl_engine


def _info():
    return {"confirmation_date": "2026-01-01", "date_of_joining": "2025-01-01", "location": "Ahmedabad"}


def _ledger(amount):
    return [{"employee_id": "e", "amount": amount, "transaction_type": "credit", "remarks": "[LEDGER-IMPORT-2026] opening",
             "entry_date": "2026-01-01"}]


def test_half_day_draws_half_a_pl_when_covered():
    r = pl_engine.simulate(_info(), _ledger(3.0), [], date(2026, 12, 12), ["2026-12-05"])
    assert date(2026, 12, 5) in r["half_covered"]
    ev = [e for e in r["events"] if e["kind"] == "leave_half"]
    assert len(ev) == 1 and ev[0]["amount"] == -0.5


def test_half_day_not_covered_without_balance():
    r = pl_engine.simulate(_info(), [], [], date(2026, 12, 12), ["2026-12-05"])
    assert r["half_covered"] == set()
    assert not [e for e in r["events"] if e["kind"] == "leave_half"]


def test_strip_turns_covered_half_day_into_paid(monkeypatch):
    sim = {"e": {"uncovered": set(), "half_covered": {date(2026, 12, 5)}}}
    monkeypatch.setattr(pl_engine, "simulate_for", lambda *a, **k: sim)
    days = {date(2026, 12, 5): "half_day", date(2026, 12, 6): "half_day"}
    pl_engine.strip_uncovered_leave({"e": days}, date(2026, 12, 12), ["e"])
    assert days[date(2026, 12, 5)] == "paid" and days[date(2026, 12, 6)] == "half_day"
