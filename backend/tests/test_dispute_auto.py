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


def _row(would, status):
    return {"shadow_would": would, "status": status}


def test_trial_summary_counts_matches_and_misses():
    from dispute_auto import trial_summary as t
    s = t([_row("approve", "approved")] * 3 + [_row("approve", "rejected"), _row("needs_person", "approved"), _row("needs_person", "rejected"), {"status": "pending", "shadow_would": "approve"}, {"status": "approved"}])
    assert (s["decided"], s["suggested_approve"], s["matched"], s["wrong"], s["approved_not_suggested"], s["approved_total"]) == (6, 4, 3, 1, 1, 4)
    assert not s["ready_to_consider"] and "Not ready" in s["verdict"]


def test_trial_needs_enough_clean_cases_before_it_is_ready():
    from dispute_auto import trial_summary as t, MIN_TRIAL_CASES
    assert "Too early" in t([_row("approve", "approved")] * 5)["verdict"] and not t([_row("approve", "approved")] * 5)["ready_to_consider"]
    ok = t([_row("approve", "approved")] * MIN_TRIAL_CASES)
    assert ok["ready_to_consider"] and "never switched on automatically" in ok["verdict"]
    assert t([])["suggested_approve"] == 0
