"""New-joiner training schedules, and the read-only Leavers list.

Trainers (hr_trainers, e.g. Vikas Rane, L&D) get a pop-up on every login until each recent joiner has a
training schedule. They post schedules; a joiner sees their own; Accounts and anyone granted 'training.view'
(Nimit) see every joiner, every schedule and the reminders for joiners still without one.

Leavers (permission 'leavers.view', e.g. Jagdish): everyone who resigned (notice running), left, or absconded.
Read-only. Needs sql/103_training_and_leavers.sql.
"""
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import get_current_user, require_permission, user_can
from database import absconded_ids, supabase

router = APIRouter(tags=["training"])

NEW_JOINER_DAYS = 30
EMP_COLS = "id,employee_code,first_name,last_name,department,designation,location,date_of_joining,is_active"


class ScheduleIn(BaseModel):
    employee_id: str | None = None
    employee_ids: list[str] = []      # book one slot for several joiners at once
    start_date: date
    end_date: date | None = None
    start_time: str | None = None     # "HH:MM", the slot the trainer picked
    end_time: str | None = None
    topic: str
    venue: str = ""
    notes: str = ""


def _check_times(body: ScheduleIn):
    import re
    for t in (body.start_time, body.end_time):
        if t and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t):
            raise HTTPException(status_code=400, detail="Times must look like 10:00")
    if body.start_time and body.end_time and body.end_time <= body.start_time:
        raise HTTPException(status_code=400, detail="The slot must end after it starts")


def _not_ready(exc: Exception):
    raise HTTPException(status_code=503, detail="Training needs the latest database update (sql/103) before it can be used") from exc


def _name(e: dict) -> str:
    return f"{e.get('first_name', '')} {e.get('last_name', '')}".strip()


def _is_trainer(user: dict) -> bool:
    try:
        rows = supabase.table("hr_trainers").select("employee_id").eq("employee_id", user["id"]).execute().data
    except Exception:
        return False
    return bool(rows)


def _can_view_all(user: dict) -> bool:
    return user["role"] in ("accounts", "hr") and user_can(user, "training.view")


def _recent_joiners() -> list[dict]:
    since = (date.today() - timedelta(days=NEW_JOINER_DAYS)).isoformat()
    rows = (supabase.table("hr_employees").select(EMP_COLS).eq("is_active", True)
            .gte("date_of_joining", since).execute().data) or []
    gone = absconded_ids()
    return [r for r in rows if r["id"] not in gone]


def _schedules(employee_ids: list[str] | None = None) -> list[dict]:
    q = supabase.table("hr_training_schedules").select("*").order("start_date")
    if employee_ids is not None:
        if not employee_ids:
            return []
        q = q.in_("employee_id", employee_ids)
    try:
        return q.execute().data or []
    except Exception as e:
        _not_ready(e)


def _trainer_names(rows: list[dict]) -> dict:
    ids = list({r["trainer_id"] for r in rows if r.get("trainer_id")})
    if not ids:
        return {}
    emps = supabase.table("hr_employees").select("id,first_name,last_name").in_("id", ids).execute().data or []
    return {e["id"]: _name(e) for e in emps}


def _view(joiners: list[dict], schedules: list[dict]) -> list[dict]:
    by_emp: dict[str, list[dict]] = {}
    trainers = _trainer_names(schedules)
    for s in schedules:
        by_emp.setdefault(s["employee_id"], []).append({**s, "trainer_name": trainers.get(s.get("trainer_id"), "")})
    today = date.today()
    out = []
    for j in joiners:
        sched = by_emp.get(j["id"], [])
        joined = date.fromisoformat(j["date_of_joining"]) if j.get("date_of_joining") else today
        out.append({
            "employee_id": j["id"], "employee_code": j["employee_code"], "name": _name(j),
            "department": j.get("department"), "designation": j.get("designation"), "location": j.get("location"),
            "date_of_joining": j.get("date_of_joining"), "days_since_joining": (today - joined).days,
            "schedules": sched, "needs_schedule": not sched,
        })
    out.sort(key=lambda r: (not r["needs_schedule"], r["date_of_joining"] or ""))
    return out


@router.get("/api/training/me")
def my_training(user: dict = Depends(get_current_user)):
    """Everyone: their own schedule. Trainers: also the joiners still waiting for one (drives the pop-up)."""
    trainer = _is_trainer(user)
    mine = _schedules([user["id"]])
    trainers = _trainer_names(mine)
    today = date.today().isoformat()
    out = {"is_trainer": trainer, "can_view_all": _can_view_all(user),
           "my_schedule": [{**s, "trainer_name": trainers.get(s.get("trainer_id"), "")} for s in mine
                           if (s.get("end_date") or s["start_date"]) >= today],
           "pending": [], "joiners": []}
    if trainer:
        joiners = _recent_joiners()
        view = _view(joiners, _schedules([j["id"] for j in joiners]))
        out["joiners"] = view
        out["pending"] = [v for v in view if v["needs_schedule"]]
    return out


def _require_trainer_or_accounts(user: dict):
    if user["role"] != "accounts" and not _is_trainer(user):
        raise HTTPException(status_code=403, detail="Only the training team can set training schedules")


