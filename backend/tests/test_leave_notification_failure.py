"""A broken email must never fail or lose a leave request: the row is saved first."""
from datetime import date, timedelta

import pytest

import applications_window
from routers import leave


@pytest.fixture(autouse=True)
def _outside_the_monthly_lock(monkeypatch):
    """These tests must not depend on the day they run; the lock itself is covered in test_applications_window.py."""
    monkeypatch.setattr(applications_window, "window", lambda now=None: {"locked": False})


class _Any:
    """Chainable stand-in for the supabase query builder; every call returns itself."""
    def __init__(self, data): self._data = data
    def __getattr__(self, name): return lambda *a, **k: self
    def execute(self): return type("R", (), {"data": self._data})()


class _DB:
    def table(self, name):
        return _Any([{"id": "req-1", "email": None, "first_name": "A", "last_name": "B"}])


def test_leave_request_is_saved_even_if_the_notification_raises(monkeypatch):
    import auth
    monkeypatch.setattr(auth, "APPLICATIONS_OPEN", True)
    monkeypatch.setattr(leave, "supabase", _DB())
    monkeypatch.setattr(leave, "maybe_single_data", lambda r: {})
    monkeypatch.setattr(leave, "find_recent_duplicate", lambda *a, **k: None)  # reads the real DB otherwise
    def boom(*a, **k): raise RuntimeError("smtp down")
    monkeypatch.setattr(leave.email_service, "notify_leave_submitted", boom)
    d = date.today() + timedelta(days=10)
    body = leave.LeaveRequestCreate(leave_type="unpaid", start_date=d, end_date=d, reason="trip")
    user = {"id": "u1", "first_name": "A", "last_name": "B", "role": "employee", "date_of_joining": "2020-01-01"}
    out = leave.create_leave_request(body, user=user)
    assert out["id"] == "req-1"


def test_employee_cannot_apply_while_applications_are_closed(monkeypatch):
    import pytest
    from fastapi import HTTPException
    import auth
    monkeypatch.setattr(auth, "APPLICATIONS_OPEN", False)
    d = date.today() + timedelta(days=10)
    body = leave.LeaveRequestCreate(leave_type="unpaid", start_date=d, end_date=d, reason="trip")
    with pytest.raises(HTTPException) as e:
        leave.create_leave_request(body, user={"id": "u1", "role": "employee"})
    assert e.value.status_code == 403
    # HR and Accounts logins are never blocked by the switch
    auth.ensure_applications_open({"id": "h1", "role": "hr"})
    auth.ensure_applications_open({"id": "a1", "role": "accounts"})


def test_paid_leave_can_be_filed_without_balance_or_confirmation(monkeypatch):
    """81 people had no confirmation date and could not apply at all (23 Dec 2026). Uncovered days are unpaid in payroll."""
    import auth
    monkeypatch.setattr(auth, "APPLICATIONS_OPEN", True)
    monkeypatch.setattr(leave, "supabase", _DB())
    monkeypatch.setattr(leave, "maybe_single_data", lambda r: {})
    monkeypatch.setattr(leave, "find_recent_duplicate", lambda *a, **k: None)
    monkeypatch.setattr(leave, "_is_red_carded_current_cycle", lambda e: False)
    monkeypatch.setattr(leave.pl_engine, "engine_active", lambda: True)
    monkeypatch.setattr(leave.pl_engine, "is_confirmed", lambda *a, **k: False)
    monkeypatch.setattr(leave.pl_engine, "balance_as_of", lambda *a, **k: 0.0)
    monkeypatch.setattr(leave.email_service, "notify_leave_submitted", lambda *a, **k: None)
    d = date.today()
    body = leave.LeaveRequestCreate(leave_type="paid", start_date=d, end_date=d + timedelta(days=4), reason="trip")
    user = {"id": "u1", "first_name": "A", "last_name": "B", "role": "employee", "date_of_joining": d.isoformat()}
    assert leave.create_leave_request(body, user=user)["id"] == "req-1"
