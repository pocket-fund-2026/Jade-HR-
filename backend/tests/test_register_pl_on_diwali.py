"""Laki 2026-12-24 (14728, 10 Nov): the loaded Oct-Nov register marked Diwali as PL. Diwali 9/10 Nov is a paid
holiday for everyone, so the day shows as Holiday, keeping the sheet's credit so the closed cycle pays the same."""
from datetime import date

from payroll import compute_daily_attendance
from routers.payroll import _register_override


def _reg(shift, credit, d):
    return _register_override({
        "shift_code": shift, "first_in": None, "last_out": None, "credit": credit, "late_count": None,
        "work_hours": 0, "ot_hours": 0, "created_at": "2026-11-30T10:00:00+00:00", "date": d.isoformat(),
    })


def _row(shift, credit, d):
    rows = compute_daily_attendance(2026, 11, [], 8.0, overrides={d: _reg(shift, credit, d)}, date_range=(d, d))
    return rows[0]


def test_register_pl_on_diwali_shows_as_holiday_with_same_credit():
    r = _row("PL", 1.0, date(2026, 11, 10))
    assert r["status"] == "holiday"
    assert r.get("leave_type") is None
    assert r["register_credit"] == 1.0  # same pay as the PL day; the cycle stays in register mode


def test_register_pl_on_an_ordinary_day_is_unchanged():
    r = _row("PL", 1.0, date(2026, 11, 12))
    assert r["status"] == "leave" and r["leave_type"] == "paid" and r["register_credit"] == 1.0


def test_stripped_register_pl_on_diwali_is_left_alone():
    # A PL day the ledger could not cover (credit removed) is not lifted here, so a paid cycle's pay never moves.
    r = _row("PL", 0.0, date(2026, 11, 10))
    assert r["status"] != "holiday"
