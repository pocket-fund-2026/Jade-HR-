import base64
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from activity import record_login
from jose import JWTError, jwt

import email_service
from auth import COOKIE_NAME, is_bills_only, burn_password_check, _password_fingerprint, create_access_token, get_current_user, hash_password, verify_password
from config import COOKIE_SECURE, JWT_ALGORITHM, JWT_EXPIRE_MINUTES, JWT_SECRET
from database import maybe_single_data, supabase
from paging import ContextThreadPoolExecutor
from models import AvatarUpload, BootstrapAdminRequest, ForgotPasswordRequest, LoginRequest, MagicLinkRequest, MagicLinkVerify, PasswordChange, ResetPasswordRequest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
RESET_LINK_MINUTES = 30
RESET_URL = "https://jade-hr.vercel.app/reset-password"
FORGOT_REPLY = {
    "ok": True,
    "message": "If that employee code has an email address on file, a reset link has been sent to it. "
               "No email on file? Ask HR to reset your password.",
}


MAGIC_LINK_MINUTES = 15
MAGIC_URL = "https://jade-hr.vercel.app/login"
MAGIC_RESEND_SECONDS = 20
MAGIC_REPLY = {
    "ok": True,
    "message": "If we have an email address on file for you, a sign-in link has been sent to it. "
               "It works once and expires in 15 minutes.",
}
# employee id -> monotonic time of last send; stops the form being used to spam someone's inbox.
_magic_last_sent: dict[str, float] = {}


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=JWT_EXPIRE_MINUTES * 60,
        path="/",
    )


@router.post("/login")
def login(body: LoginRequest, response: Response, request: Request):
    resp = (
        supabase.table("hr_employees")
        .select("*")
        .eq("employee_code", body.employee_code)
        .maybe_single()
        .execute()
    )
    employee = maybe_single_data(resp)
    if not employee or not employee["is_active"] or employee.get("absconded_at"):
        burn_password_check()
        raise HTTPException(status_code=401, detail="Invalid employee code or password")

    locked_until = employee.get("locked_until")
    if locked_until:
        locked_until_dt = datetime.fromisoformat(locked_until)
        remaining = (locked_until_dt - datetime.now(timezone.utc)).total_seconds()
        if remaining > 0:
            raise HTTPException(
                status_code=423,
                detail=f"Too many failed attempts. Try again in {max(1, int(remaining // 60) + 1)} minute(s).",
            )

    if not verify_password(body.password, employee["password_hash"]):
        # Compare-and-swap on the counter: parallel guesses used to all read the same count and so were counted once.
        seen = employee.get("failed_login_count", 0) or 0
        for _ in range(6):
            new_count = seen + 1
            updates = {"failed_login_count": new_count}
            if new_count >= MAX_FAILED_ATTEMPTS:
                updates["failed_login_count"] = 0
                updates["locked_until"] = (datetime.now(timezone.utc) + timedelta(minutes=LOCKOUT_MINUTES)).isoformat()
            won = supabase.table("hr_employees").update(updates).eq("id", employee["id"]).eq("failed_login_count", seen).execute()
            if getattr(won, "data", None):
                break
            fresh = maybe_single_data(supabase.table("hr_employees").select("failed_login_count").eq("id", employee["id"]).maybe_single().execute()) or {}
            seen = fresh.get("failed_login_count", seen) or 0
        left = MAX_FAILED_ATTEMPTS - new_count
        if new_count >= MAX_FAILED_ATTEMPTS:
            raise HTTPException(
                status_code=423,
                detail=f"Too many failed attempts. Try again in {LOCKOUT_MINUTES} minutes, or ask HR to reset your password.",
            )
        if left <= 2:
            raise HTTPException(
                status_code=401,
                detail=f"Invalid employee code or password. {left} attempt(s) left before a {LOCKOUT_MINUTES}-minute lock.",
            )
        raise HTTPException(status_code=401, detail="Invalid employee code or password")

    if employee.get("failed_login_count", 0) > 0 or employee.get("locked_until"):
        # Best-effort: the password was correct, so a database hiccup while clearing the
        # counter must never turn into a login error for the user.
        try:
            supabase.table("hr_employees").update(
                {"failed_login_count": 0, "locked_until": None}
            ).eq("id", employee["id"]).execute()
        except Exception:
            logger.exception("Could not reset failed-login counter for %s", employee.get("id"))

    record_login(employee, request.headers.get("user-agent", ""))
    token = create_access_token(employee)
    _set_session_cookie(response, token)
    return {
        "access_token": token,
        "token_type": "bearer",
        "role": employee["role"],
        "name": f"{employee['first_name']} {employee.get('last_name', '')}".strip(),
    }


