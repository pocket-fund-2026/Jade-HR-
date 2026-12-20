from datetime import date, datetime, timezone

import payroll as pr
from config import IST
import pl_engine


def _row(leaves, punches=()):
    rows = pr.compute_daily_attendance(2026, 12, list(punches), 8.0, leaves=leaves, weekly_off_day=6, date_range=(date(2026, 12, 7), date(2026, 12, 11)),
                                       is_corporate=True, ot_eligible=False)
    return {r["date"]: r for r in rows}


def at(d, h, m=0):
    return datetime(2026, 12, d, h, m, tzinfo=IST).astimezone(timezone.utc)


def test_uncovered_leave_without_punches_reads_as_approved_leave_without_pay():
    r = _row({date(2026, 12, 8): pl_engine.UNCOVERED_LEAVE})["2026-12-08"]
    assert r["status"] == "leave" and r["leave_type"] == "unpaid" and r["approved_no_balance"] is True


def test_uncovered_leave_on_a_worked_day_is_paid_from_the_punches_as_before():
    r = _row({date(2026, 12, 8): pl_engine.UNCOVERED_LEAVE}, [at(8, 10), at(8, 19)])["2026-12-08"]
    assert r["status"] == "present" and not r.get("approved_no_balance")


def test_covered_paid_leave_is_unchanged():
    r = _row({date(2026, 12, 8): "paid"})["2026-12-08"]
    assert r["status"] == "leave" and r["leave_type"] == "paid" and not r.get("approved_no_balance")
