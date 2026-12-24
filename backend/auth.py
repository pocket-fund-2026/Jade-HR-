import os
import hashlib
import time
import applications_window
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from jose import JWTError, jwt

from activity import touch_seen
from config import JWT_ALGORITHM, JWT_EXPIRE_MINUTES, JWT_SECRET
from database import maybe_single_data, supabase

# Browser sessions authenticate via this httpOnly cookie (set on login, not
# reachable from JS — closes the XSS-can-steal-the-token gap localStorage had).
# Non-browser callers (cron scripts: biometric_sync.py, employee_roster_sync.py,
# late_digest_notify.py) keep using the Authorization: Bearer header they already
# get back in the /api/auth/login response body, so both paths are accepted.
COOKIE_NAME = "jade_hr_token"


def hash_password(password: str) -> str:
    if len(password.encode("utf-8")) > 72:
        raise HTTPException(status_code=400, detail="Password is too long (72 bytes maximum)")
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


MAX_PASSWORD_BYTES = 72  # bcrypt's hard limit; bcrypt>=5 raises beyond it, so longer values are refused up front

# A real bcrypt hash of a throwaway value: checked when the employee code does not exist so that unknown and known codes take the same time.
_DUMMY_HASH = bcrypt.hashpw(b"timing-equaliser", bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    raw = password.encode("utf-8")
    if len(raw) > MAX_PASSWORD_BYTES:
        return False
    try:
        return bcrypt.checkpw(raw, password_hash.encode("utf-8"))
    except ValueError:
        return False


def burn_password_check() -> None:
    """Spend the same time as a real password check (unknown / inactive account) so response time does not reveal which codes exist."""
    verify_password("x", _DUMMY_HASH)


def _password_fingerprint(password_hash: str) -> str:
    """Short fingerprint of the current password_hash, embedded in the JWT so a
    password change (self-service or admin reset) invalidates any tokens issued
    before it — without needing a separate token-version column/migration."""
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16]


def create_access_token(employee: dict, via_magic_link: bool = False) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=JWT_EXPIRE_MINUTES)
    payload = {
        "sub": employee["employee_code"],
        "id": employee["id"],
        "role": employee["role"],
        "name": f"{employee['first_name']} {employee.get('last_name', '')}".strip(),
        "pv": _password_fingerprint(employee["password_hash"]),
        "exp": expire,
    }
    if via_magic_link:
        payload["ml"] = True
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def _credentials_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


# Owner decision 2026-12-21: Nehal sir's login is for vendor bills only (he approves them and supersedes every other
# approver, see INVOICE_ALL_STAGES_CODES in routers/invoices.py). Nothing else in the console: no F&F / exit, work
# absence, disputes, leave, WFH, payroll, employees. Enforced here, so every router refuses him, not just the menu.
BILLS_ONLY_CODES = {"nehal"}
BILLS_ONLY_PATH_PREFIXES = ("/api/auth/", "/api/invoices/", "/api/policy/", "/api/me/personal-info/", "/api/permissions/me/")


def is_bills_only(user: dict) -> bool:
    return str((user or {}).get("employee_code") or "").lower() in BILLS_ONLY_CODES


def _enforce_bills_only(employee: dict, request: Request) -> None:
    if not is_bills_only(employee):
        return
    path = request.url.path.rstrip("/") + "/"
    if not path.startswith(BILLS_ONLY_PATH_PREFIXES):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This login is for vendor bills only.")


def get_current_user(request: Request) -> dict:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    if not token:
        raise _credentials_error()

    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except JWTError:
        raise _credentials_error()

    # Emailed magic-link and password-reset tokens are signed with the same key and carry the same id/pv claims,
    # so without this check they would double as session tokens. Only purpose-less tokens are sessions.
    if payload.get("purpose"):
        raise _credentials_error()
    employee_id = payload.get("id")
    if not employee_id:
        raise _credentials_error()

    resp = supabase.table("hr_employees").select("*").eq("id", employee_id).maybe_single().execute()
    employee = maybe_single_data(resp)
    if not employee or not employee["is_active"] or employee.get("absconded_at"):
        raise _credentials_error()
    if payload.get("pv") != _password_fingerprint(employee["password_hash"]):
        raise _credentials_error()

    employee["_claims"] = payload
    _enforce_bills_only(employee, request)
    touch_seen(employee)
    return employee


