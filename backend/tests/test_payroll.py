import pytest
from datetime import date, datetime, time, timezone

from config import IST
from payroll import (
    apply_late_coming_policy_v3,
    FLEXIBLE_TIME_SLOT,
    LATE_POLICY_V2_EFFECTIVE,
    apply_late_coming_policy,
    compute_daily_attendance,
    compute_monthly_summary,
    days_in_month,
    fy_quarter_for_month,
    group_punches_by_day,
    late_card_status,
    late_policy_params,
    pay_period_bounds,
    quarter_month_labels,
)

EMPLOYEE = {
    "id": "emp-1",
    "employee_code": "E001",
    "first_name": "Sarita",
    "last_name": "",
    "location": "Madhu Estate, Mumbai",
    "basic": 16000,
    "hra": 9600,
    "conveyance": 1200,
    "standard_hours_per_day": 8,
    "weekly_off_day": 6,  # Sunday
}

CORPORATE_EMPLOYEE = {**EMPLOYEE, "id": "emp-2", "employee_code": "E002", "employee_category": "corporate"}


def test_pay_period_bounds_within_year():
    start, end = pay_period_bounds(2026, 7)
    assert start == date(2026, 6, 23)
    assert end == date(2026, 7, 22)


def test_pay_period_bounds_january_wraps_to_prior_december():
    start, end = pay_period_bounds(2026, 1)
    assert start == date(2025, 12, 23)
    assert end == date(2026, 1, 22)


def test_days_in_month_spans_a_year_boundary_correctly():
    # Dec 23 2025 - Jan 22 2026 = 31 days, even though it crosses New Year's.
    assert days_in_month(2026, 1) == 31
    # Jun 23 - Jul 22 2026 = 30 days.
    assert days_in_month(2026, 7) == 30


def test_group_punches_by_day_uses_ist_calendar_not_utc():
    # 2026-07-08 19:00 UTC = 2026-07-09 00:30 IST — must file under the IST
    # date, not the UTC date. This is the exact bug fixed in 6e0c12c.
    punch = datetime(2026, 7, 8, 19, 0, tzinfo=timezone.utc)
    by_day = group_punches_by_day([punch])
    assert date(2026, 7, 9) in by_day
    assert date(2026, 7, 8) not in by_day


def test_late_grace_boundary_is_exclusive():
    # Exactly 10:11 IST counts as on time; a second later is late.
    on_time = datetime(2026, 1, 5, 10, 11, 0, tzinfo=IST)
    late = datetime(2026, 1, 5, 10, 11, 1, tzinfo=IST)
    out = datetime(2026, 1, 5, 18, 0, tzinfo=IST)

    rows_on_time = compute_daily_attendance(2026, 1, [on_time, out], 8, weekly_off_day=6)
    rows_late = compute_daily_attendance(2026, 1, [late, out], 8, weekly_off_day=6)

    row_on_time = next(r for r in rows_on_time if r["date"] == "2026-01-05")
    row_late = next(r for r in rows_late if r["date"] == "2026-01-05")
    assert row_on_time["late"] is False
    assert row_late["late"] is True


def test_late_grace_default_10am_shift_unaffected_by_time_slot_change():
    # No time_slot (or an unrecognized value) must still behave exactly like
    # the old single-global-constant 10:11 AM grace. "Flexible" is NOT part of
    # this fallback — see the flexible-time_slot tests below.
    on_time = datetime(2026, 1, 5, 10, 11, 0, tzinfo=IST)
    late = datetime(2026, 1, 5, 10, 11, 1, tzinfo=IST)
    out = datetime(2026, 1, 5, 18, 0, tzinfo=IST)
    for time_slot in (None, "some-unrecognized-value"):
        rows_on_time = compute_daily_attendance(2026, 1, [on_time, out], 8, weekly_off_day=6, time_slot=time_slot)
        rows_late = compute_daily_attendance(2026, 1, [late, out], 8, weekly_off_day=6, time_slot=time_slot)
        assert next(r for r in rows_on_time if r["date"] == "2026-01-05")["late"] is False
        assert next(r for r in rows_late if r["date"] == "2026-01-05")["late"] is True


def test_flexible_time_slot_late_arrival_but_full_hours_is_not_late():
    # A "Flexible" employee (e.g. Sagar) has no fixed clock-in cutoff at all —
    # arriving at 1 PM is fine as long as they complete their 8 standard
    # hours that day. Previously this fell back to the 10:11 AM default grace
    # and got wrongly flagged late.
    in_time = datetime(2026, 1, 5, 13, 0, tzinfo=IST)
    out = datetime(2026, 1, 5, 21, 0, tzinfo=IST)  # exactly 8 hours
    rows = compute_daily_attendance(2026, 1, [in_time, out], 8, weekly_off_day=6, time_slot="Flexible")
    row = next(r for r in rows if r["date"] == "2026-01-05")
    assert row["late"] is False


def test_flexible_time_slot_short_hours_is_late():
    # Same Flexible employee, but they left early and fell short of their 8
    # standard hours — this is what should now trip the late flag instead of
    # arrival time.
    in_time = datetime(2026, 1, 5, 10, 0, tzinfo=IST)
    out = datetime(2026, 1, 5, 17, 0, tzinfo=IST)  # only 7 hours
    rows = compute_daily_attendance(2026, 1, [in_time, out], 8, weekly_off_day=6, time_slot="Flexible")
    row = next(r for r in rows if r["date"] == "2026-01-05")
    assert row["late"] is True


def test_late_grace_11am_shift_employee_arriving_1030am_not_late():
    # An employee moved to "11:00 AM – 8:00 PM" must be graced against THAT
    # shift's start (11:00 + 11min = 11:11), not the global 10:11 default —
    # 10:30 AM would have been incorrectly flagged late under the old
    # single-global-constant logic.
    in_time = datetime(2026, 1, 5, 10, 30, tzinfo=IST)
    out = datetime(2026, 1, 5, 20, 0, tzinfo=IST)
    rows = compute_daily_attendance(
        2026, 1, [in_time, out], 8, weekly_off_day=6, time_slot="11:00 AM – 8:00 PM",
    )
    row = next(r for r in rows if r["date"] == "2026-01-05")
    assert row["late"] is False


def test_late_grace_11am_shift_employee_arriving_1115am_is_late():
    # Same 11 AM shift employee, but now past their 11:11 grace cutoff.
    in_time = datetime(2026, 1, 5, 11, 15, tzinfo=IST)
    out = datetime(2026, 1, 5, 20, 0, tzinfo=IST)
    rows = compute_daily_attendance(
        2026, 1, [in_time, out], 8, weekly_off_day=6, time_slot="11:00 AM – 8:00 PM",
    )
    row = next(r for r in rows if r["date"] == "2026-01-05")
    assert row["late"] is True


def test_stay_back_past_830pm_extends_next_day_grace_to_11am():
    day1 = [datetime(2026, 1, 5, 10, 0, tzinfo=IST), datetime(2026, 1, 5, 20, 31, tzinfo=IST)]
    # 10:45am would normally be late (past 10:11) but is within the extended 11am grace.
    day2 = [datetime(2026, 1, 6, 10, 45, tzinfo=IST), datetime(2026, 1, 6, 19, 0, tzinfo=IST)]
    rows = compute_daily_attendance(2026, 1, day1 + day2, 8, weekly_off_day=6)
    row2 = next(r for r in rows if r["date"] == "2026-01-06")
    assert row2["late"] is False


def test_finish_before_midnight_gives_11am_grace_not_noon():
    # v1.1 §4: only a past-MIDNIGHT finish earns the noon grace. A finish that
    # ran past 8:30 PM but before midnight (e.g. 10:30 PM) earns 11 AM only.
    day1 = [datetime(2026, 1, 5, 10, 0, tzinfo=IST), datetime(2026, 1, 5, 22, 30, tzinfo=IST)]
    # 10:45am is within the 11am grace...
    day2_ok = [datetime(2026, 1, 6, 10, 45, tzinfo=IST), datetime(2026, 1, 6, 19, 0, tzinfo=IST)]
    rows_ok = compute_daily_attendance(2026, 1, day1 + day2_ok, 8, weekly_off_day=6)
    assert next(r for r in rows_ok if r["date"] == "2026-01-06")["late"] is False
    # ...but 11:45am is NOT (it would have been fine under the old 10:30pm->noon tier).
    day2_late = [datetime(2026, 1, 6, 11, 45, tzinfo=IST), datetime(2026, 1, 6, 19, 0, tzinfo=IST)]
    rows_late = compute_daily_attendance(2026, 1, day1 + day2_late, 8, weekly_off_day=6)
    assert next(r for r in rows_late if r["date"] == "2026-01-06")["late"] is True


def test_stay_back_past_midnight_extends_next_day_grace_to_noon():
    # Jan 5's shift runs past midnight, so its real finish (00:30) is bucketed
    # under Jan 6 by IST calendar date, not Jan 5. v1.1 §4: a past-midnight
    # finish lets them report by 12:00 PM next day WITHOUT a late mark — a
    # grace extension, NOT a comp-off.
    day1_in = datetime(2026, 1, 5, 10, 0, tzinfo=IST)
    day1_true_out = datetime(2026, 1, 6, 0, 30, tzinfo=IST)
    day2_real_in = datetime(2026, 1, 6, 11, 45, tzinfo=IST)  # within the extended noon grace
    day2_out = datetime(2026, 1, 6, 19, 0, tzinfo=IST)
    rows = compute_daily_attendance(
        2026, 1, [day1_in, day1_true_out, day2_real_in, day2_out], 8, weekly_off_day=6, is_corporate=True,
    )
    row1 = next(r for r in rows if r["date"] == "2026-01-05")
    row2 = next(r for r in rows if r["date"] == "2026-01-06")

    # Clock-out at 00:30 earns the late-night comp-off (from 25 Nov 2026), credited to Jan 5;
    # the plain weekly-off/holiday flag is untouched.
    assert "comp_off_eligible" not in row1
    assert row1["midnight_comp_off"] is True
    assert row1["midnight_comp_off_clock_out"] == "00:30:00"
    assert "midnight_comp_off" not in row2
    # Day 2's own first_in must reflect the REAL 11:45am arrival, not the
    # stray 00:30 tail punch left over from Jan 5's shift.
    assert row2["first_in"] == day2_real_in.isoformat()
    # Past-midnight finish -> 12:00 PM grace -> 11:45am is on time.
    assert row2["late"] is False

    # Past noon is still late even with the extension.
    day2_past_noon = datetime(2026, 1, 6, 12, 15, tzinfo=IST)
    rows_late = compute_daily_attendance(
        2026, 1, [day1_in, day1_true_out, day2_past_noon, day2_out], 8, weekly_off_day=6, is_corporate=True,
    )
    assert next(r for r in rows_late if r["date"] == "2026-01-06")["late"] is True


