from datetime import date

import leave_insight as li
from routers import leave as lv
from tests.fakedb import FakeDb

PAID = ("paid", "casual", "sick", "earned", "compassionate")


def req(i, emp, start, end, typ="paid", loc="Ballard", dept="Sales", status="pending"):
    return {"id": i, "employee_id": emp, "leave_type": typ, "start_date": start, "end_date": end, "status": status,
            "hr_employees": {"first_name": f"N{emp}", "last_name": "X", "location": loc, "department": dept, "is_active": True}}


def test_days_and_balance_flags():
    r = req("r1", "e1", "2026-12-15", "2026-12-17")
    ins = li.build(r, [], 5.0, None, PAID)
    assert ins["days"] == 3 and ins["balance_after"] == 2.0 and ins["clean"] and not ins["flags"]
    ins = li.build(r, [], 2.0, None, PAID)
    assert ins["enough"] is False and not ins["clean"] and "Not enough Paid Leave" in ins["flags"][0]
    assert li.build(req("r2", "e1", "2026-12-15", "2026-12-15", typ="half_day"), [], 0.5, None, PAID)["days"] == 0.5
    assert li.build(req("r3", "e1", "2026-12-15", "2026-12-15", typ="comp_off"), [], None, 0.0, PAID)["enough"] is False
    assert li.build(req("r4", "e1", "2026-12-15", "2026-12-16", typ="maternity"), [], None, None, PAID)["clean"] is True  # no balance applies


def test_team_clashes_same_store_and_department_only():
    r = req("r1", "e1", "2026-12-15", "2026-12-17")
    others = [
        req("a", "e2", "2026-12-16", "2026-12-16", status="approved"),
        req("b", "e3", "2026-12-17", "2026-12-20"),                      # pending colleague
        req("c", "e4", "2026-12-16", "2026-12-16", loc="Hyderabad"),     # other store
        req("d", "e5", "2026-12-16", "2026-12-16", dept="Design"),       # other department
        req("e", "e6", "2026-12-18", "2026-12-19", status="approved"),   # no overlap
        req("f", "e7", "2026-12-16", "2026-12-16", status="rejected"),
    ]
    ins = li.build(r, others, 10.0, None, PAID)
    assert ins["clash_count"] == 2 and any("(pending)" in n for n in ins["clashes"])
    assert ins["clean"] is False and "2 colleagues" in ins["flags"][0]


def test_bulk_approve_only_approves_clean(monkeypatch):
    db = FakeDb(hr_leave_requests=[])
    monkeypatch.setattr(lv, "supabase", db)
    good, bad = req("g", "e1", "2026-12-15", "2026-12-15"), req("b", "e2", "2026-12-15", "2026-12-20")
    class Q:
        def __init__(s): pass
        def select(s, *a, **k): return s
        def in_(s, *a, **k): return s
        def execute(s): return type("R", (), {"data": [good, bad]})()
    monkeypatch.setattr(lv, "supabase", type("S", (), {"table": lambda s, n: Q()})())
    def fake_insights(rows):
        for r in rows:
            r["insight"] = {"clean": r["id"] == "g", "flags": [] if r["id"] == "g" else ["Not enough Paid Leave: balance 1, asks 6"]}
    monkeypatch.setattr(lv, "_attach_insights", fake_insights)
    done = []
    monkeypatch.setattr(lv, "resolve_leave_request", lambda rid, body, user: done.append((rid, body.action, body.admin_note)))
    out = lv.bulk_approve_leave(lv.LeaveBulkApprove(ids=["g", "b", "zzz"]), user={"id": "hr"})
    assert out["approved"] == ["g"] and done == [("g", "approve", "Approved by HR (bulk)")]
    whys = {s["id"]: s["why"] for s in out["skipped"]}
    assert "Not enough" in whys["b"] and "no longer pending" in whys["zzz"]


def test_withdraw_and_edit_only_own_pending(monkeypatch):
    import pytest
    from fastapi import HTTPException
    db = FakeDb(hr_leave_requests=[
        {"id": "p", "employee_id": "e1", "status": "pending", "leave_type": "paid", "start_date": "2026-12-15", "end_date": "2026-12-15", "reason": "old"},
        {"id": "a", "employee_id": "e1", "status": "approved", "leave_type": "paid", "start_date": "2026-12-16", "end_date": "2026-12-16", "reason": "x"},
    ])
    monkeypatch.setattr(lv, "supabase", db)
    monkeypatch.setattr(lv, "record_step", lambda *a, **k: None)
    me = {"id": "e1"}
    assert lv.edit_leave_reason("p", lv.LeaveReasonEdit(reason="new reason"), me) == {"ok": True}
    assert db.tables["hr_leave_requests"][0]["reason"] == "new reason"
    for fn in (lambda: lv.withdraw_leave_request("a", me), lambda: lv.edit_leave_reason("a", lv.LeaveReasonEdit(reason="hello"), me), lambda: lv.withdraw_leave_request("p", {"id": "e9"})):
        with pytest.raises(HTTPException):
            fn()
    assert lv.withdraw_leave_request("p", me) == {"ok": True}
    assert [r["id"] for r in db.tables["hr_leave_requests"]] == ["a"]
