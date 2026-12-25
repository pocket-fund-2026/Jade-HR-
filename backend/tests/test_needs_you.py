from datetime import date

import pytest

from routers import hr_actions as h
from routers import leave_reminders as lr

T = date(2026, 12, 25)
EMP = {"first_name": "A", "last_name": "B", "employee_code": "1", "is_active": True}
GONE = {**EMP, "is_active": False}
FOUR = {"aip", "leave", "disputes", "wfh"}
ALL_EXTRA = {"absence", "onboarding", "payslips", "loans", "exits"}


class _Query:
    """Returns the table's rows, applying only the filters the code under test relies on."""

    def __init__(self, rows):
        self.rows = rows

    def eq(self, column, value):
        return _Query([r for r in self.rows if r.get(column, value) == value])

    def in_(self, column, values):
        return _Query([r for r in self.rows if r.get(column) in values])

    def __getattr__(self, name):
        return lambda *a, **k: self

    def execute(self):
        return type("R", (), {"data": [dict(r) for r in self.rows]})()


class _DB:
    def __init__(self, tables, broken=()):
        self.tables, self.broken = tables, broken

    def table(self, name):
        if name in self.broken:
            raise RuntimeError("boom")
        return _Query(self.tables.get(name, []))


TABLES = {
    "hr_wfh_requests": [
        {"id": "w", "employee_id": "e", "status": "approved", "start_date": "2026-12-01", "end_date": "2026-12-02", "work_completed": None, "hr_employees": EMP},
        {"id": "w-gone", "employee_id": "g", "status": "approved", "start_date": "2026-12-01", "end_date": "2026-12-02", "work_completed": None, "hr_employees": GONE},
        {"id": "w-abs", "employee_id": "ab", "status": "approved", "start_date": "2026-12-01", "end_date": "2026-12-02", "work_completed": None, "hr_employees": EMP}],
    "hr_absence_requests": [
        {"id": "ab1", "employee_id": "e", "status": "pending", "created_at": "2026-12-20", "hr_employees": EMP},
        {"id": "ab2", "employee_id": "g", "status": "pending", "created_at": "2026-12-20", "hr_employees": GONE}],
    "hr_onboarding_submissions": [{"id": "on", "status": "pending", "full_name": "New Person", "submitted_at": "2026-12-24"}],
    "hr_payslip_approvals": [{"id": "p", "employee_id": "e", "status": "pending", "period_year": 2026, "period_month": 11,
                              "submitted_at": "2026-12-01", "hr_employees": EMP}],
    "hr_loan_requests": [{"id": "l", "employee_id": "e", "status": "pending", "created_at": "2026-12-25", "hr_employees": EMP}],
    "hr_exit_records": [
        {"id": "x", "employee_id": "e", "status": "in_progress", "last_working_day": "2026-12-01"},
        {"id": "x-future", "employee_id": "e", "status": "in_progress", "last_working_day": "2027-01-10"}],
    "hr_exit_checklist_items": [
        {"exit_id": "x", "department": "Admin", "status": "pending"},
        {"exit_id": "x", "department": "Admin", "status": "pending"},
        {"exit_id": "x", "department": "Accounts", "status": "completed"},
        {"exit_id": "x", "department": "IT (Rajendra Power)", "status": "pending"}],
    "hr_employees": [{"id": "e", **EMP}],
}


@pytest.fixture(autouse=True)
def _no_live(monkeypatch):
    monkeypatch.setattr(h, "absconded_ids", lambda: {"ab"})
    monkeypatch.setattr(lr, "absconded_ids", lambda: {"ab"})
    monkeypatch.delenv("LEAVE_ESCALATE_PAST_DATED", raising=False)
    monkeypatch.delenv("LEAVE_REMINDER_INCLUDE_DISPUTES", raising=False)


def test_without_a_user_only_the_four_email_sections(monkeypatch):
    monkeypatch.setattr(h, "supabase", _DB(TABLES))
    d = h.collect(T)
    assert set(d["items"]) == FOUR and "failed" not in d
    assert [x["id"] for x in d["items"]["wfh"]] == ["w"]
    assert d["items"]["wfh"][0]["employee_code"] == "1" and d["total"] == 1


def test_sections_follow_permissions(monkeypatch):
    monkeypatch.setattr(h, "supabase", _DB(TABLES))
    monkeypatch.setattr(h, "user_can", lambda user, *keys: False)
    assert set(h.collect(T, {"id": "hr"})["items"]) == FOUR
    monkeypatch.setattr(h, "user_can", lambda user, *keys: keys == ("loans.manage",))
    assert set(h.collect(T, {"id": "hr"})["items"]) == FOUR | {"loans"}


def test_all_sections_with_permission(monkeypatch):
    monkeypatch.setattr(h, "supabase", _DB(TABLES))
    monkeypatch.setattr(h, "user_can", lambda user, *keys: True)
    d = h.collect(T, {"id": "hr"})
    it = d["items"]
    assert set(it) == FOUR | ALL_EXTRA and d["failed"] == [] and d["total"] == sum(map(len, it.values()))
    assert [x["id"] for x in it["absence"]] == ["ab1"]
    assert it["onboarding"][0]["who"] == "New Person"
    assert [x["id"] for x in it["exits"]] == ["x"]
    assert it["exits"][0]["why"] == "checklist open: Admin; exit form not submitted"
    assert all({"id", "who", "employee_code", "why"} <= set(x) for rows in it.values() for x in rows)


