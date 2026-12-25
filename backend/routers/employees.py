import re
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from auth import CONSOLE_ROLES, get_current_user, hash_password, require_accounts, require_permission, user_can
from avatars import attach_avatar_urls
from database import maybe_single_data, supabase
from email_service import notify_new_joiner
from models import (
    EmployeeCreate, EmployeeUpdate, PasswordReset, ReportingManagerImportRequest, ReportingManagerSaveRequest,
    SalaryImportRequest,
    StatutoryFlagsImportRequest,
)
from routers.employee_profile import SENSITIVE_PROFILE_FIELDS
from routers.new_joiner_email import recipient_emails
from routers.onboarding import _next_employee_code
from routers.org_chart import CHAIRMAN_NAMES

router = APIRouter(prefix="/api/employees", tags=["employees"])

SALARY_FIELDS = ("basic", "hra", "conveyance", "other_allowance", "monthly_bonus", "retention", "incentive")


def _sanitize(employee: dict, can_view_salary: bool) -> dict:
    employee.pop("password_hash", None)
    # salary.edit deliberately does NOT imply salary.view here — HR can be
    # granted the ability to set salary figures (bulk import, new hires)
    # without being able to see anyone's existing pay; only salary.view
    # (accounts always, or a per-person override) shows the actual numbers.
    if not can_view_salary:
        for field in SALARY_FIELDS:
            employee.pop(field, None)
    return employee


LITE_FIELDS = "id,employee_code,first_name,last_name,is_active,department,designation,location,role,employee_category,is_intern,avatar_path,absconded_at"


@router.get("/email-suggestions")
def email_suggestions(user: dict = Depends(require_permission("employees.view"))):
    """Active employees' name, code and email, for the console's email-field auto-suggest (typing a letter lists matches)."""
    rows = (supabase.table("hr_employees").select("employee_code,first_name,last_name,email").eq("is_active", True).order("first_name").execute().data or [])
    return [{"name": f"{r.get('first_name', '')} {r.get('last_name') or ''}".strip(), "code": r.get("employee_code"), "email": r["email"].strip()}
            for r in rows if (r.get("email") or "").strip() and not str(r.get("last_name") or "").startswith("(auto-added")]


@router.get("")
def list_employees(lite: bool = False, include_inactive: bool = False, user: dict = Depends(require_permission("employees.view"))):
    # Most callers of this endpoint just need it for an id->name lookup
    # (a dropdown, a report filter) — lite=true skips salary/compliance/bank
    # columns and the salary.view permission check entirely.
    # Deactivated employees stay out of every list, dropdown, search and
    # dashboard until their access is switched back on. Only the Employees page's
    # "Deactivated"/"Master" views ask for them (include_inactive=true), because
    # that is where an inactive record is reactivated.
    if lite:
        def fetch(fields):
            q = supabase.table("hr_employees").select(fields)
            if not include_inactive:
                q = q.eq("is_active", True)
            return q.order("first_name").execute().data
        try:
            rows = fetch(LITE_FIELDS)
        except Exception as e:
            if "absconded_at" not in str(e):  # only a database without sql/101 falls back
                raise
            rows = fetch(LITE_FIELDS.replace(",absconded_at", ""))
        return attach_avatar_urls(rows)
    q = supabase.table("hr_employees").select("*")
    if not include_inactive:
        q = q.eq("is_active", True)
    resp = q.order("first_name").execute()
    # Compute once per request, not once per employee — user_can() re-queries
    # hr_permissions/hr_permission_overrides for any non-"accounts" role, so
    # calling it inside the loop turned a single request into 2x the
    # employee count in extra Supabase round-trips (~450 for 223 employees).
    can_view_salary = user_can(user, "salary.view")
    return attach_avatar_urls([_sanitize(e, can_view_salary) for e in resp.data])


@router.get("/recent-additions")
def recent_additions(days: int = 3, user: dict = Depends(require_permission("employees.view"))):
    """Employees added in the last `days` days (biometric first-punch stub,
    roster sync, onboarding approval or manual add) — feeds the console's
    "new employee added, please create his ID" pop-up. Narrow select + a
    created_at filter keeps this cheap enough for the 25 s sidebar poll."""
    from datetime import datetime, timedelta, timezone

    since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 14)))).isoformat()
    rows = (
        supabase.table("hr_employees")
        .select("id,employee_code,first_name,last_name,location,created_at")
        .eq("role", "employee")
        .eq("is_active", True)
        .gte("created_at", since)
        .order("created_at", desc=True)
        .execute()
        .data
    )
    # What SmartOffice holds for an auto-added code: only the number itself, as
    # seen on the device that read the punch — so whoever creates the ID knows
    # which code to look for and where it was punched.
    codes = [e["employee_code"] for e in rows]
    first_punch: dict[str, dict] = {}
    if codes:
        punches = (
            supabase.table("hr_biometric_punches")
            .select("employee_code,punch_time,device_location")
            .in_("employee_code", codes)
            .order("punch_time")
            .execute()
            .data
        )
        for p in punches:
            first_punch.setdefault(p["employee_code"], p)
    out = []
    for e in rows:
        placeholder = (e.get("last_name") or "").startswith("(auto-added")
        punch = first_punch.get(e["employee_code"], {})
        out.append({
            "id": e["id"], "employee_code": e["employee_code"], "location": e.get("location", ""),
            "created_at": e["created_at"], "name_pending": placeholder,
            "name": e["employee_code"] if placeholder else f"{e['first_name']} {e.get('last_name') or ''}".strip(),
            "smartoffice_stored_as": e["employee_code"] if placeholder else None,
            "first_punch_at": punch.get("punch_time"), "first_punch_device": punch.get("device_location"),
        })
    return out


