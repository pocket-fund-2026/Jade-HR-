"""Daily SmartOffice / roster health check (read-only; never logs in to SmartOffice itself, so it cannot trigger lockouts).

Alerts once a day while the employee roster feed is stale (> 36 h) and says why (SmartOffice's own message from the roster log).
From 3 days before a Quarter Red Card day (23 Mar/Jun/Sep/Dec) a stale roster is called out as "will hold the job".

    . /etc/jade-hr-sync.env && python3 smartoffice_health_watch.py [--dry-run]
"""
import json
import os
import re
import sys
import time
import urllib.request
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline"))

URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
LOG = os.environ.get("ROSTER_LOG", "/var/log/jade-hr-roster-sync.log")
STATE = os.environ.get("SO_WATCH_STATE", "/var/lib/jade-hr-pipeline/so_watch.json")
STALE_H = 36
QUARTER_MONTHS = {3, 6, 9, 12}


def days_to_red_card(today: date) -> int | None:
    """Days until the next quarter red card day (23rd of Mar/Jun/Sep/Dec), None if more than 3 away."""
    for m in sorted(QUARTER_MONTHS):
        d = date(today.year, m, 23)
        if 0 <= (d - today).days <= 3:
            return (d - today).days
    return None


def last_reason(log_text: str) -> str:
    said = re.findall(r'SmartOffice says "([^"]+)"', log_text)
    if said:
        return f'SmartOffice says "{said[-1]}"'
    if "web login failed" in log_text:
        return "SmartOffice web login is failing (no message captured)"
    return "no login error in the roster log; check the cron run"


def build_alert(age_h: float, reason: str, days_left: int | None) -> tuple[str, str]:
    subject = "Roster sync stale" + (" - Quarter Red Card at risk" if days_left is not None else "")
    text = f"Employee roster last synced {age_h:.0f} h ago. {reason}."
    if days_left is not None:
        text += f"\nQuarter Red Card runs in {days_left} day(s) and is held while the roster is stale; fix SmartOffice or decide to run it by hand."
    return subject, text


def run(dry=False, readiness=None, log_text=None, send=None, today=None, now=None) -> str:
    now = time.time() if now is None else now
    today = today or date.today()
    if readiness is None:
        u, p = os.environ["JADE_HR_USER"], os.environ["JADE_HR_PASS"]
        r = urllib.request.Request(URL + "/api/auth/login", json.dumps({"employee_code": u, "password": p}).encode(), {"Content-Type": "application/json"})
        tok = json.loads(urllib.request.urlopen(r, timeout=30).read())["access_token"]
        r = urllib.request.Request(URL + "/api/data-readiness", headers={"Authorization": "Bearer " + tok})
        readiness = json.loads(urllib.request.urlopen(r, timeout=60).read())
    feed = next((f for f in readiness.get("feeds", []) if f.get("feed") == "Employee roster sync"), None)
    if not feed or feed.get("age_hours") is None:
        return "roster feed not found"
    age = float(feed["age_hours"])
    if age <= STALE_H:
        return f"roster fresh ({age:.0f} h)"
    if log_text is None:
        try:
            log_text = open(LOG, errors="replace").read()[-200000:]
        except OSError:
            log_text = ""
    try:
        st = json.load(open(STATE))
    except (OSError, ValueError):
        st = {}
    if now - st.get("alerted_at", 0) < 20 * 3600:
        return "already alerted today"
    subject, text = build_alert(age, last_reason(log_text), days_to_red_card(today))
    if send is None:
        from hrpipe import alerts
        send = lambda s, t: alerts.send(s, t, dry_run=dry)  # noqa: E731
    send(subject, text)
    if not dry:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        json.dump({"alerted_at": now}, open(STATE, "w"))
    return "alerted"


if __name__ == "__main__":
    print(run(dry="--dry-run" in sys.argv))
