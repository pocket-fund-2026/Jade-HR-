from types import SimpleNamespace

from database import drop_inactive
from routers import hr_tasks, permissions
import auth


class FakeDB:
    def __init__(self, tables):
        self.tables = tables

    def table(self, name):
        db = self

        class Query:
            def __getattr__(self, _):
                return lambda *a, **kw: self

            def execute(self):
                return SimpleNamespace(data=db.tables.get(name, []))

        return Query()


def test_drop_inactive():
    rows = [
        {"id": 1, "hr_employees": {"is_active": False}},
        {"id": 2, "hr_employees": {"is_active": True}},
        {"id": 3, "hr_employees": None},
        {"id": 4},
    ]
    assert [r["id"] for r in drop_inactive(rows)] == [2, 3, 4]
    assert [r["id"] for r in drop_inactive([{"id": 5, "e": {"is_active": False}}], rel="e")] == []


def test_hr_tasks_hides_inactive_assignee(monkeypatch):
    db = FakeDB({"hr_tasks": [
        {"id": "a", "assignee": {"is_active": False}},
        {"id": "b", "assignee": {"is_active": True}},
        {"id": "c", "assignee": None},
    ]})
    monkeypatch.setattr(hr_tasks, "supabase", db)
    assert [t["id"] for t in hr_tasks.list_tasks(user={})] == ["b", "c"]


def test_permission_overrides_hide_inactive(monkeypatch):
    db = FakeDB({"hr_permission_overrides": [
        {"employee_id": "x", "hr_employees": {"is_active": False}},
        {"employee_id": "y", "hr_employees": {"is_active": True}},
    ]})
    monkeypatch.setattr(permissions, "supabase", db)
    monkeypatch.setattr(permissions, "get_overrides_scope", lambda u: None)
    assert [r["employee_id"] for r in permissions.list_all_overrides(user={})] == ["y"]


def test_my_report_ids_skips_inactive(monkeypatch):
    db = FakeDB({
        "hr_employees": [{"id": "e1", "is_active": True}, {"id": "e2", "is_active": False}],
        "hr_employee_profile": [],
    })
    monkeypatch.setattr(auth, "supabase", db)
    assert auth.my_report_ids({"id": "m"}) == ["e1"]