@router.get("/birthdays")
def list_birthdays(user: dict = Depends(require_permission("employees.view"))):
    """Bulk join, not one profile fetch per employee — date_of_birth lives
    on hr_employee_profile, not hr_employees, so this can't just reuse
    list_employees' response. HQ (Madhu Estate, Mumbai) only, by design —
    every location (HQ, retail, warehouse) since 2026-12-01."""
    employees = (
        supabase.table("hr_employees")
        .select("id,employee_code,first_name,last_name,department,location,is_active")
        .eq("is_active", True)
        .execute()
        .data
    )
    profiles = supabase.table("hr_employee_profile").select("employee_id,date_of_birth").execute().data
    dob_by_employee = {p["employee_id"]: p["date_of_birth"] for p in profiles if p.get("date_of_birth")}
    return [
        {
            "employee_id": e["id"],
            "employee_code": e["employee_code"],
            "name": f"{e['first_name']} {e.get('last_name', '')}".strip(),
            "department": e.get("department", ""),
            "location": e.get("location", ""),
            "is_active": e["is_active"],
            "date_of_birth": dob_by_employee.get(e["id"]),
        }
        for e in employees
    ]


@router.get("/anniversaries")
def list_anniversaries(user: dict = Depends(require_permission("employees.view"))):
    """Mirrors /birthdays, but date_of_joining lives directly on hr_employees
    (no hr_employee_profile join needed). Every location, like birthdays."""
    employees = (
        supabase.table("hr_employees")
        .select("id,employee_code,first_name,last_name,department,location,is_active,date_of_joining")
        .eq("is_active", True)
        .execute()
        .data
    )
    return [
        {
            "employee_id": e["id"],
            "employee_code": e["employee_code"],
            "name": f"{e['first_name']} {e.get('last_name', '')}".strip(),
            "department": e.get("department", ""),
            "location": e.get("location", ""),
            "is_active": e["is_active"],
            "date_of_joining": e.get("date_of_joining"),
        }
        for e in employees
    ]


@router.get("/celebrations")
def todays_celebrations(user: dict = Depends(get_current_user)):
    """Today's birthdays and work anniversaries for the login popup shown to
    EVERY logged-in user (employee, hr, accounts) — so it only needs a valid
    login, not employees.view, and returns names + years of service only,
    never a date of birth or joining date. Covers every active employee at
    every location. 'Today' is IST, computed here so it doesn't depend on the
    viewer's device clock."""
    from datetime import timedelta
    from routers.celebrations import find_celebrants
    today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()
    found = find_celebrants(today)
    return {
        "birthdays": [{"name": p["name"]} for p in found["birthdays"]],
        "anniversaries": [{"name": p["name"], "years": p["years"]} for p in found["anniversaries"]],
    }


