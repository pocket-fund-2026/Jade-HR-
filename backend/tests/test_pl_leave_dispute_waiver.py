"""An approved "Leave marked wrongly" dispute gives the day's Paid Leave back (2026-12-20)."""
from datetime import date

import pl_engine as pe
from test_pl_engine import CONF, LEDGER

LEAVES = [("2026-12-01", "2026-12-03")]
H = date(2026, 12, 5)


def _fake_paged(disputes, overrides):
    def fake(table, columns, order, apply=lambda q: q, **kw):
        return {"hr_attendance_disputes": disputes, "hr_attendance_overrides": overrides}[table]
    return fake


def test_waived_day_costs_no_paid_leave_and_the_other_days_still_do():
    base = pe.simulate(CONF, LEDGER, LEAVES, H)
    waived = pe.simulate(CONF, LEDGER, LEAVES, H, exempt_days={date(2026, 12, 2)})
    assert base["balance"] == 5 and waived["balance"] == 6
    assert waived["covered"] == {date(2026, 12, 1), date(2026, 12, 3)}


def test_dispute_plus_present_correction_waives_the_day(monkeypatch):
    monkeypatch.setattr(pe, "fetch_all_paged", _fake_paged(
        [{"employee_id": "e1", "date": "2026-12-02"}],
        [{"employee_id": "e1", "date": "2026-12-02", "status_override": "present"}]))
    assert pe.waived_leave_days(None, H) == {"e1": {date(2026, 12, 2)}}


def test_dispute_without_a_correction_waives_nothing(monkeypatch):
    # e.g. settled after the pay cycle closed: paid as an arrear, no correction written
    monkeypatch.setattr(pe, "fetch_all_paged", _fake_paged([{"employee_id": "e1", "date": "2026-12-02"}], []))
    assert not pe.waived_leave_days(None, H)


def test_a_correction_with_no_leave_dispute_waives_nothing(monkeypatch):
    # manual attendance edits and other dispute types must never move a balance
    monkeypatch.setattr(pe, "fetch_all_paged", _fake_paged([], [{"employee_id": "e1", "date": "2026-12-02", "status_override": "present"}]))
    assert not pe.waived_leave_days(None, H)


def test_only_the_asked_employees_are_looked_at(monkeypatch):
    monkeypatch.setattr(pe, "fetch_all_paged", _fake_paged(
        [{"employee_id": "e1", "date": "2026-12-02"}, {"employee_id": "e2", "date": "2026-12-02"}],
        [{"employee_id": "e1", "date": "2026-12-02", "status_override": "present"},
         {"employee_id": "e2", "date": "2026-12-02", "status_override": "weekoff"}]))
    assert set(pe.waived_leave_days({"e2"}, H)) == {"e2"}


def test_lookup_failure_leaves_balances_unchanged(monkeypatch):
    def boom(*a, **k): raise RuntimeError("db down")
    monkeypatch.setattr(pe, "fetch_all_paged", boom)
    assert not pe.waived_leave_days(None, H)