def test_normal_finish_does_not_extend_next_day_grace():
    day1 = [datetime(2026, 1, 5, 10, 0, tzinfo=IST), datetime(2026, 1, 5, 19, 0, tzinfo=IST)]  # ordinary finish
    day2 = [datetime(2026, 1, 6, 10, 30, tzinfo=IST), datetime(2026, 1, 6, 19, 0, tzinfo=IST)]  # past normal 10:11 grace
    rows = compute_daily_attendance(2026, 1, day1 + day2, 8, weekly_off_day=6)
    row2 = next(r for r in rows if r["date"] == "2026-01-06")
    assert row2["late"] is True


def test_weekly_off_only_paid_if_earned():
    # PL & Weekly-Off rule: a weekly-off is only automatically paid if the
    # employee attended >=3 days that week, or was on Paid Leave the whole
    # week. 2026-01-04 is a Sunday with zero attendance and zero leave in
    # the week before it -> not earned -> absent, not a free weekoff.
    rows = compute_daily_attendance(2026, 1, [], 8, weekly_off_day=6)
    sunday_row = next(r for r in rows if r["date"] == "2026-01-04")
    assert sunday_row["status"] == "absent"
    assert sunday_row["weekoff_forfeited"] is True
    assert sunday_row["weekoff_days_attended"] == 0

    # A non-Sunday day with no punches falls back to absent regardless.
    monday_row = next(r for r in rows if r["date"] == "2025-12-29")
    assert monday_row["status"] == "absent"


def test_weekly_off_stays_paid_with_three_attended_days():
    # Jan 11 2026 is a Sunday; present Jan 5,6,7 (Mon-Wed that week) earns
    # the weekoff even though the rest of the week is unaccounted for.
    punches = []
    for d in (5, 6, 7):
        punches.append(datetime(2026, 1, d, 10, 0, tzinfo=IST))
        punches.append(datetime(2026, 1, d, 19, 0, tzinfo=IST))
    rows = compute_daily_attendance(2026, 1, punches, 8, weekly_off_day=6)
    sunday_row = next(r for r in rows if r["date"] == "2026-01-11")
    assert sunday_row["status"] == "weekoff"


def test_weekly_off_becomes_paid_leave_for_a_full_pl_week():
    # A Paid Leave request covering the 6 days before a Sunday (but not the
    # Sunday itself) still converts that Sunday to Paid Leave too.
    leaves = {date(2026, 1, d): "paid" for d in range(5, 11)}  # Mon 5 - Sat 10
    rows = compute_daily_attendance(2026, 1, [], 8, leaves=leaves, weekly_off_day=6)
    sunday_row = next(r for r in rows if r["date"] == "2026-01-11")
    assert sunday_row["status"] == "leave"
    assert sunday_row["leave_type"] == "paid"


def test_leave_fills_in_for_a_day_with_no_punches():
    leaves = {date(2026, 1, 10): "sick"}
    rows = compute_daily_attendance(2026, 1, [], 8, leaves=leaves, weekly_off_day=6)
    row = next(r for r in rows if r["date"] == "2026-01-10")
    assert row["status"] == "leave"
    assert row["leave_type"] == "sick"


def test_override_takes_priority_over_raw_punches():
    # Employee actually punched in/out, but an admin-approved dispute
    # override for the same day should win over the raw punch data.
    punch_in = datetime(2026, 1, 6, 9, 0, tzinfo=IST)
    punch_out = datetime(2026, 1, 6, 17, 0, tzinfo=IST)
    overrides = {
        date(2026, 1, 6): {
            "status_override": "present",
            "first_in": time(8, 0),
            "last_out": time(20, 0),
        }
    }
    rows = compute_daily_attendance(2026, 1, [punch_in, punch_out], 8, overrides=overrides, weekly_off_day=6)
    row = next(r for r in rows if r["date"] == "2026-01-06")
    assert row["corrected"] is True
    assert row["hours_worked"] == 12.0  # 8:00-20:00, not the raw 9:00-17:00 punch


def test_compute_monthly_summary_ot_formula_matches_documented_example():
    # Single 10-hour day (2h worked past standard) in an otherwise-empty
    # 31-day period. EMPLOYEE's gross (26,800 = 16,000 + 9,600 + 1,200) is
    # above OT_ELIGIBLE_GROSS_CEILING (25,000), so under the OT-eligibility
    # policy this employee earns no OT at all — see
    # test_compute_monthly_summary_ot_formula_for_ot_eligible_employee below
    # for the same formula/arithmetic on an employee under the ceiling.
    punch_in = datetime(2026, 1, 5, 9, 0, tzinfo=IST)
    punch_out = datetime(2026, 1, 5, 19, 0, tzinfo=IST)

    summary = compute_monthly_summary({**EMPLOYEE, "esic_applicable": True}, 2026, 1, [punch_in, punch_out])

    assert summary["days_in_month"] == 31
    assert summary["total_ot_hours"] == 0.0
    # OT's per-day/per-hour divisor always uses the full monthly rate
    # (26,800 = 16,000 + 9,600 + 1,200), never the prorated actual below —
    # still computed regardless of OT eligibility, just unused for ot_amount.
    assert summary["per_day_salary"] == 864.52  # 26800 / 31
    assert summary["per_hour_salary"] == 108.06  # per_day_salary / 8
    assert summary["ot_amount"] == 0.0  # gross above the OT ceiling -> no OT pay
    # Only 1 present day in this otherwise-empty period, and every weekoff's
    # week falls short of 3 attended days / a full Paid Leave week -> none of
    # the 4 weekoffs are earned (see the weekly-off-earning-rule tests) ->
    # paid_days = 1, so Basic/HRA/Conveyance are prorated to 1/31 of rate.
    assert summary["paid_days"] == 1.0
    assert summary["basic"] == 516.13  # 16000 * 1/31
    assert summary["gross_salary"] == 864.52  # 516.13 + 309.68 + 38.71
    assert summary["ded_esic"] == 4.0  # basic 16000 <= 21000 -> ESIC on 516.13 (Labour Codes), rounded up
    assert summary["total_payable"] == round(864.52 - 4.0, 2)  # gross_salary less ESIC — ot_amount is 0


def test_compute_monthly_summary_ot_formula_for_ot_eligible_employee():
    # Same 10-hour day (2h OT) as the test above, but for an employee whose
    # gross (12,000 + 3,000 + 1,000 = 16,000) is at/below
    # OT_ELIGIBLE_GROSS_CEILING (25,000) -> OT is actually paid.
    low_gross_employee = {**EMPLOYEE, "basic": 12000, "hra": 3000, "conveyance": 1000}
    punch_in = datetime(2026, 1, 5, 9, 0, tzinfo=IST)
    punch_out = datetime(2026, 1, 5, 19, 0, tzinfo=IST)

    summary = compute_monthly_summary(low_gross_employee, 2026, 1, [punch_in, punch_out])

    assert summary["total_ot_hours"] == 2.0
    assert summary["per_day_salary"] == 516.13  # 16000 / 31
    assert summary["per_hour_salary"] == 64.52  # per_day_salary / 8
    assert summary["ot_amount"] == 129.03  # unrounded per_hour_salary * 2h, then rounded
    assert summary["total_payable"] == round(summary["gross_salary"] + 129.03 - summary["ded_esic"], 2)


def test_compute_monthly_summary_ot_ceiling_is_inclusive_at_exactly_25000():
    at_ceiling = {**EMPLOYEE, "basic": 20000, "hra": 4000, "conveyance": 1000}  # gross exactly 25000
    over_ceiling = {**EMPLOYEE, "basic": 20000, "hra": 4000, "conveyance": 1001}  # gross 25001
    punch_in = datetime(2026, 1, 5, 9, 0, tzinfo=IST)
    punch_out = datetime(2026, 1, 5, 19, 0, tzinfo=IST)

    at_summary = compute_monthly_summary(at_ceiling, 2026, 1, [punch_in, punch_out])
    over_summary = compute_monthly_summary(over_ceiling, 2026, 1, [punch_in, punch_out])

    assert at_summary["total_ot_hours"] == 2.0
    assert at_summary["ot_amount"] > 0
    assert over_summary["total_ot_hours"] == 0.0
    assert over_summary["ot_amount"] == 0.0


def test_compute_monthly_summary_ot_applicable_false_overrides_low_gross():
    # The pre-existing per-employee ot_applicable flag still works as an
    # independent override even for an employee under the gross ceiling.
    low_gross_ot_off = {**EMPLOYEE, "basic": 12000, "hra": 3000, "conveyance": 1000, "ot_applicable": False}
    punch_in = datetime(2026, 1, 5, 9, 0, tzinfo=IST)
    punch_out = datetime(2026, 1, 5, 19, 0, tzinfo=IST)

    summary = compute_monthly_summary(low_gross_ot_off, 2026, 1, [punch_in, punch_out])

    assert summary["total_ot_hours"] == 0.0
    assert summary["ot_amount"] == 0.0


def _late_punch(y, m, d, hour=11):
    first_in = datetime(y, m, d, hour, 0, tzinfo=IST)
    last_out = datetime(y, m, d, 19, 0, tzinfo=IST)
    return [first_in, last_out]


def test_red_card_and_lop_only_apply_to_corporate_roster():
    # 5 late arrivals (all weekdays, none Sunday) within the Dec23-Jan22 cycle.
    late_days = [(2025, 12, 29), (2025, 12, 30), (2025, 12, 31), (2026, 1, 2), (2026, 1, 5)]
    punches = [p for day in late_days for p in _late_punch(*day)]

    corporate_summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, punches)
    assert corporate_summary["late_mark_count"] == 5
    assert corporate_summary["red_card"] is True
    # v1.1 §4: first 2 late marks are free; the 3rd, 4th and 5th are each a
    # ½-day LOP -> 3 x 0.5 = 1.5.
    assert corporate_summary["lop_days"] == 1.5

    factory_summary = compute_monthly_summary(EMPLOYEE, 2026, 1, punches)
    assert factory_summary["late_mark_count"] == 0
    assert factory_summary["red_card"] is False
    assert factory_summary["lop_days"] == 0
    assert factory_summary["late_days"] == 5  # the plain "late" badge is unaffected either way