@router.post("/bulk-salary")
def bulk_import_salary(body: SalaryImportRequest, user: dict = Depends(require_permission("salary.edit"))):
    """Set Basic/HRA/Conveyance/Other/Incentive for many employees at once,
    matched by employee_code. Also writes each employee's Salary Structure
    (hr_salary_structure) for the effective date, so payslips, PF/ESIC/PT and
    the salary reports all pick the new figures up — not just hr_employees.

    Round trips are the cost here, so the
    profiles and existing structures are read once for the whole batch and new
    structures are inserted in one call."""
    from datetime import date as _date, datetime as _dt, timezone as _tz
    from models import SalaryStructureSave
    from routers.salary_structure import _apply_statutory, _compute_summary
    from statutory import location_to_state

    codes = [r.employee_code for r in body.rows]
    existing = (
        supabase.table("hr_employees").select("id,employee_code,date_of_joining,location,basic,hra,conveyance,other_allowance,incentive")
        .in_("employee_code", codes).execute().data
    )
    by_code = {e["employee_code"]: e for e in existing}
    ids = [e["id"] for e in existing]

    profiles, structs = {}, {}
    if ids:
        for p in (
            supabase.table("hr_employee_profile")
            .select("employee_id,pf_applicable,eps_applicable,pf_gross_limit,esic_applicable,pt_applicable,gender")
            .in_("employee_id", ids).execute().data
        ):
            profiles[p["employee_id"]] = p
        for st in supabase.table("hr_salary_structure").select("*").in_("employee_id", ids).execute().data:
            structs.setdefault(st["employee_id"], []).append(st)

    updated, not_found, to_insert, writes = [], [], [], []
    salary_log = []
    today = _date.today()
    for row in body.rows:
        emp = by_code.get(row.employee_code)
        if not emp:
            not_found.append(row.employee_code)
            continue
        # Plain UPDATE per row: a partial-row UPSERT trips NOT NULL checks on
        # the insert path of ON CONFLICT.
        writes.append(lambda emp=emp, row=row: supabase.table("hr_employees").update({
            "basic": row.basic, "hra": row.hra, "conveyance": row.conveyance,
            "other_allowance": row.other_allowance, "incentive": row.incentive,
        }).eq("id", emp["id"]).execute())
        updated.append(row.employee_code)
        salary_log.append((emp, row))

        eff = body.effective_date or today.replace(day=1)
        doj = emp.get("date_of_joining")
        if doj and eff < _date.fromisoformat(doj):
            eff = _date.fromisoformat(doj)
        mine = sorted(structs.get(emp["id"], []), key=lambda x: x["effective_date"])
        cur = next((x for x in mine if x["effective_date"] == eff.isoformat()), None)
        prev = [x for x in mine if x["effective_date"] <= eff.isoformat()]
        src = cur or (prev[-1] if prev else {})
        base = {**SalaryStructureSave(effective_date=eff).model_dump(), **{k: v for k, v in src.items() if v is not None}}
        for k in ("id", "created_at", "updated_at", "created_by"):
            base.pop(k, None)
        base.update({
            "employee_id": emp["id"], "effective_date": eff.isoformat(),
            "me_basic": row.basic, "me_hra": row.hra, "me_conv": row.conveyance,
            "me_other_allow": row.other_allowance, "me_incentive": row.incentive,
            "earn_basic": row.basic, "earn_hra": row.hra, "earn_conv": row.conveyance,
            "earn_other_allow": row.other_allowance, "earn_incentive": row.incentive,
        })
        base.update(_apply_statutory(base, profiles.get(emp["id"], {}), location_to_state(emp.get("location")), eff.month, eff))
        base.update(_compute_summary(base))
        if cur:
            base["updated_at"] = _dt.now(_tz.utc).isoformat()
            writes.append(lambda base=base, cid=cur["id"]: supabase.table("hr_salary_structure").update(base).eq("id", cid).execute())
        else:
            base["created_by"] = user["id"]
            to_insert.append(base)

    if to_insert:
        writes.append(lambda: supabase.table("hr_salary_structure").insert(to_insert).execute())
    # Independent writes, each a slow round trip: run them side by side.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as pool:
        for fut in [pool.submit(w) for w in writes]:
            fut.result()

    from workflow_log import record_step as _rs
    for emp, row in salary_log:
        changed = {f: [emp.get(f), getattr(row, f)] for f in ("basic", "hra", "conveyance", "other_allowance", "incentive")
                   if str(emp.get(f)) != str(getattr(row, f)) and float(emp.get(f) or 0) != float(getattr(row, f) or 0)}
        if changed:
            _rs("salary_edit", emp["id"], "bulk_salary_import", user, employee_id=emp["id"], basis={"changed": changed})

    return {"updated": len(updated), "not_found": not_found, "structures_written": len(updated)}


_HONORIFIC_TOKENS = {"maam", "ma'am", "madam", "mam", "sir", "ma'amsir"}
_NAME_SPLIT_RE = re.compile(r"[/,&]|\band\b", re.IGNORECASE)


def _clean_name_token(token: str) -> str:
    return re.sub(r"[^a-z' ]", "", token.strip().lower()).strip()


def _split_reporting_to(text: str) -> list[str]:
    """Splits a free-text reporting_to entry into individual name references
    — HR often wrote "Dharmesh/Akshay" or "Unnati/ Dharmesh" meaning EITHER
    could be the real manager, not a typo needing normalizing. Each part is
    resolved separately; an honorific-only part ("Ma'am", "Sir") contributes
    no candidate at all, matching how it carries no actual name."""
    parts = [p.strip() for p in _NAME_SPLIT_RE.split(text) if p.strip()]
    return [p for p in parts if _clean_name_token(p) not in _HONORIFIC_TOKENS]


def _strip_honorific_words(part: str) -> str:
    """A name and an honorific are often written as one token — "Monica
    Ma'am", "Nehal sir" — rather than split by a separator _split_reporting_to
    would catch. Drops just the honorific word(s), leaving the actual name to
    match against, without changing how many parts the entry counted as."""
    words = [w for w in re.split(r"\s+", part.strip()) if w]
    kept = [w for w in words if _clean_name_token(w) not in _HONORIFIC_TOKENS]
    return " ".join(kept) if kept else part


def _active_name_index(active: list[dict]) -> dict[str, list[dict]]:
    name_index: dict[str, list[dict]] = {}
    for e in active:
        full = f"{e['first_name']} {e.get('last_name') or ''}".strip()
        for key in {_clean_name_token(e["first_name"]), _clean_name_token(full)}:
            if key:
                name_index.setdefault(key, []).append(e)
    return name_index


def _resolve_reporting_to(reporting_to: str, name_index: dict[str, list[dict]]) -> tuple[str, list[dict]]:
    """(status, candidates) for a free-text reporting_to — see
    reporting_manager_suggestions for what matched/ambiguous/unresolved mean."""
    parts = _split_reporting_to(reporting_to)
    candidates_by_code: dict[str, dict] = {}
    for part in parts:
        for c in name_index.get(_clean_name_token(_strip_honorific_words(part)), []):
            candidates_by_code[c["employee_code"]] = c
    candidates = list(candidates_by_code.values())
    if not parts or not candidates:
        return "unresolved", candidates
    if len(parts) == 1 and len(candidates) == 1:
        return "matched", candidates
    return "ambiguous", candidates


