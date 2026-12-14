import pytest
from fastapi import HTTPException

from models import EmployeeUpdate
from routers import employees


class _Q:
    def __init__(self, db): self.db = db
    def select(self, *a): return self
    def eq(self, *a): return self
    def limit(self, *a): return self
    def update(self, row): self.db.updated = row; return self
    def execute(self): return type("R", (), {"data": self.db.rows if self.db.updated is None else [{"id": "e1", **self.db.updated}]})()


class _DB:
    def __init__(self, status): self.rows, self.updated = [{"employee_status": status}], None
    def table(self, n): return _Q(self)


USER = {"id": "u", "role": "accounts"}


@pytest.fixture(autouse=True)
def _no_guards(monkeypatch):
    monkeypatch.setattr(employees, "_require_role_grant_allowed", lambda *a: None)
    monkeypatch.setattr(employees, "_protect_console_target", lambda *a: None)
    monkeypatch.setattr(employees, "user_can", lambda *a, **k: True)


@pytest.mark.parametrize("status", ["Exited", "Absconded", "Terminated"])
def test_save_cannot_reactivate_a_leaver(monkeypatch, status):
    monkeypatch.setattr(employees, "supabase", _DB(status))
    with pytest.raises(HTTPException) as e:
        employees.update_employee("e1", EmployeeUpdate(is_active=True), True, USER)
    assert e.value.status_code == 409


def test_normal_save_and_deactivation_still_work(monkeypatch):
    db = _DB("Active"); monkeypatch.setattr(employees, "supabase", db)
    employees.update_employee("e1", EmployeeUpdate(is_active=True), True, USER)
    employees.update_employee("e1", EmployeeUpdate(is_active=False), True, USER)
    assert db.updated == {"is_active": False}
