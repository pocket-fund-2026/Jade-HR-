"""What changed on my own requests: leave requests and attendance disputes decided since a given time.
The app shows these as 'Your request was decided' and remembers on the device what has been seen."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query

from auth import get_current_user
from database import supabase

router = APIRouter(prefix="/api/me", tags=["me"])

LEAVE_LABELS = {"paid": "Paid leave", "unpaid": "Unpaid leave", "comp_off": "Comp-off", "half_day": "Half day", "paternity": "Paternity leave",
                "maternity": "Maternity leave", "compassionate": "Compassionate leave", "other": "Leave"}


def _title_leave(r: dict) -> str:
    label = LEAVE_LABELS.get(r["leave_type"], "Leave")
    span = r["start_date"] if r["start_date"] == r["end_date"] else f"{r['start_date']} to {r['end_date']}"
    return f"{label}, {span}"


@router.get("/updates")
def my_updates(since: str | None = Query(default=None), user: dict = Depends(get_current_user)):
    try:
        cutoff = datetime.fromisoformat(since.replace("Z", "+00:00")) if since else None
    except ValueError:
        cutoff = None
    floor = datetime.now(timezone.utc) - timedelta(days=14)
    cutoff = max(cutoff, floor) if cutoff else floor
    items = []
    leaves = (supabase.table("hr_leave_requests").select("id,leave_type,start_date,end_date,status,admin_note,resolved_at")
              .eq("employee_id", user["id"]).neq("status", "pending").gte("resolved_at", cutoff.isoformat()).execute().data) or []
    for r in leaves:
        items.append({"kind": "leave", "id": r["id"], "status": r["status"], "title": _title_leave(r), "note": r.get("admin_note"), "at": r["resolved_at"]})
    disputes = (supabase.table("hr_attendance_disputes").select("id,date,issue_type,status,admin_note,resolved_at")
                .eq("employee_id", user["id"]).neq("status", "pending").gte("resolved_at", cutoff.isoformat()).execute().data) or []
    for r in disputes:
        items.append({"kind": "dispute", "id": r["id"], "status": r["status"], "title": f"Attendance dispute, {str(r['date'])[:10]}", "note": r.get("admin_note"), "at": r["resolved_at"]})
    items.sort(key=lambda i: i["at"] or "", reverse=True)
    return items[:30]
