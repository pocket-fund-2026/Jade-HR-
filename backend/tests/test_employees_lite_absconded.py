"""The lite employee list carries absconded_at, and still loads on a database without sql/101."""
import pytest

from routers import employees


def _db(monkeypatch, error=None):
    asked = []

    class Q:
        def select(self, fields): self.fields = fields; asked.append(fields); return self
        def eq(self, *a): return self
        def order(self, *a): return self
        def execute(self):
            if error and "absconded_at" in self.fields:
                raise Exception(error)
            return type("R", (), {"data": [{"id": "1"}]})()

    monkeypatch.setattr(employees, "supabase", type("DB", (), {"table": lambda self, name: Q()})())
    monkeypatch.setattr(employees, "attach_avatar_urls", lambda rows: rows)
    return asked


def test_lite_list_asks_for_absconded_at(monkeypatch):
    asked = _db(monkeypatch)
    assert employees.list_employees(lite=True, include_inactive=True, user={}) == [{"id": "1"}]
    assert len(asked) == 1 and "absconded_at" in asked[0]


def test_lite_list_falls_back_only_when_the_column_is_missing(monkeypatch):
    asked = _db(monkeypatch, "column hr_employees.absconded_at does not exist")
    assert employees.list_employees(lite=True, include_inactive=False, user={}) == [{"id": "1"}]
    assert "absconded_at" not in asked[-1]
    _db(monkeypatch, "connection refused: absent")
    with pytest.raises(Exception, match="connection refused"):
        employees.list_employees(lite=True, include_inactive=False, user={})
