from routers import reports


def test_counts_cover_every_column_and_leave_goes_to_pl_except_comp_off():
    daily = [
        {"status": "present"}, {"status": "present", "worked_on_weekly_off": True}, {"status": "weekoff"}, {"status": "holiday"},
        {"status": "leave", "leave_type": "paid"}, {"status": "leave", "leave_type": "compassionate"}, {"status": "leave", "leave_type": "comp_off"},
        {"status": "half_day"}, {"status": "wfh"}, {"status": "absent"}, {"status": "absent", "single_punch": True},
        {"status": "present", "lop_days": 0.25}, {"status": "present", "lop_days": 0.5},
    ]
    c = reports.attendance_final_counts(daily)
    assert c == {"present": 4, "weekoff": 1, "pl": 2, "holiday": 1, "comp_off": 1, "half_day": 2, "absent": 2, "deductions": 0.75}


def test_empty_days_are_zero():
    assert reports.attendance_final_counts(None)["present"] == 0


def test_route_needs_the_restricted_reports_permission():
    route = next(r for r in reports.router.routes if getattr(r, "path", "") == "/api/reports/attendance-final")
    assert route.dependant.dependencies