def _email_for(employee: dict) -> str:
    recipient = (employee.get("email") or "").strip()
    if recipient:
        return recipient
    prof = maybe_single_data(
        supabase.table("hr_employee_profile").select("personal_email_id").eq("employee_id", employee["id"]).maybe_single().execute()
    ) or {}
    return (prof.get("personal_email_id") or "").strip()


def _find_for_magic_link(identifier: str) -> dict | None:
    """Employee code first; otherwise an email that matches exactly one active
    person (a shared address could otherwise sign someone into the wrong account)."""
    emp = maybe_single_data(supabase.table("hr_employees").select("*").eq("employee_code", identifier).maybe_single().execute())
    if emp:
        return emp
    if "@" not in identifier:
        return None
    escaped = identifier.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    found = {r["id"]: r for r in supabase.table("hr_employees").select("*").ilike("email", escaped).eq("is_active", True).limit(3).execute().data}
    prof_rows = supabase.table("hr_employee_profile").select("employee_id").ilike("personal_email_id", escaped).limit(3).execute().data
    for pr in prof_rows:
        if pr["employee_id"] not in found:
            emp = maybe_single_data(supabase.table("hr_employees").select("*").eq("id", pr["employee_id"]).eq("is_active", True).maybe_single().execute())
            if emp:
                found[emp["id"]] = emp
    return next(iter(found.values())) if len(found) == 1 else None


@router.post("/magic-link")
def request_magic_link(body: MagicLinkRequest):
    """Emails a one-click sign-in link. Same reply whether or not the person
    exists so it can't be used to discover codes/emails. Single use is enforced
    by embedding login_count in the token: verifying bumps it atomically."""
    if not body.identifier:
        return MAGIC_REPLY
    # The Google token round trip is independent of the lookups below: start it now so they overlap.
    warm = threading.Thread(target=email_service.prewarm_gmail_token, daemon=True)
    warm.start()
    employee = _find_for_magic_link(body.identifier)
    if not employee or not employee.get("is_active"):
        return MAGIC_REPLY
    now = time.monotonic()
    if now - _magic_last_sent.get(employee["id"], -1e9) < MAGIC_RESEND_SECONDS:
        return MAGIC_REPLY
    name = f"{employee['first_name']} {employee.get('last_name') or ''}".strip()
    recipient = _email_for(employee)
    if not recipient:
        email_service.send_email(
            email_service.HR_NOTIFY_EMAIL,
            f"Sign-in link requested but no email on file: {name} ({employee['employee_code']})",
            f"{name} ({employee['employee_code']}) asked for an emailed sign-in link but has no email address on file. "
            "Please add their email to their employee record.",
            kind="magic_link_no_email",
        )
        _magic_last_sent[employee["id"]] = now
        return MAGIC_REPLY
    _magic_last_sent[employee["id"]] = now
    token = jwt.encode(
        {
            "purpose": "magic", "id": employee["id"], "lc": employee.get("login_count") or 0,
            "pv": _password_fingerprint(employee["password_hash"]),
            "exp": datetime.now(timezone.utc) + timedelta(minutes=MAGIC_LINK_MINUTES),
        },
        JWT_SECRET, algorithm=JWT_ALGORITHM,
    )
    warm.join(timeout=5)
    sent = email_service.send_email(
        recipient,
        "Your JADE HR sign-in link",
        f"Hi {name},\n\nClick to sign in to JADE HR (valid for {MAGIC_LINK_MINUTES} minutes, one use):\n"
        f"{MAGIC_URL}?magic={token}\n\nIf you didn't ask for this, ignore this email; nobody can sign in without it.\n",
        kind="magic_link",
    )
    if not sent:
        _magic_last_sent.pop(employee["id"], None)  # let them retry straight away
    return MAGIC_REPLY


