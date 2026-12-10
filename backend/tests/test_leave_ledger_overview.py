from datetime import date

import pytest
from fastapi import HTTPException

from routers import leave_ledger as ll
from models import LeaveLedgerEntryCreate


class _Ins:
    def __init__(self, store): self.store = store
    def insert(self, row): self.store.append(row); return self
    def execute(self):
        class R: pass
        r = R(); r.data = [self.store[-1]]; return r


class _Db:
    def __init__(self): self.rows = []
    def table(self, name): return _Ins(self.rows)


def _entry(**kw):
    base = dict(employee_id="e1", leave_type="paid", transaction_type="adjustment", amount=1.5, remarks="carry-over fix", entry_date=date(2026, 12, 10))
    base.update(kw)
    return LeaveLedgerEntryCreate(**base)


def test_adjustment_requires_reason_nonzero_amount_and_paid_type(monkeypatch):
    db = _Db(); monkeypatch.setattr(ll, "supabase", db)
    for bad in (dict(remarks="  "), dict(amount=0), dict(amount=99), dict(leave_type="comp_off")):
        with pytest.raises(HTTPException) as e:
            ll.create_entry(_entry(**bad), user={"id": "u"})
        assert e.value.status_code == 400
    assert db.rows == []
    out = ll.create_entry(_entry(), user={"id": "u"})
    assert out["amount"] == 1.5 and out["created_by"] == "u"


def test_balances_lists_only_employee_role_sorted(monkeypatch):
    emps = [
        {"id": "2", "employee_code": "B", "first_name": "Zed", "last_name": None, "is_active": True, "role": "employee"},
        {"id": "1", "employee_code": "A", "first_name": "Amy", "last_name": "K", "is_active": True, "role": "employee"},
        {"id": "3", "employee_code": "C", "first_name": "Boss", "last_name": "", "is_active": True, "role": "accounts"},
    ]
    monkeypatch.setattr(ll, "fetch_all_paged", lambda *a, **k: emps)
    monkeypatch.setattr(ll.pl_engine, "engine_active", lambda: True)
    monkeypatch.setattr(ll.pl_engine, "simulate_for", lambda ids, d: {"1": {"balance": 7.25}, "2": {"balance": 0}})
    out = ll.all_balances(status="active", user={"id": "u"})
    assert [r["employee_code"] for r in out["rows"]] == ["A", "B"]
    assert out["rows"][0]["balance"] == 7.25 and out["rows"][1]["name"] == "Zed"
