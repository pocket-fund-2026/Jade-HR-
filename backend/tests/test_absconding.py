import pytest
from fastapi import HTTPException

import database
from routers import absconding as ab
from tests.fakedb import FakeDb

HR = {"id": "hr1", "role": "hr"}


def _db():
    return FakeDb(
        hr_employees=[
            {"id": "e1", "employee_code": "101", "role": "employee", "is_active": True, "absconded_at": None},
            {"id": "a1", "employee_code": "acc", "role": "accounts", "is_active": True, "absconded_at": None},
            {"id": "x1", "employee_code": "102", "role": "employee", "is_active": False, "absconded_at": None},
        ],
        hr_employee_profile=[{"employee_id": "e1", "employee_status": "Active", "salary_hold": False}],
        hr_abscond_cases=[],
    )


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    db = _db()
    for mod in (ab, database):
        monkeypatch.setattr(mod, "supabase", db)
    database._absconded_cache = None
    return db


def test_mark_sets_everything_and_reverse_restores(fake):
    case = ab.mark_absconded(ab.MarkAbsconded(employee_id="e1", reason="No contact since 1 Dec, 6 calls and a text"), user=HR)
    emp = fake.tables["hr_employees"][0]
    prof = fake.tables["hr_employee_profile"][0]
    assert emp["absconded_at"] and emp["is_active"] is True  # separate from deactivation
    assert prof["employee_status"] == "Absconded" and prof["salary_hold"] is True
    assert "e1" in database.absconded_ids(force=True)

    out = ab.reverse_case(case["id"], ab.ReverseCase(reason="Returned to work 9 Dec"), user=HR)
    assert out["salary_hold"] is False
    assert fake.tables["hr_employees"][0]["absconded_at"] is None
    assert fake.tables["hr_employee_profile"][0]["employee_status"] == "Active"
    assert "e1" not in database.absconded_ids(force=True)
    with pytest.raises(HTTPException) as e:
        ab.reverse_case(case["id"], ab.ReverseCase(reason="again please"), user=HR)
    assert e.value.status_code == 409


def test_validation(fake):
    mk = lambda **k: ab.mark_absconded(ab.MarkAbsconded(**{"employee_id": "e1", "reason": "Long enough reason here", **k}), user=HR)  # noqa: E731
    for kw, code in ((dict(reason="short"), 400), (dict(employee_id="a1"), 403), (dict(employee_id="x1"), 400),
                     (dict(employee_id="nope"), 404), (dict(employee_id="hr1"), 404)):
        with pytest.raises(HTTPException) as e:
            mk(**kw)
        assert e.value.status_code == code, kw
    mk()
    with pytest.raises(HTTPException) as e:
        mk()
    assert e.value.status_code == 409


def test_notice_trail(fake):
    case = ab.mark_absconded(ab.MarkAbsconded(employee_id="e1", reason="No contact since 1 Dec, 6 calls and a text"), user=HR)
    out = ab.record_notice(case["id"], ab.RecordNotice(kind="absence_show_cause"), user=HR)
    assert out["notices"][0]["kind"] == "absence_show_cause"
    with pytest.raises(HTTPException):
        ab.record_notice(case["id"], ab.RecordNotice(kind="bogus"), user=HR)


def test_ids_empty_when_table_missing(monkeypatch):
    class Boom:
        def table(self, n): raise Exception("relation does not exist")
    monkeypatch.setattr(database, "supabase", Boom())
    database._absconded_cache = None
    assert database.absconded_ids(force=True) == set()


def test_suggestions_is_a_read_only_preview(monkeypatch):
    from routers import payroll
    seen = {}

    def fake_scan(dry_run, user):
        seen["dry"] = dry_run
        return {"date": "2026-12-10", "threshold_days": 5,
                "newly_held": [{"employee_code": "1", "name": "A", "days": 6, "start": "2026-12-04", "end": "2026-12-09"}],
                "already_on_hold": [{"employee_code": "2", "name": "B", "days": 9, "start": "2026-12-01", "end": "2026-12-09"}]}
    monkeypatch.setattr(payroll, "absence_hold_scan", fake_scan)
    out = ab.suggestions(user=HR)
    assert seen["dry"] is True
    assert [p["employee_code"] for p in out["people"]] == ["2", "1"] and out["people"][0]["salary_on_hold"] is True