CONSOLE_ROLES = ("accounts", "hr")

# Applications are CLOSED (user request 27 Nov 2026): employees cannot file leave, work-absence, disputes/appeals,
# WFH or loan requests. HR and Accounts logins (incl. Jade HR and Nehal) can still file on someone's behalf and approve.
# Set APPLICATIONS_OPEN=on to reopen.
APPLICATIONS_OPEN = os.environ.get("APPLICATIONS_OPEN", "").strip().lower() in ("on", "1", "true", "yes")


def ensure_applications_open(user: dict) -> None:
    if user.get("role") in CONSOLE_ROLES:
        return
    if not APPLICATIONS_OPEN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Applications are temporarily closed. Please contact HR.")
    monthly = applications_window.window()
    if monthly["locked"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=applications_window.closed_message(monthly))


def my_report_ids(user: dict) -> list[str]:
    """IDs of everyone who lists this user as their leave approver OR their
    reporting manager (hr_employees.leave_approver_id / hr_employee_profile.
    reporting_to_id) — the same "who's on my team" definition get_current_user
    uses for is_leave_approver above. Single source of truth for every
    /me/team-* endpoint (leave.py, wfh.py, market_visits.py) instead of each
    router keeping its own copy of this union query, which could otherwise
    silently drift out of step with each other."""
    direct_resp = supabase.table("hr_employees").select("id,is_active").eq("leave_approver_id", user["id"]).execute()
    reporting_resp = supabase.table("hr_employee_profile").select("employee_id").eq("reporting_to_id", user["id"]).execute()
    ids = {r["id"] for r in direct_resp.data} | {r["employee_id"] for r in reporting_resp.data}
    if not ids:
        return []
    # Deactivated employees stay off every team screen until reactivated.
    inactive = {r["id"] for r in direct_resp.data if not r.get("is_active", True)}
    extra = [i for i in ids - {r["id"] for r in direct_resp.data}]
    if extra:
        rows = supabase.table("hr_employees").select("id,is_active").in_("id", extra).execute().data or []
        inactive |= {r["id"] for r in rows if not r.get("is_active", True)}
    return list(ids - inactive)


def require_console(user: dict = Depends(get_current_user)) -> dict:
    """Any admin-console user (accounts or hr) — endpoint itself decides finer-grained access."""
    if user["role"] not in CONSOLE_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin console access required")
    return user


def require_accounts(user: dict = Depends(get_current_user)) -> dict:
    if user["role"] != "accounts":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Accounts access required")
    return user


# require_permission() runs on nearly every hr-role request, and previously
# hit Supabase twice per call (role defaults + overrides) with no caching —
# on top of the identity lookup in get_current_user, that was 3 sequential
# network round-trips before an endpoint's own logic even started, on every
# page and every poll. These rarely change, so a short TTL cache removes 2
# of those 3 round-trips almost all of the time. Writes in routers/permissions.py
# call invalidate_permission_cache() so admin changes still apply immediately
# rather than waiting out the TTL.
_PERMISSION_CACHE_TTL = 30  # seconds
MISSING_ROW_DEFAULTS = {"comp_off.manage": True, "arrears.add_days": False, "problems.report": False}
_hr_permissions_cache: dict[str, bool] | None = None
_hr_permissions_cache_at = 0.0
_override_cache: dict[str, tuple[float, dict[str, bool]]] = {}


def invalidate_permission_cache(employee_id: str | None = None) -> None:
    global _hr_permissions_cache, _hr_permissions_cache_at
    _hr_permissions_cache = None
    _hr_permissions_cache_at = 0.0
    if employee_id is None:
        _override_cache.clear()
    else:
        _override_cache.pop(employee_id, None)


def get_hr_permissions() -> dict[str, bool]:
    """permission_key -> whether the 'hr' role currently has that capability."""
    global _hr_permissions_cache, _hr_permissions_cache_at
    now = time.monotonic()
    if _hr_permissions_cache is None or now - _hr_permissions_cache_at > _PERMISSION_CACHE_TTL:
        resp = supabase.table("hr_permissions").select("permission_key,hr_can_access").execute()
        _hr_permissions_cache = {row["permission_key"]: row["hr_can_access"] for row in resp.data}
        # sql/065 never reached the live database, so HR logins without the broad
        # employees.manage grant were locked out of Comp-Off. Keep the intended
        # default in code too; a real row or a per-person override still wins.
        for key, default in MISSING_ROW_DEFAULTS.items():
            _hr_permissions_cache.setdefault(key, default)
        _hr_permissions_cache_at = now
    return _hr_permissions_cache


