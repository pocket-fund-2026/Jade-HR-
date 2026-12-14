from datetime import date, datetime, timezone

import pl_engine
from payroll import compute_daily_attendance

LEDGER = [{"employee_id": "e", "amount": 5.0, "transaction_type": "credit", "remarks": "[LEDGER-IMPORT-2026] opening",
           "entry_date": "2026-01-01"}]
INFO = {"confirmation_date": "2026-01-01", "date_of_joining": "2025-01-01", "location": "Mumbai"}


def test_leave_on_closed_holiday_costs_no_pl():
    leave = [("2026-11-06", "2026-11-08")]
    base = pl_engine.simulate(INFO, LEDGER, leave, date(2026, 11, 30))
    ex = pl_engine.simulate(INFO, LEDGER, leave, date(2026, 11, 30), None, {date(2026, 11, 8)})
    assert sum(1 for e in base["events"] if e["kind"] == "leave") == 3
    assert sum(1 for e in ex["events"] if e["kind"] == "leave") == 2


def test_payroll_shows_leave_on_closed_holiday_as_holiday_for_corporate_only():
    d = date(2026, 11, 8)
    hol = {d: {"description": "Diwali", "day_type": "closed"}}
    kw = dict(leaves={d: "paid"}, holidays=hol, weekly_off_day=3, date_range=(d, d))
    corp = compute_daily_attendance(2026, 11, [], 8.0, is_corporate=True, **kw)[0]
    retail = compute_daily_attendance(2026, 11, [], 8.0, is_corporate=False, **kw)[0]
    assert corp["status"] == "holiday"
    assert retail["status"] == "leave"


def test_all_staff_store_retail_also_gets_the_holiday_not_leave():
    d = date(2026, 11, 8)
    hol = {d: {"description": "Diwali", "day_type": "closed"}}
    r = compute_daily_attendance(2026, 11, [], 8.0, is_corporate=False, holiday_all_staff=True, leaves={d: "paid"},
                                 holidays=hol, weekly_off_day=3, date_range=(d, d))[0]
    assert r["status"] == "holiday"


def test_closed_holidays_for_corporate_and_pedder_only():
    hols = [{"holiday_date": "2026-11-08", "day_type": "closed", "location": None}]
    f = pl_engine._closed_holidays_for
    assert f({"employee_category": "corporate", "location": "Madhu Estate, Mumbai"}, hols) == {date(2026, 11, 8)}
    assert f({"employee_category": "factory_retail", "location": "Pedder Road, Mumbai"}, hols) == {date(2026, 11, 8)}
    assert f({"employee_category": "factory_retail", "location": "Mehrauli (Ambawatta), Delhi"}, hols) == frozenset()
