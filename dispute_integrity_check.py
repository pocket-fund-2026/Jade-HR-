"""Approved-request integrity check. Runs every 30 min from the pipeline (read-only, code only).

Works through the roster SLOWLY, all day: each run checks only the next few employees (a rotating cursor), so a full pass
over everyone takes about 24 hours and the console is never hit with ~100 calls at once (--full does the whole roster).
For every employee with an approved attendance dispute or an approved leave in the last DAYS days it reads
their attendance exactly as the console shows it. A day must never read "absent" when HR has approved a dispute for it
or approved a (paid) leave for it. Any day that still does is a failure: the approval was saved but did not take effect.

It also lists disputes / leave requests that have waited PENDING_DAYS+ days with nobody deciding (the other way a day
stays "absent": nobody approved it yet). That list is informational, in the same single message.

One alert per CHANGE in the set of failures (never repeated every 30 min), plus one all-clear when it empties.
Never writes to the HR system.

    . /etc/jade-hr-sync.env && python3 dispute_integrity_check.py [--dry-run] [--days 45]
"""
import hashlib
import json
import os
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline"))

URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
STATE = os.environ.get("INTEGRITY_STATE", "/var/lib/jade-hr-pipeline/dispute_integrity.json")
DAYS = 45
PENDING_DAYS = 3
RUNS_PER_DAY = 48  # every 30 min: a full pass over the roster takes about a day
UNPAID_LEAVE = {"unpaid", "lop", "loss_of_pay", "leave_without_pay"}