def test_one_broken_section_does_not_break_the_rest(monkeypatch):
    monkeypatch.setattr(h, "supabase", _DB(TABLES, broken=("hr_loan_requests",)))
    monkeypatch.setattr(h, "user_can", lambda user, *keys: True)
    d = h.collect(T, {"id": "hr"})
    assert d["items"]["loans"] == [] and d["failed"] == ["loans"] and d["items"]["absence"]


def _leave(i, created, end, emp="e"):
    return {"id": i, "employee_id": emp, "status": "pending", "created_at": created, "start_date": end, "end_date": end,
            "hr_employees": {**EMP, "leave_approver_id": "mgr"}}


ESCALATION = {
    "hr_leave_requests": [
        _leave("past-day-19", "2026-12-06", "2026-12-10"),
        _leave("past-day-5", "2026-12-20", "2026-12-21"),
        _leave("day-13", "2026-12-12", "2026-12-31"),
        _leave("day-8", "2026-12-17", "2026-12-31"),
        _leave("absconded", "2026-12-17", "2026-12-31", emp="ab")],
    "hr_employee_profile": [{"employee_id": "e", "reporting_to_id": "mgr"}],
    "hr_employees": [{"id": "mgr", "first_name": "M", "last_name": "G", "email": "m@x.com", "is_active": True}],
}


@pytest.mark.parametrize("flag,expected", [(None, 1), ("off", 1), ("on", 3), ("TRUE", 3)])
def test_past_dated_escalation_is_off_by_default(monkeypatch, flag, expected):
    if flag:
        monkeypatch.setenv("LEAVE_ESCALATE_PAST_DATED", flag)
    monkeypatch.setattr(h, "supabase", _DB(ESCALATION))
    # off: only day-8; on: day-8 plus the two past-dated ones (day 19 is due again, day 13 is not)
    assert sum(g["requests"] for g in h.escalate_leave(T, dry_run=True)) == expected


def _person(i, email, **extra):
    return {"id": i, "first_name": i.title(), "last_name": "X", "email": email, "role": "employee", "is_active": True, **extra}


def _dispute(i, emp, email, **extra):
    return {"id": i, "employee_id": emp, "status": "pending", "created_at": "2026-12-20", "date": "2026-12-19",
            "reason": "SECRET", "hr_employees": {"first_name": i, "last_name": "", "employee_code": i, "email": email,
                                                 "is_active": True, "leave_approver_id": "mgr", **extra}}


def _digest(monkeypatch):
    class Today(lr.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 8, 9, tzinfo=tz)

    sent = []
    monkeypatch.setattr(lr, "datetime", Today)
    monkeypatch.setattr(lr, "_attach_reporting_manager", lambda rows: rows)
    monkeypatch.setattr(lr.email_service, "send_email_detailed", lambda *a, **k: sent.append(a) or (True, None))
    monkeypatch.setattr(lr, "supabase", _DB({
        "hr_attendance_disputes": [
            _dispute("d1", "e", "e@x.com"),
            _dispute("own", "mgr", "m@x.com"),
            _dispute("gone", "g", "g@x.com", is_active=False),
            _dispute("abs", "ab", "a@x.com")],
        "hr_employee_profile": [{"employee_id": "e", "reporting_to_id": "mgr"}, {"employee_id": "mgr", "reporting_to_id": "boss"}],
        "hr_employees": [_person("mgr", "m@x.com"), _person("boss", "boss@x.com")],
    }))
    out = lr.leave_reminder_digest(dry_run=True, weekly=False, user={})
    assert sent == []
    return out


def test_disputes_not_mentioned_while_off(monkeypatch):
    out = _digest(monkeypatch)
    assert out["manager_reminders"] == [] and "dispute" not in str(out).lower()


def test_disputes_go_to_approvers_never_to_the_filer(monkeypatch):
    monkeypatch.setenv("LEAVE_REMINDER_INCLUDE_DISPUTES", "1")
    bodies = {}
    real = lr._dispute_line
    monkeypatch.setattr(lr, "_dispute_line", lambda d, today: bodies.setdefault(d["id"], real(d, today)))
    out = _digest(monkeypatch)
    counts = {r["recipient"]: r["dispute_count"] for r in out["manager_reminders"]}
    # mgr gets d1 only: mgr's own dispute goes to boss, although mgr is also on file as its leave approver
    assert counts == {"m@x.com": 1, "boss@x.com": 1}
    assert set(bodies) == {"d1", "own"} and "SECRET" not in str(bodies)


def test_broken_wfh_section_is_reported(monkeypatch):
    monkeypatch.setattr(h, "supabase", _DB(TABLES, broken=("hr_wfh_requests",)))
    monkeypatch.setattr(h, "user_can", lambda user, *keys: True)
    d = h.collect(T, {"id": "hr"})
    assert d["failed"] == ["wfh"] and d["items"]["wfh"] == []