def test_red_card_does_not_convert_an_already_approved_leave_to_lop():
    # Same 5 late arrivals (Red Card), plus an approved Paid Leave day inside
    # the same cycle. Approving the leave is itself the exception-granting
    # step — Red Card must not silently turn it into unpaid LOP behind HR's
    # back (regression for the Rushikesh Chande case, 2026-07).
    late_days = [(2025, 12, 29), (2025, 12, 30), (2025, 12, 31), (2026, 1, 2), (2026, 1, 5)]
    punches = [p for day in late_days for p in _late_punch(*day)]
    leaves = {date(2026, 1, 8): "paid"}

    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, punches, leaves=leaves)
    assert summary["red_card"] is True
    leave_row = next(r for r in summary["daily"] if r["date"] == "2026-01-08")
    assert leave_row["status"] == "leave"
    assert not leave_row.get("red_card_lop")
    assert summary["pl_days"] == 1  # counted as paid leave, not LOP


def test_wfh_day_pays_half_and_is_never_late_or_absent():
    # Policy v3 doc §25: an approved+completion-confirmed WFH day is paid
    # 50%, the same fractional treatment as an existing half_day status, and
    # must never be flagged late/absent/LOP — regardless of whether the
    # employee also happened to badge in that day (the approved+confirmed
    # WFH record is authoritative, per compute_daily_attendance's docstring).
    wfh_days = {date(2026, 1, 5): {"id": "req-1", "pay_treatment_percent": 50.0}}
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, [], wfh_days=wfh_days)
    wfh_row = next(r for r in summary["daily"] if r["date"] == "2026-01-05")
    assert wfh_row["status"] == "wfh"
    assert wfh_row["late"] is False
    assert "lop_days" not in wfh_row
    assert summary["wfh_days"] == 1
    assert summary["late_mark_count"] == 0
    assert summary["red_card"] is False
    # 31-day Jan 2026 cycle, 1 WFH day at 0.5, no other present/paid days:
    # only weekoffs/holidays plus the 0.5 WFH contribute to paid_days.
    baseline = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, [])
    assert round(summary["paid_days"] - baseline["paid_days"], 2) == 0.5
    assert round(baseline["without_pay_days"] - summary["without_pay_days"], 2) == 0.5


def test_wfh_absent_zero_impact_when_no_wfh_days_passed():
    # Safety proof for the default (wfh_days=None) path used by every
    # production call site today, since no real hr_wfh_requests rows exist
    # yet — must be byte-identical to pre-WFH behavior.
    punches = [p for day in [(2025, 12, 29), (2026, 1, 5)] for p in _late_punch(*day)]
    before = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, punches)
    after = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, punches, wfh_days=None)
    before.pop("daily")
    after.pop("daily")
    assert before == after
    assert before["wfh_days"] == 0


def test_worked_example_two_free_then_half_day_each():
    # v1.1 §4 worked example: 30 total days in the cycle, 5 late marks ->
    # 2 free + 3 penalized at ½ day each = 1.5 LOP, i.e. paid for 28.5 days.
    late_days = [(2025, 12, 29), (2025, 12, 30), (2025, 12, 31), (2026, 1, 2), (2026, 1, 5)]
    punches = [p for day in late_days for p in _late_punch(*day)]
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, punches)
    assert summary["lop_days"] == 1.5


def test_after_noon_arrival_is_half_day_lop_regardless_of_count():
    # v1.1 §4: arrival after 12:00 PM is a ½-day LOP regardless of the
    # late-mark count — even a lone after-noon arrival (1st late mark) is
    # NOT free.
    punches = [datetime(2026, 1, 5, 12, 0, 1, tzinfo=IST), datetime(2026, 1, 5, 19, 0, tzinfo=IST)]
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, punches)
    assert summary["late_mark_count"] == 1
    assert summary["lop_days"] == 0.5  # after-noon -> ½ day even within the free allowance


def test_late_arrival_with_short_hours_has_no_special_penalty():
    # v1.1 has no hours-shortfall late rule. Arriving late (1st late mark) and
    # leaving early — short of the 8h standard — is still free within the
    # 2-mark allowance; only after-noon or the 3rd+ late mark is charged.
    punches = [datetime(2026, 1, 5, 11, 0, tzinfo=IST), datetime(2026, 1, 5, 17, 0, tzinfo=IST)]  # 6h worked
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, punches)
    assert summary["late_mark_count"] == 1
    assert summary["lop_days"] == 0


def test_saturday_ot_uses_usual_shift_for_ot_eligible_staff():
    saturday = date(2026, 1, 3)
    start = datetime(2026, 1, 3, 10, tzinfo=IST)
    end = datetime(2026, 1, 3, 20, tzinfo=IST)
    for slot, expected in [("10:00 AM – 7:00 PM", 1.0), ("10:00 AM – 6:30 PM", 1.5)]:
        rows = compute_daily_attendance(2026, 1, [start, end], 8, time_slot=slot)
        row = next(r for r in rows if r["date"] == saturday.isoformat())
        assert row["ot_hours"] == expected
        assert row["status"] == "present"
    assert __import__("payroll")._standard_hours_for_day(saturday, 8, "10:00 AM – 6:30 PM", False) == 5
    assert __import__("payroll")._standard_hours_for_day(saturday, 8, "10:00 AM – 6:30 PM", True) == 8.5
    rows = compute_daily_attendance(2026, 1, [start, end], 8, time_slot="10:00 AM – 6:30 PM", ot_eligible=False)
    assert next(r for r in rows if r["date"] == saturday.isoformat())["ot_hours"] == 0


def test_closed_holiday_is_paid_for_corporate_only():
    holidays = [{"holiday_date": "2026-01-01", "day_type": "closed", "description": "New Year's Day", "location": None}]

    corporate_summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, [], holidays=holidays)
    corporate_jan1 = next(r for r in corporate_summary["daily"] if r["date"] == "2026-01-01")
    assert corporate_jan1["status"] == "holiday"

    factory_summary = compute_monthly_summary(EMPLOYEE, 2026, 1, [], holidays=holidays)
    factory_jan1 = next(r for r in factory_summary["daily"] if r["date"] == "2026-01-01")
    assert factory_jan1["status"] == "absent"  # Jan 1 2026 is a Thursday, not their Sunday weekoff


def test_day_off_holiday_is_paid_same_as_closed():
    holidays = [{"holiday_date": "2026-01-01", "day_type": "day_off", "description": "Extra day off", "location": None}]

    corporate_summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, [], holidays=holidays)
    corporate_jan1 = next(r for r in corporate_summary["daily"] if r["date"] == "2026-01-01")
    assert corporate_jan1["status"] == "holiday"

    factory_summary = compute_monthly_summary(EMPLOYEE, 2026, 1, [], holidays=holidays)
    factory_jan1 = next(r for r in factory_summary["daily"] if r["date"] == "2026-01-01")
    assert factory_jan1["status"] == "absent"  # day_off, like closed, is corporate-roster only


def test_holiday_location_only_applies_to_matching_employees():
    # CORPORATE_EMPLOYEE is at "Madhu Estate, Mumbai" — a Delhi-only holiday
    # must not apply to them, but a "Mumbai" or "HQ" one must.
    delhi_only = [{"holiday_date": "2026-01-01", "day_type": "closed", "description": "Delhi holiday", "location": "Delhi"}]
    not_applied = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, [], holidays=delhi_only)
    jan1 = next(r for r in not_applied["daily"] if r["date"] == "2026-01-01")
    assert jan1["status"] == "absent"

    for location in ("Mumbai", "HQ"):
        holidays = [{"holiday_date": "2026-01-01", "day_type": "closed", "description": "test", "location": location}]
        summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, [], holidays=holidays)
        jan1 = next(r for r in summary["daily"] if r["date"] == "2026-01-01")
        assert jan1["status"] == "holiday", f"expected location={location!r} to apply"


def test_anniversary_holiday_never_affects_attendance():
    holidays = [{"holiday_date": "2026-01-01", "day_type": "anniversary", "description": "JADE Anniversary", "location": None}]
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 1, [], holidays=holidays)
    jan1 = next(r for r in summary["daily"] if r["date"] == "2026-01-01")
    assert jan1["status"] == "absent"  # not "holiday" — anniversaries are informational only


def test_standard_working_days_per_month_overrides_the_per_day_rate_divisor():
    nimit = {**CORPORATE_EMPLOYEE, "standard_working_days_per_month": 20}
    summary = compute_monthly_summary(nimit, 2026, 1, [])
    assert summary["per_day_salary"] == 1340.0  # 26800 / 20, not / 31


# ── Late-coming policy v2, w.e.f. 22 Sept 2026 ──────────────────────────────
# v2 was superseded before it ever went live: Policy v3 (LATE_POLICY_V3_EFFECTIVE
# = 23 Aug 2026, see below) is checked FIRST in compute_monthly_summary and wins
# for any pay period ending on/after that date — which includes every cycle
# that would ever reach v2's own 22 Sept 2026 effective date, since 23 Aug
# precedes 22 Sept. v2's tiering can therefore never actually run through
# compute_monthly_summary in production; apply_late_coming_policy is exercised
# directly below purely to keep its internal v1.1<->v2 transition logic under
# regression coverage, in case LATE_POLICY_V3_EFFECTIVE is ever pushed later.

def _punch_at(y, m, d, hour, minute=0, second=0, out_hour=19):
    return [
        datetime(y, m, d, hour, minute, second, tzinfo=IST),
        datetime(y, m, d, out_hour, 0, tzinfo=IST),
    ]


def _legacy_late_summary(year, month, punches, overrides=None):
    """Runs apply_late_coming_policy (v1.1/v2) directly, bypassing the v3 gate
    in compute_monthly_summary — see note above on why v2 is otherwise
    unreachable."""
    daily = compute_daily_attendance(
        year, month, punches, 8, overrides=overrides, weekly_off_day=6, is_corporate=True,
    )
    late_mark_count, red_card = apply_late_coming_policy(daily, 8, None)
    return {
        "late_mark_count": late_mark_count,
        "red_card": red_card,
        "lop_days": round(sum(r.get("lop_days", 0) for r in daily), 2),
        "daily": {r["date"]: r for r in daily},
    }