@router.get("/reporting-manager-suggestions")
def reporting_manager_suggestions(user: dict = Depends(require_permission("employees.manage"))):
    """Best-guess resolution of hr_employee_profile.reporting_to (a free-text
    name HR typed by hand, e.g. "Sagar", "Dharmesh/Akshay", "Ma'am/ Sir") to
    an actual employee_code — feeds the reporting-manager import template's
    prefill so HR reviews/corrects ~150 rows instead of typing every one from
    scratch. Never writes anything; bulk_import_reporting_manager below is
    still the one place reporting_to_id actually gets set, so a wrong guess
    here can only produce a wrong prefill HR can edit before importing, never
    a silent wrong write.

    A name is only "matched" when it splits to exactly one name reference AND
    that reference matches exactly one active employee — several first names
    are shared by 2+ people company-wide (checked directly against
    hr_employees), so a same-first-name match is reported as "ambiguous" with
    every candidate listed rather than guessed at. A multi-person entry like
    "Dharmesh/Akshay" is always "ambiguous" even if both halves individually
    resolve cleanly — picking either one over the other isn't this
    endpoint's call to make."""
    employees = (
        supabase.table("hr_employees")
        .select("id,employee_code,first_name,last_name,department,is_active")
        .execute()
        .data
    ) or []
    by_id = {e["id"]: e for e in employees}
    active = [e for e in employees if e.get("is_active")]

    name_index = _active_name_index(active)

    profiles = (
        supabase.table("hr_employee_profile")
        .select("employee_id,reporting_to,reporting_to_id")
        .execute()
        .data
    ) or []

    rows = []
    for p in profiles:
        emp = by_id.get(p["employee_id"])
        if not emp or not emp.get("is_active"):
            continue
        reporting_to = (p.get("reporting_to") or "").strip()
        if p.get("reporting_to_id") or not reporting_to:
            continue  # already resolved, or genuinely nothing on file

        status, candidates = _resolve_reporting_to(reporting_to, name_index)
        suggested = candidates[0] if status == "matched" else None

        rows.append({
            "employee_code": emp["employee_code"],
            "name": f"{emp['first_name']} {emp.get('last_name') or ''}".strip(),
            "department": emp.get("department"),
            "reporting_to": reporting_to,
            "status": status,
            "suggested_manager_code": suggested["employee_code"] if suggested else None,
            "suggested_manager_name": (
                f"{suggested['first_name']} {suggested.get('last_name') or ''}".strip() if suggested else None
            ),
            "candidates": [
                f"{c['employee_code']} — {c['first_name']} {c.get('last_name') or ''} ({c.get('department') or '—'})".strip()
                for c in candidates
            ],
        })
    return rows


@router.post("/bulk-reporting-manager")
def bulk_import_reporting_manager(
    body: ReportingManagerImportRequest, user: dict = Depends(require_permission("employees.manage")),
):
    """Set each employee's reporting manager (hr_employee_profile.reporting_to_id
    + a cached reporting_to_email) at once, matched by employee_code on both
    sides. This is the field routers/payroll.py's late-digest reads to email
    each late employee's actual manager — until it's populated, that digest
    only ever reaches HR (see _reporting_manager_emails), which is why a bulk
    import exists here instead of requiring 223 one-by-one profile edits."""
    existing = supabase.table("hr_employees").select("id,employee_code,first_name,last_name,email").execute().data
    by_code = {e["employee_code"]: e for e in existing}

    updated, not_found, no_manager_email, rows_to_upsert = [], [], [], []
    for row in body.rows:
        emp = by_code.get(row.employee_code)
        mgr = by_code.get(row.manager_employee_code)
        if not emp:
            not_found.append(row.employee_code)
            continue
        if not mgr:
            not_found.append(row.manager_employee_code)
            continue
        if not mgr.get("email"):
            no_manager_email.append(row.manager_employee_code)
            continue
        rows_to_upsert.append({
            "employee_id": emp["id"],
            "reporting_to_id": mgr["id"],
            "reporting_to_email": mgr["email"],
            "reporting_to": f"{mgr['first_name']} {mgr.get('last_name', '')}".strip(),
        })
        updated.append(row.employee_code)

    if rows_to_upsert:
        supabase.table("hr_employee_profile").upsert(rows_to_upsert, on_conflict="employee_id").execute()

    return {"updated": len(updated), "not_found": not_found, "no_manager_email": no_manager_email}


def _person(e: dict) -> dict:
    return {
        "id": e["id"],
        "employee_code": e["employee_code"],
        "name": f"{e['first_name']} {e.get('last_name') or ''}".strip(),
        "designation": e.get("designation"),
        "department": e.get("department"),
        "location": e.get("location"),
    }