@router.post("/magic-link/verify")
def verify_magic_link(body: MagicLinkVerify, response: Response, request: Request):
    bad = HTTPException(status_code=400, detail="This sign-in link is invalid, expired or already used. Request a new one.")
    try:
        payload = jwt.decode(body.token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except JWTError:
        raise bad
    if payload.get("purpose") != "magic":
        raise bad
    employee = maybe_single_data(supabase.table("hr_employees").select("*").eq("id", payload.get("id")).maybe_single().execute())
    if not employee or not employee.get("is_active") or _password_fingerprint(employee["password_hash"]) != payload.get("pv"):
        raise bad
    used = employee.get("login_count") or 0
    if used != payload.get("lc"):
        raise bad
    # Compare-and-swap on login_count: of two simultaneous clicks only one row updates.
    now = datetime.now(timezone.utc).isoformat()
    updated = (
        supabase.table("hr_employees")
        .update({"login_count": used + 1, "last_login_at": now, "last_seen_at": now, "failed_login_count": 0, "locked_until": None})
        .eq("id", employee["id"]).eq("login_count", used)
        .execute()
    )
    if not updated.data:
        raise bad
    try:
        from activity import DISABLED, _mark_day, device_label
        if not DISABLED:
            ua = request.headers.get("user-agent", "")
            # Two independent best-effort writes: run them side by side instead of one after the other.
            def _log_event():
                supabase.table("hr_login_events").insert(
                    {"employee_id": employee["id"], "device": device_label(ua), "user_agent": ua[:400]}
                ).execute()
            def _day():
                _mark_day(employee["id"], datetime.now(timezone.utc))
            with ContextThreadPoolExecutor(max_workers=2) as pool:
                for f in [pool.submit(_log_event), pool.submit(_day)]:
                    try:
                        f.result(timeout=10)
                    except Exception:
                        pass
    except Exception:
        pass
    token = create_access_token(employee, via_magic_link=True)
    _set_session_cookie(response, token)
    return {
        "access_token": token, "token_type": "bearer", "role": employee["role"],
        "name": f"{employee['first_name']} {employee.get('last_name', '')}".strip(),
    }


@router.post("/forgot-password")
def forgot_password(body: ForgotPasswordRequest):
    """Self-service recovery. Always returns the same reply so it cannot be used
    to discover which employee codes exist. The link is a short-lived signed
    token tied to the current password hash, so it works once."""
    resp = supabase.table("hr_employees").select("*").eq("employee_code", body.employee_code).maybe_single().execute()
    employee = maybe_single_data(resp)
    if not employee or not employee.get("is_active"):
        return FORGOT_REPLY
    recipient = (employee.get("email") or "").strip()
    if not recipient:
        prof = maybe_single_data(
            supabase.table("hr_employee_profile").select("personal_email_id").eq("employee_id", employee["id"]).maybe_single().execute()
        ) or {}
        recipient = (prof.get("personal_email_id") or "").strip()
    name = f"{employee['first_name']} {employee.get('last_name') or ''}".strip()
    if not recipient:
        email_service.send_email(
            email_service.HR_NOTIFY_EMAIL,
            f"Password reset needed for {name} ({employee['employee_code']})",
            f"{name} ({employee['employee_code']}) tried to reset their password but has no email address on file. "
            "Please reset it from their employee record and tell them.",
            kind="password_reset_no_email",
        )
        return FORGOT_REPLY
    token = jwt.encode(
        {
            "purpose": "pwreset", "id": employee["id"], "pv": _password_fingerprint(employee["password_hash"]),
            "exp": datetime.now(timezone.utc) + timedelta(minutes=RESET_LINK_MINUTES),
        },
        JWT_SECRET, algorithm=JWT_ALGORITHM,
    )
    email_service.send_email(
        recipient,
        "Reset your JADE HR password",
        f"Hi {name},\n\nUse this link to choose a new password (valid for {RESET_LINK_MINUTES} minutes, one use):\n"
        f"{RESET_URL}?token={token}\n\nIf you didn't ask for this, ignore this email; your password is unchanged.\n",
        kind="password_reset",
    )
    return FORGOT_REPLY


@router.post("/reset-password")
def reset_password(body: ResetPasswordRequest):
    bad = HTTPException(status_code=400, detail="This reset link is invalid or has expired. Request a new one.")
    try:
        payload = jwt.decode(body.token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except JWTError:
        raise bad
    if payload.get("purpose") != "pwreset":
        raise bad
    if len(body.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    employee = maybe_single_data(supabase.table("hr_employees").select("*").eq("id", payload.get("id")).maybe_single().execute())
    if not employee or not employee.get("is_active") or _password_fingerprint(employee["password_hash"]) != payload.get("pv"):
        raise bad  # already used (password changed since) or account gone
    supabase.table("hr_employees").update(
        {
            "password_hash": hash_password(body.password),
            "failed_login_count": 0,
            "locked_until": None,
            "password_changed_by_employee": True,
        }
    ).eq("id", employee["id"]).execute()
    return {"ok": True}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"ok": True}


@router.post("/change-password")
def change_password(body: PasswordChange, response: Response, user: dict = Depends(get_current_user)):
    """Self-service password change — available to EVERY authenticated user
    (employees and console users alike), for their own account only. Requires
    the current password; distinct from the admin-only reset at
    PUT /api/employees/{id}/password which sets another person's password."""
    # Someone who signed in via an emailed link has proven they own the inbox
    # (the same trust as a reset link), and may never have known their password.
    via_link = bool((user.get("_claims") or {}).get("ml"))
    if not via_link and not verify_password(body.current_password, user["password_hash"]):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    if len(body.new_password) < 6:
        raise HTTPException(status_code=400, detail="New password must be at least 6 characters")
    new_hash = hash_password(body.new_password)
    supabase.table("hr_employees").update(
        {
            "password_hash": new_hash,
            "failed_login_count": 0,
            "locked_until": None,
            "password_changed_by_employee": True,
        }
    ).eq("id", user["id"]).execute()
    # The old cookie's "pv" fingerprint no longer matches — issue a fresh one so
    # the user changing their own password isn't immediately logged out by it.
    user["password_hash"] = new_hash
    _set_session_cookie(response, create_access_token(user))
    return {"ok": True}


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    user.pop("password_hash", None)
    user["via_magic_link"] = bool((user.pop("_claims", None) or {}).get("ml"))
    # Two independent tables — fires on ~every page load across the whole
    # console, so it's worth collapsing to one round-trip's wait instead of two.
    # (A third, hr_employee_profile.head_of_department, used to be resolved
    # here too as is_head_of_department, but nothing ever consumed it — the
    # HOD-based reporting-manager lookup it was meant for was abandoned in
    # favor of reporting_to_id/reporting_to_email, see payroll.py's
    # _reporting_manager_emails — so it was a dead extra query on every call.)
    with ContextThreadPoolExecutor(max_workers=3) as pool:
        head_future = pool.submit(
            lambda: supabase.table("hr_employee_profile").select("head_of_department").eq("employee_id", user["id"]).limit(1).execute()
        )
        direct_future = pool.submit(
            lambda: supabase.table("hr_employees").select("id").eq("leave_approver_id", user["id"]).limit(1).execute()
        )
        reporting_future = pool.submit(
            lambda: supabase.table("hr_employee_profile").select("employee_id").eq("reporting_to_id", user["id"]).limit(1).execute()
        )
        direct_resp = direct_future.result()
        reporting_resp = reporting_future.result()
    user["is_leave_approver"] = bool(direct_resp.data or reporting_resp.data)
    head_rows = head_future.result().data
    user["is_dept_head"] = bool(head_rows and head_rows[0].get("head_of_department")) or user.get("role") in ("accounts", "hr") or user["is_leave_approver"]
    user["avatar_url"] = _avatar_url(user.get("avatar_path"))
    if is_bills_only(user):
        user["bills_only"] = True
        user["is_leave_approver"] = False
        user["is_dept_head"] = False
    return user


AVATAR_BUCKET = "profile-photos"
AVATAR_MAX_BYTES = 1_000_000  # the browser sends ~20 KB; this is only a ceiling
AVATAR_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def _avatar_url(path: str | None) -> str | None:
    if not path:
        return None
    try:
        res = supabase.storage.from_(AVATAR_BUCKET).create_signed_url(path, 3600)
        return res.get("signedURL") or res.get("signedUrl")
    except Exception:
        return None


@router.post("/me/avatar")
def upload_avatar(body: AvatarUpload, user: dict = Depends(get_current_user)):
    ext = AVATAR_TYPES.get(body.content_type)
    if not ext:
        raise HTTPException(status_code=400, detail="Use a JPG, PNG or WebP image")
    try:
        data = base64.b64decode(body.content_base64.split(",", 1)[-1])
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid image data")
    if len(data) > AVATAR_MAX_BYTES:
        raise HTTPException(status_code=400, detail="Image is too large")
    # A new filename each time so the browser never shows a cached old photo.
    path = f"{user['id']}/{int(datetime.now(timezone.utc).timestamp())}.{ext}"
    try:
        supabase.storage.from_(AVATAR_BUCKET).upload(path, data, {"content-type": body.content_type})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Upload failed: {e}")
    old = user.get("avatar_path")
    supabase.table("hr_employees").update({"avatar_path": path}).eq("id", user["id"]).execute()
    if old:
        try:
            supabase.storage.from_(AVATAR_BUCKET).remove([old])
        except Exception:
            pass
    return {"avatar_url": _avatar_url(path)}


@router.delete("/me/avatar")
def delete_avatar(user: dict = Depends(get_current_user)):
    old = user.get("avatar_path")
    supabase.table("hr_employees").update({"avatar_path": None}).eq("id", user["id"]).execute()
    if old:
        try:
            supabase.storage.from_(AVATAR_BUCKET).remove([old])
        except Exception:
            pass
    return {"ok": True}


@router.post("/bootstrap-admin")
def bootstrap_admin(body: BootstrapAdminRequest, response: Response):
    """Creates the first account, as 'accounts' (full access, controls what HR
    can see). Only works while hr_employees is empty."""
    existing = supabase.table("hr_employees").select("id").limit(1).execute()
    if existing.data:
        raise HTTPException(status_code=403, detail="Setup already completed — an account already exists")

    row = {
        "employee_code": body.employee_code,
        "first_name": body.first_name,
        "last_name": body.last_name,
        "role": "accounts",
        "password_hash": hash_password(body.password),
        "basic": 0,
        "hra": 0,
        "conveyance": 0,
    }
    inserted = supabase.table("hr_employees").insert(row).execute()
    employee = inserted.data[0]
    token = create_access_token(employee)
    _set_session_cookie(response, token)
    return {"access_token": token, "token_type": "bearer", "role": "accounts"}
