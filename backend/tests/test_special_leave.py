"""Statutory & special leave rules (both policy documents): maternity, paternity, compassionate."""
from datetime import date

import pytest
from fastapi import HTTPException

from routers import leave


class _Q:
    def __init__(self, rows): self.rows = rows
    def select(self, *a, **k): return self
    def eq(self, *a): return self
    def in_(self, *a): return self
    def gte(self, *a): return self
    def lte(self, *a): return self
    def execute(self):
        class R: pass
        r = R(); r.data = self.rows
        return r


def _wire(monkeypatch, gender="", paternity_rows=()):
    tables = {"hr_employee_profile": [{"gender": gender}], "hr_leave_requests": list(paternity_rows)}
    class DB:
        def table(self, name): return _Q(tables.get(name, []))
    monkeypatch.setattr(leave, "supabase", DB())


EMP = {"id": "e1", "date_of_joining": "2025-01-10", "employee_category": "factory_retail"}
V = leave._validate_special_leave


def test_retail_staff_are_not_refused_special_leave():
    assert leave.CORPORATE_ONLY_TYPES == set()


def test_maternity_26_weeks_ok_for_eligible_woman(monkeypatch):
    _wire(monkeypatch, "Female")
    V(EMP, "maternity", date(2026, 12, 15), date(2027, 6, 14), 182, False, False)


def test_maternity_over_26_weeks_refused(monkeypatch):
    _wire(monkeypatch, "female")
    with pytest.raises(HTTPException):
        V(EMP, "maternity", date(2026, 12, 15), date(2027, 6, 20), 188, False, False)


def test_maternity_needs_one_year_unless_hr_files_it(monkeypatch):
    _wire(monkeypatch, "female")
    new = {**EMP, "date_of_joining": "2026-06-01"}
    with pytest.raises(HTTPException) as e:
        V(new, "maternity", date(2026, 12, 15), date(2027, 1, 15), 32, False, False)
    assert "1 year" in e.value.detail
    V(new, "maternity", date(2026, 12, 15), date(2027, 1, 15), 32, True, False)  # senior-management exception


def test_maternity_refused_for_men(monkeypatch):
    _wire(monkeypatch, "Male")
    with pytest.raises(HTTPException):
        V(EMP, "maternity", date(2026, 12, 15), date(2026, 12, 20), 6, False, False)


def test_paternity_three_days_with_document(monkeypatch):
    _wire(monkeypatch, "male")
    V(EMP, "paternity", date(2026, 12, 15), date(2026, 12, 17), 3, False, True)
    with pytest.raises(HTTPException) as e:
        V(EMP, "paternity", date(2026, 12, 15), date(2026, 12, 17), 3, False, False)
    assert "document" in e.value.detail


def test_paternity_cap_counts_pending_and_approved(monkeypatch):
    _wire(monkeypatch, "male", [{"start_date": "2026-03-01", "end_date": "2026-03-02"}])
    with pytest.raises(HTTPException) as e:
        V(EMP, "paternity", date(2026, 12, 15), date(2026, 12, 16), 2, False, True)
    assert "1 day(s) left" in e.value.detail


def test_compassionate_max_two_days(monkeypatch):
    _wire(monkeypatch)
    V(EMP, "compassionate", date(2026, 12, 15), date(2026, 12, 16), 2, False, False)
    with pytest.raises(HTTPException):
        V(EMP, "compassionate", date(2026, 12, 15), date(2026, 12, 17), 3, False, False)


def test_payroll_register_drops_only_people_who_left_before_the_cycle():
    from routers import payroll as pr
    emps = [{"id": "a"}, {"id": "b"}, {"id": "c"}, {"id": "d"}]
    profiles = {"a": {"exit_date": "2026-10-17"}, "b": {"exit_date": "2026-11-21"}, "c": {"exit_date": None}}
    # Dec 2026 cycle starts 23 Nov: a and b left before it; Nov cycle (from 23 Oct) keeps b (left inside it).
    assert [e["id"] for e in pr.drop_left_before_cycle(emps, profiles, 2026, 12)] == ["c", "d"]
    assert [e["id"] for e in pr.drop_left_before_cycle(emps, profiles, 2026, 11)] == ["b", "c", "d"]
