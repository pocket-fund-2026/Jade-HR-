"""HR daily action list: the one message that says what still needs a person.

Everything else in HR runs by itself (digests, reminders, comp-off, AIP start/flag, dispute first pass).
This collects what is left, each item with the reason and a recommendation, so HR confirms instead of
hunting. It NEVER applies anything: warning letters, AIP outcomes, leave/dispute decisions and salary
holds stay one click away in the console ("prepare + one-click", the owner's choice 2026-11-26).

POST /api/hr-actions/digest?dry_run=true computes and sends nothing. Sends nothing on a day with no items.

GET /api/hr-actions (the 'Needs you' page) also lists the other waiting queues the caller may open. The email does not.
"""
import logging
import os
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query

import email_service
from auth import require_accounts, require_console, require_permission, user_can
from config import IST
from database import absconded_ids, supabase
from routers.exit_procedure import RETIRED_DEPARTMENTS

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/hr-actions", tags=["hr-actions"])

LEAVE_ESCALATE_DAYS = 5      # pending leave older than this is escalated to HR by name of approver
DISPUTE_ESCALATE_DAYS = 3
AIP_FLAG_MARKER = "[AUTO-FLAG]"
CONSOLE = "https://jade-hr.vercel.app"


def _name(e: dict | None) -> str:
    e = e or {}
    return f"{e.get('first_name', '')} {e.get('last_name') or ''}".strip()


def _age_days(row: dict, today: date) -> int:
    created = (row.get("created_at") or "")[:10]
    return (today - date.fromisoformat(created)).days if created else 0


def aip_recommendation(record: dict, today: date) -> dict | None:
    """What HR should do with an AIP, or None if it is still running with nothing to decide.
    Rule (doc §15): one late arrival is tolerated for the whole plan; a second is a failure.
    The system has already flagged a failure at the second late arrival ([AUTO-FLAG] in notes)."""
    if AIP_FLAG_MARKER in (record.get("notes") or ""):
        return {"action": "close_failed", "why": "second late arrival during the plan (auto-flagged); a person decides the outcome"}
    return None  # a clean plan that has ended is closed as PASSED by the daily AIP enforcement, no decision needed


def _person(e: dict | None) -> dict:
    """who / employee_code for one item."""
    e = e or {}
    return {"who": f"{_name(e)} ({e.get('employee_code', '')})", "employee_code": e.get("employee_code", "")}


def _waited(row: dict, today: date, column: str = "created_at") -> str:
    days = _age_days({"created_at": row.get(column)}, today)
    return "filed today" if days <= 0 else f"waiting {days} day{'s' if days != 1 else ''}"


def _pending_with_employee(table: str) -> list[dict]:
    """Pending rows of one request queue, oldest first, without inactive or absconded people."""
    column = "submitted_at" if table == "hr_payslip_approvals" else "created_at"
    rows = (supabase.table(table)
            .select(f"*, hr_employees!{table}_employee_id_fkey(first_name,last_name,employee_code,is_active)")
            .eq("status", "pending").order(column).execute().data) or []
    gone = absconded_ids()
    return [r for r in rows if (r.get("hr_employees") or {}).get("is_active", True) and r.get("employee_id") not in gone]


def _absence(today: date) -> list[dict]:
    return [{"id": r["id"], **_person(r.get("hr_employees")), "start_date": r.get("start_date"), "end_date": r.get("end_date"),
             "why": _waited(r, today)} for r in _pending_with_employee("hr_absence_requests")]


def _onboarding(today: date) -> list[dict]:
    rows = (supabase.table("hr_onboarding_submissions").select("id,full_name,submitted_at")
            .eq("status", "pending").order("submitted_at").execute().data) or []
    return [{"id": r["id"], "who": r.get("full_name") or "Unnamed", "employee_code": "",
             "why": f"joining form, {_waited(r, today, 'submitted_at')}"} for r in rows]


def _payslips(today: date) -> list[dict]:
    return [{"id": r["id"], **_person(r.get("hr_employees")),
             "period": date(r["period_year"], r["period_month"], 1).strftime("%b %Y"),
             "why": _waited(r, today, "submitted_at")} for r in _pending_with_employee("hr_payslip_approvals")]


def _loans(today: date) -> list[dict]:
    return [{"id": r["id"], **_person(r.get("hr_employees")), "why": _waited(r, today)}
            for r in _pending_with_employee("hr_loan_requests")]