def test_v2_grace_runs_to_1020_not_1011():
    # 10:20:00 exactly is on time from 22 Sept 2026; a second later is late.
    on_time = _legacy_late_summary(2026, 10, _punch_at(2026, 9, 23, 10, 20, 0))
    late = _legacy_late_summary(2026, 10, _punch_at(2026, 9, 23, 10, 20, 1))
    assert on_time["late_mark_count"] == 0
    assert late["late_mark_count"] == 1
    # 10:15 was late under v1.1's 10:11 grace — now inside the window.
    assert _legacy_late_summary(2026, 10, _punch_at(2026, 9, 24, 10, 15))["daily"]["2026-09-24"]["late"] is False


def test_v2_first_three_lates_are_a_yellow_card_with_no_deduction():
    late_days = [(2026, 9, 23), (2026, 9, 24), (2026, 9, 25)]
    punches = [p for day in late_days for p in _punch_at(*day, 10, 30)]
    summary = _legacy_late_summary(2026, 10, punches)
    assert summary["late_mark_count"] == 3
    assert summary["lop_days"] == 0
    assert summary["red_card"] is False
    period_end = pay_period_bounds(2026, 10)[1]
    assert late_card_status(summary["late_mark_count"], period_end) == "yellow"


def test_v2_fourth_late_is_quarter_day_and_triggers_the_red_card():
    late_days = [(2026, 9, 23), (2026, 9, 24), (2026, 9, 25), (2026, 9, 28)]
    punches = [p for day in late_days for p in _punch_at(*day, 10, 30)]
    summary = _legacy_late_summary(2026, 10, punches)
    assert summary["late_mark_count"] == 4
    assert summary["lop_days"] == 0.25  # only the 4th is chargeable, at ¼ day
    # "Red Card issued to individuals late beyond 3 times in a month."
    assert summary["red_card"] is True
    period_end = pay_period_bounds(2026, 10)[1]
    assert late_card_status(summary["late_mark_count"], period_end) == "red"


def test_v2_chargeable_late_from_11am_is_half_a_day():
    # 3 free, then a 10:45 (¼) and two 11:00+ arrivals (½ each) = 1.25.
    punches = []
    for day in [(2026, 9, 23), (2026, 9, 24), (2026, 9, 25)]:
        punches += _punch_at(*day, 10, 30)
    punches += _punch_at(2026, 9, 28, 10, 45)
    punches += _punch_at(2026, 9, 29, 11, 0)      # boundary: 11:00 itself is ½
    punches += _punch_at(2026, 9, 30, 11, 45)
    summary = _legacy_late_summary(2026, 10, punches)
    assert summary["late_mark_count"] == 6
    assert summary["lop_days"] == 1.25


def test_v2_after_noon_arrival_inside_the_yellow_card_is_no_longer_charged():
    # Deliberate softening vs v1.1, which charged ½ day for an after-noon
    # arrival even on the 1st late mark: v2's Yellow Card covers the first 3
    # late arrivals unconditionally.
    summary = _legacy_late_summary(2026, 10, _punch_at(2026, 9, 23, 13, 0))
    assert summary["late_mark_count"] == 1
    assert summary["lop_days"] == 0


def test_transitional_cycle_prices_each_day_on_its_own_generation():
    # 23 Aug - 22 Sept 2026. Cycle-level counters are v2 (3 free), but the
    # 4th late mark falls on a pre-22-Sept day, so it prices at v1.1's flat
    # ½ day rather than v2's ¼. (Direct apply_late_coming_policy call — see
    # note above; through compute_monthly_summary this cycle is v3.)
    late_days = [(2026, 9, 1), (2026, 9, 2), (2026, 9, 3), (2026, 9, 4)]
    punches = [p for day in late_days for p in _punch_at(*day, 10, 30)]
    summary = _legacy_late_summary(2026, 9, punches)
    assert summary["late_mark_count"] == 4
    assert summary["lop_days"] == 0.5
    assert summary["red_card"] is True


def test_transitional_cycle_switches_grace_on_the_effective_date():
    # Same 10:15 arrival: late on 21 Sept (v1.1's 10:11 grace), on time on
    # 22 Sept (v2's 10:20) — both inside the one Sept-2026 cycle.
    punches = _punch_at(2026, 9, 21, 10, 15) + _punch_at(2026, 9, 22, 10, 15)
    summary = _legacy_late_summary(2026, 9, punches)
    assert summary["late_mark_count"] == 1
    assert summary["lop_days"] == 0
    assert summary["daily"]["2026-09-21"]["late"] is True
    assert summary["daily"]["2026-09-22"]["late"] is False


def test_pre_effective_cycles_are_untouched_by_the_revision():
    # A July-2026 cycle must still grade on v1.1 exactly as before: 10:15 is
    # late, 2 free marks, flat ½ day, no Yellow Card, Red Card only at 5.
    late_days = [(2026, 6, 23), (2026, 6, 24), (2026, 6, 25), (2026, 6, 26)]
    punches = [p for day in late_days for p in _punch_at(*day, 10, 15)]
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 7, punches)
    assert summary["late_mark_count"] == 4
    assert summary["lop_days"] == 1.0  # 2 free, 2 charged at ½
    assert summary["red_card"] is False
    assert summary["late_card"] == "none"
    assert summary["late_policy_version"] == 1


def test_corrected_punch_is_tiered_on_arrival_time_like_a_raw_one():
    # An HR attendance override filling in an 11:30 arrival must be graded on
    # arrival time exactly like a raw punch would be. Through the real
    # compute_monthly_summary codepath this cycle is v3 (not v2): 11:30 is 90
    # minutes past the 10:00 shift start, landing in v3's level2 band
    # (46-105 min), charged ¼ day every occurrence — no free allowance.
    overrides = {
        d: {"status_override": "present", "first_in": time(11, 30), "last_out": time(19, 0)}
        for d in [date(2026, 9, 23), date(2026, 9, 24), date(2026, 9, 25), date(2026, 9, 28)]
    }
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 10, [], overrides=overrides)
    assert summary["late_mark_count"] == 4
    assert summary["lop_days"] == 1.0
    assert summary["late_policy_version"] == 3


# ── Late-coming policy v3 ("JADE BY MONICA & KARISHMA: Attendance,
# Punctuality, Leave & WFH Policy" v2.0), activated 23 Aug 2026 — see
# LATE_POLICY_V3_EFFECTIVE in payroll.py. This is what actually governs every
# real payroll cycle today, via compute_monthly_summary directly (unlike the
# v1.1/v2 tests above, which only reach their code through a direct call).

def test_v3_has_no_blanket_grace_but_daily_tolerance_is_free():
    # +1..+10 min = Daily Tolerance: a Yellow Card, unlimited, no deduction —
    # unlike v1.1/v2 there is no true "on time" grace window at all.
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 10, _punch_at(2026, 9, 23, 10, 5))
    assert summary["late_mark_count"] == 1
    assert summary["lop_days"] == 0
    assert summary["late_card"] == "yellow"
    assert summary["late_policy_version"] == 3


def test_v3_extended_buffer_first_three_free_then_charged_as_level1():
    # +11..+20 min = Extended Monthly Buffer: first 3/cycle free, 4th+ priced
    # as level1 (¼ day).
    late_days = [(2026, 9, 23), (2026, 9, 24), (2026, 9, 25), (2026, 9, 28)]
    punches = [p for day in late_days for p in _punch_at(*day, 10, 15)]
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 10, punches)
    assert summary["late_mark_count"] == 4
    assert summary["lop_days"] == 0.25


def test_v3_levels_1_and_2_charge_a_quarter_day_every_occurrence():
    # Unlike Extended Buffer, levels 1/2 have no free allowance at all.
    punches = _punch_at(2026, 9, 23, 10, 30) + _punch_at(2026, 9, 24, 11, 45)
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 10, punches)
    assert summary["late_mark_count"] == 2
    assert summary["lop_days"] == 0.5


def test_v3_level3_beyond_105_minutes_charges_half_a_day():
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 10, _punch_at(2026, 9, 23, 13, 0))
    assert summary["late_mark_count"] == 1
    assert summary["lop_days"] == 0.5
    assert summary["late_card"] == "yellow"


def test_v3_red_card_at_seven_yellow_cards():
    late_days = [(2026, 9, 23), (2026, 9, 24), (2026, 9, 25), (2026, 9, 26),
                 (2026, 9, 28), (2026, 9, 29), (2026, 9, 30)]  # skips Sun 27
    punches = [p for day in late_days for p in _punch_at(*day, 10, 5)]  # Daily Tolerance, still a Yellow Card
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 10, punches)
    assert summary["late_mark_count"] == 7
    assert summary["red_card"] is True
    assert summary["late_card"] == "red"


def test_v3_flexible_time_slot_is_exempt_from_banding():
    flexible_employee = {**CORPORATE_EMPLOYEE, "time_slot": FLEXIBLE_TIME_SLOT}
    summary = compute_monthly_summary(flexible_employee, 2026, 10, _punch_at(2026, 9, 23, 13, 0))
    assert summary["late_mark_count"] == 0
    assert summary["lop_days"] == 0


def test_late_policy_params_and_cards_switch_on_the_effective_date():
    assert LATE_POLICY_V2_EFFECTIVE == date(2026, 9, 22)
    assert late_policy_params(date(2026, 9, 21)) == {"free_count": 2, "red_card_at": 5}
    assert late_policy_params(date(2026, 9, 22)) == {"free_count": 3, "red_card_at": 4}
    assert [late_card_status(n, date(2026, 10, 22)) for n in range(5)] == [
        "none", "yellow", "yellow", "yellow", "red",
    ]
    # No Yellow Card is invented for cycles that closed before the revision.
    assert [late_card_status(n, date(2026, 7, 22)) for n in range(5)] == ["none"] * 5


def test_fy_quarters_map_pay_period_labels_apr_to_mar():
    assert fy_quarter_for_month(2026, 8) == ("2026-27", 2)
    assert fy_quarter_for_month(2026, 9) == ("2026-27", 2)
    assert fy_quarter_for_month(2027, 2) == ("2026-27", 4)
    assert quarter_month_labels("2026-27", 2) == [(2026, 7), (2026, 8), (2026, 9)]
    # Q4's Jan-Mar fall in the FY's second calendar year.
    assert quarter_month_labels("2026-27", 4) == [(2027, 1), (2027, 2), (2027, 3)]


