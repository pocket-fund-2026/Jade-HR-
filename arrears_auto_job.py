#!/usr/bin/env python3
"""Automatic arrears for closed pay cycles (code only, no model).

Every night: (1) freezes what the cycle that JUST closed paid (baseline, never overwritten), (2) compares the last three closed cycles
that have a baseline with a fresh calculation and raises a PENDING arrear for anyone now owed more. Accounts approves; nothing is paid
or deducted automatically. Re-running is safe (each cycle carries a tag, already-raised money is not raised twice).

Credentials: JADE_HR_USER / JADE_HR_PASS from /etc/jade-hr-sync.env.
    . /etc/jade-hr-sync.env && python3 arrears_auto_job.py --dry-run
"""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
USER, PASS = os.environ.get("JADE_HR_USER", ""), os.environ.get("JADE_HR_PASS", "")
IST = timezone(timedelta(hours=5, minutes=30))


def call(path, token=None, body=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(URL + path, json.dumps(body).encode() if body is not None else None, h, method="POST" if body is not None else "GET")
    return json.loads(urllib.request.urlopen(req, timeout=170).read())


def label_for(d):
    """Pay cycle (year, month) a date falls in: the 23rd starts the next month's cycle."""
    if d.day >= 23:
        return (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return d.year, d.month


def prev(y, m):
    return (y - 1, 12) if m == 1 else (y, m - 1)


def main():
    dry = "--dry-run" in sys.argv
    if not USER or not PASS:
        print("ERROR: JADE_HR_USER / JADE_HR_PASS not set", file=sys.stderr)
        sys.exit(1)
    token = call("/api/auth/login", body={"employee_code": USER, "password": PASS})["access_token"]
    today = datetime.now(IST).date()
    y, m = prev(*label_for(today))                       # the cycle that closed most recently
    closed = [(y, m)]
    for _ in range(2):
        closed.append(prev(*closed[-1]))
    baselined = created = total = 0
    notes = []
    if not dry:
        r = call(f"/api/arrears/auto/baseline?year={y}&month={m}", token, {})
        baselined = r.get("added", 0)
    for cy, cm in closed:
        try:
            r = call(f"/api/arrears/auto/scan?year={cy}&month={cm}&dry_run={'true' if dry else 'false'}", token, {})
        except urllib.error.HTTPError as e:
            if e.code == 409:         # no baseline for that cycle: nothing to compare with
                continue
            raise
        created += r["created"] if not dry else 0
        total += r["to_raise_total"]
        for item in r["fewer_paid_days_now"]:
            notes.append(f"{cy}-{cm:02d} {item['employee_id'][:8]} {item['delta_days']:+g} day(s)")
        print(f"cycle {cy}-{cm:02d}: {r['to_raise']} to raise (Rs {r['to_raise_total']}), {len(r['fewer_paid_days_now'])} with fewer paid days, {r['unchanged']} unchanged")
    print(f"arrears-auto: {created} raised, {baselined} baselined, Rs {total:.2f}{' (dry run)' if dry else ''}, {len(notes)} reductions to review")
    for n in notes:
        print("  reduction (not deducted):", n)


if __name__ == "__main__":
    main()