def _exits(today: date) -> list[dict]:
    """Open exits whose last working day has passed, each with what still blocks it."""
    records = (supabase.table("hr_exit_records").select("id,employee_id,last_working_day")
               .eq("status", "in_progress").lt("last_working_day", today.isoformat())
               .order("last_working_day").execute().data) or []
    records = [r for r in records if r.get("last_working_day") and r["last_working_day"] < today.isoformat()]
    if not records:
        return []
    people, checklist, submitted = {}, [], set()
    for i in range(0, len(records), 50):   # in chunks, so the checklist read stays under the API's row limit
        chunk = records[i:i + 50]
        ids = [r["id"] for r in chunk]
        people.update({e["id"]: e for e in supabase.table("hr_employees").select("id,first_name,last_name,employee_code")
                       .in_("id", [r["employee_id"] for r in chunk]).execute().data or []})
        checklist += supabase.table("hr_exit_checklist_items").select("exit_id,department,status").in_("exit_id", ids).execute().data or []
        submitted |= {x["exit_id"] for x in supabase.table("hr_exit_interviews").select("exit_id").in_("exit_id", ids).execute().data or []}
    out = []
    for r in records:
        departments = list(dict.fromkeys(
            c["department"] for c in checklist
            if c["exit_id"] == r["id"] and c["status"] != "completed" and c["department"] not in RETIRED_DEPARTMENTS))
        blockers = ([f"checklist open: {', '.join(departments)}"] if departments else []) + \
                   ([] if r["id"] in submitted else ["exit form not submitted"])
        out.append({"id": r["id"], **_person(people.get(r["employee_id"])), "last_working_day": r["last_working_day"],
                    "why": "; ".join(blockers) or "nothing outstanding on the checklist, exit not closed"})
    return out


# (section, permission needed to open its page, loader). Only GET uses these; the daily email never does.
EXTRA_SECTIONS = (
    ("absence", "absence.manage", _absence),
    ("onboarding", "onboarding.manage", _onboarding),
    ("payslips", "payslip_approvals.manage", _payslips),
    ("loans", "loans.manage", _loans),
    ("exits", "exit.manage", _exits),
)


def collect(today: date | None = None, user: dict | None = None) -> dict:
    """Without `user` (the daily email): aip, leave, disputes, wfh. With `user` (the page): also every other waiting queue
    that person has the permission to open. A section that cannot be read is empty and named in `failed`."""
    today = today or datetime.now(IST).date()
    items = {"leave": [], "disputes": [], "aip": [], "wfh": []}

    leave = (supabase.table("hr_leave_requests")
             .select("*, hr_employees!hr_leave_requests_employee_id_fkey(first_name,last_name,employee_code,is_active)")
             .eq("status", "pending").order("created_at").execute().data) or []
    leave = [r for r in leave if (r.get("hr_employees") or {}).get("is_active", True) and r.get("employee_id") not in absconded_ids()]
    for r in leave:
        waited = _age_days(r, today)
        past = r["end_date"] < today.isoformat()
        if waited > LEAVE_ESCALATE_DAYS or past:
            e = r.get("hr_employees") or {}
            items["leave"].append({
                "id": r["id"], **_person(e), "dates": f"{r['start_date']} to {r['end_date']}",
                "leave_type": r.get("leave_type"), "start_date": r["start_date"], "end_date": r["end_date"],
                "waiting_days": waited, "dates_passed": past,
                "why": "dates already passed, still undecided" if past else f"waiting {waited} days for the approver"})

    disputes = (supabase.table("hr_attendance_disputes")
                .select("*, hr_employees!hr_attendance_disputes_employee_id_fkey(first_name,last_name,employee_code,is_active)")
                .eq("status", "pending").order("created_at").execute().data) or []
    disputes = [r for r in disputes if (r.get("hr_employees") or {}).get("is_active", True) and r.get("employee_id") not in absconded_ids()]
    for r in disputes:
        waited = _age_days(r, today)
        if waited > DISPUTE_ESCALATE_DAYS:
            e = r.get("hr_employees") or {}
            items["disputes"].append({"id": r["id"], **_person(e), "date": r.get("date"), "issue_type": r.get("issue_type"),
                                      "waiting_days": waited, "why": f"waiting {waited} days"})

    aips = supabase.table("hr_aip_records").select("*, hr_employees!hr_aip_records_employee_id_fkey(first_name,last_name,employee_code,is_active)") \
        .eq("status", "active").execute().data or []
    aips = [r for r in aips if (r.get("hr_employees") or {}).get("is_active", True) and r.get("employee_id") not in absconded_ids()]
    for r in aips:
        rec = aip_recommendation(r, today)
        if rec:
            e = r.get("hr_employees") or {}
            items["aip"].append({"id": r["id"], **_person(e), "started": r.get("start_date"), "ends": r["end_date"],
                                 "notes": r.get("notes") or "", **rec})

    failed = []
    try:
        wfh = (supabase.table("hr_wfh_requests")
               .select("*, hr_employees!hr_wfh_requests_employee_id_fkey(first_name,last_name,employee_code,is_active)")
               .eq("status", "approved").execute().data) or []
        items["wfh"] = [{"id": w["id"], "employee_id": w.get("employee_id"), **_person(w.get("hr_employees")), "start_date": w.get("start_date"), "end_date": w["end_date"],
                         "why": "work from home finished, completion not confirmed"} for w in wfh
                        if w.get("work_completed") is None and w["end_date"] < today.isoformat()
                        and (w.get("hr_employees") or {}).get("is_active", True) and w.get("employee_id") not in absconded_ids()]
    except Exception:
        logger.exception("hr actions: wfh section failed")
        failed.append("wfh")
    if user:
        for name, permission, load in EXTRA_SECTIONS:
            if not user_can(user, permission):
                continue
            try:
                items[name] = load(today)
            except Exception:
                logger.exception("hr actions: %s section failed", name)
                items[name] = []
                failed.append(name)
    out = {"date": today.isoformat(), "items": items, "total": sum(len(v) for v in items.values())}
    return {**out, "failed": failed} if user else out


