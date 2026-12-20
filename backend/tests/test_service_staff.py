import pytest
from fastapi import HTTPException

import service_staff_rules as r
from routers import biometric, service_staff
from tests.fakedb import FakeDb


def test_service_codes_are_a_separate_series():
    assert r.is_service_code("SV0001") and r.is_service_code("sv12345") and r.is_service_code(" SV0042 ")
    assert not r.is_service_code("14851") and not r.is_service_code("SV") and not r.is_service_code("SVX001") and not r.is_service_code(None)
    assert r.next_code([]) == "SV0001"
    assert r.next_code(["SV0001", "SV0009", "14851", "garbage"]) == "SV0010"      # one above the highest, never reuses


def test_person_checks_and_phone_cleaning():
    assert r.clean_phone("+91 98200-12345") == "9820012345"
    assert r.person_problem("", "security") and r.person_problem("Ram", "driver") and r.person_problem("Ram", "security", "123")
    assert r.person_problem("Ram Kumar", "security", "98200 12345") is None
    assert r.person_problem("Ram Kumar", "housekeeping") is None


def test_parse_pasted_lines():
    got = r.parse_lines("Ramesh Kumar, 98200 12345\n\n  Sita   Devi \nAnil;9123456789")
    assert got == [{"full_name": "Ramesh Kumar", "phone": "9820012345"}, {"full_name": "Sita Devi", "phone": ""}, {"full_name": "Anil", "phone": "9123456789"}]


def _db(**t):
    db = FakeDb(**t)
    return db


def test_add_person_gets_next_sv_code_and_defaults_biometric_code(monkeypatch):
    db = _db(hr_service_agencies=[{"id": "a1", "name": "Servco"}], hr_service_staff=[{"id": "p0", "code": "SV0004", "biometric_code": "SV0004"}], hr_employees=[])
    monkeypatch.setattr(service_staff, "supabase", db)
    row = service_staff.add_person(service_staff.StaffIn(full_name="Ramesh Kumar", agency_id="a1", category="security", location="Mumbai", phone="98200 12345"), {"id": "u1"})
    assert row["code"] == "SV0005" and row["biometric_code"] == "SV0005" and row["phone"] == "9820012345"


def test_biometric_code_cannot_clash_with_an_employee_or_another_person(monkeypatch):
    db = _db(hr_service_agencies=[{"id": "a1", "name": "x"}], hr_service_staff=[{"id": "p0", "code": "SV0001", "biometric_code": "5001"}],
             hr_employees=[{"id": "e1", "employee_code": "14851"}])
    monkeypatch.setattr(service_staff, "supabase", db)
    for taken in ("5001", "14851"):
        with pytest.raises(HTTPException) as e:
            service_staff.add_person(service_staff.StaffIn(full_name="Ram", agency_id="a1", category="support", biometric_code=taken), {"id": "u"})
        assert e.value.status_code == 409


def test_bulk_checks_every_line_before_adding_anyone(monkeypatch):
    db = _db(hr_service_agencies=[{"id": "a1", "name": "x"}], hr_service_staff=[], hr_employees=[])
    monkeypatch.setattr(service_staff, "supabase", db)
    with pytest.raises(HTTPException) as e:
        service_staff.add_many(service_staff.BulkIn(agency_id="a1", category="security", people="Good Name, 9820012345\nX, 12"), {"id": "u"})
    assert "Line 2" in e.value.detail and db.tables["hr_service_staff"] == []
    out = service_staff.add_many(service_staff.BulkIn(agency_id="a1", category="security", people="Good Name\nOther Name"), {"id": "u"})
    assert out["added"] == 2 and [p["code"] for p in out["people"]] == ["SV0001", "SV0002"]


def test_inactive_sets_an_exit_date_and_active_clears_it(monkeypatch):
    db = _db(hr_service_agencies=[], hr_service_staff=[{"id": "p1", "code": "SV0001", "full_name": "Ram Kumar", "category": "security", "phone": "", "status": "active"}], hr_employees=[])
    monkeypatch.setattr(service_staff, "supabase", db)
    out = service_staff.update_person("p1", service_staff.StaffUpdate(status="inactive"), {"id": "u"})
    assert out["status"] == "inactive" and out["exit_date"]
    out = service_staff.update_person("p1", service_staff.StaffUpdate(status="active"), {"id": "u"})
    assert out["exit_date"] is None


def test_biometric_ingest_never_makes_service_staff_employees(monkeypatch):
    created = []

    class Q:
        def __init__(self, name): self.name = name
        def select(self, *a): return self
        def in_(self, *a): return self
        def upsert(self, rows, **k): created.extend(r["employee_code"] for r in rows); return self
        def execute(self):
            class R: data = []
            return R()
    class DB:
        def table(self, n): return Q(n)
    monkeypatch.setattr(biometric, "supabase", DB())
    n = biometric._auto_provision_employees([{"employee_code": "SV0007", "device_location": "Mumbai"}, {"employee_code": "14900", "device_location": "Mumbai"}])
    assert created == ["14900"] and n == 1


class _Canned:
    """Chainable stand-in that returns canned rows per table and ignores filters."""
    def __init__(self, tables): self.tables = tables
    def table(self, name):
        rows = self.tables.get(name, [])
        class Q:
            def __getattr__(s, _): return lambda *a, **k: s
            def execute(s):
                class R: data = rows
                return R()
        return Q()


def test_overview_groups_presence_by_biometric_code(monkeypatch):
    punches = [
        {"employee_code": "SV0001", "punch_time": "2026-12-14T03:30:00+00:00"},   # 09:00 IST
        {"employee_code": "SV0001", "punch_time": "2026-12-14T12:30:00+00:00"},   # 18:00 IST -> present
        {"employee_code": "SV0001", "punch_time": "2026-12-15T03:30:00+00:00"},   # one punch only -> not present
        {"employee_code": "5001", "punch_time": "2026-12-14T04:00:00+00:00"},
    ]
    staff = [{"id": "p1", "code": "SV0001", "biometric_code": "SV0001", "status": "active", "location": "Mumbai", "agency_id": "a1"},
             {"id": "p2", "code": "SV0002", "biometric_code": "5001", "status": "active", "location": "", "agency_id": "a1"}]
    monkeypatch.setattr(service_staff, "supabase", _Canned({"hr_service_agencies": [{"id": "a1", "name": "Servco"}], "hr_service_staff": staff, "hr_biometric_punches": punches}))
    out = service_staff.overview("2026-12", {"id": "u"})
    by = {s["code"]: s for s in out["staff"]}
    assert by["SV0001"]["days_present"] == 1 and by["SV0001"]["days"]["2026-12-14"]["first"] == "09:00"
    assert by["SV0002"]["days_present"] == 0 and by["SV0002"]["last_punch"]
    assert out["counts"] == {"active": 2, "total": 2} and out["known_locations"] == ["Mumbai"]
    with pytest.raises(HTTPException):
        service_staff.overview("garbage", {"id": "u"})
