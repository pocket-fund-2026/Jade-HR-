from datetime import datetime, time

from fastapi import APIRouter, Depends

from auth import hash_password, require_accounts, require_console, require_permission
from config import EXCLUDED_SERIAL_LABELS, IST, NO_AUTO_PROVISION_SERIALS, SERIAL_TO_LOCATION, serial_allowed
from database import supabase
from initial_passwords import initial_employee_password
from models import BiometricPunch
from paging import fetch_all_paged
import service_staff_rules

router = APIRouter(prefix="/api/biometric", tags=["biometric"])


def _auto_provision_employees(rows: list[dict]) -> int:
    """A punch from an employee_code jade-hr has never seen shouldn't just be
    silently dropped from payroll — create a bare-minimum, active record so
    the attendance counts from day one. employee_roster_sync.py's nightly
    run fills in the real name/DOJ the next time it sees this code in
    SmartOffice's employee master (it PUTs onto any existing employee_code,
    auto-provisioned or not)."""
    location_by_code = {}
    for row in rows:
        # Real codes are 5 digits (14xxx/21xxx/22xxx) or a console login name. 1-4 digit codes (1005, 1234, 2001...) are
        # device test enrolments: never turn them into employees (removed 2026-12-16, they kept coming back).
        if str(row["employee_code"]).isdigit() and len(str(row["employee_code"])) <= 4:
            continue
        if service_staff_rules.is_service_code(row["employee_code"]):
            continue   # third-party staff (SV series) are never employees
        location_by_code.setdefault(row["employee_code"], row["device_location"])
    if not location_by_code:
        return 0

    existing = (
        supabase.table("hr_employees")
        .select("employee_code")
        .in_("employee_code", list(location_by_code.keys()))
        .execute()
        .data
    )
    missing = set(location_by_code) - {e["employee_code"] for e in existing}
    if missing:   # a code registered to a service person under another biometric code is theirs, not a new employee
        try:
            svc = supabase.table("hr_service_staff").select("biometric_code").in_("biometric_code", sorted(missing)).execute().data or []
            missing -= {r["biometric_code"] for r in svc}
        except Exception:
            pass      # table not there yet: behave as before
    if not missing:
        return 0

    new_rows = [
        {
            "employee_code": code,
            "first_name": code,
            "last_name": "(auto-added from biometric)",
            "location": location_by_code[code],
            "role": "employee",
            # Use the same initial password HR distributes and roster sync
            # assigns. Existing employees are excluded above, so personal
            # passwords are never replaced by an attendance ingest.
            "password_hash": hash_password(initial_employee_password(code)),
            "password_changed_by_employee": False,
            "is_active": True,
        }
        for code in missing
    ]
    # ignore_duplicates guards a race with a concurrent ingest call for the same code.
    supabase.table("hr_employees").upsert(new_rows, on_conflict="employee_code", ignore_duplicates=True).execute()
    return len(new_rows)


