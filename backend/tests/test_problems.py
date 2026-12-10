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


def _row(**agent):
    d = {"text": "t", "shots": []}
    if agent:
        d["agent"] = agent
    return {"id": "p1", "title": problems.PROBLEM_PREFIX + "x", "description": json.dumps(d), "status": "open"}


def _wire(monkeypatch, rows):
    db = _DB(rows)
    monkeypatch.setattr(problems, "supabase", db)
    monkeypatch.setattr(problems, "maybe_single_data", lambda r: r.data[0] if r.data else None)
    monkeypatch.setattr(problems, "_signed_urls", lambda paths: {})
    return db


def test_agent_fixed_closes_problem_with_reply(monkeypatch):
    db = _wire(monkeypatch, [_row(state="working", attempts=1)])
    problems.agent_update("p1", problems.AgentUpdate(state="fixed", reply="Out time after midnight now saves.", commit="abc123"), {"role": "accounts"})
    d = json.loads(db.q.updated["description"])
    assert db.q.updated["status"] == "done"
    assert d["resolved_by"] == problems.AGENT_NAME and d["resolution"].startswith("Out time")
    assert d["agent"]["commit"] == "abc123" and d["agent"]["attempts"] == 1


def test_agent_needs_person_keeps_problem_open(monkeypatch):
    db = _wire(monkeypatch, [_row()])
    problems.agent_update("p1", problems.AgentUpdate(state="needs_person", reply="Needs Accounts to confirm the salary figure."), {"role": "accounts"})
    assert "status" not in db.q.updated
    assert json.loads(db.q.updated["description"])["agent"]["state"] == "needs_person"


def test_agent_endpoints_refuse_hr_login(monkeypatch):
    _wire(monkeypatch, [_row()])
    with pytest.raises(HTTPException) as e:
        problems.agent_update("p1", problems.AgentUpdate(state="fixed"), {"role": "hr"})
    assert e.value.status_code == 403
    with pytest.raises(HTTPException):
        problems.agent_queue({"role": "hr"})


def test_agent_rejects_unknown_state(monkeypatch):
    _wire(monkeypatch, [_row()])
    with pytest.raises(HTTPException) as e:
        problems.agent_update("p1", problems.AgentUpdate(state="deleted"), {"role": "accounts"})
    assert e.value.status_code == 400


def test_queue_skips_finished_and_needs_person(monkeypatch):
    rows = [_row(), {**_row(state="needs_person"), "id": "p2"}, {**_row(state="failed"), "id": "p3"}]
    _wire(monkeypatch, rows)
    ids = [p["id"] for p in problems.agent_queue({"role": "accounts"})["problems"]]
    assert ids == ["p1", "p3"]


def test_follow_up_reopens_and_requeues(monkeypatch):
    row = {**_row(state="fixed"), "status": "done"}
    db = _wire(monkeypatch, [row])
    problems.follow_up("p1", problems.ProblemFollowUp(note="Still shows the old time"), {"first_name": "Laki", "id": "u1"})
    d = json.loads(db.q.updated["description"])
    assert db.q.updated["status"] == "open" and d["agent"]["state"] == "queued"
    assert d["follow_ups"][0]["note"] == "Still shows the old time"


def test_approval_only_from_awaiting_state_and_only_by_reviewer(monkeypatch):
    db = _wire(monkeypatch, [_row(state="awaiting_approval")])
    with pytest.raises(HTTPException) as e:
        problems.approve_fix("p1", {"role": "hr"})
    assert e.value.status_code == 403
    problems.approve_fix("p1", {"role": "accounts", "first_name": "Kabir"})
    agent = json.loads(db.q.updated["description"])["agent"]
    assert agent["state"] == "approved" and agent["approved_by"] == "Kabir"

    _wire(monkeypatch, [_row(state="working")])
    with pytest.raises(HTTPException) as e:
        problems.approve_fix("p1", {"role": "accounts"})
    assert e.value.status_code == 409


def test_decline_sends_it_to_a_person_and_keeps_it_open(monkeypatch):
    db = _wire(monkeypatch, [_row(state="awaiting_approval")])
    problems.decline_fix("p1", problems.ApprovalDecision(note="touches payroll"), {"role": "accounts"})
    agent = json.loads(db.q.updated["description"])["agent"]
    assert agent["state"] == "needs_person" and "touches payroll" in agent["reply"] and "status" not in db.q.updated


def test_queue_includes_approved_but_not_awaiting(monkeypatch):
    rows = [_row(state="approved"), {**_row(state="awaiting_approval"), "id": "p2"}]
    _wire(monkeypatch, rows)
    assert [p["id"] for p in problems.agent_queue({"role": "accounts"})["problems"]] == ["p1"]
