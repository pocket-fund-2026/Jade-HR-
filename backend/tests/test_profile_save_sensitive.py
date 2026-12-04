"""Saving the employee profile must never silently drop a value the editor typed.

2026-12-04: HR (no salary.view) typed PAN/UAN/ESIC/bank numbers, the screen said
"Saved", and nothing was stored: the save guard discarded every sensitive field
for such editors. Blanks (the form round-trips fields the editor could not read)
must still be ignored so existing values are not wiped.
"""
import pytest

from models import EmployeeProfileUpdate
from routers import employee_profile as ep

SENSITIVE_VALUES = {
    "bank_name": "HDFC Bank", "bank_account_no": "501001234567", "bank_ifsc": "HDFC0000123",
    "pan_no": "ABCDE1234F", "uan_no": "100200300400", "aadhar_no": "999988887777",
    "pf_no": "MH/BAN/1234567/000/0000001", "esic_no": "3100012345000999",
}


class _Table:
    def __init__(self, store):
        self.store = store

    def upsert(self, row, on_conflict=None):
        self.store.append(row)
        return self

    def execute(self):
        return type("R", (), {"data": []})()


class _DB:
    def __init__(self):
        self.upserts = []

    def table(self, name):
        assert name == "hr_employee_profile"
        return _Table(self.upserts)


@pytest.fixture
def db(monkeypatch):
    fake = _DB()
    monkeypatch.setattr(ep, "supabase", fake)
    monkeypatch.setattr(ep, "_employee_exists", lambda _id: True)
    monkeypatch.setattr(ep, "get_employee_profile", lambda *a, **k: {})
    return fake


def _save(db, monkeypatch, can_view_salary, **fields):
    monkeypatch.setattr(ep, "user_can", lambda user, *keys: can_view_salary)
    user = {"id": "editor", "role": "accounts" if can_view_salary else "hr"}
    ep.update_employee_profile("emp1", EmployeeProfileUpdate(**fields), user)
    return db.upserts[-1] if db.upserts else {}


@pytest.mark.parametrize("can_view_salary", [True, False])
@pytest.mark.parametrize("field", sorted(SENSITIVE_VALUES))
def test_typed_sensitive_value_is_stored_for_every_editor(db, monkeypatch, can_view_salary, field):
    row = _save(db, monkeypatch, can_view_salary, **{field: SENSITIVE_VALUES[field]})
    assert row[field] == SENSITIVE_VALUES[field]


def test_all_sensitive_fields_together_for_hr(db, monkeypatch):
    row = _save(db, monkeypatch, False, **SENSITIVE_VALUES)
    for k, v in SENSITIVE_VALUES.items():
        assert row[k] == v


@pytest.mark.parametrize("blank", ["", "  ", None])
def test_blank_from_editor_without_salary_view_never_wipes_existing(db, monkeypatch, blank):
    row = _save(db, monkeypatch, False, pan_no=blank, uan_no=blank, bank_account_no=blank, job_profile="Designer")
    assert "pan_no" not in row and "uan_no" not in row and "bank_account_no" not in row
    assert row["job_profile"] == "Designer"
