"""Daily bills nudge (pipeline job bills_chaser). Logs in with the sync account and POSTs /api/invoices/chase, which emails HR the bills
waiting 2+ days for review/approval and Accounts the approved bills unpaid 5+ days. Sends nothing when nothing is stuck.

    . /etc/jade-hr-sync.env && python3 bills_chaser.py [--dry-run]
"""
import json
import os
import sys
import urllib.request

URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")


def main() -> None:
    user, pw = os.environ.get("JADE_HR_USER", ""), os.environ.get("JADE_HR_PASS", "")
    if not user or not pw:
        print("ERROR: JADE_HR_USER / JADE_HR_PASS not set (see /etc/jade-hr-sync.env)", file=sys.stderr)
        sys.exit(1)
    req = urllib.request.Request(URL + "/api/auth/login", json.dumps({"employee_code": user, "password": pw}).encode(), {"Content-Type": "application/json"}, method="POST")
    token = json.loads(urllib.request.urlopen(req, timeout=20).read())["access_token"]
    q = "?dry_run=true" if "--dry-run" in sys.argv else ""
    req = urllib.request.Request(URL + "/api/invoices/chase" + q, b"", {"Authorization": "Bearer " + token}, method="POST")
    r = json.loads(urllib.request.urlopen(req, timeout=90).read())
    print(f"bills-chaser run finished: {r['awaiting_review']} awaiting HR, {r['awaiting_hod']} with HODs, {r['awaiting_accounts']} awaiting Accounts, {r['awaiting_signoff']} awaiting sign-off, {r['approved_unpaid']} approved unpaid, emailed={r['emailed']}", flush=True)


if __name__ == "__main__":
    main()
