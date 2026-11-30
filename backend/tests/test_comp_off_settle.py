from datetime import date

from routers import comp_off


def test_settle_item_and_request_shapes():
    it = comp_off.CompOffSettleItem(employee_code="14014", earned_date=date(2026, 10, 25), taken_date=date(2026, 10, 29), note="x")
    assert it.taken_date == date(2026, 10, 29)
    body = comp_off.CompOffSettle(items=[it])
    assert body.dry_run is True  # never writes unless asked


def test_settle_route_is_accounts_only():
    route = next(r for r in comp_off.router.routes if getattr(r, "path", "") == "/api/comp-off/settle")
    deps = [d.call.__name__ for d in route.dependant.dependencies]
    assert "require_accounts" in deps


def test_unsettle_is_accounts_only_and_dry_run_by_default():
    route = next(r for r in comp_off.router.routes if getattr(r, "path", "") == "/api/comp-off/unsettle")
    assert "require_accounts" in [d.call.__name__ for d in route.dependant.dependencies]
    assert comp_off.CompOffUnsettle(items=[]).dry_run is True
