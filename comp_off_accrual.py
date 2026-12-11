"""Comp-Off accrual runner.

Logs into jade-hr with the sync account (JADE_HR_USER / JADE_HR_PASS — the
same credentials biometric_sync.py and late_digest_notify.py use) and POSTs
/api/comp-off/accrual-scan, which credits hr_comp_off_ledger for every
comp-off the attendance engine says was earned in the pay period: working a
weekly off or declared holiday (0.5 units under 4h, else 1.0), and work
continuing past 12:30 AM (1.0).

Idempotent — the ledger has a UNIQUE (employee_id, earned_date), so a day
already credited is skipped rather than duplicated. Safe to re-run, and safe
to run daily even though it re-walks the whole period each time.

Runs daily from /etc/cron.d/jade-hr-sync, after the morning punch sync.

Manual usage:
    # dry run — lists what WOULD be credited, writes nothing
    . /etc/jade-hr-sync.env && python3 comp_off_accrual.py --dry-run

    # backfill a specific pay period
    . /etc/jade-hr-sync.env && python3 comp_off_accrual.py --year 2026 --month 9
"""

import json
import os
import sys
import urllib.parse
import urllib.request

JADE_HR_URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
JADE_HR_USER = os.environ.get("JADE_HR_USER", "")  # set via /etc/jade-hr-sync.env, not hardcoded
JADE_HR_PASS = os.environ.get("JADE_HR_PASS", "")


def _get_token() -> str:
    payload = json.dumps({"employee_code": JADE_HR_USER, "password": JADE_HR_PASS}).encode()
    req = urllib.request.Request(
        f"{JADE_HR_URL}/api/auth/login",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())["access_token"]


def _arg(flag: str) -> str | None:
    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv else None


def main() -> None:
    if not JADE_HR_USER or not JADE_HR_PASS:
        print("ERROR: JADE_HR_USER / JADE_HR_PASS not set (see /etc/jade-hr-sync.env)", file=sys.stderr)
        sys.exit(1)

    base = {}
    if "--dry-run" in sys.argv:
        base["dry_run"] = "true"
    flagged = {f.lstrip("-"): _arg(f) for f in ("--year", "--month") if _arg(f)}

    # Pay periods run 23rd -> 22nd. Scanning only the current one left days
    # earned (or punches synced/corrected) just before the rollover un-credited
    # for good, so always re-walk the previous one as well.
    # Idempotent: the ledger's UNIQUE (employee_id, earned_date) skips credited days.
    scans = [flagged]
    if not flagged:
        from datetime import datetime, timedelta, timezone
        today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()
        if True:  # always: a dispute for a past day can be approved weeks after its pay period rolled over
            # label of the period containing `today` is its month (day<=22) or next month (day>=23)
            label = (today.year + (today.month == 12), today.month % 12 + 1) if today.day >= 23 else (today.year, today.month)
            prev = (label[0] - (label[1] == 1), 12 if label[1] == 1 else label[1] - 1)
            scans = [{}, {"year": str(prev[0]), "month": str(prev[1])}]

    token = _get_token()
    result = {"credited_count": 0, "already_credited_skipped": 0, "credited": [], "dry_run": bool(base)}
    for extra in scans:
        params = {**base, **extra}
        url = f"{JADE_HR_URL}/api/comp-off/accrual-scan"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(
            url, data=b"", headers={"Authorization": f"Bearer {token}"}, method="POST",
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            part = json.loads(resp.read())
        result["credited_count"] += part["credited_count"]
        result["already_credited_skipped"] += part["already_credited_skipped"]
        result["credited"] += part["credited"]
        result["dry_run"] = part.get("dry_run", result["dry_run"])

    print(json.dumps(result, indent=2))
    print(
        f"comp-off accrual: {result['credited_count']} credited, "
        f"{result['already_credited_skipped']} already on file"
        + (" (DRY RUN, nothing written)" if result.get("dry_run") else ""),
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