@router.get("/reporting-managers")
def list_reporting_managers(user: dict = Depends(require_permission("employees.manage"))):
    """Everything the Reporting Managers page needs in one call: every active
    employee with their current reporting manager (the real reporting_to_id
    link), the free-text name on file when there's no link yet, and — for
    those — the same best-guess resolution reporting_manager_suggestions
    gives the CSV template, so HR can accept or pick a candidate on screen.
    Never writes anything; save_reporting_managers below does."""
    employees = (
        supabase.table("hr_employees")
        .select("id,employee_code,first_name,last_name,designation,department,location,email,is_active,avatar_path")
        .execute()
        .data
    ) or []
    attach_avatar_urls(employees)
    by_id = {e["id"]: e for e in employees}
    active = [e for e in employees if e.get("is_active")]
    name_index = _active_name_index(active)
    profiles = {
        p["employee_id"]: p for p in (
            supabase.table("hr_employee_profile")
            .select("employee_id,reporting_to,reporting_to_id,reporting_to_email")
            .execute()
            .data
        ) or []
    }

    rows = []
    for e in active:
        p = profiles.get(e["id"], {})
        manager = by_id.get(p.get("reporting_to_id")) if p.get("reporting_to_id") else None
        note = (p.get("reporting_to") or "").strip()
        if manager:
            status, candidates = "assigned", []
        elif note and " ".join(note.lower().split()) in CHAIRMAN_NAMES:
            status, candidates = "top", []  # reports to the Chairman, who has no employee record
        elif note:
            status, candidates = _resolve_reporting_to(note, name_index)
            candidates = [c for c in candidates if c["id"] != e["id"]]
            if status == "matched" and not candidates:
                status = "unresolved"
            status = {"matched": "suggested", "ambiguous": "ambiguous"}.get(status, "missing")
        else:
            status, candidates = "missing", []
        rows.append({
            **_person(e),
            "avatar_url": e.get("avatar_url"),
            "manager_id": manager["id"] if manager else None,
            "manager_active": bool(manager and manager.get("is_active")),
            "reporting_to_text": note or None,
            "status": status,
            "candidate_ids": [c["id"] for c in candidates],
        })

    # Pickable managers: every active employee, plus any inactive person
    # still linked as someone's manager so their row can render the name.
    linked_ids = {r["manager_id"] for r in rows if r["manager_id"]}
    managers = [
        {**_person(e), "email": e.get("email"), "is_active": bool(e.get("is_active")), "avatar_url": e.get("avatar_url")}
        for e in employees if e.get("is_active") or e["id"] in linked_ids
    ]
    managers.sort(key=lambda m: m["name"].lower())
    return {"rows": rows, "managers": managers}


@router.post("/reporting-managers")
def save_reporting_managers(
    body: ReportingManagerSaveRequest, user: dict = Depends(require_permission("employees.manage")),
):
    """Set or clear the reporting manager for several employees at once (the
    Reporting Managers page's Save). Same three columns
    bulk_import_reporting_manager writes, but by id, allowing clears, and
    allowing a manager with no email on file — they're reported back in
    no_manager_email (the late digest can't reach them) rather than refused,
    since leave/WFH approval and My Team still work without an email. Rejects
    the whole batch if it would make anyone their own manager, directly or
    through a loop (A -> B -> A), since approval-chain walks follow it."""
    if not body.changes:
        return {"updated": 0, "no_manager_email": []}
    employees = supabase.table("hr_employees").select("id,first_name,last_name,email,is_active").execute().data or []
    by_id = {e["id"]: e for e in employees}
    name = lambda e: f"{e['first_name']} {e.get('last_name') or ''}".strip()

    changes = {c.employee_id: c.manager_id or None for c in body.changes}
    for emp_id, mgr_id in changes.items():
        if emp_id not in by_id:
            raise HTTPException(status_code=404, detail="Employee not found")
        if mgr_id and mgr_id not in by_id:
            raise HTTPException(status_code=404, detail="Manager not found")
        if mgr_id and not by_id[mgr_id].get("is_active"):
            raise HTTPException(status_code=400, detail=f"{name(by_id[mgr_id])} is no longer active — pick someone else")
        if mgr_id == emp_id:
            raise HTTPException(status_code=400, detail=f"{name(by_id[emp_id])} can't report to themselves")

    current = {
        p["employee_id"]: p.get("reporting_to_id")
        for p in supabase.table("hr_employee_profile").select("employee_id,reporting_to_id").execute().data or []
    }
    graph = {**current, **changes}
    for emp_id in changes:
        seen, cur = {emp_id}, graph.get(emp_id)
        while cur:
            if cur in seen:
                raise HTTPException(
                    status_code=400,
                    detail=f"That would create a reporting loop involving {name(by_id[emp_id])} — someone would end up managing their own manager",
                )
            seen.add(cur)
            cur = graph.get(cur)

    now = datetime.now(timezone.utc).isoformat()
    rows, no_email = [], []
    for emp_id, mgr_id in changes.items():
        mgr = by_id.get(mgr_id) if mgr_id else None
        if mgr and not mgr.get("email"):
            no_email.append(name(mgr))
        rows.append({
            "employee_id": emp_id,
            "reporting_to_id": mgr_id,
            "reporting_to_email": mgr.get("email") if mgr else None,
            "reporting_to": name(mgr) if mgr else None,
            "updated_at": now,
        })
    supabase.table("hr_employee_profile").upsert(rows, on_conflict="employee_id").execute()
    return {"updated": len(rows), "no_manager_email": sorted(set(no_email))}


