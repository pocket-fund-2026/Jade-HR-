"""Nehal sir's login gets bill mail, sign-in mail and the Friday leave summary; no other HR mail."""
import email_service as es


def _with_addrs(monkeypatch, addrs):
    monkeypatch.setattr(es, "_bills_only_addrs", lambda: set(addrs))


def test_leave_wfh_and_dispute_mail_to_a_bills_only_login_is_blocked(monkeypatch):
    _with_addrs(monkeypatch, {"nehal@company.in"})
    logged = []
    monkeypatch.setattr(es, "log_attempt", lambda *a, **k: logged.append(a))
    for kind in ("leave_reminder", "leave_request", "wfh", "dispute", "exit_clearance", "general"):
        assert es.send_email_detailed("nehal@company.in", "s", "b", kind=kind) == (True, None)
    assert len(logged) == 6 and all(a[3] == "skipped" for a in logged)


def test_bills_signin_and_weekly_summary_are_not_blocked(monkeypatch):
    _with_addrs(monkeypatch, {"nehal@company.in"})
    for kind in ("invoice", "employee_bill", "leave_weekly_summary", "magic_link", "password_reset"):
        assert es._bills_only_blocked("nehal@company.in", kind) is False


def test_everyone_else_is_unaffected(monkeypatch):
    _with_addrs(monkeypatch, {"nehal@company.in"})
    assert es._bills_only_blocked("someone@company.in", "leave_reminder") is False


def test_weekly_summary_lists_leave_and_disputes_in_one_mail():
    from routers import leave_reminders as lr
    rows = [{"hr_employees": {"first_name": "Asha", "last_name": "K"}, "issue_type": "late_coming", "date": "2026-12-17", "status": "pending"},
            {"hr_employees": {"first_name": "Ravi", "last_name": ""}, "issue_type": "both", "date": "2026-12-18", "status": "approved"}]
    lines = lr._weekly_dispute_lines(rows)
    assert lines == ["  • Asha K: late coming, for 2026-12-17, waiting for a decision",
                     "  • Ravi: missed clock-in and clock-out, for 2026-12-18, approved"]