def render(data: dict) -> str:
    it = data["items"]
    lines = [f"What needs a person on {data['date']} — everything else is running by itself.", ""]
    if it["aip"]:
        lines.append(f"AIP failures to confirm ({len(it['aip'])}) — recommendation prepared, close in Admin > AIP:")
        lines += [f"  • {x['who']}: close as FAILED — {x['why']} (plan ends {x['ends']})" for x in it["aip"]]
        lines.append("")
    if it["leave"]:
        lines.append(f"Leave stuck with an approver ({len(it['leave'])}):")
        lines += [f"  • {x['who']}: {x['dates']} — {x['why']}" for x in it["leave"]]
        lines.append("")
    if it["disputes"]:
        lines.append(f"Disputes waiting more than {DISPUTE_ESCALATE_DAYS} days ({len(it['disputes'])}):")
        lines += [f"  • {x['who']}: {x['date']} — {x['why']}" for x in it["disputes"]]
        lines.append("")
    if it["wfh"]:
        lines.append(f"Work-from-home completions to confirm ({len(it['wfh'])}).")
        lines.append("")
    lines.append(f"Open {CONSOLE}. Nothing has been approved, closed or deducted automatically.")
    return "\n".join(lines)


ESCALATION_DAYS = (5, 8, 12)   # each threshold fires once (the job runs daily), so no state is needed and nobody is nagged daily


def escalation_due(waited_days: int) -> bool:
    return waited_days in ESCALATION_DAYS


def _escalate_past_dated() -> bool:
    """Off unless LEAVE_ESCALATE_PAST_DATED is set: switching it on changes who gets automatic mail."""
    return os.environ.get("LEAVE_ESCALATE_PAST_DATED", "").strip().lower() in ("on", "1", "true", "yes")


