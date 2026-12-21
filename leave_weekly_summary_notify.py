"""Friday 5 PM IST: one weekly email to Nehal sir (a bills-only login) listing the leave applications and disputes his team made this week.

Logs into jade-hr with the sync account (JADE_HR_USER / JADE_HR_PASS from /etc/jade-hr-sync.env) and POSTs
/api/leave-reminders/weekly-summary. It is the only leave mail that login receives.

    . /etc/jade-hr-sync.env && python3 leave_weekly_summary_notify.py --dry-run
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
USER, PASS = os.environ.get("JADE_HR_USER", ""), os.environ.get("JADE_HR_PASS", "")


def main() -> None:
    dry = "--dry-run" in sys.argv
    print(f"leave-weekly-summary starting at {datetime.now(timezone.utc).isoformat()}", file=sys.stderr, flush=True)
    if not USER or not PASS:
        print("ERROR: JADE_HR_USER / JADE_HR_PASS not set (see /etc/jade-hr-sync.env)", file=sys.stderr)
        sys.exit(1)
    login = urllib.request.Request(f"{URL}/api/auth/login", json.dumps({"employee_code": USER, "password": PASS}).encode(),
                                   {"Content-Type": "application/json"}, method="POST")
    token = json.loads(urllib.request.urlopen(login, timeout=20).read())["access_token"]
    req = urllib.request.Request(f"{URL}/api/leave-reminders/weekly-summary" + ("?dry_run=true" if dry else ""), data=b"",
                                 headers={"Authorization": f"Bearer {token}"}, method="POST")
    result = json.loads(urllib.request.urlopen(req, timeout=90).read())
    print(json.dumps(result, indent=2), flush=True)
    rs = result["results"]
    sent = sum(1 for r in rs if r["emailed"])
    failed = sum(1 for r in rs if r["emailed"] is False)
    print(f"leave-weekly-summary finished: {sent}/{len(rs)} sent, {failed} failed", file=sys.stderr, flush=True)
    if failed:
        sys.exit(2)


if __name__ == "__main__":
    main()