@router.get("/statutory-flags")
def list_statutory_flags(user: dict = Depends(require_permission("salary.edit"))):
    """PF/EPS/ESIC/PT/LWF applicability per active employee — these live on
    hr_employee_profile and, unlike every other compliance field, were never
    populated at scale (only ever set one employee at a time via the profile
    edit screen), which leaves the PF/ESIC/LWF reports in routers/payroll.py
    reading `false` for almost the entire roster. Powers the bulk-edit
    template the same way bulk-reporting-manager's CSV does."""
    employees = (
        supabase.table("hr_employees")
        .select("id,employee_code,first_name,last_name,is_active")
        .eq("is_active", True)
        .order("first_name")
        .execute()
        .data
    )
    profiles = (
        supabase.table("hr_employee_profile")
        .select("employee_id,pf_applicable,eps_applicable,esic_applicable,pt_applicable,lwf_applicable")
        .execute()
        .data
    )
    flags_by_id = {p["employee_id"]: p for p in profiles}
    return [
        {
            "employee_code": e["employee_code"],
            "name": f"{e['first_name']} {e.get('last_name', '')}".strip(),
            "pf_applicable": bool(flags_by_id.get(e["id"], {}).get("pf_applicable")),
            "eps_applicable": bool(flags_by_id.get(e["id"], {}).get("eps_applicable")),
            "esic_applicable": bool(flags_by_id.get(e["id"], {}).get("esic_applicable")),
            "pt_applicable": bool(flags_by_id.get(e["id"], {}).get("pt_applicable")),
            "lwf_applicable": bool(flags_by_id.get(e["id"], {}).get("lwf_applicable")),
        }
        for e in employees
    ]


@router.post("/bulk-statutory-flags")
def bulk_import_statutory_flags(body: StatutoryFlagsImportRequest, user: dict = Depends(require_permission("salary.edit"))):
    """Set PF/EPS/ESIC/PT/LWF applicability for many employees at once,
    matched by employee_code — see list_statutory_flags above for why this
    exists (the PF/ESIC/LWF reports are near-empty without it)."""
    existing = supabase.table("hr_employees").select("id,employee_code").execute().data
    id_by_code = {e["employee_code"]: e["id"] for e in existing}

    updated, not_found, rows_to_upsert = [], [], []
    for row in body.rows:
        emp_id = id_by_code.get(row.employee_code)
        if not emp_id:
            not_found.append(row.employee_code)
            continue
        rows_to_upsert.append({
            "employee_id": emp_id,
            "pf_applicable": row.pf_applicable,
            "eps_applicable": row.eps_applicable,
            "esic_applicable": row.esic_applicable,
            "pt_applicable": row.pt_applicable,
            "lwf_applicable": row.lwf_applicable,
        })
        updated.append(row.employee_code)

    if rows_to_upsert:
        supabase.table("hr_employee_profile").upsert(rows_to_upsert, on_conflict="employee_id").execute()

    return {"updated": len(updated), "not_found": not_found}


@router.get("/export-full")
def export_full(user: dict = Depends(require_permission("employees.manage"))):
    """Every field for every employee (core hr_employees + hr_employee_profile,
    merged), for the Employees page's "Complete Details (Excel)" export —
    unlike GET "" above, this includes the profile columns (personal/official/
    dates/communication/statutory/other) that page never fetches, so a caller
    who only wants the roster table isn't paying for ~140 extra columns on
    every page load. Gated the same as the bulk-import endpoints above
    (employees.manage) since it's a bulk read of the same sensitive fields."""
    core_resp = supabase.table("hr_employees").select("*").order("first_name").execute()
    can_view_salary = user_can(user, "salary.view")
    profiles = {p["employee_id"]: p for p in supabase.table("hr_employee_profile").select("*").execute().data}

    rows = []
    for emp in core_resp.data:
        core = _sanitize(dict(emp), can_view_salary)
        profile = dict(profiles.get(core["id"], {}))
        profile.pop("employee_id", None)
        profile.pop("updated_at", None)
        if not can_view_salary:
            for field in SENSITIVE_PROFILE_FIELDS:
                profile.pop(field, None)
        # core wins on any name collision (there are none today, but core is
        # the source of truth for anything both tables happen to define).
        rows.append({**profile, **core})
    return rows


def _require_role_grant_allowed(user: dict, role: str | None) -> None:
    """Handing out admin-console access (hr/accounts roles) requires the
    dedicated 'roles.manage' permission — accounts always has it; hr only if
    granted (role-wide default or per-person override), so employees.manage
    alone can't be used to self-escalate or mint new Accounts/HR logins."""
    if role and role != "employee" and not user_can(user, "roles.manage"):
        raise HTTPException(status_code=403, detail="Not permitted to assign HR/Accounts console roles — ask Accounts for access")


# Changing these on an HR/Accounts login (reset its password, repoint its email so a magic link reaches someone else,
# deactivate it, rename its code) is an account takeover for anyone who holds only employees.manage / policy.manage.
CONSOLE_ACCOUNT_FIELDS = {"password", "email", "is_active", "role"}


