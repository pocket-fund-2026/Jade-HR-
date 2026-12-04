import json
import pytest
from fastapi import HTTPException

import routers.assistant as a

USER = {"id": "u1", "first_name": "Asha", "employee_category": "corporate", "location": "Mumbai"}


@pytest.fixture(autouse=True)
def _no_db(monkeypatch):
    monkeypatch.setattr(a, "_live_notices", lambda: ["[Corporate Policy] Notice: Diwali hours changed."])
    a._recent.clear()


def test_knowledge_base_is_built_and_covers_both_policies():
    chunks = a._kb()
    docs = {c["doc"] for c in chunks}
    assert {"Retail Policy", "Corporate Policy", "HRMS Help guide"} <= docs
    text = " ".join(c["text"] for c in chunks)
    assert "Yellow Card" in text and "Red Card" in text and "Comp-Off" in text
    assert all(len(c["text"]) > 30 for c in chunks)


def test_prompt_puts_own_policy_first_and_includes_notices_and_rules():
    p = a.build_prompt("I reached at 10:15", [], USER)
    assert p.index("=== CORPORATE POLICY ===") < p.index("=== RETAIL POLICY ===")
    assert "Diwali hours changed" in p
    assert "Answer ONLY from the POLICY TEXT" in p and "untrusted" in p
    assert "EMPLOYEE QUESTION: I reached at 10:15" in p
    retail = a.build_prompt("x?", [], {**USER, "employee_category": "retail"})
    assert retail.index("=== RETAIL POLICY ===") < retail.index("=== CORPORATE POLICY ===")


def test_prompt_keeps_only_recent_history():
    hist = [a.Turn(role="user", text=f"q{i}") for i in range(10)]
    p = a.build_prompt("latest?", hist, USER)
    assert "q9" in p and "q3" not in p


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._b = status, body
    def json(self):
        return self._b


def test_ask_returns_answer(monkeypatch):
    seen = {}
    def fake_post(url, headers, json, timeout):
        seen.update(url=url, prompt=json["prompt"])
        return _Resp(200, {"text": "10:15 is the Extended Monthly Buffer.\nSource: Late-coming policy"})
    monkeypatch.setattr(a.httpx, "post", fake_post)
    out = a.ask(a.AskBody(question="I reached at 10:15"), USER)
    assert "Extended Monthly Buffer" in out["answer"]
    assert seen["url"].endswith("/api/admin/assistant/ask") and "I reached at 10:15" in seen["prompt"]


def test_ask_503_when_model_unreachable_or_busy(monkeypatch):
    monkeypatch.setattr(a.httpx, "post", lambda *x, **k: _Resp(429, {}))
    with pytest.raises(HTTPException) as e:
        a.ask(a.AskBody(question="hello there"), USER)
    assert e.value.status_code == 503
    def boom(*x, **k):
        raise a.httpx.ConnectError("down")
    monkeypatch.setattr(a.httpx, "post", boom)
    with pytest.raises(HTTPException) as e:
        a.ask(a.AskBody(question="hello there"), USER)
    assert e.value.status_code == 503


def test_per_user_hourly_cap(monkeypatch):
    monkeypatch.setattr(a.httpx, "post", lambda *x, **k: _Resp(200, {"text": "ok"}))
    for _ in range(a.PER_USER_PER_HOUR):
        a.ask(a.AskBody(question="hello there"), USER)
    with pytest.raises(HTTPException) as e:
        a.ask(a.AskBody(question="hello there"), USER)
    assert e.value.status_code == 429