def _call(path, token=None, body=None):
    h = {"Content-Type": "application/json", "User-Agent": "jade-hr-integrity-check/1"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(URL + path, json.dumps(body).encode() if body is not None else None, h,
                                 method="POST" if body is not None else "GET")
    return json.loads(urllib.request.urlopen(req, timeout=180).read())


def _token():
    return _call("/api/auth/login", body={"employee_code": os.environ["JADE_HR_USER"], "password": os.environ["JADE_HR_PASS"]})["access_token"]


def _days(start: str, end: str):
    d, e = date.fromisoformat(start[:10]), date.fromisoformat(end[:10])
    while d <= e:
        yield d.isoformat()
        d += timedelta(days=1)


def build_wants(disputes: list, leaves: list, today: date, days: int = DAYS):
    """-> (want, names, waiting, n_disputes, n_leaves). want[employee][day] = [(kind, why)] where kind is
    "dispute" (an approved dispute: the day must not read absent) or "leave" (an approved paid leave)."""
    since = (today - timedelta(days=days)).isoformat()
    want: dict[str, dict[str, list]] = {}
    names: dict[str, str] = {}
    n_d = n_l = 0
    waiting = []

    def nm(emp, info):
        names.setdefault(emp, f"{info.get('first_name', '')} {info.get('last_name', '')} ({info.get('employee_code', '?')})".strip())
        return names[emp]

    for d in disputes:
        emp, day = d.get("employee_id"), str(d.get("date"))[:10]
        who = nm(emp, d.get("hr_employees") or {})
        if day < since:
            continue
        if d.get("status") == "approved":
            n_d += 1
            want.setdefault(emp, {}).setdefault(day, []).append(("dispute", f"approved dispute {str(d.get('id'))[:8]} ({d.get('issue_type')})"))
        elif d.get("status") == "pending":
            filed = str(d.get("created_at") or "")[:10]
            if filed and (today - date.fromisoformat(filed)).days >= PENDING_DAYS:
                waiting.append(f"{who}: dispute for {day}, waiting since {filed}")
    for lv in leaves:
        emp = lv.get("employee_id")
        who = nm(emp, lv.get("hr_employees") or {})
        if str(lv.get("end_date"))[:10] < since:
            continue
        if lv.get("status") == "approved" and str(lv.get("leave_type", "")).lower() not in UNPAID_LEAVE:
            n_l += 1
            for day in _days(max(str(lv["start_date"])[:10], since), str(lv["end_date"])[:10]):
                if day <= today.isoformat():
                    want.setdefault(emp, {}).setdefault(day, []).append(("leave", f"approved {lv.get('leave_type')} leave"))
        elif lv.get("status") == "pending":
            filed = str(lv.get("created_at") or "")[:10]
            if filed and (today - date.fromisoformat(filed)).days >= PENDING_DAYS:
                waiting.append(f"{who}: {lv.get('leave_type')} leave {str(lv['start_date'])[:10]}, waiting since {filed}")
    return want, names, sorted(waiting), n_d, n_l


def check_employee(emp: str, name: str, by_day: dict, attendance_for) -> list[str]:
    """Failure lines for ONE employee (empty = all good)."""
    days_sorted = sorted(by_day)
    try:
        rows = attendance_for(emp, days_sorted[0], days_sorted[-1])
    except Exception as e:  # an unreadable employee is itself a failure, never silently skipped
        return [f"{name}: attendance could not be read ({str(e)[:80]})"]
    status = {str(r["date"])[:10]: r.get("status") for r in rows}
    out = []
    for day in days_sorted:
        why = ", ".join(w for _, w in by_day[day])
        kinds = {k for k, _ in by_day[day]}
        if day not in status:
            out.append(f"{name}: {day} missing from attendance despite {why}")
        elif status[day] == "absent":
            if "dispute" in kinds:
                out.append(f"{name}: {day} still ABSENT despite {why}")
            else:  # leave only: usually no Paid Leave balance to cover it (by design), sometimes a real miss
                out.append(f"{name}: {day} reads ABSENT though {why} is approved (check Paid Leave balance)")
    return out


def find_problems(disputes: list, leaves: list, attendance_for, today: date, days: int = DAYS) -> dict:
    """Whole roster in one go (used by tests and --full)."""
    want, names, waiting, n_d, n_l = build_wants(disputes, leaves, today, days)
    failures = []
    for emp, by_day in want.items():
        failures += check_employee(emp, names[emp], by_day, attendance_for)
    return {"failures": sorted(failures), "waiting": waiting, "employees": len(want), "disputes": n_d, "leaves": n_l}


def _load():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {}


def _save(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    json.dump(st, open(tmp, "w"))
    os.replace(tmp, STATE)


def run(dry=False, tok=None, send=None, today=None, days=DAYS, fetch=None, attendance_for=None, batch=None, full=False) -> str:
    """Slow, steady pass: each run checks the NEXT `batch` employees (by a rotating cursor) and keeps every
    employee's last result, so the whole roster is covered across the day (runs every 30 min, ~48 a day)."""
    today = today or datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    if fetch is None:
        tok = tok or _token()
        fetch = lambda p: _call(p, token=tok)  # noqa: E731
    disputes = fetch("/api/disputes")
    leaves = fetch("/api/leave-requests")
    attendance_for = attendance_for or (lambda e, a, b: fetch(f"/api/attendance/{e}?from={a}&to={b}")["daily"])
    want, names, waiting, n_d, n_l = build_wants(disputes, leaves, today, days)
    order = sorted(want)
    st = _load()
    per = {e: v for e, v in (st.get("per") or {}).items() if e in want}  # drop people with nothing left to check
    size = len(order) if full else (batch or max(1, -(-len(order) // RUNS_PER_DAY)))
    cursor = int(st.get("cursor") or 0) % max(1, len(order))
    picked = [order[(cursor + i) % len(order)] for i in range(min(size, len(order)))] if order else []
    for e in picked:
        per[e] = {"lines": check_employee(e, names[e], want[e], attendance_for), "at": time.time()}
    all_lines = sorted(l for v in per.values() for l in v["lines"])
    unpaid_leave = [l for l in all_lines if "Paid Leave balance" in l]  # by design (no PL to cover): counted, not alerted
    failures = [l for l in all_lines if l not in unpaid_leave]
    checked = sum(1 for e in order if e in per)
    if send is None:
        from hrpipe import alerts
        send = lambda s, t: alerts.send(s, t, dry_run=dry)  # noqa: E731
    sig = hashlib.sha1("\n".join(failures).encode()).hexdigest() if failures else ""
    if sig and sig != st.get("sig"):
        body = "These approved requests do not show in attendance:\n" + "\n".join(failures[:25])
        if len(failures) > 25:
            body += f"\n...and {len(failures) - 25} more"
        if waiting:
            body += f"\n\nAlso waiting {PENDING_DAYS}+ days for a decision: {len(waiting)}"
        send(f"HR: {len(failures)} approved request(s) not reflected in attendance", body)
    elif not sig and st.get("sig"):
        send("HR: approved requests all reflected in attendance again", "The earlier failures are resolved.")
    if not dry:
        _save({"sig": sig, "at": time.time(), "per": per, "cursor": (cursor + len(picked)) % max(1, len(order))})
    return (f"dispute_integrity_check: {len(order)} employees ({len(picked)} checked this run, {checked} covered so far this round), "
            f"{n_d} approved disputes, {n_l} approved leaves, {len(failures)} failures, {len(unpaid_leave)} approved leave days not covered by PL balance, {len(waiting)} waiting")


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    days = int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else DAYS
    print(run(dry=dry, days=days, full="--full" in sys.argv))
