"""Routine mail to the HR inbox is held for the daily summary; action-needed mail still goes out at once."""
import email_service as es


def _capture(monkeypatch):
    log, sent = [], []
    monkeypatch.setattr(es, "log_attempt", lambda kind, to, subject, status, *a, **k: log.append((kind, status)))
    monkeypatch.setattr(es, "is_configured", lambda: True)
    monkeypatch.setattr(es, "RESEND_API_KEY", "re_x")
    monkeypatch.setattr(es, "EMAIL_TRANSPORT", "resend")
    monkeypatch.setattr(es, "_resend_send", lambda payload: sent.append(payload) or "id1")
    monkeypatch.setattr(es, "HR_MAIL_TEST_ONLY", "")
    monkeypatch.setattr(es, "HR_SUMMARY_ENABLED", True)
    return log, sent


def test_routine_kind_to_hr_is_held(monkeypatch):
    log, sent = _capture(monkeypatch)
    ok, err = es.send_email_detailed(es.HR_NOTIFY_EMAIL, "Leave request from A", "b", kind="leave_submitted")
    assert (ok, err) == (True, None) and not sent and log == [("leave_submitted", "held")]


def test_urgent_kind_to_hr_is_sent(monkeypatch):
    log, sent = _capture(monkeypatch)
    for kind in ("exit_signoff_request", "offer_approval", "access_revocation_notice", "invoice", "salary_hold", "magic_link"):
        es.send_email_detailed(es.HR_NOTIFY_EMAIL, "x", "b", kind=kind)
    assert len(sent) == 6 and all(s == "sent" for _, s in log)


def test_routine_kind_to_someone_else_is_sent(monkeypatch):
    log, sent = _capture(monkeypatch)
    es.send_email_detailed("manager@jadecouture.com", "Leave request from A", "b", kind="leave_submitted")
    assert len(sent) == 1 and log == [("leave_submitted", "sent")]


def test_switch_off_sends_everything(monkeypatch):
    log, sent = _capture(monkeypatch)
    monkeypatch.setattr(es, "HR_SUMMARY_ENABLED", False)
    es.send_email_detailed(es.HR_NOTIFY_EMAIL, "x", "b", kind="hr_actions")
    assert len(sent) == 1


def test_summary_folds_events_and_keeps_only_newest_snapshot():
    rows = [
        {"kind": "leave_submitted", "subject": "Leave request from A (d1)", "created_at": "1"},
        {"kind": "leave_submitted", "subject": "Leave request from A (d1)", "created_at": "2"},
        {"kind": "leave_submitted", "subject": "Leave request from B (d2)", "created_at": "3"},
        {"kind": "hr_actions", "subject": "HR: 90 items need a person today", "created_at": "4"},
        {"kind": "hr_actions", "subject": "HR: 103 items need a person today", "created_at": "5"},
    ]
    subject, body = es.render_held_summary(rows, "16 Dec 2026")
    assert subject == "HR summary, 16 Dec 2026: 4 routine updates"
    assert body.startswith("Hi Nimit,") and "Where things stand" in body
    assert "Leave request from A (d1)  (x2)" in body and "Leave request from B (d2)" in body
    assert "103 items" in body and "90 items" not in body
