"""Owner, 23 Dec 2026: anyone can apply whatever their balance. 8 days with 6 Paid Leave left = 6 paid, 2 deducted."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pl_engine as pe
from payroll import compute_monthly_summary

IST = ZoneInfo("Asia/Kolkata")
CONF = {"confirmation_date": "2024-01-01", "date_of_joining": "2023-10-01", "location": "Madhu Estate, Mumbai"}
EMP = {"id": "e", "employee_code": "1", "first_name": "A", "last_name": "B", "basic": 30000, "hra": 15000, "conveyance": 0,
       "standard_hours_per_day": 8, "weekly_off_day": 6, "employee_category": "corporate", "location": "Madhu Estate, Mumbai",
       "ot_applicable": False, "time_slot": "10:00 AM – 7:00 PM", "date_of_joining": "2023-10-01"}


def _month(balance, start, end):
    # 2 more are credited on 10 Dec by the engine, so the ledger holds balance - 2 before that.
    ledger = [{"amount": balance - 2, "entry_date": "2026-11-10", "remarks": pe.LEDGER_IMPORT_TAG + " Opening balance"}]
    sim = pe.simulate(CONF, ledger, [(start.isoformat(), end.isoformat())], date(2026, 12, 22))
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    leaves = {d: ("paid" if d in sim["covered"] else pe.UNCOVERED_LEAVE) for d in days}
    punches, d = [], date(2026, 11, 23)
    while d <= date(2026, 12, 22):
        if d.weekday() != 6 and d not in leaves:
            punches += [datetime(d.year, d.month, d.day, 9, 55, tzinfo=IST), datetime(d.year, d.month, d.day, 19, 5, tzinfo=IST)]
        d += timedelta(days=1)
    return sim, compute_monthly_summary(EMP, 2026, 12, punches, leaves=leaves)


def test_eight_days_applied_with_six_left_pays_six_and_deducts_two():
    # Thu 10 Dec to Thu 17 Dec
    sim, s = _month(6, date(2026, 12, 10), date(2026, 12, 17))
    assert (len(sim["covered"]), len(sim["uncovered"]), sim["balance"]) == (6, 2, 0)
    _, full = _month(8, date(2026, 12, 10), date(2026, 12, 17))
    assert full["without_pay_days"] == 0
    assert s["without_pay_days"] == 2
    assert full["paid_days"] - s["paid_days"] == 2
