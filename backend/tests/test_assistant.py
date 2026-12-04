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


# ── personal data (own payslip, leave) ────────────────────────────────────
import assistant_personal as ap
from datetime import date

SLIP = {
    "year": 2026, "month": 11, "period_start": "2026-10-23", "period_end": "2026-11-22", "days_in_month": 31,
    "present_days": 24, "wfh_days": 0, "leave_days": 1, "weekoff_days": 4, "holiday_days": 2, "absent_days": 0,
    "paid_days": 30.75, "without_pay_days": 0.25, "late_days": 3, "late_mark_count": 3, "late_card": "yellow", "red_card": False,
    "lop_days": 0.25, "lop_amount": 500.0, "total_hours_worked": 210.5, "total_ot_hours": 2.0, "ot_amount": 400.0,
    "basic": 20000, "hra": 5000, "conveyance": 1600, "other_allowance": 0, "monthly_bonus": 0, "retention": 0, "incentive": 0,
    "gross_salary": 26600, "ded_pf": 1800, "ded_esic": 0, "ded_pt": 200, "ded_lwf": 0, "ded_tds": 0, "ded_standing_loan": 0,
    "total_payable": 25000.0, "bank_account_no": "1234567890", "pan_no": "ABCDE1234F", "aadhar_no": "999988887777",
    "daily": [
        {"date": "2026-11-05", "status": "present", "late": True, "first_in": "2026-11-05T10:25:00+05:30", "lop_days": 0.25},
        {"date": "2026-11-06", "status": "present", "late": False},
    ],
}


def test_period_helpers():
    assert ap.current_period(date(2026, 12, 4)) == (2026, 12)
    assert ap.current_period(date(2026, 12, 23)) == (2027, 1)
    assert ap.previous_period(2027, 1) == (2026, 12)
    assert ap.previous_period(2026, 12) == (2026, 11)


def test_wants_personal():
    for q in ["Explain my payslip", "Why was my pay cut last month?", "how many leaves do I have left", "mera salary kitna kata", "I reached at 10:15"]:
        assert ap.wants_personal(q), q
    for q in ["What is the comp-off policy?", "Explain the Red Card rule", "Retail store timings"]:
        assert not ap.wants_personal(q), q


def test_payslip_text_has_figures_and_no_identifiers():
    t = ap.format_payslip(SLIP, date(2026, 12, 4))
    assert "November 2026" in t and "closed" in t
    assert "Rs 25,000.00" in t and "Rs 1,800.00" in t and "0.25 day(s) = Rs 500.00" in t
    assert "2026-11-05" in t and "late" in t
    assert "1234567890" not in t and "ABCDE1234F" not in t and "999988887777" not in t
    assert "STILL IN PROGRESS" in ap.format_payslip({**SLIP, "period_end": "2026-12-22", "month": 12}, date(2026, 12, 4))


def test_personal_block_uses_only_own_id_and_survives_failures(monkeypatch):
    import routers.leave as leave_mod
    import routers.payroll as payroll_mod
    seen = []
    def fake_payroll(y, m, user):
        seen.append((y, m, user["id"]))
        if m == 12:
            raise RuntimeError("db down")
        return {**SLIP, "year": y, "month": m}
    monkeypatch.setattr(payroll_mod, "my_payroll", fake_payroll)
    monkeypatch.setattr(leave_mod, "my_leave_balance", lambda user: [{"leave_type": "paid", "allocated": 12, "used": 3, "remaining": 9, "carried_forward": 0}])
    class Q:
        def select(s, *a): return s
        def eq(s, k, v): seen.append(("eq", k, v)); return s
        def order(s, *a, **k): return s
        def limit(s, *a): return s
        def execute(s): return type("R", (), {"data": [{"leave_type": "paid", "start_date": "2026-11-10", "end_date": "2026-11-10", "status": "approved", "reviewer_note": None}]})()
    monkeypatch.setattr(ap, "supabase", type("S", (), {"table": lambda s, n: Q()})())
    block = ap.personal_block({"id": "u1"}, date(2026, 12, 4))
    assert {x[:2] for x in seen if len(x) == 3 and isinstance(x[0], int)} == {(2026, 12), (2026, 11)}
    assert all(x[2] == "u1" for x in seen if len(x) == 3)
    assert "November 2026" in block and "December 2026" not in block   # failed period dropped, rest kept
    assert "paid: remaining 9" in block and "2026-11-10" in block


def test_ask_includes_personal_data_only_for_personal_questions(monkeypatch):
    calls = []
    monkeypatch.setattr(a.assistant_personal, "personal_block", lambda user: calls.append(user["id"]) or "PAYSLIP, pay period November 2026 ...")
    prompts = []
    def fake_post(url, headers, json, timeout):
        prompts.append(json["prompt"]); return _Resp(200, {"text": "ok"})
    monkeypatch.setattr(a.httpx, "post", fake_post)
    a.ask(a.AskBody(question="Explain my payslip for last month"), USER)
    a.ask(a.AskBody(question="What is the comp-off policy?"), USER)
    assert calls == ["u1"]
    assert "THIS EMPLOYEE'S OWN LIVE DATA" in prompts[0] and "PAYSLIP, pay period November 2026" in prompts[0]
    assert "THIS EMPLOYEE'S OWN LIVE DATA (from" not in prompts[1]
