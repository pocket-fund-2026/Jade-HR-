"""ops_summary: ONE short daily email to Dev with how many outages happened (code only, no model).

Replaces the per-incident error mails to Dev. Urgent alerts still go to Kabir on WhatsApp (email fallback to Tina only).
Reads the HA monitor log (database/office link/replication/app health) and the biometric sync log (SmartOffice reachability).

    . /etc/jade-hr-sync.env && python3 ops_summary.py [--dry-run] [--days 7]
"""
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline"))

MON_LOG = os.environ.get("HA_MON_LOG", "/var/log/hr-ha-monitor.log")
BIO_LOG = os.environ.get("BIO_LOG", "/var/log/jade-hr-biometric-sync.log")
STATUS = os.environ.get("HA_MON_STATUS", "/var/lib/hr-ha-monitor/status.json")
IST = timezone(timedelta(hours=5, minutes=30))
LABELS = {"smartoffice": "SmartOffice biometric server unreachable", "failover": "HR running on Supabase (office database out)",
          "office": "Office database / tunnel unreachable", "lag": "Replication lag", "app": "HR app health check failed"}


def _ts(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def kinds_of(msg: str) -> set:
    k = set()
    if "FAILED OVER" in msg: k.add("failover")
    if "Office database unreachable" in msg or "Cannot read Supabase" in msg or "lease is not being renewed" in msg: k.add("office")
    if "waiting to replicate" in msg: k.add("lag")
    if "App health check" in msg: k.add("app")
    return k


def monitor_episodes(lines):
    """-> [{start, end|None, kinds:{kind}}], one episode per kind. An ALERT line lists the problems active right then: a kind
    that appears opens an episode, a kind missing from a later ALERT closes it, RECOVERED closes all."""
    eps, open_ = [], {}
    for ln in lines:
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (ALERT|RECOVERED)\s*(.*)", ln)
        if not m:
            continue
        t, what, rest = _ts(m.group(1)), m.group(2), m.group(3)
        now_kinds = kinds_of(rest) if what == "ALERT" else set()
        for k in list(open_):
            if k not in now_kinds:
                open_.pop(k)["end"] = t
        for k in now_kinds:
            if k not in open_:
                open_[k] = {"start": t, "end": None, "kinds": {k}}
                eps.append(open_[k])
    return eps


def smartoffice_episodes(lines):
    """Consecutive failed pulls until the next successful one = one SmartOffice outage."""
    eps, cur = [], None
    for ln in lines:
        m = re.match(r"\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] \[pipeline\] biometric_sync\.py -> (ok|failed)", ln)
        if not m:
            continue
        t, res = _ts(m.group(1)), m.group(2)
        if res == "failed" and cur is None:
            cur = {"start": t, "end": None, "kinds": {"smartoffice"}}
            eps.append(cur)
        elif res == "ok" and cur is not None:
            cur["end"] = t
            cur = None
    return eps


def summarize(episodes, now, days):
    """Episodes overlapping [now-days, now], grouped by kind: count, total minutes, longest, ongoing."""
    lo = now - timedelta(days=days)
    out = {}
    for e in episodes:
        end = e["end"] or now
        if end < lo:
            continue
        for k in e["kinds"]:
            d = out.setdefault(k, {"count": 0, "minutes": 0, "longest": 0, "ongoing": False})
            mins = int((end - max(e["start"], lo)).total_seconds() // 60)
            d["count"] += 1
            d["minutes"] += mins
            d["longest"] = max(d["longest"], mins)
            d["ongoing"] = d["ongoing"] or e["end"] is None
    return out


def dur(mins):
    h, m = divmod(int(mins), 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def build(episodes, now, current):
    day, week = summarize(episodes, now, 1), summarize(episodes, now, 7)
    total_day = sum(v["count"] for k, v in day.items() if k != "lag")
    lines = [f"JADE HR outage summary, {now.astimezone(IST):%d %b %Y %H:%M} IST", "", "Last 24 hours:"]
    for k in ("smartoffice", "failover", "office", "app", "lag"):
        v = day.get(k)
        lines.append(f"  - {LABELS[k]}: " + (f"{v['count']}x, {dur(v['minutes'])} total, longest {dur(v['longest'])}" + (" (still ongoing)" if v["ongoing"] else "") if v else "none"))
    lines += ["", "Last 7 days:"]
    for k in ("smartoffice", "failover", "office", "app", "lag"):
        v = week.get(k)
        lines.append(f"  - {LABELS[k]}: " + (f"{v['count']}x, {dur(v['minutes'])} total" if v else "none"))
    lines += ["", "Right now: " + current]
    subject = f"JADE HR: {total_day} outage{'s' if total_day != 1 else ''} in the last 24h" + (" (nothing to do)" if total_day == 0 and "healthy" in current else "")
    return subject, "\n".join(lines)


def current_state():
    try:
        st = json.load(open(STATUS))
        if st.get("problems"):
            return "; ".join(p[:140] for p in st["problems"])
    except (OSError, ValueError):
        pass
    return "all checks healthy"


def main():
    dry = "--dry-run" in sys.argv
    now = datetime.now(timezone.utc)
    read = lambda p: open(p, errors="replace").read().splitlines()[-200000:] if os.path.exists(p) else []  # noqa: E731
    eps = monitor_episodes(read(MON_LOG)) + smartoffice_episodes(read(BIO_LOG))
    subject, body = build(eps, now, current_state())
    if dry:
        print(subject + "\n\n" + body)
    else:
        from hrpipe import alerts
        env = alerts._env()
        to = [x.strip() for x in env.get("SUMMARY_EMAIL", "").split(",") if x.strip()]
        if not to or not env.get("RESEND_API_KEY"):
            print("ERROR: SUMMARY_EMAIL / RESEND_API_KEY not configured", file=sys.stderr)
            sys.exit(1)
        req = urllib.request.Request("https://api.resend.com/emails", json.dumps({"from": f"JADE HR Summary <{env['ALERT_FROM']}>", "to": to, "subject": subject, "text": body}).encode(),
                                     {"Authorization": "Bearer " + env["RESEND_API_KEY"], "Content-Type": "application/json", "User-Agent": "jade-hr-pipeline/1"})
        urllib.request.urlopen(req, timeout=20).read()
    print(f"ops-summary run finished: {subject}", flush=True)


if __name__ == "__main__":
    main()