def _protect_console_target(user: dict, employee_id: str, touched: set[str]) -> None:
    """Editing the credentials of a console (hr/accounts) login needs 'roles.manage' (Accounts always has it); your own login is exempt."""
    if not (touched & CONSOLE_ACCOUNT_FIELDS) or employee_id == user["id"] or user_can(user, "roles.manage"):
        return
    resp = supabase.table("hr_employees").select("role").eq("id", employee_id).maybe_single().execute()
    target = maybe_single_data(resp)
    if target and target.get("role") in CONSOLE_ROLES:
        raise HTTPException(status_code=403, detail="Changing the password, email or status of an HR/Accounts login needs the 'roles.manage' permission — ask Accounts")


@router.get("/{employee_id}")
def get_employee(employee_id: str, user: dict = Depends(get_current_user)):
    if user["id"] != employee_id:
        if user["role"] not in CONSOLE_ROLES or not user_can(user, "employees.view"):
            raise HTTPException(status_code=403, detail="Not authorized")
    resp = supabase.table("hr_employees").select("*").eq("id", employee_id).maybe_single().execute()
    data = maybe_single_data(resp)
    if not data:
        raise HTTPException(status_code=404, detail="Employee not found")
    return _sanitize(data, user_can(user, "salary.view"))


@router.post("")
def create_employee(body: EmployeeCreate, notify_joiner: bool = True, user: dict = Depends(require_permission("employees.manage"))):
    _require_role_grant_allowed(user, body.role)
    # Blank code/password = auto-assign the next free ID and a temporary
    # password (returned once in the response so HR can hand it over).
    if not body.employee_code.strip():
        # Auto-assign path (HR typing a new joiner by hand): refuse a second
        # active person with the same name. 2026-11-12: Tanishka Malhotra was
        # added twice (16263, 16264) while her real biometric code 14845
        # already existed. Roster sync always passes an explicit code, so it
        # is never blocked by this.
        full = f"{body.first_name} {body.last_name}".split()
        same = [
            e for e in supabase.table("hr_employees").select("employee_code,first_name,last_name")
            .ilike("first_name", body.first_name.strip().replace("%", "\\%").replace("_", "\\_")).eq("is_active", True).execute().data
            if f"{e['first_name']} {e.get('last_name') or ''}".split() == full
            or f"{e['first_name']} {e.get('last_name') or ''}".lower().split() == " ".join(full).lower().split()
        ]
        if same:
            raise HTTPException(
                status_code=409,
                detail=f"{body.first_name} {body.last_name}".strip()
                + f" already exists as employee {same[0]['employee_code']}. Open that record instead of adding a duplicate.",
            )
    body.employee_code = body.employee_code.strip() or _next_employee_code(intern=bool(body.is_intern))
    generated_password = None
    if not body.password:
        generated_password = body.password = secrets.token_urlsafe(9)
    existing = (
        supabase.table("hr_employees")
        .select("id")
        .eq("employee_code", body.employee_code)
        .execute()
    )
    if existing.data:
        raise HTTPException(status_code=409, detail="Employee code already exists")

    row = body.model_dump(exclude={"password"})
    row["date_of_joining"] = row["date_of_joining"].isoformat() if row["date_of_joining"] else None
    row["leave_approver_id"] = row["leave_approver_id"] or None
    row["password_hash"] = hash_password(body.password)
    if not user_can(user, "salary.edit"):
        for field in SALARY_FIELDS:
            row[field] = 0

    inserted = supabase.table("hr_employees").insert(row).execute()
    new_employee = inserted.data[0]
    if notify_joiner and new_employee.get("date_of_joining"):
        notify_new_joiner(new_employee, recipient_emails())
    return {**_sanitize(new_employee, user_can(user, "salary.view")), "generated_password": generated_password}


LEAVER_STATUSES = ("Exited", "Absconded", "Terminated", "Resigned")


