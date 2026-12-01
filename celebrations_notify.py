"""Daily birthday / work-anniversary greeting trigger.

Logs into jade-hr with the sync account (JADE_HR_USER / JADE_HR_PASS, same as
late_digest_notify.py) and POSTs /api/celebrations/send, which emails each
active employee whose birthday or work anniversary (1+ years) is today a warm
note from Tina. Each person is greeted at most once a day; sends nothing on a
day with no celebrants.

Runs once daily from the HR pipeline (pipeline/hrpipe/config.py, job
"celebrations").

Manual usage (dry run — prints who would be emailed, sends nothing):
    . /etc/jade-hr-sync.env && python3 celebrations_notify.py --dry-run
"""

import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

JADE_HR_URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
JADE_HR_USER = os.environ.get("JADE_HR_USER", "")  # set via /etc/jade-hr-sync.env, not hardcoded
JADE_HR_PASS = os.environ.get("JADE_HR_PASS", "")


def _get_token() -> str:
    payload = json.dumps({"employee_code": JADE_HR_USER, "password": JADE_HR_PASS}).encode()
    req = urllib.request.Request(
        f"{JADE_HR_URL}/api/auth/login", data=payload, headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())["access_token"]


def main() -> None:
    dry = "--dry-run" in sys.argv
    print(f"celebrations run starting at {datetime.now(timezone.utc).isoformat()}", file=sys.stderr, flush=True)
    if not JADE_HR_USER or not JADE_HR_PASS:
        print("ERROR: JADE_HR_USER / JADE_HR_PASS not set (see /etc/jade-hr-sync.env)", file=sys.stderr)
        sys.exit(1)
    token = _get_token()
    url = f"{JADE_HR_URL}/api/celebrations/send" + ("?dry_run=true" if dry else "")
    req = urllib.request.Request(url, data=b"", headers={"Authorization": f"Bearer {token}"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as resp:
        result = json.loads(resp.read())
    for p in result.get("preview", []):
        print(f"  {p['status']:<12} {p['kind'].replace('celebration_', ''):<12} {p['name']} -> {p['to']}: {p['subject']}", flush=True)
    print(
        f"celebrations: {result['birthdays']} birthdays, {result['anniversaries']} anniversaries on {result['date']}, "
        f"sent={result['sent']} already_sent={result['already_sent']} no_email={result['no_email']} failed={result['failed']}",
        flush=True,
    )
    print(f"celebrations run finished at {datetime.now(timezone.utc).isoformat()}", file=sys.stderr, flush=True)
    if result["failed"]:
        sys.exit(2)


if __name__ == "__main__":
    main()
