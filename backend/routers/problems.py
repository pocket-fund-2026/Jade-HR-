"""Problems: Laki and Nimit report something wrong in the console with a screenshot and a plain description.

Stored as hr_tasks rows whose title starts with PROBLEM_PREFIX (no schema change, so nothing to mirror to the
Supabase fallback). The structured part (text, page, screenshots, resolution) is JSON in `description`.
hr_tasks.list/report hide these rows so they never show up as ordinary HR tasks.
"""

import base64
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import get_current_user, require_permission, user_can
from database import maybe_single_data, supabase
from routers.disputes import BUCKET, MAX_UPLOAD_BYTES, _signed_urls

router = APIRouter(prefix="/api/problems", tags=["problems"])

PROBLEM_PREFIX = "[PROBLEM] "
PERMISSION = "problems.report"
MAX_SCREENSHOTS = 4
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}


class ProblemUpload(BaseModel):
    filename: str
    content_base64: str
    content_type: str = "image/png"


class ProblemShot(BaseModel):
    path: str
    filename: str = ""


class ProblemCreate(BaseModel):
    what_happened: str = Field(min_length=10, max_length=4000)
    where: str = Field(default="", max_length=300)  # page / screen where it happened
    screenshots: list[ProblemShot] = []


class ProblemResolve(BaseModel):
    status: str  # open | done
    note: str = Field(default="", max_length=2000)


class ProblemFollowUp(BaseModel):
    note: str = Field(min_length=3, max_length=2000)


# What the Problems Agent (problem_agent/ on the VPS) reports back. Final states close the problem.
AGENT_STATES = {"working", "fixed", "answered", "needs_person", "failed", "awaiting_approval", "approved"}
AGENT_FINAL_DONE = {"fixed", "answered"}
AGENT_NAME = "Problems Agent"


class AgentUpdate(BaseModel):
    state: str
    reply: str = Field(default="", max_length=4000)      # plain-language message to the reporter
    detail: str = Field(default="", max_length=8000)     # technical notes for the developer (not shown to the reporter)
    commit: str = Field(default="", max_length=80)


def _is_reviewer(user: dict) -> bool:
    return user.get("role") == "accounts"


def _parse(row: dict) -> dict:
    try:
        data = json.loads(row.get("description") or "{}")
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _agent_public(d: dict) -> dict:
    a = d.get("agent") or {}
    return {"state": a.get("state") or "queued", "reply": a.get("reply", ""), "updated_at": a.get("updated_at"),
            "attempts": a.get("attempts", 0), "commit": a.get("commit", "")}


def _shape(row: dict, urls: dict[str, str | None]) -> dict:
    d = _parse(row)
    who = row.get("assigner") or {}
    return {
        "agent": _agent_public(d),
        "follow_ups": d.get("follow_ups", []),
        "id": row["id"],
        "what_happened": d.get("text", ""),
        "where": d.get("where", ""),
        "screenshots": [{"filename": s.get("filename") or "screenshot", "url": urls.get(s.get("path"))} for s in d.get("shots", [])],
        "status": row.get("status", "open"),
        "resolution_note": d.get("resolution", ""),
        "resolved_by": d.get("resolved_by", ""),
        "reported_by": f"{who.get('first_name', '')} {who.get('last_name') or ''}".strip(),
        "reported_by_code": who.get("employee_code"),
        "created_at": row.get("created_at"),
        "completed_at": row.get("completed_at"),
    }


@router.post("/upload")
def upload_screenshot(body: ProblemUpload, user: dict = Depends(require_permission(PERMISSION))):
    if body.content_type not in IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="Attach a screenshot image (PNG, JPG, WEBP or GIF)")
    try:
        file_bytes = base64.b64decode(body.content_base64.split(",", 1)[-1])
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid image data")
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="Image too large, please use one under 4MB")
    now = datetime.now(timezone.utc)
    safe = body.filename.replace("/", "_").replace("\\", "_") or "screenshot.png"
    path = f"problems/{user['id']}/{now.strftime('%Y%m%d_%H%M%S')}_{now.microsecond}_{safe}"
    try:
        supabase.storage.from_(BUCKET).upload(path, file_bytes, {"content-type": body.content_type})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Upload failed: {e}")
    return {"path": path, "filename": body.filename}