def test_esic_labour_codes_rule():
    from statutory import compute_esic, esic_applies, esic_wages
    assert esic_applies(21000) and not esic_applies(21001)
    assert not esic_applies(25100)  # basic over 21k: no ESIC even if gross is higher
    assert esic_wages(18000, 500) == 18500  # Basic + DA + Retention, not gross
    e = compute_esic(esic_wages(18000, 0))
    assert e["ded_esic"] == 135.0 and e["oth_esic_employer"] == 585.0


def test_register_mode_uses_sheet_credits_exactly():
    from datetime import date, time, timedelta
    emp = {**CORPORATE_EMPLOYEE, "basic": 31000, "hra": 0, "conveyance": 0, "other_allowance": 0}
    start = date(2026, 8, 23)
    overrides = {}
    for i in range(31):
        d = start + timedelta(days=i)
        credit, late = (0.75, 1) if i == 3 else (0.0, None) if i == 5 else (1.0, None)
        overrides[d] = {
            "status_override": "present", "first_in": time(10, 20), "last_out": time(19, 0),
            "register": {"credit": credit, "late_count": late, "shift_code": "P", "work_hours": 8.0, "ot_hours": 0.0},
        }
    s = compute_monthly_summary(emp, 2026, 9, [], overrides, {}, [], 0.0)
    assert s["paid_days"] == 29.75  # shown exactly, not rounded to 29.8
    assert s["without_pay_days"] == 1.25
    assert s["late_mark_count"] == 1
    assert s["basic"] == round(31000 * 29.75 / 31, 2) == 29750.0


# ── 2026-11-04: shift-based OT cutoff + OT-day full-day rule ──────────────
def _punch(d, hh, mm):
    from datetime import datetime
    from config import IST
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)


def test_ot_is_hours_worked_beyond_shift_length_not_shift_end():
    from datetime import date
    import payroll
    d = date(2026, 10, 23)
    # Vaibhav 14645 (10-7, 9h shift), 23 Oct: 08:05-20:04 (11.98h) -> ~2.98h OT, not 1h04m
    assert payroll._ot_hours(d, _punch(d, 8, 5), _punch(d, 20, 4), 9.0, "10:00 AM – 7:00 PM") == pytest.approx(11.983333333333333 - 9)
    assert payroll._ot_hours(d, _punch(d, 10, 0), _punch(d, 19, 0), 9.0, "10:00 AM – 7:00 PM") == 0.0
    assert payroll._ot_hours(d, _punch(d, 10, 0), _punch(d, 20, 0), 9.0, "10:00 AM – 7:00 PM") == 1.0
    # explicit 7:40 PM slot keeps its 7 PM clock cutoff
    assert payroll._ot_hours(d, _punch(d, 10, 0), _punch(d, 20, 0), 8.0, "10:00 AM – 7:40 PM") == 1.0


def test_flexible_and_blank_slot_keep_hours_rule():
    from datetime import date
    import payroll
    d = date(2026, 10, 14)
    assert payroll._ot_hours(d, _punch(d, 10, 0), _punch(d, 19, 0), 8.0, None) == 1.0
    assert payroll._ot_hours(d, _punch(d, 10, 0), _punch(d, 19, 0), 8.0, "Flexible") == 1.0


def test_ot_day_is_never_half_day_or_lop():
    rows = [
        {"date": "2026-10-14", "status": "half_day", "ot_hours": 1.0},
        {"date": "2026-10-15", "status": "present", "ot_hours": 0.5, "lop_days": 0.5, "register_credit": 0.5},
        {"date": "2026-10-16", "status": "half_day", "ot_hours": 0.0},
    ]
    import payroll
    payroll.enforce_ot_full_day(rows)
    assert rows[0]["status"] == "present"
    assert "lop_days" not in rows[1] and rows[1]["register_credit"] == 1.0
    assert rows[2]["status"] == "half_day"


def test_one_bad_employee_does_not_break_whole_payroll(monkeypatch):
    import routers.payroll as rp
    monkeypatch.setattr(rp, "_fetch_all_punches_by_employee", lambda *a, **k: {})
    monkeypatch.setattr(rp, "_fetch_all_overrides_by_employee", lambda *a, **k: {})
    monkeypatch.setattr(rp, "fetch_all_approved_leaves_by_employee", lambda *a, **k: {})
    monkeypatch.setattr(rp, "fetch_all_confirmed_wfh_by_employee", lambda *a, **k: {})
    monkeypatch.setattr(rp, "_fetch_all_tax_declarations", lambda *a, **k: {})
    monkeypatch.setattr(rp, "fetch_approved_arrears", lambda *a, **k: {})
    good = {**CORPORATE_EMPLOYEE, "id": "g", "employee_code": "G1"}
    bad = {**CORPORATE_EMPLOYEE, "id": "b", "employee_code": "B1", "basic": "not-a-number"}
    out = rp._all_summaries_for_month([good, bad, good], {}, [], 2026, 9)
    assert len(out) == 3
    assert "calc_error" not in out[0] and out[0]["basic_rate"] > 0
    assert out[1]["calc_error"] and out[1]["total_payable"] == 0
    assert all(f in out[1] for f in rp.RANGE_SUM_FIELDS)


def test_approved_weekoff_override_is_not_forfeited_again():
    # An approved "Sunday" dispute writes a weekoff override; the earning
    # rule must not flip it back to absent.
    overrides = {date(2026, 1, 4): {"status_override": "weekoff", "first_in": None, "last_out": None}}
    rows = compute_daily_attendance(2026, 1, [], 8, overrides=overrides, weekly_off_day=6)
    row = next(r for r in rows if r["date"] == "2026-01-04")
    assert row["status"] == "weekoff"
    assert not row.get("weekoff_forfeited")


SLOT = "10:00 AM – 7:00 PM"


def _two_day_punches(day1_out, day2_in):
    return [
        datetime(2026, 1, 5, 10, 0, tzinfo=IST), datetime(2026, 1, 5, *day1_out, tzinfo=IST),
        datetime(2026, 1, 6, *day2_in, tzinfo=IST), datetime(2026, 1, 6, 19, 0, tzinfo=IST),
    ]


def _day2(punches, **kw):
    rows = compute_daily_attendance(2026, 1, punches, 8, weekly_off_day=6, time_slot=SLOT, **kw)
    return next(r for r in rows if r["date"] == "2026-01-06")


def test_extra_hours_buy_late_allowance_at_two_to_one():
    # Shift ends 7 PM; out 9:30 PM = 2h30 extra -> 1h15 allowed -> until 11:15
    # (beyond the 11:00 stay-back grace on its own).
    r = _day2(_two_day_punches((21, 30), (11, 10)), is_corporate=True)
    assert r["late"] is False
    assert r["late_excused_by_extra_hours"] is True
    assert r["late_allowance_minutes"] == 75 and r["late_allowance_until"] == "11:15"
    assert r["after_noon"] is False and r["late_half_day_tier"] is False


def test_arriving_past_the_allowance_is_still_late():
    r = _day2(_two_day_punches((21, 30), (11, 20)), is_corporate=True)
    assert r["late"] is True
    assert not r.get("late_excused_by_extra_hours")
    assert r["late_allowance_minutes"] == 75  # still highlighted as earned


def test_small_extra_gives_a_small_allowance():
    # Out 8:30 PM = 1h30 extra -> 45 min -> until 10:45; 10:40 is excused.
    r = _day2(_two_day_punches((20, 30), (10, 40)))
    assert r["late"] is False and r["late_minutes_excused"] == 40


def test_no_allowance_without_extra_hours():
    r = _day2(_two_day_punches((19, 0), (10, 45)))
    assert r["late"] is True
    assert "late_allowance_minutes" not in r


def test_no_allowance_without_an_assigned_shift():
    rows = compute_daily_attendance(2026, 1, _two_day_punches((21, 30), (11, 10)), 8, weekly_off_day=6)
    r = next(r for r in rows if r["date"] == "2026-01-06")
    assert "late_allowance_minutes" not in r


def test_approved_arrears_reach_net_pay_from_go_live_period(monkeypatch):
    import routers.payroll as rp
    for name in ("_fetch_all_punches_by_employee", "_fetch_all_overrides_by_employee",
                 "fetch_all_approved_leaves_by_employee", "fetch_all_confirmed_wfh_by_employee",
                 "_fetch_all_tax_declarations"):
        monkeypatch.setattr(rp, name, lambda *a, **k: {})
    monkeypatch.setattr(rp, "fetch_approved_arrears", lambda y, m, *a: {"e1": [{"arrear_amount": 1000, "tds_amount": 100}]})
    monkeypatch.setattr(rp, "_summary_for_employee", lambda *a, **k: {"total_payable": 5000.0})
    emp = {"id": "e1", "employee_code": "E1"}
    old = rp._all_summaries_for_month([emp], {}, {}, 2026, 11)[0]
    new = rp._all_summaries_for_month([emp], {}, {}, 2026, 12)[0]
    assert old["total_payable"] == 5000.0 and old["arrear"] == 1000
    assert new["total_payable"] == 5900.0
    # ESIC-style calendar-month view must never see pay-period arrears
    cal = rp._all_summaries_for_month([emp], {}, {}, 2026, 12, calendar_month=True)[0]
    assert cal["total_payable"] == 5000.0 and "arrear" not in cal


def test_v3_does_not_deduct_a_day_excused_by_extra_hours():
    # Regression: attendance marked the day "late_excused_by_extra_hours" (arrival
    # inside the allowance earned by the previous evening's stay-back) but the v3
    # banding re-read raw first_in and still charged a Yellow Card + LOP.
    punches = [
        datetime(2026, 11, 5, 10, 0, tzinfo=IST), datetime(2026, 11, 5, 21, 30, tzinfo=IST),   # 2h30 extra after 7 PM
        datetime(2026, 11, 6, 11, 10, tzinfo=IST), datetime(2026, 11, 6, 19, 0, tzinfo=IST),   # inside 1h15 allowance
    ]
    emp = {**CORPORATE_EMPLOYEE, "time_slot": "10:00 AM – 7:00 PM"}
    rows = compute_daily_attendance(2026, 11, punches, 8, weekly_off_day=6, time_slot="10:00 AM – 7:00 PM", is_corporate=True)
    day = next(r for r in rows if r["date"] == "2026-11-06")
    assert day["late_excused_by_extra_hours"] is True
    summary = apply_late_coming_policy_v3(rows, "10:00 AM – 7:00 PM")
    assert summary["yellow_card_count"] == 0
    assert not day.get("late_band_v3") and not day.get("lop_days")


