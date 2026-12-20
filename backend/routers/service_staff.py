"""Third-party / service staff section: housekeeping, security and support staff supplied by agencies (Servco, AV Hind, Jam
Security ...). Grouped by agency, then location, then category. NOT employees: no payroll, leave, login or org chart, and the
biometric and roster syncs never turn their codes into employees (service_staff_rules.is_service_code + /codes)."""
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

import service_staff_rules as rules
from auth import require_permission
from database import supabase

router = APIRouter(prefix="/api/service-staff", tags=["service-staff"])
IST = timezone(timedelta(hours=5, minutes=30))
PRESENT_MIN_HOURS = 1.0     # first and last punch at least this far apart counts as a day present


class StaffIn(BaseModel):
    full_name: str
    agency_id: str
    category: str
    location: str = ""
    phone: str = ""
    designation: str = ""
    biometric_code: str | None = None
    date_of_joining: date | None = None
    notes: str = ""


class StaffUpdate(BaseModel):
    full_name: str | None = None
    agency_id: str | None = None
    category: str | None = None
    location: str | None = None
    phone: str | None = None
    designation: str | None = None
    biometric_code: str | None = None
    date_of_joining: date | None = None
    status: str | None = None
    exit_date: date | None = None
    notes: str | None = None


class BulkIn(BaseModel):
    agency_id: str
    category: str
    location: str = ""
    designation: str = ""
    people: str          # one person per line: "Name, phone"


class AgencyIn(BaseModel):
    name: str
    notes: str = ""


class AgencyUpdate(BaseModel):
    name: str | None = None
    notes: str | None = None
    is_active: bool | None = None


def _agency_or_404(agency_id: str) -> dict:
    rows = supabase.table("hr_service_agencies").select("*").eq("id", agency_id).execute().data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Agency not found")
    return rows[0]


def _all_codes() -> list[str]:
    return [r["code"] for r in (supabase.table("hr_service_staff").select("code").execute().data or [])]


def _biometric_taken(code: str, except_id: str | None = None) -> bool:
    rows = supabase.table("hr_service_staff").select("id").eq("biometric_code", code).execute().data or []
    if any(r["id"] != except_id for r in rows):
        return True
    emp = supabase.table("hr_employees").select("id").eq("employee_code", code).execute().data or []
    return bool(emp)


def _create_one(body: dict, user: dict, codes: list[str]) -> dict:
    code = rules.next_code(codes)
    codes.append(code)
    bio = (body.get("biometric_code") or "").strip() or code
    if _biometric_taken(bio):
        raise HTTPException(status_code=409, detail=f"Biometric code {bio} is already used by someone else")
    row = {
        "code": code, "full_name": " ".join(body["full_name"].split()), "phone": rules.clean_phone(body.get("phone")),
        "agency_id": body["agency_id"], "location": (body.get("location") or "").strip(), "category": body["category"],
        "designation": (body.get("designation") or "").strip(), "biometric_code": bio,
        "date_of_joining": body["date_of_joining"].isoformat() if body.get("date_of_joining") else None,
        "notes": (body.get("notes") or "").strip(), "created_by": user["id"],
    }
    return supabase.table("hr_service_staff").insert(row).execute().data[0]


def _month_presence(staff: list[dict], month_start: date, month_end: date) -> dict[str, dict]:
    """biometric code -> {"days": {iso: {"first","last","hours"}}, "last_punch": iso|None} for the month."""
    codes = sorted({s["biometric_code"] or s["code"] for s in staff})
    out = {c: {"days": {}, "last_punch": None} for c in codes}
    if not codes:
        return out
    lo = datetime.combine(month_start, datetime.min.time(), IST).isoformat()
    hi = datetime.combine(month_end + timedelta(days=1), datetime.min.time(), IST).isoformat()
    punches = (supabase.table("hr_biometric_punches").select("employee_code,punch_time").in_("employee_code", codes)
               .gte("punch_time", lo).lt("punch_time", hi).order("punch_time").limit(20000).execute().data) or []
    for p in punches:
        t = datetime.fromisoformat(str(p["punch_time"]).replace("Z", "+00:00")).astimezone(IST)
        d = out[p["employee_code"]]["days"].setdefault(t.date().isoformat(), {"first": t, "last": t})
        d["first"], d["last"] = min(d["first"], t), max(d["last"], t)
        out[p["employee_code"]]["last_punch"] = t.isoformat()
    for v in out.values():
        for iso, d in v["days"].items():
            d["hours"] = round((d["last"] - d["first"]).total_seconds() / 3600, 2)
            d["present"] = d["hours"] >= PRESENT_MIN_HOURS
            d["first"], d["last"] = d["first"].strftime("%H:%M"), d["last"].strftime("%H:%M")
    return out


