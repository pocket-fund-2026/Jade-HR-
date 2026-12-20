from datetime import date, timedelta

from payroll import _apply_weekly_off_earning_rule

NEW = date(2026, 12, 6)       # a Sunday inside the open cycle (rule applies)
OLD = date(2026, 11, 15)      # a Sunday in a paid cycle (rule does not apply)


def week(spec, sunday=NEW):
    """spec = 6 items, oldest first: a status, or (status, leave_type)."""
    rows = []
    for i, s in enumerate(spec):
        st, lt = s if isinstance(s, tuple) else (s, None)
        r = {"date": (sunday - timedelta(days=6 - i)).isoformat(), "status": st}
        if lt:
            r["leave_type"] = lt
        rows.append(r)
    rows.append({"date": sunday.isoformat(), "status": "weekoff"})
    return rows


def sunday(spec, d=NEW):
    rows = week(spec, d)
    _apply_weekly_off_earning_rule(rows)
    return rows[-1]


PL, CO, UN = ("leave", "paid"), ("leave", "comp_off"), ("leave", "unpaid")


def test_four_paid_leave_and_two_absent_still_earns_the_sunday():
    assert sunday([PL, PL, PL, PL, "absent", "absent"])["status"] == "weekoff"


def test_four_comp_off_and_two_worked_earns_the_sunday():
    assert sunday([CO, CO, CO, CO, "present", "present"])["status"] == "weekoff"


def test_all_comp_off_week_earns_the_sunday():
    assert sunday([CO] * 6)["status"] == "weekoff"


def test_mixed_paid_days_and_holidays_earn_it():
    assert sunday([PL, CO, "holiday", "holiday", "absent", "absent"])["status"] == "weekoff"


def test_special_leave_counts_too():
    assert sunday([("leave", "maternity")] * 3 + ["absent"] * 3)["status"] == "weekoff"


def test_unpaid_leave_and_plain_absence_never_count():
    r = sunday([UN, UN, UN, UN, "absent", "absent"])
    assert r["status"] == "absent" and r["weekoff_forfeited"]
    r = sunday([PL, UN, UN, "absent", "absent", "present"])           # 1 paid + 1 worked = 2 paid/attended days only
    assert r["status"] == "absent"


def test_two_paid_days_and_four_absences_is_still_forfeited():
    assert sunday([PL, PL, "absent", "absent", "absent", "absent"])["status"] == "absent"


def test_approved_half_day_leave_counts_as_a_paid_day():
    assert sunday([("half_day", "half_day"), "present", "present", "absent", "absent", "absent"])["status"] == "weekoff"
    assert sunday([("half_day", None), "present", "absent", "absent", "absent", "absent"])["status"] == "absent"   # a short-hours half day is not leave


def test_cycles_before_the_effective_date_are_not_re_judged():
    assert sunday([PL, PL, PL, PL, "absent", "absent"], OLD)["status"] == "absent"


def test_existing_rules_unchanged_for_the_all_pl_week():
    r = sunday([PL] * 6)
    assert r["status"] == "leave" and r["leave_type"] == "paid"
