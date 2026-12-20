from dispute_auto import shadow_decision

D = lambda **k: {"issue_type": "leave", "status": "pending", "date": "2026-12-10", **k}


def test_only_pending_leave_disputes_get_a_suggestion():
    assert shadow_decision(D(issue_type="both"), {}, True) is None
    assert shadow_decision(D(status="approved"), {}, True) is None


def test_all_staff_holiday_with_leave_charged_would_approve():
    out = shadow_decision(D(date="2026-11-10"), {"worked_hours": None}, True)
    assert out["would"] == "approve" and "Diwali" in out["reason"]


def test_full_day_of_punches_with_leave_charged_would_approve():
    assert shadow_decision(D(), {"worked_hours": 8.6}, True)["would"] == "approve"


def test_everything_else_needs_a_person():
    assert shadow_decision(D(), {"worked_hours": 4.0}, True)["would"] == "needs_person"
    assert shadow_decision(D(), {"worked_hours": None}, True)["would"] == "needs_person"
    assert shadow_decision(D(), {"worked_hours": 9.0}, False)["would"] == "needs_person"   # no leave charged: nothing to give back
