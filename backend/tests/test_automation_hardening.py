"""Access rules added to the automation endpoints and to credential changes on console logins. No database or network."""
import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import auth
from routers import employees as employees_router
from routers import policy_notices
from routers import careers as careers_router


def hr_user(**kw):
    return {"id": "hr1", "role": "hr", "employee_code": "H1", "first_name": "H", "last_name": "R", "is_active": True, **kw}


# ---- credential changes on console logins ---------------------------------------------------------------------------
class FakeTable:
    def __init__(self, row): self.row = row
    def select(self, *_a, **_k): return self
    def eq(self, *_a, **_k): return self
    def maybe_single(self): return self
    def execute(self):
        class R: pass
        r = R(); r.data = self.row
        return r


class FakeDb:
    def __init__(self, row): self.row = row
    def table(self, _name): return FakeTable(self.row)


def test_hr_without_roles_manage_cannot_touch_console_login(monkeypatch):
    monkeypatch.setattr(employees_router, "supabase", FakeDb({"role": "accounts"}))
    monkeypatch.setattr(employees_router, "user_can", lambda u, *k: False)
    for fields in ({"password"}, {"email"}, {"is_active"}, {"role"}):
        with pytest.raises(HTTPException) as e:
            employees_router._protect_console_target(hr_user(), "target", fields)
        assert e.value.status_code == 403


def test_ordinary_targets_and_unrelated_fields_and_self_are_untouched(monkeypatch):
    monkeypatch.setattr(employees_router, "user_can", lambda u, *k: False)
    monkeypatch.setattr(employees_router, "supabase", FakeDb({"role": "employee"}))
    employees_router._protect_console_target(hr_user(), "target", {"password"})          # an employee login: allowed
    monkeypatch.setattr(employees_router, "supabase", FakeDb({"role": "accounts"}))
    employees_router._protect_console_target(hr_user(), "target", {"designation", "phone"})  # not a credential field
    employees_router._protect_console_target(hr_user(), "hr1", {"password"})            # own login


def test_roles_manage_holder_may_change_console_login(monkeypatch):
    monkeypatch.setattr(employees_router, "supabase", FakeDb({"role": "accounts"}))
    monkeypatch.setattr(employees_router, "user_can", lambda u, *k: True)
    employees_router._protect_console_target(hr_user(), "target", {"password"})


# ---- policy notices are rendered as HTML for every employee ----------------------------------------------------------
def test_policy_notice_html_is_sanitized_on_read(monkeypatch):
    class T(FakeTable):
        def execute(self):
            r = super().execute()
            return r
    monkeypatch.setattr(policy_notices, "supabase", FakeDb([{"key": "k", "title": "t",
        "body_html": '<h4>Rules</h4><script>alert(1)</script><p onclick="x()">Hi <a href="javascript:alert(1)">l</a></p><img src=x onerror=alert(1)>'}]))
    out = policy_notices.list_notices(user={})[0]["body_html"]
    assert "<h4>Rules</h4>" in out and "Hi" in out
    for bad in ("<script", "alert(1)</", "onclick", "javascript:", "onerror"):
        assert bad not in out


# ---- job endpoints: an HR login without the matching permission is refused before anything runs ----------------------
@pytest.mark.parametrize("path", [
    "/api/biometric/ingest", "/api/celebrations/send", "/api/clocks/digest", "/api/hr-actions/digest",
    "/api/leave-reminders/digest", "/api/attendance/late-digest", "/api/comp-off/accrual-scan",
    "/api/attendance/absence-hold-scan", "/api/late-policy/v3/aip/enforce", "/api/late-policy/v3/aip/notify",
])
def test_hr_login_cannot_trigger_automation_jobs(monkeypatch, path):
    from main import app
    monkeypatch.setattr(auth, "get_hr_permissions", lambda: {})
    monkeypatch.setattr(auth, "get_permission_overrides", lambda _id: {})
    app.dependency_overrides[auth.get_current_user] = lambda: hr_user()
    try:
        r = TestClient(app).post(path, json=[] if path.endswith("ingest") else None)
    finally:
        app.dependency_overrides.pop(auth.get_current_user, None)
    assert r.status_code == 403, (path, r.status_code, r.text[:200])


# ---- careers token ---------------------------------------------------------------------------------------------------
def test_careers_token_expires(monkeypatch):
    monkeypatch.setattr(careers_router, "CAREERS_JWT_SECRET", "s")
    claims = jwt.decode(careers_router._careers_token(None), "s", algorithms=["HS256"]) if hasattr(jwt, "decode") else None
    assert claims["exp"] - __import__("time").time() <= 15 * 60 + 5
