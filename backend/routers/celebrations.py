"""Birthdays and work anniversaries: who is celebrating today, and Tina's
congratulatory email to each of them.

Covers EVERY active employee at every location (the login popup for all users
and the daily email use the same list). Triggered once a day by
celebrations_notify.py from the HR pipeline; dry_run=true previews the emails
and sends nothing.

Each person gets at most one email of each kind per day: the send is skipped if
hr_email_log already has a sent row of that kind to that address today (IST), so
a retried or double-fired run cannot greet anyone twice.
"""
import zlib
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query

import email_service
from auth import require_accounts, require_console
from config import IST
from database import absconded_ids, supabase

router = APIRouter(prefix="/api/celebrations", tags=["celebrations"])

KIND_BIRTHDAY = "celebration_birthday"
KIND_ANNIVERSARY = "celebration_anniversary"
MILESTONE_YEARS = {5, 10, 15, 20, 25, 30}


def _parse(iso) -> date | None:
    try:
        return date.fromisoformat(str(iso)[:10])
    except (ValueError, TypeError):
        return None


def _is_on(d: date | None, today: date) -> bool:
    """Month/day match; a 29 Feb date is celebrated on 28 Feb in non-leap years."""
    if d is None:
        return False
    if (d.month, d.day) == (today.month, today.day):
        return True
    leap_today = today.month == 2 and today.day == 29
    return (d.month, d.day) == (2, 29) and (today.month, today.day) == (2, 28) and not _is_leap(today.year) and not leap_today


def _is_leap(y: int) -> bool:
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def find_celebrants(today: date) -> dict:
    """Active employees (all locations) with a birthday / work anniversary
    (1+ completed years) today. Returns {"birthdays": [...], "anniversaries": [...]}
    where each item carries name, first_name, email, years (anniversaries) and id."""
    employees = (
        supabase.table("hr_employees")
        .select("id,first_name,last_name,date_of_joining,email,is_active")
        .eq("is_active", True)
        .execute().data
    ) or []
    employees = [e for e in employees if e["id"] not in absconded_ids()]
    profiles = {
        p["employee_id"]: p
        for p in (supabase.table("hr_employee_profile").select("employee_id,date_of_birth,personal_email_id").execute().data or [])
    }
    birthdays, anniversaries = [], []
    for e in employees:
        prof = profiles.get(e["id"], {})
        first = (e.get("first_name") or "").strip()
        name = f"{first} {e.get('last_name') or ''}".strip()
        email = (e.get("email") or "").strip() or (prof.get("personal_email_id") or "").strip()
        item = {"id": e["id"], "name": name, "first_name": first.split(" ")[0].title() if first else name, "email": email}
        if _is_on(_parse(prof.get("date_of_birth")), today):
            birthdays.append(item)
        doj = _parse(e.get("date_of_joining"))
        if _is_on(doj, today) and today.year - doj.year >= 1:
            anniversaries.append({**item, "years": today.year - doj.year})
    return {"birthdays": birthdays, "anniversaries": anniversaries}


def _pick(seed: str, options: list):
    return options[zlib.crc32(seed.encode()) % len(options)]


def birthday_email(first_name: str, seed: str) -> tuple[str, str]:
    subject = f"Happy birthday, {first_name}!"
    middle = _pick(seed, [
        "Thank you for the care and effort you bring to your work at JADE. We hope today leaves you with a little time for the people and things you love.",
        "It is a pleasure having you on the team, and we are grateful for everything you do here. We hope you get to enjoy the day properly.",
        "The team is better for having you in it. We hope today is a relaxed and happy one, with something nice to look forward to.",
    ])
    body = (
        f"Dear {first_name},\n\n"
        f"Wishing you a very happy birthday from everyone at JADE.\n\n"
        f"{middle}\n\n"
        f"Here is to a good year ahead.\n\n"
        f"Warm wishes,\nTina\non behalf of everyone at JADE\n"
    )
    return subject, body


def anniversary_email(first_name: str, years: int, seed: str) -> tuple[str, str]:
    span = f"{years} year{'s' if years != 1 else ''}"
    subject = f"Congratulations on your {ordinal(years)} work anniversary, {first_name}!"
    middle = _pick(seed, [
        "Thank you for the time, effort and care you have given to JADE over these years.",
        "We are grateful for the commitment you have shown, and glad to have you with us.",
        "Thank you for being part of JADE for this long. It is not lost on us how much of that is down to you.",
    ])
    milestone = f"{ordinal(years)} year is a real milestone, and we wanted to mark it.\n\n" if years in MILESTONE_YEARS else ""
    body = (
        f"Dear {first_name},\n\n"
        f"Today marks {span} since you joined JADE. Congratulations!\n\n"
        f"{milestone}"
        f"{middle}\n\n"
        f"Here is to the years ahead.\n\n"
        f"Warm wishes,\nTina\non behalf of everyone at JADE\n"
    )
    return subject, body


def _already_sent_today(kind: str, email: str, today: date) -> bool:
    start = datetime(today.year, today.month, today.day, tzinfo=IST)
    try:
        rows = (
            supabase.table("hr_email_log").select("id").eq("kind", kind).ilike("to_email", email)
            .eq("status", "sent").gte("created_at", start.isoformat()).limit(1).execute().data
        )
        return bool(rows)
    except Exception:
        return False


@router.post("/send")
def send_celebration_emails(dry_run: bool = Query(default=False), user: dict = Depends(require_accounts)):
    today = datetime.now(IST).date()
    found = find_celebrants(today)
    result = {"date": today.isoformat(), "dry_run": dry_run, "birthdays": len(found["birthdays"]),
              "anniversaries": len(found["anniversaries"]), "sent": 0, "already_sent": 0, "no_email": 0, "failed": 0, "preview": []}
    jobs = [(KIND_BIRTHDAY, p, *birthday_email(p["first_name"], p["id"] + today.isoformat())) for p in found["birthdays"]]
    jobs += [(KIND_ANNIVERSARY, p, *anniversary_email(p["first_name"], p["years"], p["id"] + today.isoformat()))
             for p in found["anniversaries"]]
    for kind, person, subject, body in jobs:
        entry = {"kind": kind, "name": person["name"], "to": person["email"] or None, "subject": subject}
        if not person["email"]:
            result["no_email"] += 1
            entry["status"] = "no_email"
        elif _already_sent_today(kind, person["email"], today):
            result["already_sent"] += 1
            entry["status"] = "already_sent"
        elif dry_run:
            entry["status"] = "would_send"
            entry["body"] = body
        else:
            ok, _err = email_service.send_email_detailed(person["email"], subject, body, kind=kind)
            result["sent" if ok else "failed"] += 1
            entry["status"] = "sent" if ok else "failed"
        result["preview"].append(entry)
    return result
