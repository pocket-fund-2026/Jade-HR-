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