@router.post("")
def report_problem(body: ProblemCreate, user: dict = Depends(require_permission(PERMISSION))):
    if len(body.screenshots) > MAX_SCREENSHOTS:
        raise HTTPException(status_code=400, detail=f"At most {MAX_SCREENSHOTS} screenshots")
    for s in body.screenshots:  # only paths this endpoint's own upload could have produced
        if not s.path.startswith("problems/"):
            raise HTTPException(status_code=400, detail="Invalid screenshot")
    text = body.what_happened.strip()
    headline = " ".join(text.split())[:80]
    payload = {"text": text, "where": body.where.strip(), "shots": [s.model_dump() for s in body.screenshots]}
    row = {
        "title": PROBLEM_PREFIX + headline,
        "description": json.dumps(payload),
        "priority": "normal",
        "created_by": user["id"],
    }
    inserted = supabase.table("hr_tasks").insert(row).execute()
    return {"id": inserted.data[0]["id"], "ok": True}


@router.get("")
def list_problems(user: dict = Depends(require_permission(PERMISSION))):
    rows = (
        supabase.table("hr_tasks")
        .select("*, assigner:hr_employees!hr_tasks_created_by_fkey(first_name,last_name,employee_code)")
        .like("title", PROBLEM_PREFIX + "%")
        .order("created_at", desc=True)
        .limit(300)
        .execute()
        .data
    ) or []
    paths = [s.get("path") for r in rows for s in _parse(r).get("shots", [])]
    urls = _signed_urls(paths)
    return {"problems": [_shape(r, urls) for r in rows], "can_resolve": _is_reviewer(user)}


@router.put("/{problem_id}")
def resolve_problem(problem_id: str, body: ProblemResolve, user: dict = Depends(get_current_user)):
    if not _is_reviewer(user):
        raise HTTPException(status_code=403, detail="Only the developer/Accounts login can mark a problem fixed")
    if body.status not in ("open", "done"):
        raise HTTPException(status_code=400, detail="status must be 'open' or 'done'")
    row = maybe_single_data(
        supabase.table("hr_tasks").select("id,title,description").eq("id", problem_id).maybe_single().execute()
    )
    if not row or not (row.get("title") or "").startswith(PROBLEM_PREFIX):
        raise HTTPException(status_code=404, detail="Problem not found")
    d = _parse(row)
    d["resolution"] = body.note.strip() if body.status == "done" else ""
    d["resolved_by"] = f"{user.get('first_name', '')} {user.get('last_name') or ''}".strip() if body.status == "done" else ""
    supabase.table("hr_tasks").update({
        "status": body.status,
        "description": json.dumps(d),
        "completed_at": datetime.now(timezone.utc).isoformat() if body.status == "done" else None,
    }).eq("id", problem_id).execute()
    return {"ok": True}


def _load_problem(problem_id: str) -> tuple[dict, dict]:
    row = maybe_single_data(
        supabase.table("hr_tasks").select("id,title,description,status,created_by").eq("id", problem_id).maybe_single().execute()
    )
    if not row or not (row.get("title") or "").startswith(PROBLEM_PREFIX):
        raise HTTPException(status_code=404, detail="Problem not found")
    return row, _parse(row)


@router.post("/{problem_id}/follow-up")
def follow_up(problem_id: str, body: ProblemFollowUp, user: dict = Depends(require_permission(PERMISSION))):
    """Reporter says it is still not fixed (or adds detail): reopens it and hands it back to the agent."""
    row, d = _load_problem(problem_id)
    name = f"{user.get('first_name', '')} {user.get('last_name') or ''}".strip()
    d.setdefault("follow_ups", []).append({"by": name, "note": body.note.strip(), "at": _now()})
    d["agent"] = {**(d.get("agent") or {}), "state": "queued", "attempts": 0, "updated_at": _now()}
    d["resolution"], d["resolved_by"] = "", ""
    supabase.table("hr_tasks").update({"status": "open", "description": json.dumps(d), "completed_at": None}).eq("id", problem_id).execute()
    return {"ok": True}


