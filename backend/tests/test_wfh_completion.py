"""A work-from-home completion is decided once: a second answer (from a stale list) must not overwrite the first."""
import pytest
from fastapi import HTTPException

from models import WFHCompletionConfirm
from routers import wfh

from fakedb import FakeDb


def test_second_answer_is_refused(monkeypatch):
    db = FakeDb(hr_wfh_requests=[{"id": "w", "employee_id": "e", "status": "approved", "work_completed": None}])
    monkeypatch.setattr(wfh, "supabase", db)
    monkeypatch.setattr(wfh, "_is_reporting_manager_of", lambda *a: True)
    wfh.confirm_completion("w", WFHCompletionConfirm(confirmed=False, note=""), user={"id": "m"})
    with pytest.raises(HTTPException) as e:
        wfh.confirm_completion("w", WFHCompletionConfirm(confirmed=True, note=""), user={"id": "hr"})
    assert e.value.status_code == 409
    assert db.tables["hr_wfh_requests"][0]["work_completed"] is False
