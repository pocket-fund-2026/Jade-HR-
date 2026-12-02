import pytest
from fastapi import HTTPException

from models import AbsenceResolve, ExitChecklistItemUpdate
from routers import absence, exit_procedure


class _Q:
    def __init__(self, rows): self.rows = rows
    def table(self, *_): return self
    def select(self, *_): return self
    def eq(self, *_): return self
    def in_(self, *_): return self
    def limit(self, *_): return self
    def order(self, *_): return self
    def update(self, *_): return self
    def maybe_single(self): return self
    def execute(self):
        class R: pass
        r = R(); r.data = self.rows; return r


def test_manager_cannot_resolve_someone_elses_absence(monkeypatch):
    monkeypatch.setattr(absence, "supabase", _Q({"id": "a1", "employee_id": "emp-x", "status": "pending", "start_date": "2026-12-01", "end_date": "2026-12-01"}))
    with pytest.raises(HTTPException) as e:
        absence._resolve_absence("a1", AbsenceResolve(action="approve"), {"id": "mgr"}, {"emp-y"})
    assert e.value.status_code == 403


def test_manager_cannot_resolve_own_absence(monkeypatch):
    monkeypatch.setattr(absence, "supabase", _Q({"id": "a1", "employee_id": "mgr", "status": "pending", "start_date": "2026-12-01", "end_date": "2026-12-01"}))
    with pytest.raises(HTTPException) as e:
        absence._resolve_absence("a1", AbsenceResolve(action="approve"), {"id": "mgr"}, {"mgr"})
    assert e.value.status_code == 403


def test_exit_handover_only_for_own_reports(monkeypatch):
    monkeypatch.setattr(exit_procedure, "supabase", _Q({"id": "x1", "employee_id": "emp-x", "status": "in_progress"}))
    monkeypatch.setattr(exit_procedure, "my_report_ids", lambda u: ["emp-y"])
    with pytest.raises(HTTPException) as e:
        exit_procedure.team_exit_handover("x1", ExitChecklistItemUpdate(status="completed"), {"id": "mgr"})
    assert e.value.status_code == 403


def test_exit_handover_rejects_bad_status():
    with pytest.raises(HTTPException) as e:
        exit_procedure.team_exit_handover("x1", ExitChecklistItemUpdate(status="nonsense"), {"id": "mgr"})
    assert e.value.status_code == 400


def test_late_dispute_goes_to_arrears_only_after_its_cycle_closes():
    from routers.disputes import dispute_goes_to_arrears as late
    # 21 Oct belongs to the cycle that ends 22 Oct
    assert not late({"date": "2026-10-21", "created_at": "2026-10-22T10:00:00+05:30"})
    assert late({"date": "2026-10-21", "created_at": "2026-10-23T10:00:00+05:30"})
    # 5 Nov belongs to the cycle ending 22 Nov
    assert not late({"date": "2026-11-05", "created_at": "2026-11-22T20:00:00+05:30"})
    assert late({"date": "2026-11-05", "created_at": "2026-12-02T09:00:00+05:30"})
    # 30 Nov belongs to the cycle ending 22 Dec: still open on 2 Dec
    assert not late({"date": "2026-11-30", "created_at": "2026-12-02T09:00:00+05:30"})
    # a day on/after the 23rd falls in the NEXT month's cycle
    assert not late({"date": "2026-10-23", "created_at": "2026-11-22T09:00:00+05:30"})


def test_hr_filing_needs_a_delay_reason():
    from models import HrDisputeEntry, HrFileDisputes
    from routers import disputes
    import datetime as dt
    body = HrFileDisputes(employee_code="1", reason="r", delay_reason="short", entries=[HrDisputeEntry(date=dt.date(2026, 11, 5))])
    class Q(_Q):
        pass
    import pytest as _p
    _p.MonkeyPatch().setattr(disputes, "supabase", Q({"id": "e", "employee_code": "1", "first_name": "A", "is_active": True}))
    with pytest.raises(HTTPException) as e:
        disputes.file_disputes_for_employee(body, {"id": "hr"})
    assert e.value.status_code == 400
