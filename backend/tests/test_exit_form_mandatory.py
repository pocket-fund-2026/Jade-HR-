import pytest
from fastapi import HTTPException

from routers import exit_procedure as ep
from models import ExitInterviewSubmit


def test_biggest_reason_is_required(monkeypatch):
    monkeypatch.setattr(ep, "_open_exit_for", lambda _id: {"id": "x"})
    with pytest.raises(HTTPException) as e:
        ep.submit_my_exit_interview(ExitInterviewSubmit(reason_other="   "), {"id": "u"})
    assert e.value.status_code == 400


def test_mandatory_now_from_last_working_day(monkeypatch):
    monkeypatch.setattr(ep, "_open_exit_for", lambda _id: {"id": "x", "resignation_date": "2026-12-01", "last_working_day": "2026-12-19"})
    monkeypatch.setattr(ep, "_employee_brief", lambda _id: {"employee_code": "E1"})
    monkeypatch.setattr(ep, "maybe_single_data", lambda _r: None)

    class Q:
        def __getattr__(self, _n): return lambda *a, **k: self
        def execute(self): return None

    class DB:
        def table(self, _n): return Q()

    monkeypatch.setattr(ep, "supabase", DB())
    monkeypatch.setattr(ep, "_ist_today", lambda: "2026-12-18")
    assert ep.my_exit_interview({"id": "u"})["mandatory_now"] is False
    monkeypatch.setattr(ep, "_ist_today", lambda: "2026-12-19")
    r = ep.my_exit_interview({"id": "u"})
    assert r["mandatory_now"] is True and r["employee_code"] == "E1"


def test_exit_answers_are_confidential(monkeypatch):
    row = {"id": "i", "submitted_at": "2026-12-21", "reason_other": "secret"}
    monkeypatch.setattr(ep, "EXIT_FORM_VIEWERS", {"e9"})
    monkeypatch.setattr(ep, "_employee_brief", lambda _id: {"employee_code": "E1"})
    hr = ep._redact_interview(row, {"id": "u", "employee_code": "E1"})
    assert hr == {"id": "i", "submitted_at": "2026-12-21", "confidential": True}
    assert ep._redact_interview(row, {"id": "v", "employee_code": "E9"}) == row
    assert ep._redact_interview(None, None) is None


def test_nobody_reads_answers_when_viewers_unset(monkeypatch):
    monkeypatch.setattr(ep, "EXIT_FORM_VIEWERS", set())
    assert ep._redact_interview({"id": "i", "reason_other": "x"}, {"id": "u", "employee_code": "E9"})["confidential"] is True