@router.get("")
def overview(month: str | None = Query(None, description="YYYY-MM, default this month"),
             user: dict = Depends(require_permission("employees.view"))):
    today = datetime.now(IST).date()
    try:
        y, m = (int(x) for x in month.split("-")) if month else (today.year, today.month)
        start = date(y, m, 1)
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="month must look like 2026-12")
    end = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    agencies = supabase.table("hr_service_agencies").select("*").order("name").execute().data or []
    staff = supabase.table("hr_service_staff").select("*").order("code").execute().data or []
    presence = _month_presence(staff, start, end)
    for s in staff:
        p = presence.get(s["biometric_code"] or s["code"], {"days": {}, "last_punch": None})
        s["days_present"] = sum(1 for d in p["days"].values() if d["present"])
        s["last_punch"] = p["last_punch"]
        s["days"] = p["days"]
    cities = sorted({rules_city for rules_city in (s["location"] for s in staff) if rules_city})
    return {"month": f"{y:04d}-{m:02d}", "agencies": agencies, "staff": staff, "categories": rules.CATEGORY_LABELS,
            "known_locations": cities, "counts": {"active": sum(1 for s in staff if s["status"] == "active"), "total": len(staff)}}


@router.get("/locations")
def locations(user: dict = Depends(require_permission("employees.view"))):
    """Cities already used by employees and service staff, to pick from."""
    from routers.org_chart import city_of
    emp = supabase.table("hr_employees").select("location").eq("is_active", True).execute().data or []
    svc = supabase.table("hr_service_staff").select("location").execute().data or []
    return sorted({city_of(r["location"]) for r in emp + svc if r.get("location")})


@router.get("/codes")
def codes(user: dict = Depends(require_permission("employees.view"))):
    """Every biometric code that belongs to service staff. The roster/biometric syncs use this to never create them as employees."""
    rows = supabase.table("hr_service_staff").select("code,biometric_code").execute().data or []
    return sorted({c for r in rows for c in (r["code"], r.get("biometric_code")) if c})


@router.post("")
def add_person(body: StaffIn, user: dict = Depends(require_permission("employees.manage"))):
    problem = rules.person_problem(body.full_name, body.category, body.phone)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    _agency_or_404(body.agency_id)
    return _create_one(body.model_dump(), user, _all_codes())


@router.post("/bulk")
def add_many(body: BulkIn, user: dict = Depends(require_permission("employees.manage"))):
    """Several people for one agency/location/category at once. Checks every line first; nothing is added if any line is wrong."""
    _agency_or_404(body.agency_id)
    people = rules.parse_lines(body.people)
    if not people:
        raise HTTPException(status_code=400, detail="Paste at least one name")
    if len(people) > 100:
        raise HTTPException(status_code=400, detail="Add at most 100 people at a time")
    for i, p in enumerate(people, 1):
        problem = rules.person_problem(p["full_name"], body.category, p["phone"])
        if problem:
            raise HTTPException(status_code=400, detail=f"Line {i} ({p['full_name'] or 'blank'}): {problem}")
    codes_ = _all_codes()
    made = [_create_one({**p, "agency_id": body.agency_id, "category": body.category, "location": body.location,
                         "designation": body.designation}, user, codes_) for p in people]
    return {"added": len(made), "people": made}


@router.put("/{staff_id}")
def update_person(staff_id: str, body: StaffUpdate, user: dict = Depends(require_permission("employees.manage"))):
    rows = supabase.table("hr_service_staff").select("*").eq("id", staff_id).execute().data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Person not found")
    cur = rows[0]
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items()}
    if "status" in changes and changes["status"] not in ("active", "inactive"):
        raise HTTPException(status_code=400, detail="status must be active or inactive")
    problem = rules.person_problem(changes.get("full_name", cur["full_name"]), changes.get("category", cur["category"]), changes.get("phone", cur["phone"]))
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    if "agency_id" in changes:
        _agency_or_404(changes["agency_id"])
    if "biometric_code" in changes:
        changes["biometric_code"] = (changes["biometric_code"] or "").strip() or cur["code"]
        if _biometric_taken(changes["biometric_code"], except_id=staff_id):
            raise HTTPException(status_code=409, detail=f"Biometric code {changes['biometric_code']} is already used by someone else")
    if "phone" in changes:
        changes["phone"] = rules.clean_phone(changes["phone"])
    for k in ("date_of_joining", "exit_date"):
        if k in changes and changes[k] is not None:
            changes[k] = changes[k].isoformat()
    if changes.get("status") == "inactive" and not changes.get("exit_date") and not cur.get("exit_date"):
        changes["exit_date"] = datetime.now(IST).date().isoformat()
    if changes.get("status") == "active":
        changes["exit_date"] = None
    changes["updated_at"] = datetime.now(timezone.utc).isoformat()
    return supabase.table("hr_service_staff").update(changes).eq("id", staff_id).execute().data[0]


@router.post("/agencies")
def add_agency(body: AgencyIn, user: dict = Depends(require_permission("employees.manage"))):
    name = " ".join(body.name.split())
    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Enter the agency name")
    if supabase.table("hr_service_agencies").select("id").ilike("name", name).execute().data:
        raise HTTPException(status_code=409, detail="That agency already exists")
    return supabase.table("hr_service_agencies").insert({"name": name, "notes": body.notes.strip()}).execute().data[0]


@router.put("/agencies/{agency_id}")
def update_agency(agency_id: str, body: AgencyUpdate, user: dict = Depends(require_permission("employees.manage"))):
    _agency_or_404(agency_id)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes:
        changes["name"] = " ".join((changes["name"] or "").split())
        if len(changes["name"]) < 2:
            raise HTTPException(status_code=400, detail="Enter the agency name")
    return supabase.table("hr_service_agencies").update(changes).eq("id", agency_id).execute().data[0]
