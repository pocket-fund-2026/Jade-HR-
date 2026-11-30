from routers import payroll as pr
from routers import tds_admin


def test_manual_tds_wins_over_the_projection():
    emp = {"id": "e1"}
    decl = {"regime": "new", "_tds_override": 12345.678}
    assert pr._monthly_tds(emp, 2026, 11, decl) == 12345.68


def test_zero_is_a_valid_manual_tds():
    assert pr._monthly_tds({"id": "e1"}, 2026, 11, {"regime": "new", "_tds_override": 0}) == 0.0


def test_without_an_override_the_projection_is_used():
    v = pr._monthly_tds({"id": "e1", "basic": 0}, 2026, 11, {"regime": "new"})
    assert isinstance(v, float)


def test_every_tds_route_is_accounts_only():
    for r in tds_admin.router.routes:
        deps = [d.call.__name__ for d in r.dependant.dependencies]
        assert "require_accounts" in deps, r.path


def test_latest_workflow_entry_wins_and_cleared_returns_to_projection(monkeypatch):
    rows = [
        {"id": 1, "employee_id": "e1", "action": "set", "basis": {"year": 2026, "month": 11, "amount": 5000}, "note": "first"},
        {"id": 2, "employee_id": "e1", "action": "set", "basis": {"year": 2026, "month": 11, "amount": 7000}, "note": "second"},
        {"id": 3, "employee_id": "e2", "action": "set", "basis": {"year": 2026, "month": 11, "amount": 100}, "note": ""},
        {"id": 4, "employee_id": "e2", "action": "cleared", "basis": {"year": 2026, "month": 11}, "note": ""},
        {"id": 5, "employee_id": "e3", "action": "set", "basis": {"year": 2026, "month": 10, "amount": 9}, "note": ""},
    ]
    monkeypatch.setattr(pr, "fetch_all_paged", lambda *a, **k: rows)
    state = pr._tds_override_state(2026, 11)
    assert state == {"e1": {"amount": 7000.0, "note": "second"}}
    assert pr._fetch_tds_overrides(2026, 11) == {"e1": 7000.0}