# ── Store-calendar staff (Pedder Road): closed days are a paid H for everyone,
# "open till 4pm" days cost half a day to anyone who did not work them.

def _store_rows(punches, holidays, overrides=None, leaves=None, location="Pedder Road, Mumbai"):
    from payroll import compute_daily_attendance, holiday_applies_to_all_staff
    return {
        r["date"]: r for r in compute_daily_attendance(
            2026, 11, punches, 8, overrides, leaves, 6, holidays=holidays, is_corporate=False,
            holiday_all_staff=holiday_applies_to_all_staff(location),
        )
    }


def _hol(d, day_type, desc="Diwali"):
    return {date.fromisoformat(d): {"holiday_date": d, "description": desc, "day_type": day_type}}


def test_closed_holiday_is_paid_h_for_retail_even_if_punched_or_corrected():
    hol = _hol("2026-11-09", "closed", "Govardhan Puja")
    punches = [datetime(2026, 11, 9, 10, 0, tzinfo=IST), datetime(2026, 11, 9, 19, 0, tzinfo=IST)]
    rows = _store_rows(punches, hol)
    assert rows["2026-11-09"]["status"] == "holiday"
    assert rows["2026-11-09"]["holiday_description"] == "Govardhan Puja"
    corrected = {date(2026, 11, 9): {"status_override": "present", "first_in": None, "last_out": None}}
    assert _store_rows([], hol, overrides=corrected)["2026-11-09"]["status"] == "holiday"
    assert _store_rows([], hol)["2026-11-09"]["status"] == "holiday"  # no punch: was "absent" before


def test_other_stores_retail_still_get_no_closed_holiday():
    hol = _hol("2026-11-12", "closed")
    rows = _store_rows([], hol, location="Madhu Estate, Mumbai")
    assert rows["2026-11-12"]["status"] == "absent"
    # ...except Diwali (9 and 10 Nov 2026), a paid holiday for every employee (HR, 7 Dec 2026)
    assert _store_rows([], _hol("2026-11-09", "closed"), location="Madhu Estate, Mumbai")["2026-11-09"]["status"] == "holiday"


def test_open_till_4pm_full_day_if_worked_half_day_lost_if_not():
    hol = _hol("2026-11-07", "open_till_4pm", "Choti Diwali")
    worked = [datetime(2026, 11, 7, 10, 0, tzinfo=IST), datetime(2026, 11, 7, 16, 30, tzinfo=IST)]
    assert _store_rows(worked, hol)["2026-11-07"]["status"] == "present"
    absent = _store_rows([], hol)["2026-11-07"]
    assert absent["status"] == "half_day" and absent["half_day_holiday"] is True
    # approved leave still follows the leave policy (its own branch), not the half-day rule
    on_leave = _store_rows([], hol, leaves={date(2026, 11, 7): "paid"})["2026-11-07"]
    assert on_leave["status"] == "leave"


def test_pedder_road_monthly_pay_for_nov_7_and_9():
    from payroll import compute_monthly_summary
    emp = {**EMPLOYEE, "employee_category": "factory_retail", "location": "Pedder Road, Mumbai", "basic": 30000.0}
    hol = [
        {"holiday_date": "2026-11-07", "description": "Choti Diwali", "day_type": "open_till_4pm", "location": "Pedder Road"},
        {"holiday_date": "2026-11-09", "description": "Govardhan Puja", "day_type": "closed", "location": "Mumbai"},
    ]
    s = compute_monthly_summary(emp, 2026, 11, [], holidays=hol)
    daily = {r["date"]: r for r in s["daily"]}
    assert daily["2026-11-09"]["status"] == "holiday"
    assert daily["2026-11-07"]["status"] == "half_day"
    # Same month at another retail store (no store-calendar rule): Nov 7 is a plain absence. Nov 9
    # (Diwali) is now a paid holiday for every employee, so only the Nov 7 half day differs.
    other = compute_monthly_summary({**emp, "location": "Madhu Estate, Mumbai"}, 2026, 11, [], holidays=hol)
    assert {r["date"]: r for r in other["daily"]}["2026-11-09"]["status"] == "holiday"
    assert round(s["paid_days"] - other["paid_days"], 1) == 0.5  # Nov 7 half day (0.5)
    assert round(other["without_pay_days"] - s["without_pay_days"], 1) == 0.5


def test_missed_clock_out_correction_keeps_the_real_punch_in():
    # HR approved "I left at 19:40" (claimed_out only). The raw 10:05 punch-in
    # must still show, with real hours — it used to vanish, leaving In = blank.
    from payroll import compute_daily_attendance
    punches = [datetime(2026, 11, 2, 10, 5, tzinfo=IST)]
    overrides = {date(2026, 11, 2): {"status_override": "present", "first_in": None, "last_out": time(19, 40)}}
    rows = {r["date"]: r for r in compute_daily_attendance(2026, 11, punches, 8, overrides, None, 6, time_slot="10:00 AM – 7:00 PM")}
    r = rows["2026-11-02"]
    assert r["first_in"].startswith("2026-11-02T10:05") and r["last_out"].startswith("2026-11-02T19:40")
    assert round(r["hours_worked"], 2) == 9.58 and r["status"] == "present"


def test_correction_with_both_sides_or_no_raw_punch_is_untouched():
    from payroll import compute_daily_attendance
    ov = {date(2026, 11, 2): {"status_override": "present", "first_in": None, "last_out": time(19, 40)}}
    r = {x["date"]: x for x in compute_daily_attendance(2026, 11, [], 8, ov, None, 6)}["2026-11-02"]
    assert r["first_in"] is None  # nothing to recover
    both = {date(2026, 11, 2): {"status_override": "present", "first_in": time(9, 0), "last_out": time(18, 0)}}
    punches = [datetime(2026, 11, 2, 10, 5, tzinfo=IST)]
    r = {x["date"]: x for x in compute_daily_attendance(2026, 11, punches, 8, both, None, 6)}["2026-11-02"]
    assert r["first_in"].startswith("2026-11-02T09:00")


def test_store_holiday_rule_never_overrides_an_imported_register_day():
    from payroll import compute_daily_attendance
    reg = {"status_override": "present", "first_in": time(10, 0), "last_out": time(19, 0),
           "register": {"credit": 1.0, "work_hours": 9.0, "ot_hours": 0.0, "late_count": None, "shift_code": "G"}}
    hol = _hol("2026-11-09", "closed", "Govardhan Puja")
    rows = {r["date"]: r for r in compute_daily_attendance(
        2026, 11, [], 8, {date(2026, 11, 9): reg}, None, 6, holidays=hol, holiday_all_staff=True)}
    assert rows["2026-11-09"]["register_credit"] == 1.0 and rows["2026-11-09"]["status"] == "present"


# ── Display consistency under Policy v3 (2026-11-24 audit) ──────────────────

def test_v3_every_yellow_card_day_is_marked_late_and_counted():
    # 10:05 (Daily Tolerance) and 10:15 (Extended Buffer) earn Yellow Cards
    # under v3 although they sit inside v2's old 10:20 grace. The day must be
    # flagged late (badge, dispute button, digest) and counted in late_days.
    punches = _punch_at(2026, 9, 23, 10, 5) + _punch_at(2026, 9, 24, 10, 15) + _punch_at(2026, 9, 25, 9, 58)
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 10, punches)
    days = {r["date"]: r for r in summary["daily"]}
    assert days["2026-09-23"]["late"] is True
    assert days["2026-09-24"]["late"] is True
    assert days["2026-09-25"]["late"] is False
    assert summary["late_days"] == summary["late_mark_count"] == 2
    assert summary["on_time_days"] == 1


def test_v3_charged_day_is_never_shown_as_on_time():
    late_days = [(2026, 9, 23), (2026, 9, 24), (2026, 9, 25), (2026, 9, 28)]
    punches = [p for day in late_days for p in _punch_at(*day, 10, 15)]
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 10, punches)
    for r in summary["daily"]:
        if r.get("lop_days"):
            assert r["late"] is True


def test_quarter_day_paid_days_keep_two_decimals():
    # One ¼-day deduction: 25.75-style figures must not be rounded to 1 dp.
    late_days = [(2026, 9, 23), (2026, 9, 24), (2026, 9, 25), (2026, 9, 28)]
    punches = [p for day in late_days for p in _punch_at(*day, 10, 15)]
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 10, punches)
    assert summary["lop_days"] == 0.25
    assert round(summary["paid_days"] * 100) % 25 == 0
    assert round(summary["without_pay_days"] * 100) % 25 == 0


def test_corrected_day_on_weekly_off_carries_no_late_or_card():
    # Sun 27 Sept 2026 is the weekly off; an HR correction with an 11:30 in
    # must still read as WOP, never a Yellow Card or deduction.
    overrides = {date(2026, 9, 27): {"status_override": "present", "first_in": time(11, 30), "last_out": time(19, 0)}}
    summary = compute_monthly_summary(CORPORATE_EMPLOYEE, 2026, 10, [], overrides=overrides)
    day = next(r for r in summary["daily"] if r["date"] == "2026-09-27")
    assert day["worked_on_weekly_off"] is True
    assert day["late"] is False
    assert "lop_days" not in day
    assert summary["late_mark_count"] == 0


def test_range_attendance_marks_v3_late_like_the_payslip():
    from payroll import compute_attendance_for_range
    punches = _punch_at(2026, 9, 23, 10, 5) + _punch_at(2026, 9, 24, 9, 55)
    daily = compute_attendance_for_range(CORPORATE_EMPLOYEE, date(2026, 9, 23), date(2026, 9, 24), punches)
    by = {r["date"]: r for r in daily}
    assert by["2026-09-23"]["late"] is True
    assert by["2026-09-23"]["late_band_v3"] == "daily_tolerance"
    assert by["2026-09-24"]["late"] is False
    assert all("lop_days" not in r for r in daily)


def test_finish_past_1230_am_earns_comp_off_for_corporate_and_never_for_non_corporate():
    day1_in = datetime(2026, 1, 5, 10, 0, tzinfo=IST)
    early_out = datetime(2026, 1, 6, 0, 15, tzinfo=IST)
    rows = compute_daily_attendance(2026, 1, [day1_in, early_out], 8, weekly_off_day=6, is_corporate=True)
    assert "midnight_comp_off" not in next(r for r in rows if r["date"] == "2026-01-05")   # before 12:30 AM earns nothing
    rows = compute_daily_attendance(2026, 1, [day1_in, early_out], 8, weekly_off_day=6, is_corporate=False)
    assert "midnight_comp_off" not in next(r for r in rows if r["date"] == "2026-01-05")
    late_out = datetime(2026, 1, 6, 1, 10, tzinfo=IST)
    rows = compute_daily_attendance(2026, 1, [day1_in, late_out], 8, weekly_off_day=6, is_corporate=False)
    assert "midnight_comp_off" not in next(r for r in rows if r["date"] == "2026-01-05")
    rows = compute_daily_attendance(2026, 1, [day1_in, late_out], 8, weekly_off_day=6, is_corporate=True)
    assert next(r for r in rows if r["date"] == "2026-01-05")["midnight_comp_off"] is True