@router.get("/agent-queue")
def agent_queue(user: dict = Depends(get_current_user)):
    """Open problems the agent has not finished, oldest first, with screenshot links. Accounts (service) login only."""
    if not _is_reviewer(user):
        raise HTTPException(status_code=403, detail="Agent queue is for the service login")
    rows = (
        supabase.table("hr_tasks")
        .select("*, assigner:hr_employees!hr_tasks_created_by_fkey(first_name,last_name,employee_code)")
        .like("title", PROBLEM_PREFIX + "%")
        .eq("status", "open")
        .order("created_at", desc=False)
        .limit(50)
        .execute()
        .data
    ) or []
    rows = [r for r in rows if (_parse(r).get("agent") or {}).get("state", "queued") in ("queued", "working", "failed", "approved")]
    urls = _signed_urls([s.get("path") for r in rows for s in _parse(r).get("shots", [])])
    out = []
    for r in rows:
        item = _shape(r, urls)
        item["agent_detail"] = (_parse(r).get("agent") or {}).get("detail", "")
        out.append(item)
    return {"problems": out}


class ApprovalDecision(BaseModel):
    note: str = Field(default="", max_length=1000)


def _awaiting(problem_id: str, user: dict) -> tuple[dict, dict]:
    if not _is_reviewer(user):
        raise HTTPException(status_code=403, detail="Only the developer/Accounts login can approve a fix")
    row, d = _load_problem(problem_id)
    if (d.get("agent") or {}).get("state") != "awaiting_approval":
        raise HTTPException(status_code=409, detail="There is no fix waiting for approval on this problem")
    return row, d


@router.post("/{problem_id}/approve")
def approve_fix(problem_id: str, user: dict = Depends(get_current_user)):
    """Release the verified fix the agent prepared. The runner picks it up within minutes, re-checks it against the
    newest main, deploys it and compares every salary before and after."""
    row, d = _awaiting(problem_id, user)
    name = f"{user.get('first_name', '')} {user.get('last_name') or ''}".strip()
    d["agent"] = {**d["agent"], "state": "approved", "approved_by": name, "approved_at": _now(), "updated_at": _now()}
    supabase.table("hr_tasks").update({"description": json.dumps(d)}).eq("id", problem_id).eq("status", "open").execute()
    return {"ok": True}


@router.post("/{problem_id}/decline")
def decline_fix(problem_id: str, body: ApprovalDecision, user: dict = Depends(get_current_user)):
    """Do not release the prepared fix. The problem stays open and needs a person."""
    row, d = _awaiting(problem_id, user)
    d["agent"] = {**d["agent"], "state": "needs_person", "reply": "The prepared fix was not approved." + (f" {body.note.strip()}" if body.note.strip() else ""),
                  "declined": True, "updated_at": _now()}
    supabase.table("hr_tasks").update({"description": json.dumps(d)}).eq("id", problem_id).eq("status", "open").execute()
    return {"ok": True}


@router.post("/{problem_id}/agent")
def agent_update(problem_id: str, body: AgentUpdate, user: dict = Depends(get_current_user)):
    if not _is_reviewer(user):
        raise HTTPException(status_code=403, detail="Agent updates are for the service login")
    if body.state not in AGENT_STATES:
        raise HTTPException(status_code=400, detail=f"state must be one of {sorted(AGENT_STATES)}")
    row, d = _load_problem(problem_id)
    prev = d.get("agent") or {}
    attempts = prev.get("attempts", 0) + (1 if body.state == "working" else 0)
    d["agent"] = {"state": body.state, "reply": body.reply.strip() or prev.get("reply", ""), "detail": body.detail.strip(),
                  "commit": body.commit or prev.get("commit", ""), "attempts": attempts, "updated_at": _now()}
    update = {"description": None}
    if body.state in AGENT_FINAL_DONE:
        d["resolution"], d["resolved_by"] = body.reply.strip(), AGENT_NAME
        update.update(status="done", completed_at=_now())
    update["description"] = json.dumps(d)
    supabase.table("hr_tasks").update(update).eq("id", problem_id).execute()
    return {"ok": True, "attempts": attempts}
