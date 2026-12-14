"""Console smoke check (read-only). Calls the key read endpoints with the service login and alerts when any answers with a
server error (5xx) or cannot be reached: catches a bad deploy, a migration missing on the primary database, or an outage
before staff notice. One alert per endpoint per day.

    . /etc/jade-hr-sync.env && python3 console_smoke_check.py [--dry-run]
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline"))

URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
STATE = os.environ.get("SMOKE_STATE", "/var/lib/jade-hr-pipeline/smoke_check.json")
REALERT_S = 20 * 3600


def endpoints(today: date) -> list[str]:
    week_ago = (today - timedelta(days=7)).isoformat()
    return [
        "/api/data-readiness", "/api/employees?lite=true", "/api/disputes?status=pending", "/api/leave-requests?status=pending",
        "/api/leave-ledger/balances", "/api/reports/ctc-as-per-salary", "/api/absconding", "/api/invoices?limit=1", "/api/invoices/mine", "/api/invoices/categories",
        f"/api/selfie-checkins?from_date={week_ago}&to_date={today.isoformat()}", "/api/permissions/overrides",
    ]


def _call(path, token=None, body=None):
    h = {"Content-Type": "application/json", "User-Agent": "jade-hr-smoke/1"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(URL + path, json.dumps(body).encode() if body is not None else None, h, method="POST" if body is not None else "GET")
    return urllib.request.urlopen(req, timeout=90).read()


def probe(paths: list[str], token: str, fetch=_call) -> dict[str, str]:
    """endpoint -> problem text, only for failures (5xx, network error). 4xx are permission/data answers, not outages."""
    bad = {}
    for p in paths:
        try:
            fetch(p, token)
        except urllib.error.HTTPError as e:
            if e.code >= 500:
                try:
                    detail = json.loads(e.read()).get("detail", "")
                except Exception:
                    detail = ""
                bad[p.split("?")[0]] = f"HTTP {e.code} {str(detail)[:140]}".strip()
        except Exception as e:
            bad[p.split("?")[0]] = f"unreachable: {type(e).__name__}"
    return bad


def run(dry=False, token=None, fetch=_call, send=None, now=None, today=None) -> str:
    now = time.time() if now is None else now
    today = today or date.today()
    if token is None:
        try:
            token = json.loads(_call("/api/auth/login", body={"employee_code": os.environ["JADE_HR_USER"], "password": os.environ["JADE_HR_PASS"]}))["access_token"]
        except Exception as e:
            bad = {"/api/auth/login": f"service login failed: {type(e).__name__}"}
            token = ""
    if token:
        bad = probe(endpoints(today), token, fetch)
    try:
        st = json.load(open(STATE))
    except (OSError, ValueError):
        st = {}
    fresh = {k: v for k, v in bad.items() if now - st.get(k, 0) > REALERT_S}
    if fresh:
        if send is None:
            from hrpipe import alerts
            send = lambda s, t: alerts.send(s, t, dry_run=dry)  # noqa: E731
        send(f"Console check: {len(fresh)} endpoint(s) failing", "\n".join(f"{k}: {v}" for k, v in fresh.items()))
        if not dry:
            st.update({k: now for k in fresh})
    st = {k: v for k, v in st.items() if k in bad}  # healed endpoints can alert again later
    if not dry:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        json.dump(st, open(STATE, "w"))
    return f"{len(bad)} failing, {len(fresh)} alerted" if bad else "all ok"


if __name__ == "__main__":
    print(run(dry="--dry-run" in sys.argv))
