import json

import pytest
from fastapi import HTTPException

from routers import problems


class _Q:
    def __init__(self, rows):
        self.rows, self.inserted, self.updated = rows, None, None

    def insert(self, row): self.inserted = row; return self
    def update(self, row): self.updated = row; return self
    def select(self, *a): return self
    def like(self, *a): return self
    def order(self, *a, **k): return self
    def limit(self, *a): return self
    def eq(self, *a): return self
    def maybe_single(self): return self
    def execute(self):
        class R: pass
        r = R(); r.data = self.inserted and [{"id": "p1"}] or self.rows
        return r


class _DB:
    def __init__(self, rows): self.q = _Q(rows)
    def table(self, name): return self.q


def test_report_stores_problem_row_with_prefix(monkeypatch):
    db = _DB([])
    monkeypatch.setattr(problems, "supabase", db)
    out = problems.report_problem(
        problems.ProblemCreate(what_happened="Out time will not save after midnight", where="Attendance",
                               screenshots=[problems.ProblemShot(path="problems/u1/a.png", filename="a.png")]),
        {"id": "u1"},
    )
    assert out["ok"] is True
    assert db.q.inserted["title"].startswith(problems.PROBLEM_PREFIX)
    assert json.loads(db.q.inserted["description"])["shots"][0]["path"] == "problems/u1/a.png"


def test_screenshot_path_must_come_from_problem_upload(monkeypatch):
    monkeypatch.setattr(problems, "supabase", _DB([]))
    with pytest.raises(HTTPException) as e:
        problems.report_problem(
            problems.ProblemCreate(what_happened="Something is broken here", screenshots=[problems.ProblemShot(path="other/x.png")]),
            {"id": "u1"},
        )
    assert e.value.status_code == 400


def test_only_accounts_can_mark_fixed(monkeypatch):
    monkeypatch.setattr(problems, "supabase", _DB([]))
    with pytest.raises(HTTPException) as e:
        problems.resolve_problem("p1", problems.ProblemResolve(status="done", note="ok"), {"role": "hr", "id": "x"})
    assert e.value.status_code == 403


def test_resolve_records_note_and_hides_nothing_else(monkeypatch):
    row = {"id": "p1", "title": problems.PROBLEM_PREFIX + "x", "description": json.dumps({"text": "t", "shots": []})}
    db = _DB([row])
    monkeypatch.setattr(problems, "supabase", db)
    monkeypatch.setattr(problems, "maybe_single_data", lambda r: r.data[0] if r.data else None)
    problems.resolve_problem("p1", problems.ProblemResolve(status="done", note="Fixed in 5 mins"), {"role": "accounts", "first_name": "K", "id": "a"})
    assert db.q.updated["status"] == "done"
    assert json.loads(db.q.updated["description"])["resolution"] == "Fixed in 5 mins"
