"""Internships: move control and the interns-included switch are passed to jade-careers exactly. No network: proxy is a stub."""

import pytest

from routers import careers

USER = {"email": "person@office.example"}


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(careers, "_proxy", lambda method, path, user=None, **kw: seen.append((method, path, kw)) or {})
    return seen


@pytest.mark.parametrize(
    ("body", "sent"),
    [
        ({"to": "internships", "status": "Hired"}, {"to": "internships"}),
        ({"job_id": 12, "actor": "someone else"}, {"job_id": 12}),
    ],
)
def test_move_sends_only_the_destination(calls, body, sent):
    careers.move_application(5, body, USER)
    assert calls == [("POST", "/api/admin/applications/5/move", {"json": sent})]


def test_interns_are_only_included_when_asked(calls):
    args = dict(job_id=None, status="New", verdict=None, search=None, include_auto_rejected=None, include_rejected=None, flag=None, user=USER)
    careers.list_applications(**args, include_interns=None)
    careers.list_applications(**args, include_interns="1")
    assert "include_interns" not in calls[0][2]["params"]
    assert calls[1][2]["params"]["include_interns"] == "1"