def test_corrected_day_next_day_finish_only_earns_comp_off_for_a_real_late_night():
    def day(out):
        ov = {date(2026, 12, 21): {"status_override": "present", "first_in": time(11, 7), "last_out": out, "last_out_date": "2026-12-22"}}
        rows = compute_daily_attendance(2026, 12, [], 8, weekly_off_day=6, is_corporate=True, ot_eligible=False, overrides=ov)
        return next(r for r in rows if r["date"] == "2026-12-21")
    assert day(time(0, 45))["midnight_comp_off"] is True
    assert "midnight_comp_off" not in day(time(0, 10))
    assert "midnight_comp_off" not in day(time(23, 22))   # 11:22 PM ticked as "next day" (14000, 21 Dec 2026)


def test_override_with_next_day_clock_out_counts_overnight_hours():
    from datetime import date as _d, time as _t
    from payroll import _apply_override
    r = _apply_override(_d(2026, 11, 20), {"status_override": "present", "first_in": _t(20, 0), "last_out": _t(2, 0), "last_out_date": "2026-11-21"}, 8)
    assert round(r["hours_worked"], 1) == 6.0
    assert r["last_out"].startswith("2026-11-21T02:00")


def test_post_midnight_clock_out_is_recorded_on_the_shift_day_with_hours_and_ot():
    day_in = datetime(2026, 1, 5, 10, 0, tzinfo=IST)
    true_out = datetime(2026, 1, 6, 1, 0, tzinfo=IST)
    rows = compute_daily_attendance(2026, 1, [day_in, true_out], 8, weekly_off_day=6, is_corporate=True)
    r = next(x for x in rows if x["date"] == "2026-01-05")
    assert r["last_out"] == true_out.isoformat() and r["last_out_next_day"] is True
    assert r["hours_worked"] == 15.0
    assert r["ot_hours"] > 0


# ── HR, 28 Nov 2026: Rushikesh Chande (14570) and Sagar Pawar (14027) ──

RUSHI_SLOT = "10:00 AM – 6:30 PM"


def test_saturday_extra_hours_carry_over_the_weekly_off_to_monday():
    # Sat 14 Nov: short Saturday ends 3 PM, worked 09:56-17:56 (~2h56 extra -> 88 min).
    # Sun 15 Nov weekly off. Mon 16 Nov in 10:13: inside the allowance, so no Yellow Card / LOP.
    punches = [
        datetime(2026, 11, 14, 9, 56, tzinfo=IST), datetime(2026, 11, 14, 17, 56, tzinfo=IST),
        datetime(2026, 11, 16, 10, 13, tzinfo=IST), datetime(2026, 11, 16, 18, 45, tzinfo=IST),
    ]
    rows = compute_daily_attendance(2026, 11, punches, 8, weekly_off_day=6, time_slot=RUSHI_SLOT,
                                    is_corporate=True, ot_eligible=False)
    sat = next(r for r in rows if r["date"] == "2026-11-14")
    mon = next(r for r in rows if r["date"] == "2026-11-16")
    assert sat["ot_hours"] == 0.0 and sat["extra_hours"] == 2.93  # OT pay unchanged
    assert mon["late_allowance_from"] == "2026-11-14"
    assert mon["late_excused_by_extra_hours"] is True
    summary = apply_late_coming_policy_v3(rows, RUSHI_SLOT)
    assert not mon.get("late_band_v3") and not mon.get("lop_days")
    assert summary["yellow_card_count"] == 0


def test_allowance_does_not_skip_a_worked_day_or_absence():
    punches = [
        datetime(2026, 11, 14, 9, 56, tzinfo=IST), datetime(2026, 11, 14, 17, 56, tzinfo=IST),
        datetime(2026, 11, 17, 10, 13, tzinfo=IST), datetime(2026, 11, 17, 18, 45, tzinfo=IST),
    ]  # Monday 16th absent: Tuesday gets nothing
    rows = compute_daily_attendance(2026, 11, punches, 8, weekly_off_day=6, time_slot=RUSHI_SLOT,
                                    is_corporate=True, ot_eligible=False)
    tue = next(r for r in rows if r["date"] == "2026-11-17")
    assert "late_allowance_minutes" not in tue


def test_dispute_clock_out_typed_on_12_hour_clock_is_read_as_pm():
    from datetime import time as t
    # Both sides claimed: 10:00 in, "07:00" out -> 7 PM, 9 hours.
    rows = compute_daily_attendance(2026, 11, [], 8, weekly_off_day=6, time_slot="Flexible", is_corporate=True,
                                    overrides={date(2026, 11, 11): {"status_override": "present", "first_in": t(10, 0), "last_out": t(7, 0)}})
    r = next(r for r in rows if r["date"] == "2026-11-11")
    assert r["last_out"].startswith("2026-11-11T19:00") and r["hours_worked"] == 9.0 and r["last_out_read_as_pm"]


def test_missed_clock_out_fills_real_clock_in_and_reads_out_as_pm():
    from datetime import time as t
    punches = [datetime(2026, 11, 12, 10, 5, tzinfo=IST)]
    rows = compute_daily_attendance(2026, 11, punches, 8, weekly_off_day=6, time_slot="Flexible", is_corporate=True,
                                    overrides={date(2026, 11, 12): {"status_override": "present", "first_in": None, "last_out": t(7, 0)}})
    r = next(r for r in rows if r["date"] == "2026-11-12")
    assert r["first_in"].startswith("2026-11-12T10:05") and r["last_out"].startswith("2026-11-12T19:00")
    assert r["hours_worked"] == 8.92


def test_approved_day_without_times_keeps_real_punches_and_midnight_finish():
    punches = [
        datetime(2026, 11, 20, 10, 7, tzinfo=IST), datetime(2026, 11, 20, 18, 25, tzinfo=IST),
        datetime(2026, 11, 21, 0, 13, tzinfo=IST), datetime(2026, 11, 21, 10, 30, tzinfo=IST),
    ]
    rows = compute_daily_attendance(2026, 11, punches, 8, weekly_off_day=6, time_slot="Flexible", is_corporate=True,
                                    overrides={date(2026, 11, 20): {"status_override": "present", "first_in": None, "last_out": None}})
    r = next(r for r in rows if r["date"] == "2026-11-20")
    assert r["first_in"].startswith("2026-11-20T10:07")
    assert r["last_out"].startswith("2026-11-21T00:13")
    assert r["hours_worked"] == 14.1


def test_dispute_clock_out_just_after_midnight_is_next_day_not_noon():
    from datetime import time as t
    punches = [datetime(2026, 11, 3, 10, 2, tzinfo=IST)]
    rows = compute_daily_attendance(2026, 11, punches, 8, weekly_off_day=6, time_slot="10:00 AM – 7:00 PM", is_corporate=True,
                                    overrides={date(2026, 11, 3): {"status_override": "present", "first_in": None, "last_out": t(0, 5)}})
    r = next(r for r in rows if r["date"] == "2026-11-03")
    assert r["last_out"].startswith("2026-11-04T00:05") and r["hours_worked"] == 14.05 and r["last_out_next_day"]


def test_approved_dispute_day_is_a_full_day_without_late_card():
    from datetime import time as t
    punches = [datetime(2026, 11, 12, 10, 40, tzinfo=IST)]
    rows = compute_daily_attendance(2026, 11, punches, 8, weekly_off_day=6, time_slot="10:00 AM – 7:00 PM", is_corporate=True,
                                    overrides={date(2026, 11, 12): {"status_override": "present", "first_in": None,
                                                                     "last_out": t(7, 0), "from_dispute": True}})
    r = next(r for r in rows if r["date"] == "2026-11-12")
    assert r["dispute_approved"] is True
    summary = apply_late_coming_policy_v3(rows, "10:00 AM – 7:00 PM")
    assert summary["yellow_card_count"] == 0 and not r.get("lop_days")


def test_hr_correction_without_dispute_is_still_banded():
    from datetime import time as t
    rows = compute_daily_attendance(2026, 11, [], 8, weekly_off_day=6, time_slot="10:00 AM – 7:00 PM", is_corporate=True,
                                    overrides={date(2026, 11, 12): {"status_override": "present", "first_in": t(10, 40), "last_out": t(19, 0)}})
    apply_late_coming_policy_v3(rows, "10:00 AM – 7:00 PM")
    r = next(r for r in rows if r["date"] == "2026-11-12")
    assert r.get("late_band_v3") == "level1"


def test_paid_cycles_before_nov_2026_keep_the_old_rules():
    from datetime import time as t
    # Sat 10 Oct -> Mon 12 Oct (Oct cycle, already paid): no carry-over, no PM reading.
    punches = [
        datetime(2026, 10, 10, 9, 56, tzinfo=IST), datetime(2026, 10, 10, 17, 56, tzinfo=IST),
        datetime(2026, 10, 12, 10, 13, tzinfo=IST), datetime(2026, 10, 12, 18, 45, tzinfo=IST),
    ]
    rows = compute_daily_attendance(2026, 10, punches, 8, weekly_off_day=6, time_slot=RUSHI_SLOT, is_corporate=True, ot_eligible=False,
                                    overrides={date(2026, 10, 14): {"status_override": "present", "first_in": t(10, 0), "last_out": t(7, 0), "from_dispute": True}})
    mon = next(r for r in rows if r["date"] == "2026-10-12")
    assert "late_allowance_minutes" not in mon
    wed = next(r for r in rows if r["date"] == "2026-10-14")
    assert wed["hours_worked"] == 0.0 and not wed.get("dispute_approved")


# ── HR, 28 Nov 2026: night crews' approved disputes (Prashant, Prachit, Ajay ...) ──

