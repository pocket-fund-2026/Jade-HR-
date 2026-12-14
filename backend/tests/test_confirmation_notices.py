from datetime import date, timedelta

from routers import confirmations


class _Q:
    def __init__(self, db, name): self.db, self.name, self.f, self.op, self.payload = db, name, [], "select", None
    def select(self, *a, **k): return self
    def eq(self, k, v): self.f.append(lambda r: r.get(k) == v); return self
    def gte(self, k, v): self.f.append(lambda r: r.get(k) is not None and r[k] >= v); return self
    def lte(self, k, v): self.f.append(lambda r: r.get(k) is not None and r[k] <= v); return self
    def in_(self, k, vals): self.f.append(lambda r: r.get(k) in vals); return self
    def limit(self, n): return self
    def upsert(self, row, **k): self.op, self.payload = "upsert", row; return self
    def execute(self):
        rows = self.db.t[self.name]
        if self.op == "upsert":
            if self.payload not in rows: rows.append(self.payload)
            return type("R", (), {"data": [self.payload]})()
        return type("R", (), {"data": [r for r in rows if all(f(r) for f in self.f)]})()


class _DB:
    def __init__(self):
        today = date.today()
        self.t = {
            "hr_employees": [
                {"id": "a", "employee_code": "1", "first_name": "Asha", "last_name": "R", "is_active": True},
                {"id": "b", "employee_code": "2", "first_name": "Old", "last_name": "", "is_active": True},
            ],
            "hr_employee_profile": [
                {"employee_id": "a", "confirmation_date": (today - timedelta(days=2)).isoformat()},
                {"employee_id": "b", "confirmation_date": (today - timedelta(days=200)).isoformat()},
            ],
            "hr_confirmation_acks": [],
        }
    def table(self, n): return _Q(self, n)


RUCHI = {"id": "r1", "role": "hr"}


def _setup(monkeypatch, granted=True):
    db = _DB()
    monkeypatch.setattr(confirmations, "supabase", db)
    monkeypatch.setattr(confirmations, "get_permission_overrides", lambda uid: {"confirmations.notify": granted})
    return db


def test_recipient_sees_recent_confirmations_until_acknowledged(monkeypatch):
    db = _setup(monkeypatch)
    first = confirmations.my_confirmation_notices(RUCHI)
    assert [n["employee_id"] for n in first] == ["a"]          # the 200-day-old confirmation is not nagging
    confirmations.ack_confirmation_notice("a", RUCHI)
    assert confirmations.my_confirmation_notices(RUCHI) == []   # gone after acknowledging
    assert db.t["hr_confirmation_acks"][0]["user_id"] == "r1"


def test_each_recipient_acknowledges_separately(monkeypatch):
    _setup(monkeypatch)
    confirmations.ack_confirmation_notice("a", RUCHI)
    other = {"id": "r2", "role": "hr"}
    assert [n["employee_id"] for n in confirmations.my_confirmation_notices(other)] == ["a"]


def test_non_recipients_get_nothing_and_cannot_ack(monkeypatch):
    import pytest
    from fastapi import HTTPException
    _setup(monkeypatch, granted=False)
    assert confirmations.my_confirmation_notices(RUCHI) == []
    with pytest.raises(HTTPException) as e:
        confirmations.ack_confirmation_notice("a", RUCHI)
    assert e.value.status_code == 403
