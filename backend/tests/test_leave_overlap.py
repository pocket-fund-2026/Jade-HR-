"""Half days never overlap another request. Every other type only with LEAVE_BLOCK_OVERLAP on (off by default)."""
from datetime import date, timedelta

import pytest
from fastapi import HTTPException

import applications_window
from routers import leave

from fakedb import FakeDb, _Q

D = date.today() + timedelta(days=30)


class _RangeQ(_Q):
    """fakedb has equality filters only; the overlap check also needs in_, lte and gte."""
    def __init__(self, db, name):
        super().__init__(db, name)
        self.tests = []

    def in_(self, k, values): self.tests.append(lambda r: r.get(k) in values); return self
    def lte(self, k, v): self.tests.append(lambda r: r.get(k) <= v); return self
    def gte(self, k, v): self.tests.append(lambda r: r.get(k) >= v); return self
    def _match(self, r): return super()._match(r) and all(t(r) for t in self.tests)


class _DB(FakeDb):
    def table(self, name): return _RangeQ(self, name)


def _existing(start=0, end=0, status="pending", leave_type="paid", **extra):
    return {"id": "old", "employee_id": "u1", "leave_type": leave_type, "status": status,
            "start_date": (D + timedelta(days=start)).isoformat(), "end_date": (D + timedelta(days=end)).isoformat(),
            "reason": "trip", **extra}


@pytest.fixture
def setup(monkeypatch):
    def run(*rows, duplicate=None):
        db = _DB(hr_leave_requests=list(rows))
        import auth
        monkeypatch.setenv("LEAVE_BLOCK_OVERLAP", "on")
        monkeypatch.setattr(auth, "APPLICATIONS_OPEN", True)
        monkeypatch.setattr(applications_window, "window", lambda now=None: {"locked": False})
        monkeypatch.setattr(leave, "supabase", db)
        monkeypatch.setattr(leave, "maybe_single_data", lambda r: {})
        monkeypatch.setattr(leave, "find_recent_duplicate", duplicate or (lambda *a, **k: None))
        monkeypatch.setattr(leave, "_is_red_carded_current_cycle", lambda e: False)
        monkeypatch.setattr(leave, "_validate_comp_off_dates", lambda *a, **k: None)
        monkeypatch.setattr(leave, "_comp_off_available", lambda *a, **k: 5.0)
        monkeypatch.setattr(leave.email_service, "notify_leave_submitted", lambda *a, **k: None)
        return db
    return run


def _file(leave_type="paid", start=0, end=0, **extra):
    body = leave.LeaveRequestCreate(leave_type=leave_type, start_date=D + timedelta(days=start),
                                    end_date=D + timedelta(days=end), reason="trip", **extra)
    user = {"id": "u1", "first_name": "A", "last_name": "B", "role": "employee",
            "employee_category": "corporate", "date_of_joining": "2020-01-01"}
    return leave.create_leave_request(body, user=user)


def _refused(db, **kwargs):
    with pytest.raises(HTTPException) as e:
        _file(**kwargs)
    assert e.value.status_code == 400
    assert e.value.detail.startswith("You already have a leave request covering that date")
    assert len(db.tables["hr_leave_requests"]) == 1
    return e.value.detail


def test_overlapping_paid_leave_is_refused_and_names_the_existing_dates(setup):
    db = setup(_existing(0, 2))
    detail = _refused(db, start=2, end=4)
    assert D.isoformat() in detail and (D + timedelta(days=2)).isoformat() in detail


def test_comp_off_over_approved_paid_leave_is_refused(setup):
    _refused(setup(_existing(status="approved")), leave_type="comp_off")


def test_half_day_over_an_existing_request_is_still_refused(setup):
    _refused(setup(_existing()), leave_type="half_day", half_day_session="second")


def test_rejected_request_does_not_block(setup):
    db = setup(_existing(status="rejected"))
    _file()
    assert len(db.tables["hr_leave_requests"]) == 2


def test_adjacent_dates_are_allowed(setup):
    db = setup(_existing(0, 1))
    _file(start=2, end=3)
    _file(start=-2, end=-1)
    assert len(db.tables["hr_leave_requests"]) == 3


def test_identical_double_submit_returns_the_first_row(setup):
    first = _existing()
    db = setup(first, duplicate=lambda table, match: first)
    assert _file()["id"] == "old"
    assert len(db.tables["hr_leave_requests"]) == 1


def test_without_the_switch_only_half_days_are_checked(setup, monkeypatch):
    db = setup(_existing(0, 2))
    monkeypatch.delenv("LEAVE_BLOCK_OVERLAP")
    _file(start=2, end=4)
    assert len(db.tables["hr_leave_requests"]) == 2
    with pytest.raises(HTTPException):
        _file(leave_type="half_day", start=1, end=1, half_day_session="first")