@router.post("/ingest")
def ingest(records: list[BiometricPunch], admin: dict = Depends(require_accounts)):
    rows = []
    dates = []

    for r in records:
        employee_code = r.EmployeeCode.strip()
        log_date = r.LogDate.strip()
        if not employee_code or not log_date:
            continue
        serial = r.SerialNumber.strip()
        if not serial_allowed(serial, employee_code):
            continue
        try:
            # SmartOffice's LogDate is IST wall-clock time with no offset —
            # tag it explicitly so it converts to the correct UTC instant.
            punch_dt = datetime.strptime(log_date, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        except ValueError:
            continue
        dates.append(punch_dt.date())
        rows.append({
            "employee_code": employee_code,
            "punch_time": punch_dt.isoformat(),
            "serial_number": serial,
            "punch_direction": r.PunchDirection.strip(),
            "device_location": SERIAL_TO_LOCATION.get(serial) or EXCLUDED_SERIAL_LABELS.get(serial, "Unknown"),
        })

    guarded_codes = {r["employee_code"] for r in rows if r["serial_number"] in NO_AUTO_PROVISION_SERIALS}
    if guarded_codes:
        known = {
            e["employee_code"]
            for e in supabase.table("hr_employees").select("employee_code").in_("employee_code", sorted(guarded_codes)).execute().data
        }
        rows = [r for r in rows if r["serial_number"] not in NO_AUTO_PROVISION_SERIALS or r["employee_code"] in known]

    auto_provisioned = _auto_provision_employees(rows)

    inserted = 0
    if rows:
        # ON CONFLICT (employee_code, punch_time) DO NOTHING — only newly
        # inserted rows come back, so len(data) is the true insert count.
        resp = (
            supabase.table("hr_biometric_punches")
            .upsert(rows, on_conflict="employee_code,punch_time", ignore_duplicates=True)
            .execute()
        )
        inserted = len(resp.data)
    skipped = len(records) - inserted

    supabase.table("hr_sync_log").insert({
        "from_date": min(dates).isoformat() if dates else None,
        "to_date": max(dates).isoformat() if dates else None,
        "fetched": len(records),
        "inserted": inserted,
        "skipped": skipped,
        "status": "ok",
    }).execute()

    return {"total": len(records), "inserted": inserted, "skipped": skipped, "auto_provisioned": auto_provisioned}


@router.get("/sync-log")
def sync_log(admin: dict = Depends(require_permission("biometric.view"))):
    resp = (
        supabase.table("hr_sync_log")
        .select("*")
        .order("run_at", desc=True)
        .limit(20)
        .execute()
    )
    return resp.data


@router.get("/present-today")
def present_today(admin: dict = Depends(require_permission("attendance.view"))):
    """Share of active employees with at least one biometric punch today
    (IST), overall and per department."""
    today = datetime.now(IST).date()
    start = datetime.combine(today, time.min, tzinfo=IST).isoformat()
    end = datetime.combine(today, time.max, tzinfo=IST).isoformat()
    employees = fetch_all_paged(
        "hr_employees", "employee_code,first_name,last_name,department,is_active", ("employee_code",),
        apply=lambda q: q.eq("is_active", True),
    )
    punches = fetch_all_paged(
        "hr_biometric_punches", "employee_code,punch_time", ("employee_code", "punch_time"),
        apply=lambda q: q.gte("punch_time", start).lte("punch_time", end),
    )
    punched = {p["employee_code"] for p in punches}

    # Department spelling differs only by case in the data ("Production" vs
    # "PRODUCTION"), so group case-insensitively and show the non-all-caps
    # spelling when there is one.
    names: dict[str, str] = {}
    by_dept: dict[str, dict] = {}
    for e in employees:
        raw = (e.get("department") or "").strip() or "Unassigned"
        key = raw.casefold()
        if key not in names or (names[key].isupper() and not raw.isupper()):
            names[key] = raw
        d = by_dept.setdefault(key, {"total": 0, "present": 0, "employees": []})
        d["total"] += 1
        here = e["employee_code"] in punched
        if here:
            d["present"] += 1
        d["employees"].append({
            "employee_code": e["employee_code"], "present": here,
            "name": f"{e.get('first_name') or ''} {e.get('last_name') or ''}".strip() or e["employee_code"],
        })

    for d in by_dept.values():
        d["employees"].sort(key=lambda x: (x["present"], x["name"].casefold()))

    def pct(present: int, total: int) -> float:
        return round(100 * present / total, 1) if total else 0.0

    total = sum(d["total"] for d in by_dept.values())
    present = sum(d["present"] for d in by_dept.values())
    return {
        "date": today.isoformat(),
        "total": total, "present": present, "percent": pct(present, total),
        "departments": sorted(
            ({"department": names[k], **v, "percent": pct(v["present"], v["total"])} for k, v in by_dept.items()),
            key=lambda x: x["department"],
        ),
    }