@router.put("/{employee_id}")
def update_employee(employee_id: str, body: EmployeeUpdate, notify_joiner: bool = True, user: dict = Depends(require_permission("employees.manage", "policy.manage"))):
    _require_role_grant_allowed(user, body.role)
    _protect_console_target(user, employee_id, set(body.model_dump(exclude_unset=True)))
    updates = body.model_dump(exclude_unset=True, exclude={"password"})
    if "date_of_joining" in updates and updates["date_of_joining"] is not None:
        updates["date_of_joining"] = updates["date_of_joining"].isoformat()
    if "roster_last_seen_at" in updates and updates["roster_last_seen_at"] is not None:
        updates["roster_last_seen_at"] = updates["roster_last_seen_at"].isoformat()
    if "leave_approver_id" in updates:
        updates["leave_approver_id"] = updates["leave_approver_id"] or None
    if body.password:
        updates["password_hash"] = hash_password(body.password)
    # Salary figures only change through someone who can see them (the Salary tab is hidden without salary.view).
    # Without this, an HR user with salary.edit but no salary.view saving any other detail sent Basic/HRA/... as 0
    # (the form never received them) and wiped the employee's pay while the Salary Structure kept the real figures.
    if not (user_can(user, "salary.edit") and user_can(user, "salary.view")):
        for field in SALARY_FIELDS:
            updates.pop(field, None)

    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    # A save must never bring a leaver back. Ex-employees (Exited / Absconded / Terminated) kept reappearing as
    # "Working" when a stale form or an import flipped is_active on; re-activating is a deliberate act with its own endpoint.
    if updates.get("is_active") is True:
        prof = (supabase.table("hr_employee_profile").select("employee_status").eq("employee_id", employee_id).limit(1).execute().data or [])
        if prof and prof[0].get("employee_status") in LEAVER_STATUSES:
            raise HTTPException(status_code=409, detail=f"This employee is marked {prof[0]['employee_status']}. Use Reactivate if they have really rejoined.")

    # Fetch the prior date_of_joining before overwriting it, so the new-joiner
    # email only fires on an actual change (a joining date being SET or
    # moved), not on every unrelated save that happens to touch this row.
    prior_date_of_joining = None
    if "date_of_joining" in updates:
        prior = (
            supabase.table("hr_employees").select("date_of_joining").eq("id", employee_id).maybe_single().execute()
        )
        prior_data = maybe_single_data(prior)
        prior_date_of_joining = prior_data.get("date_of_joining") if prior_data else None

    salary_before = None
    if any(f in updates for f in SALARY_FIELDS):
        salary_before = (supabase.table("hr_employees").select(",".join(SALARY_FIELDS)).eq("id", employee_id).limit(1).execute().data or [None])[0]
    resp = supabase.table("hr_employees").update(updates).eq("id", employee_id).execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Employee not found")
    updated_employee = resp.data[0]
    if salary_before is not None:
        changed = {f: [salary_before.get(f), updated_employee.get(f)] for f in SALARY_FIELDS
                   if f in updates and str(salary_before.get(f)) != str(updated_employee.get(f))}
        if changed:
            from workflow_log import record_step as _rs
            _rs("salary_edit", employee_id, "pay_fields_edited", user, employee_id=employee_id, basis={"changed": changed})
    if (
        notify_joiner
        and "date_of_joining" in updates
        and updated_employee.get("date_of_joining")
        and updated_employee.get("date_of_joining") != prior_date_of_joining
    ):
        notify_new_joiner(updated_employee, recipient_emails())
    return _sanitize(updated_employee, user_can(user, "salary.view"))


@router.put("/{employee_id}/password")
def reset_password(employee_id: str, body: PasswordReset, user: dict = Depends(require_permission("employees.manage", "policy.manage"))):
    """Deliberately narrower than update_employee: lets a policy.manage-only
    login (e.g. Nimit, Rushikesh) reset anyone's password without also
    unlocking editing of their name/department/designation/active-status."""
    if len(body.password) < 4:
        raise HTTPException(status_code=400, detail="Password must be at least 4 characters")
    _protect_console_target(user, employee_id, {"password"})
    resp = (
        supabase.table("hr_employees")
        .update(
            {
                "password_hash": hash_password(body.password),
                "failed_login_count": 0,
                "locked_until": None,
                "password_changed_by_employee": False,
            }
        )
        .eq("id", employee_id)
        .execute()
    )
    if not resp.data:
        raise HTTPException(status_code=404, detail="Employee not found")
    return {"ok": True}


@router.delete("/{employee_id}")
def deactivate_employee(employee_id: str, user: dict = Depends(require_permission("employees.manage"))):
    """Soft delete — payroll/attendance history must stay intact."""
    resp = (
        supabase.table("hr_employees")
        .update({"is_active": False})
        .eq("id", employee_id)
        .execute()
    )
    if not resp.data:
        raise HTTPException(status_code=404, detail="Employee not found")
    return {"ok": True}


@router.put("/{employee_id}/reactivate")
def reactivate_employee(employee_id: str, user: dict = Depends(require_permission("employees.manage"))):
    """Undoes the soft delete above — master data (salary structure, profile,
    payroll/attendance history) was never touched by deactivation, so this is
    just flipping is_active back on."""
    resp = (
        supabase.table("hr_employees")
        .update({"is_active": True})
        .eq("id", employee_id)
        .execute()
    )
    if not resp.data:
        raise HTTPException(status_code=404, detail="Employee not found")
    return {"ok": True}


@router.delete("/{employee_id}/permanent")
def permanently_delete_employee(employee_id: str, user: dict = Depends(require_accounts)):
    """Irreversible — cascades every payroll/attendance/leave/salary-structure
    row via the FK ON DELETE CASCADE constraints, plus biometric punches
    (linked only by employee_code, not a FK, so cleaned up explicitly here).
    Accounts-only, unlike the soft-delete above. Reserved for
    employee_roster_sync.py's removed-from-biometrics cleanup — every other
    removal path in the app is deliberately the soft delete instead."""
    resp = supabase.table("hr_employees").select("employee_code").eq("id", employee_id).maybe_single().execute()
    data = maybe_single_data(resp)
    if not data:
        raise HTTPException(status_code=404, detail="Employee not found")
    supabase.table("hr_biometric_punches").delete().eq("employee_code", data["employee_code"]).execute()
    # An approved joining form keeps a plain (non-cascading) pointer to the employee it created, which blocks the delete.
    # Clear just the pointer; the submission itself stays on file.
    supabase.table("hr_onboarding_submissions").update({"created_employee_id": None}).eq("created_employee_id", employee_id).execute()
    supabase.table("hr_employees").delete().eq("id", employee_id).execute()
    return {"ok": True}
