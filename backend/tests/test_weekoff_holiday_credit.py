from datetime import date, timedelta

from payroll import _apply_weekly_off_earning_rule


def week(statuses, sunday=date(2026, 11, 15)):
    """statuses = the 6 days before the Sunday, oldest first; returns rows incl. the Sunday."""
    rows = [{"date": (sunday - timedelta(days=6 - i)).isoformat(), "status": s} for i, s in enumerate(statuses)]
    rows.append({"date": sunday.isoformat(), "status": "weekoff"})
    return rows


def test_dhananjay_diwali_week_sunday_stays_weekoff():
    # Mon/Tue Diwali holidays, Wed/Thu absent, Fri/Sat present
    rows = week(["holiday", "holiday", "absent", "absent", "present", "present"])
    _apply_weekly_off_earning_rule(rows)
    assert rows[-1]["status"] == "weekoff"


def test_two_present_and_no_holiday_is_still_forfeited():
    rows = week(["absent", "absent", "absent", "absent", "present", "present"])
    _apply_weekly_off_earning_rule(rows)
    assert rows[-1]["status"] == "absent" and rows[-1]["weekoff_forfeited"]


def test_one_holiday_one_present_not_enough():
    rows = week(["holiday", "absent", "absent", "absent", "present", "absent"])
    _apply_weekly_off_earning_rule(rows)
    assert rows[-1]["status"] == "absent"


def _pl(rows, idx):
    for i in idx:
        rows[i]["status"], rows[i]["leave_type"] = "leave", "paid"


def test_kailash_pl_plus_diwali_holidays_covers_the_sunday():
    rows = week(["holiday", "holiday", "leave", "leave", "leave", "leave"])
    _pl(rows, [2, 3, 4, 5])
    _apply_weekly_off_earning_rule(rows)
    assert rows[-1]["status"] == "leave" and rows[-1]["leave_type"] == "paid"


def test_pl_and_holiday_week_with_one_absent_day_is_still_forfeited():
    rows = week(["holiday", "holiday", "absent", "leave", "leave", "leave"])
    _pl(rows, [3, 4, 5])
    _apply_weekly_off_earning_rule(rows)
    assert rows[-1]["status"] == "absent" and rows[-1]["weekoff_forfeited"]


def test_nuha_four_pl_two_worked_days_earns_the_sunday():
    rows = week(["present", "present", "leave", "leave", "leave", "leave"])
    _pl(rows, [2, 3, 4, 5])
    _apply_weekly_off_earning_rule(rows)
    assert rows[-1]["status"] == "weekoff"