def get_permission_overrides(employee_id: str) -> dict[str, bool]:
    """permission_key -> explicit grant/deny for one specific hr-role person,
    layered on top of (and taking priority over) the role-wide default."""
    now = time.monotonic()
    cached = _override_cache.get(employee_id)
    if cached is not None and now - cached[0] <= _PERMISSION_CACHE_TTL:
        return cached[1]
    resp = supabase.table("hr_permission_overrides").select("permission_key,granted").eq("employee_id", employee_id).execute()
    overrides = {row["permission_key"]: row["granted"] for row in resp.data}
    _override_cache[employee_id] = (now, overrides)
    return overrides


def user_can(user: dict, *permission_keys: str) -> bool:
    """True if user's role (or a per-person override) grants any of the given
    permission keys. 'accounts' always passes. 'hr' is checked against
    hr_permission_overrides first, falling back to the role-wide hr_permissions
    default for any key with no override set."""
    if user["role"] == "accounts":
        return True
    if user["role"] != "hr":
        return False
    role_defaults = get_hr_permissions()
    overrides = get_permission_overrides(user["id"])
    for key in permission_keys:
        if key in overrides:
            if overrides[key]:
                return True
        elif role_defaults.get(key, False):
            return True
    return False


def require_permissions_manage(user: dict = Depends(get_current_user)) -> dict:
    """Accounts always; hr only if granted 'permissions.manage' (role-wide or override)."""
    if user["role"] not in CONSOLE_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin console access required")
    if user["role"] != "accounts" and not user_can(user, "permissions.manage"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not permitted — ask Accounts for access")
    return user


# Keys an hr login can manage per-person overrides for *without* full
# 'permissions.manage' — granting the full capability would let them
# grant/revoke every other permission (salary.view, etc) for anyone, which
# is a much bigger blast radius than what was actually asked for: letting hr
# revoke/re-grant who else on the HR team can assign console roles.
SELF_SERVICE_OVERRIDE_KEYS = {"roles.manage"}


def get_overrides_scope(user: dict) -> set[str] | None:
    """Permission keys this user may manage per-person overrides for.
    None = unrestricted (accounts, or hr granted full permissions.manage). A
    (possibly empty) set = restricted to just those keys."""
    if user["role"] == "accounts" or user_can(user, "permissions.manage"):
        return None
    return {k for k in SELF_SERVICE_OVERRIDE_KEYS if user_can(user, k)}


def require_overrides_access(user: dict = Depends(get_current_user)) -> dict:
    """Looser than require_permissions_manage — also lets in an hr login
    whose only relevant grant is one of SELF_SERVICE_OVERRIDE_KEYS. Endpoints
    using this must still check get_overrides_scope() against the specific
    permission_key(s) being touched."""
    if user["role"] not in CONSOLE_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin console access required")
    if get_overrides_scope(user) == set():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not permitted — ask Accounts for access")
    return user


# The "jadehr" login is the shared HR-department account (role=accounts, so
# it already has blanket access to every other admin-console feature) —
# specifically asked to also see HR-team-only features like HR Tasks, unlike
# every other accounts login (Kabir, Rushikesh), which stays excluded.
HR_TASKS_EXTRA_CODES = {"jadehr"}


def require_hr_role(user: dict = Depends(get_current_user)) -> dict:
    """Strictly role == 'hr' (plus the jadehr exception above) — unlike every
    other gate in this file, Accounts does NOT generally pass. For features
    meant to stay HR-team-internal (e.g. HR Tasks) where Accounts having
    visibility isn't the point."""
    if user["role"] != "hr" and user.get("employee_code") not in HR_TASKS_EXTRA_CODES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="HR team access required")
    return user


def require_permission(*permission_keys: str):
    """Dependency factory: accounts always pass; hr must have at least one of the given keys."""

    def dep(user: dict = Depends(get_current_user)) -> dict:
        if user["role"] not in CONSOLE_ROLES:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin console access required")
        if not user_can(user, *permission_keys):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not permitted — ask Accounts for access")
        return user

    return dep