@router.post("/api/training/schedules")
def add_schedule(body: ScheduleIn, user: dict = Depends(get_current_user)):
    _require_trainer_or_accounts(user)
    if not body.topic.strip():
        raise HTTPException(status_code=400, detail="Add what the training covers")
    if body.end_date and body.end_date < body.start_date:
        raise HTTPException(status_code=400, detail="End date must be on or after the start date")
    _check_times(body)
    ids = list(dict.fromkeys(body.employee_ids + ([body.employee_id] if body.employee_id else [])))
    if not ids:
        raise HTTPException(status_code=400, detail="Pick at least one person")
    emps = supabase.table("hr_employees").select("id,is_active").in_("id", ids).execute().data or []
    if len(emps) != len(ids) or not all(e["is_active"] for e in emps):
        raise HTTPException(status_code=404, detail="Employee not found")
    rows = [{
        "employee_id": i, "trainer_id": user["id"],
        "start_date": body.start_date.isoformat(),
        "end_date": body.end_date.isoformat() if body.end_date else None,
        "start_time": body.start_time or None, "end_time": body.end_time or None,
        "topic": body.topic.strip(), "venue": body.venue.strip(), "notes": body.notes.strip(),
    } for i in ids]
    try:
        resp = supabase.table("hr_training_schedules").insert(rows).execute()
    except Exception as e:
        _not_ready(e)
    return {"created": len(resp.data), "schedules": resp.data}


@router.put("/api/training/schedules/{schedule_id}")
def update_schedule(schedule_id: str, body: ScheduleIn, user: dict = Depends(get_current_user)):
    _require_trainer_or_accounts(user)
    if body.end_date and body.end_date < body.start_date:
        raise HTTPException(status_code=400, detail="End date must be on or after the start date")
    _check_times(body)
    resp = supabase.table("hr_training_schedules").update({
        "start_date": body.start_date.isoformat(),
        "end_date": body.end_date.isoformat() if body.end_date else None,
        "start_time": body.start_time or None, "end_time": body.end_time or None,
        "topic": body.topic.strip(), "venue": body.venue.strip(), "notes": body.notes.strip(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", schedule_id).execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Schedule not found")
    return resp.data[0]


@router.delete("/api/training/schedules/{schedule_id}")
def delete_schedule(schedule_id: str, user: dict = Depends(get_current_user)):
    _require_trainer_or_accounts(user)
    supabase.table("hr_training_schedules").delete().eq("id", schedule_id).execute()
    return {"deleted": True}


@router.get("/api/training/overview")
def training_overview(user: dict = Depends(require_permission("training.view"))):
    """Every recent joiner with their schedule, the reminders (joiners with no schedule yet), and upcoming sessions."""
    joiners = _recent_joiners()
    view = _view(joiners, _schedules([j["id"] for j in joiners]))
    today = date.today().isoformat()
    upcoming = [{**s, "name": v["name"], "employee_code": v["employee_code"]}
                for v in view for s in v["schedules"] if (s.get("end_date") or s["start_date"]) >= today]
    upcoming.sort(key=lambda s: s["start_date"])
    return {"reminders": [v for v in view if v["needs_schedule"]], "joiners": view, "upcoming": upcoming,
            "window_days": NEW_JOINER_DAYS}


@router.get("/api/leavers")
def leavers(user: dict = Depends(require_permission("leavers.view"))):
    """Read-only: people on notice (resigned), exited, or absconded."""
    emps = {e["id"]: e for e in (supabase.table("hr_employees").select(EMP_COLS).execute().data or [])}
    profiles = {p["employee_id"]: p for p in (supabase.table("hr_employee_profile")
                .select("employee_id,employee_status,exit_date,scheduled_exit_date,reason_of_leaving").execute().data or [])}
    exits = supabase.table("hr_exit_records").select("employee_id,status,resignation_date,last_working_day").execute().data or []
    try:
        cases = supabase.table("hr_abscond_cases").select("employee_id,reason,marked_at,last_working_date,status").execute().data or []
    except Exception:
        cases = []
    exit_by = {x["employee_id"]: x for x in sorted(exits, key=lambda x: x.get("resignation_date") or "")}
    open_cases = {c["employee_id"]: c for c in cases if c["status"] == "open"}

    rows = []
    for eid, e in emps.items():
        p, x, c = profiles.get(eid, {}), exit_by.get(eid), open_cases.get(eid)
        status = p.get("employee_status")
        if c or status == "Absconded":
            cat, when = "Absconded", (c or {}).get("last_working_date") or p.get("exit_date")
        elif status == "Exited" or p.get("exit_date") or (x and x["status"] == "completed"):
            cat, when = "Left", p.get("exit_date") or (x or {}).get("last_working_day")
        elif status == "On Notice" or (x and x["status"] == "in_progress"):
            cat, when = "Resigned (serving notice)", (x or {}).get("last_working_day") or p.get("scheduled_exit_date")
        else:
            continue
        rows.append({
            "employee_id": eid, "employee_code": e["employee_code"], "name": _name(e),
            "department": e.get("department"), "designation": e.get("designation"), "location": e.get("location"),
            "date_of_joining": e.get("date_of_joining"), "category": cat,
            "resignation_date": (x or {}).get("resignation_date"), "last_working_day": when,
            "reason": (c or {}).get("reason") or p.get("reason_of_leaving") or "",
            "still_active": bool(e.get("is_active")),
        })
    rows.sort(key=lambda r: (r["last_working_day"] or "", r["name"]), reverse=True)
    return rows
