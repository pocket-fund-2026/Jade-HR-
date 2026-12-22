"""School outreach: claim -> mail -> report, HR in cc, no send in test mode. No network: proxy and email are stubs."""

import pytest
from fastapi import HTTPException

import email_service
import workflow_log
from routers import careers_schools as cs

USER = {"email": "person@office.example", "first_name": "H", "last_name": "R"}
MAIL = {"to": "placements@college.example", "cc": ["hr@office.example"], "reply_to": "careers@office.example", "subject": "S", "text": "T",
        "html": "<p>T</p>", "send_id": 9, "school": "NIFT Delhi"}


@pytest.fixture
def wired(monkeypatch):
    calls, mails, state = [], [], {"result": (True, None)}

    def proxy(method, path, user=None, **kw):
        calls.append((method, path, kw.get("json")))
        return dict(MAIL)

    def send(to, subject, text, **kw):
        mails.append((to, subject, kw))
        return state["result"]

    monkeypatch.setattr(cs, "_proxy", proxy)
    monkeypatch.setattr(email_service, "send_email_detailed", send)
    monkeypatch.setattr(email_service, "HR_MAIL_TEST_ONLY", "")
    monkeypatch.setattr(workflow_log, "record_step", lambda *a, **k: None)
    return calls, mails, state


def test_send_claims_first_then_mails_with_hr_in_cc_and_reports(wired):
    calls, mails, _ = wired
    assert cs.school_send(3, {"kind": "intro"}, USER)["ok"]
    assert [c[1] for c in calls] == ["/api/admin/schools/3/claim", "/api/admin/schools/sends/9/result"]
    assert calls[1][2] == {"ok": True, "error": None}
    to, _, kw = mails[0]
    assert to == MAIL["to"] and kw["cc"] == MAIL["cc"] and kw["reply_to"] == MAIL["reply_to"]


def test_failed_mail_is_reported_so_it_can_be_retried(wired):
    calls, _, state = wired
    state["result"] = (False, "http_500")
    with pytest.raises(HTTPException) as e:
        cs.school_send(3, {}, USER)
    assert e.value.status_code == 502 and calls[-1][2] == {"ok": False, "error": "http_500"}


def test_nothing_is_claimed_or_sent_in_mail_test_mode(wired, monkeypatch):
    calls, mails, _ = wired
    monkeypatch.setattr(email_service, "HR_MAIL_TEST_ONLY", "someone@office.example")
    with pytest.raises(HTTPException):
        cs.school_send(3, {}, USER)
    assert not calls and not mails


def test_refused_claim_sends_nothing(wired, monkeypatch):
    _, mails, _ = wired

    def refuse(*a, **k):
        raise HTTPException(status_code=409, detail="already gone")

    monkeypatch.setattr(cs, "_proxy", refuse)
    with pytest.raises(HTTPException):
        cs.school_send(3, {}, USER)
    assert not mails


def test_test_mail_goes_only_to_the_signed_in_person(wired):
    calls, mails, _ = wired
    assert cs.school_test(3, {"kind": "followup"}, USER)["to"] == USER["email"]
    assert mails[0][0] == USER["email"] and not mails[0][2].get("cc") and mails[0][1].startswith("[Test]")
    assert all("claim" not in c[1] for c in calls)
    with pytest.raises(HTTPException):
        cs.school_send(3, {"kind": "spam"}, USER)
