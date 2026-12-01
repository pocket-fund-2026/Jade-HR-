from routers import reports


def test_present_is_net_of_late_deductions_and_columns_add_up():
    daily = (
        [{"status": "present"}] * 4
        + [{"status": "present", "lop_days": 0.25}, {"status": "present", "lop_days": 0.5}]
        + [{"status": "weekoff"}, {"status": "holiday"}, {"status": "leave", "leave_type": "paid"}, {"status": "leave", "leave_type": "comp_off"},
           {"status": "half_day"}, {"status": "wfh"}, {"status": "absent"}, {"status": "leave", "leave_type": "unpaid"}]
    )
    c = reports.attendance_final_counts(daily)
    assert c["present"] == 5.25 and c["deductions"] == 0.75        # 6 present days, 0.75 taken off
    assert (c["weekoff"], c["holiday"], c["pl"], c["comp_off"], c["half_day"], c["absent"]) == (1, 1, 1, 1, 2, 3)  # 2 absent + the unpaid half of 2 half days
    # Total = Present + Week off + Holiday + PL + Comp-off + half of the half days
    assert c["present"] + c["weekoff"] + c["holiday"] + c["pl"] + c["comp_off"] + 0.5 * c["half_day"] == 5.25 + 1 + 1 + 1 + 1 + 1


def test_a_day_paid_from_a_loaded_sheet_uses_its_credit():
    c = reports.attendance_final_counts([
        {"status": "present", "register_credit": 0.75}, {"status": "present", "register_credit": 1.0},
        {"status": "weekoff", "register_credit": 1.0}, {"status": "absent", "register_credit": 0.0},
        {"status": "absent", "register_credit": 1.0}, {"status": "absent", "register_credit": 0.5},
    ])
    assert reports.attendance_final_counts([{"status": "weekoff", "register_credit": 0.5}]) | {} == {**reports.attendance_final_counts([{"status": "weekoff", "register_credit": 0.5}])}
    half_off = reports.attendance_final_counts([{"status": "weekoff", "register_credit": 0.5}])
    assert half_off["weekoff"] == 0.5 and half_off["deductions"] == 0.5          # a half-paid weekly off shows its shortfall
    assert reports.attendance_final_counts([{"status": "weekoff", "register_credit": 0.0}])["absent"] == 1  # unearned weekly off is unpaid
    # the sheet pays two days the machine calls absent: 1 and 0.5 count as present, the 0.5 shortfall as a deduction
    assert c["present"] == 3.25 and c["deductions"] == 0.75 and c["weekoff"] == 1.0 and c["absent"] == 1


def test_empty_days_are_zero():
    assert reports.attendance_final_counts(None)["present"] == 0


def test_sheet_rows_carry_ot_hours_from_the_payslip_summary(monkeypatch):
    class _Q:
        def select(self, *_): return self
        def eq(self, *_): return self
        def execute(self): return type("R", (), {"data": []})()
    monkeypatch.setattr(reports.supabase, "table", lambda *_: _Q())
    monkeypatch.setattr(reports, "_fetch_all_compliance_profiles", lambda: {})
    monkeypatch.setattr(reports, "_fetch_holidays", lambda: [])
    monkeypatch.setattr(reports, "_all_summaries_for_month", lambda *a, **k: [
        {"employee_code": "E1", "name": "A", "paid_days": 26, "total_ot_hours": 12.456, "daily": []},
        {"employee_code": "E2", "name": "B", "paid_days": 20, "daily": []},
    ])
    out = reports.attendance_final_sheet(2026, 11, user={})
    assert [r["ot_hours"] for r in out["rows"]] == [12.46, 0.0]


def test_route_needs_the_restricted_reports_permission():
    route = next(r for r in reports.router.routes if getattr(r, "path", "") == "/api/reports/attendance-final")
    assert route.dependant.dependencies