def _disp_day(day, reason, claimed_in=None, claimed_out=None, punches=(), slot="10:00 AM – 7:00 PM", corporate=True):
    from datetime import time as t
    d = date(2026, 11, day)
    ov = {"status_override": "present", "first_in": t.fromisoformat(claimed_in) if claimed_in else None,
          "last_out": t.fromisoformat(claimed_out) if claimed_out else None, "from_dispute": True,
          "note": f"Approved dispute (HR): {reason}"}
    rows = compute_daily_attendance(2026, 11, list(punches), 8, weekly_off_day=6, time_slot=slot,
                                    is_corporate=corporate, overrides={d: ov})
    return next(r for r in rows if r["date"] == d.isoformat())


def test_full_night_claimed_2am_is_next_morning_not_2pm():
    r = _disp_day(13, "Full night  Checking box with Santosh master", claimed_out="02:00",
                  punches=[datetime(2026, 11, 13, 9, 57, tzinfo=IST)])
    assert r["last_out"].startswith("2026-11-14T02:00") and r["hours_worked"] == 16.05 and r["ot_hours"] == 7.05
    assert r["midnight_comp_off"] is True


def test_explicit_am_in_reason_wins():
    r = _disp_day(21, "Box cheking  In time :- 9:57 Out time:- 6 am", claimed_out="06:00",
                  punches=[datetime(2026, 11, 21, 9, 58, tzinfo=IST)])
    assert r["last_out"].startswith("2026-11-22T06:00")


def test_out_time_only_in_reason_text():
    r = _disp_day(20, "full night for inventory Audit out punch night 2:22",
                  punches=[datetime(2026, 11, 20, 9, 38, tzinfo=IST)])
    assert r["last_out"].startswith("2026-11-21T02:22") and r["last_out_from_reason"]


def test_daytime_out_without_night_stays_pm():
    r = _disp_day(17, "Went to market  Out time 8:46", claimed_out="08:45",
                  punches=[datetime(2026, 11, 17, 10, 47, tzinfo=IST)])
    assert r["last_out"].startswith("2026-11-17T20:45")


def test_range_in_reason_with_no_punches():
    r = _disp_day(3, "Final Store Launch Party - 3rd Nov - at the store 10:30 am to 1:30 am")
    assert r["first_in"].startswith("2026-11-03T10:30") and r["last_out"].startswith("2026-11-04T01:30")


def test_numbers_that_are_not_times_are_ignored():
    r = _disp_day(10, "Informed our reporting manager about my leave in 15 days advance.",
                  punches=[datetime(2026, 11, 10, 10, 0, tzinfo=IST), datetime(2026, 11, 10, 19, 0, tzinfo=IST)])
    assert r["last_out"].startswith("2026-11-10T19:00")


def test_double_tapped_night_tail_is_not_a_clock_in():
    punches = [datetime(2026, 11, 21, 9, 44, tzinfo=IST), datetime(2026, 11, 22, 4, 1, tzinfo=IST),
               datetime(2026, 11, 22, 4, 1, 30, tzinfo=IST)]
    rows = compute_daily_attendance(2026, 11, punches, 8, weekly_off_day=6, time_slot="10:00 AM – 7:00 PM", is_corporate=True)
    sun = next(r for r in rows if r["date"] == "2026-11-22")
    assert sun["status"] != "present" and not sun.get("first_in")
    sat = next(r for r in rows if r["date"] == "2026-11-21")
    assert sat["last_out"].startswith("2026-11-22T04:01")


def test_claimed_clock_in_keeps_the_single_evening_punch():
    r = _disp_day(6, "Directly Going Pressto collect Dry cleaning", claimed_in="10:00",
                  punches=[datetime(2026, 11, 6, 21, 48, tzinfo=IST)])
    assert r["first_in"].startswith("2026-11-06T10:00") and r["last_out"].startswith("2026-11-06T21:48")


def test_reason_till_1_30am_beats_an_early_punch():
    r = _disp_day(10, "went to jade store till 1:30am ",
                  punches=[datetime(2026, 11, 10, 10, 48, tzinfo=IST), datetime(2026, 11, 10, 18, 33, tzinfo=IST)])
    assert r["last_out"].startswith("2026-11-11T01:30")


def test_full_night_time_without_out_word():
    r = _disp_day(13, "Checking for clutch box for full night  2 AM..", punches=[datetime(2026, 11, 13, 9, 16, tzinfo=IST)])
    assert r["last_out"].startswith("2026-11-14T02:00")


def test_out_known_but_no_clock_in_uses_shift_start():
    r = _disp_day(3, "full night in kalaghoda store store opening event out time night 3:30")
    assert r["first_in"].startswith("2026-11-03T10:00") and r["last_out"].startswith("2026-11-04T03:30")


def test_esic_needs_flag_yes_and_basic_within_ceiling():
    from routers.salary_structure import _apply_statutory
    from payroll import compute_monthly_summary  # noqa: F401  (import check: payslip path shares the same rule)
    row = {k: 0.0 for k in ("earn_basic", "earn_hra", "earn_conv", "earn_other_allow", "earn_bonus", "earn_leave_encash",
                            "earn_monthly_bonus", "earn_performance_linked_pay", "earn_retention", "earn_incentive")}
    row.update(earn_basic=15000.0, me_basic=15000.0)
    yes = _apply_statutory(dict(row), {"esic_applicable": True}, None, 11)
    no = _apply_statutory(dict(row), {"esic_applicable": False}, None, 11)
    assert yes["ded_esic"] > 0 and no["ded_esic"] == 0
    row.update(earn_basic=25000.0, me_basic=25000.0)
    assert _apply_statutory(dict(row), {"esic_applicable": True}, None, 11)["ded_esic"] == 0


# ── 2026-12-04: OT counts from login (pre-shift time) for assigned shifts ──
def test_ot_counts_pre_shift_login_and_post_shift_separately():
    from datetime import date
    import payroll
    d = date(2026, 12, 2)
    S = "10:00 AM – 7:00 PM"
    f = lambda a, b, slot=S, std=9.0: payroll._ot_hours(d, _punch(d, *a), _punch(d, *b), std, slot)
    assert f((9, 0), (19, 0)) == 1.0       # called in an hour early, leaves at shift end
    assert f((9, 0), (20, 0)) == 2.0       # early login + stays late
    assert f((10, 30), (20, 30)) == 1.5    # late start no longer cancels the evening
    assert f((10, 0), (19, 0)) == 0.0      # normal day
    assert f((9, 0), (13, 0)) == 0.0       # short day earns nothing
    assert f((15, 0), (20, 0)) == 0.0      # short day earns nothing
    # 7:40 PM slot: evening OT only after 7 PM, morning counted from login
    assert f((9, 0), (20, 0), "10:00 AM – 7:40 PM", 9.6667) == 2.0
    assert f((10, 0), (19, 30), "10:00 AM – 7:40 PM", 9.6667) == 0.5


def test_new_ot_rule_is_never_below_old_hours_beyond_standard():
    from datetime import date
    import payroll
    d = date(2026, 12, 2)
    S = "10:00 AM – 7:00 PM"
    for sh in range(7, 12):
        for eh in range(15, 23):
            a, b = _punch(d, sh, 0), _punch(d, eh, 0)
            old = max(0.0, (eh - sh) - 9.0)
            assert payroll._ot_hours(d, a, b, 9.0, S) >= old


def test_paid_cycles_before_effective_date_keep_old_ot_rule():
    from datetime import date
    import payroll
    d = date(2026, 10, 10)  # before OT_FROM_LOGIN_EFFECTIVE
    S = "10:00 AM – 7:00 PM"
    assert payroll._ot_hours(d, _punch(d, 9, 0), _punch(d, 19, 0), 9.0, S) == 1.0
    assert payroll._ot_hours(d, _punch(d, 9, 0), _punch(d, 18, 0), 9.0, S) == 0.0   # old rule: no credit for leaving early
    assert payroll._ot_hours(d, _punch(d, 10, 30), _punch(d, 20, 30), 9.0, S) == 1.0  # old rule nets late start against evening
    assert payroll._ot_hours(date(2026, 10, 23), _punch(date(2026, 10, 23), 10, 30), _punch(date(2026, 10, 23), 20, 30), 9.0, S) == 1.5


# ── 7 Nov 2026 (Choti Diwali) — LOCKED by HR, 16 Dec 2026 ─────────────────────────────────────────
# The store was open till 4pm: a company-policy half day. Whoever worked it is paid a FULL day at EVERY store with the
# entry, however short the clock hours (4h, 5h, 5h56m). Do not re-introduce the 6h short-day half day on this date
# (it used to hit Ahmedabad / Delhi but not Pedder Road). If this test fails, the change needs HR's sign-off first.
import pytest


@pytest.mark.parametrize("location", ["Pedder Road, Mumbai", "Ahmedabad", "Mehrauli (Ambawatta), Delhi", "Emporio, Delhi"])
@pytest.mark.parametrize("out_hour,out_min", [(14, 0), (15, 57), (16, 30)])
def test_7_nov_choti_diwali_worked_is_full_day_everywhere(location, out_hour, out_min):
    hol = _hol("2026-11-07", "open_till_4pm", "(Choti Diwali)")
    worked = [datetime(2026, 11, 7, 10, 0, tzinfo=IST), datetime(2026, 11, 7, out_hour, out_min, tzinfo=IST)]
    row = _store_rows(worked, hol, location=location)["2026-11-07"]
    assert row["status"] == "present", f"{location}: 7 Nov must stay a full day for anyone who worked it"
    assert not row.get("short_hours_half_day")


def test_late_night_comp_off_starts_at_1230_am_after_20_dec_too():
    day_in = datetime(2026, 12, 21, 10, 0, tzinfo=IST)
    early = datetime(2026, 12, 22, 0, 29, tzinfo=IST)
    rows = compute_daily_attendance(2026, 12, [day_in, early], 8, weekly_off_day=6, is_corporate=True, ot_eligible=False)
    assert "midnight_comp_off" not in next(r for r in rows if r["date"] == "2026-12-21")
    out = datetime(2026, 12, 22, 0, 30, tzinfo=IST)
    rows = compute_daily_attendance(2026, 12, [day_in, out], 8, weekly_off_day=6, is_corporate=True, ot_eligible=False)
    assert next(r for r in rows if r["date"] == "2026-12-21")["midnight_comp_off"] is True
    rows = compute_daily_attendance(2026, 12, [day_in, out], 8, weekly_off_day=6, is_corporate=True, ot_eligible=True)
    assert "midnight_comp_off" not in next(r for r in rows if r["date"] == "2026-12-21")   # OT people get OT, not comp-off