def escalate_leave(today: date, dry_run: bool) -> list[dict]:
    """Leave still undecided after 5 / 8 / 12 days goes to the APPROVER'S OWN MANAGER (HR if they have none), by name,
    with the plain consequence: it holds up the team's pay. Sends nothing else; decides nothing.
    With LEAVE_ESCALATE_PAST_DATED on, requests whose dates have passed are included and it repeats weekly after day 12."""
    pending = (supabase.table("hr_leave_requests")
               .select("*, hr_employees!hr_leave_requests_employee_id_fkey(first_name,last_name,employee_code,leave_approver_id)")
               .eq("status", "pending").execute().data) or []
    if _escalate_past_dated():
        due = []
        for r in pending:
            waited = _age_days(r, today)
            if escalation_due(waited) or (waited > ESCALATION_DAYS[-1] and (waited - ESCALATION_DAYS[-1]) % 7 == 0):
                due.append(r)
    else:
        due = [r for r in pending if escalation_due(_age_days(r, today)) and r["end_date"] >= today.isoformat()]
    if due:
        gone = absconded_ids()
        due = [r for r in due if r.get("employee_id") not in gone]
    if not due:
        return []
    ids = list({r["employee_id"] for r in due})
    profiles = {p["employee_id"]: p for p in (supabase.table("hr_employee_profile").select("employee_id,reporting_to_id")
                                              .in_("employee_id", ids).execute().data or [])}
    approver_of = {r["id"]: (profiles.get(r["employee_id"], {}).get("reporting_to_id") or (r.get("hr_employees") or {}).get("leave_approver_id")) for r in due}
    approver_ids = list({a for a in approver_of.values() if a})
    approvers = {e["id"]: e for e in (supabase.table("hr_employees").select("id,first_name,last_name,email,is_active")
                                      .in_("id", approver_ids).execute().data if approver_ids else []) or []}
    boss_profiles = {p["employee_id"]: p.get("reporting_to_id") for p in (supabase.table("hr_employee_profile").select("employee_id,reporting_to_id")
                                                                           .in_("employee_id", approver_ids).execute().data if approver_ids else []) or []}
    boss_ids = list({b for b in boss_profiles.values() if b})
    bosses = {e["id"]: e for e in (supabase.table("hr_employees").select("id,first_name,last_name,email,is_active")
                                   .in_("id", boss_ids).execute().data if boss_ids else []) or []}
    groups: dict[str, dict] = {}
    for r in due:
        approver = approvers.get(approver_of.get(r["id"]))
        boss = bosses.get(boss_profiles.get(approver["id"])) if approver else None
        target = boss if boss and boss.get("is_active") and boss.get("email") else None
        key = target["email"] if target else email_service.HR_NOTIFY_EMAIL
        g = groups.setdefault(key, {"to": _name(target) if target else "HR", "lines": []})
        e = r.get("hr_employees") or {}
        g["lines"].append(f"  • {_name(e)} ({e.get('employee_code', '')}): {r['start_date']} to {r['end_date']} — waiting {_age_days(r, today)} days "
                          f"for {_name(approver) if approver else 'an approver (none set)'}")
    out = []
    for email, g in groups.items():
        body = (f"Hi {g['to']},\n\nThese leave requests are still undecided and now hold up the team's pay cycle. "
                f"Please ask the approver to decide today, or decide them yourself in the console:\n\n" + "\n".join(g["lines"]) +
                f"\n\n{CONSOLE}\n")
        ok = None if dry_run else email_service.send_email_detailed(email, f"Leave waiting on approval: {len(g['lines'])} request(s)", body, kind="leave_escalation")[0]
        out.append({"to": email, "requests": len(g["lines"]), "sent": ok})
    return out


@router.get("")
def list_actions(user: dict = Depends(require_permission("leave.manage"))):
    """What the daily email carries, live, plus the other queues this person may open, for the 'Needs you' page.
    Read-only: decisions go through the normal endpoints."""
    return collect(user=user)


@router.post("/digest")
def hr_actions_digest(dry_run: bool = Query(default=False), user: dict = Depends(require_accounts)):
    data = collect()
    try:
        escalated = escalate_leave(datetime.now(IST).date(), dry_run)
    except Exception:   # an escalation problem must never stop the HR list going out
        escalated = []
    emailed = False
    if data["total"] and not dry_run:
        emailed, _ = email_service.send_email_detailed(
            email_service.HR_NOTIFY_EMAIL, f"HR: {data['total']} item{'s' if data['total'] != 1 else ''} need a person today",
            render(data), kind="hr_actions")
    return {**data, "dry_run": dry_run, "emailed": bool(emailed), "escalated": escalated}


@router.post("/summary")
def hr_summary(dry_run: bool = Query(default=False), user: dict = Depends(require_accounts)):
    """One daily email to HR with every routine message email_service held back (status "held" in hr_email_log).
    Sends nothing when nothing was held. Rows are marked "summarised" only after the summary is accepted for sending."""
    since = (datetime.now(IST) - timedelta(days=3)).isoformat()
    rows = (supabase.table("hr_email_log").select("id,kind,subject,created_at").eq("status", "held")
            .eq("to_email", email_service.HR_NOTIFY_EMAIL).gte("created_at", since).order("created_at").limit(2000).execute().data) or []
    if not rows:
        return {"held": 0, "emailed": False, "dry_run": dry_run}
    subject, body = email_service.render_held_summary(rows, datetime.now(IST).strftime("%d %b %Y"))
    if dry_run:
        return {"held": len(rows), "emailed": False, "dry_run": True, "subject": subject, "body": body}
    ok, err = email_service.send_email_detailed(email_service.HR_NOTIFY_EMAIL, subject, body, kind="hr_summary")
    if ok:
        for i in range(0, len(rows), 100):
            supabase.table("hr_email_log").update({"status": "summarised"}).in_("id", [r["id"] for r in rows[i:i + 100]]).execute()
    return {"held": len(rows), "emailed": bool(ok), "error": err, "dry_run": False}
