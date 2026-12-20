from routers.offers import _checkpoints

BASE = {"id": "L1", "created_at": "2026-12-20T05:00:00+00:00", "approver_email": "a@x.com", "candidate_email": "c@x.com", "field_values": {}}


def states(out): return {s["key"]: s["state"] for s in out["steps"]}


def test_draft_waits_at_sending_to_the_approver():
    out = _checkpoints({**BASE, "approval_status": None}, [])
    assert states(out)["prepared"] == "done" and states(out)["sent_approver"] == "current"
    assert out["status"] == "draft"


def test_waiting_for_the_approver_to_sign():
    out = _checkpoints({**BASE, "approval_status": "awaiting_approval"}, [{"kind": "offer_approval", "status": "sent", "created_at": "2026-12-20T06:00:00+00:00", "to_email": "a@x.com"}])
    s = states(out)
    assert s["sent_approver"] == "done" and s["approver_signed"] == "current" and s["candidate_signed"] == "pending"
    assert out["steps"][1]["at"] == "2026-12-20T06:00:00+00:00"


def test_fully_signed_all_done():
    row = {**BASE, "approval_status": "accepted", "approved_at": "2026-12-20T07:00:00+00:00", "candidate_signed_at": "2026-12-20T08:00:00+00:00"}
    out = _checkpoints(row, [{"kind": "offer_signed", "status": "sent", "created_at": "2026-12-20T08:01:00+00:00"}])
    assert set(states(out).values()) == {"done"}


def test_cancelled_shows_withdrawn_and_no_current_step_and_history():
    row = {**BASE, "approval_status": "cancelled", "approved_at": "2026-12-20T07:00:00+00:00",
           "field_values": {"_history": [{"action": "cancel", "at": "2026-12-20T09:00:00+00:00", "by": "hr", "reason": "wrong role"}]}}
    out = _checkpoints(row, [])
    assert out["withdrawn"] and "current" not in states(out).values()
    assert out["events"][0]["reason"] == "wrong role"


def test_recalled_letter_is_back_at_the_start_with_the_recall_on_record():
    row = {**BASE, "approval_status": None, "field_values": {"_history": [{"action": "recall", "at": "t", "by": "hr", "reason": ""}]}}
    out = _checkpoints(row, [])
    assert states(out)["sent_approver"] == "current" and out["events"][0]["action"] == "recall"


def test_a_failed_email_is_listed_but_does_not_count_as_sent():
    out = _checkpoints({**BASE, "approval_status": "awaiting_approval"}, [{"kind": "offer_approval", "status": "failed", "error": "bounced", "created_at": "t", "to_email": "a@x.com"}])
    assert out["steps"][1]["at"] is None and out["emails"][0]["error"] == "bounced"
