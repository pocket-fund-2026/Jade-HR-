"""After-deploy salary check. Runs every 5 min (/etc/cron.d/jade-hr-deploy-watch).

Notices when /api/health reports a new commit (anyone's deploy, not only the Problems Agent), compares every employee's
monthly CTC with the last stored snapshot, and alerts (WhatsApp, email fallback) if any pay dropped or vanished.
Baseline refreshes every few hours while the commit is unchanged, so deliberate HR edits do not alarm the next deploy.
Read-only: never writes to the HR system.

    . /etc/jade-hr-sync.env && python3 deploy_salary_watch.py [--dry-run]
"""
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline"))

URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
STATE = os.environ.get("DEPLOY_WATCH_STATE", "/var/lib/jade-hr-pipeline/deploy_watch.json")
REFRESH_S = 6 * 3600


def _get(path, token=None, body=None):
    h = {"Content-Type": "application/json", "User-Agent": "jade-hr-deploy-watch/1"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(URL + path, json.dumps(body).encode() if body is not None else None, h,
                                 method="POST" if body is not None else "GET")
    return json.loads(urllib.request.urlopen(req, timeout=120).read())


def snapshot() -> dict:
    tok = _get("/api/auth/login", body={"employee_code": os.environ["JADE_HR_USER"], "password": os.environ["JADE_HR_PASS"]})["access_token"]
    rows = _get("/api/reports/ctc-as-per-salary", token=tok)
    return {r["employee_id"]: {"name": r.get("name"), "code": r.get("employee_code"), "ctc": float(r.get("ctc_monthly") or 0)} for r in rows}


def drops(before: dict, after: dict) -> list[str]:
    out = []
    for eid, b in before.items():
        if b["ctc"] <= 0 or b.get("code") in ("99001", "99002"):  # dummy accounts are not in the report
            continue
        a = after.get(eid)
        if a is None:
            out.append(f"{b['name']} ({b['code']}): {b['ctc']:.0f} -> missing from report")
        elif a["ctc"] < b["ctc"] - 0.5:
            out.append(f"{b['name']} ({b['code']}): {b['ctc']:.0f} -> {a['ctc']:.0f}")
    return out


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


def run(dry=False, health=None, snap=None, send=None, now=None) -> str:
    """Returns a short status string. Injected callables make it unit-testable."""
    now = time.time() if now is None else now
    health = health or (lambda: json.loads(urllib.request.urlopen(URL + "/api/health", timeout=30).read()).get("commit") or "")
    snap = snap or snapshot
    if send is None:
        from hrpipe import alerts
        send = lambda s, t: alerts.send(s, t, dry_run=dry)  # noqa: E731
    commit = health()
    if not commit:
        return "health unreadable; skipped"
    st = _load()
    if not st.get("snapshot"):
        st = {"commit": commit, "snapshot": snap(), "at": now}
        if not dry:
            _save(st)
        return f"baseline stored at {commit[:8]} ({len(st['snapshot'])} employees)"
    if commit != st.get("commit"):
        after = snap()
        bad = drops(st["snapshot"], after)
        if bad:
            send(f"Salary drop after deploy {commit[:8]}",
                 f"{len(bad)} employee(s) have lower monthly CTC than before the deploy (was {st['commit'][:8]}):\n" + "\n".join(bad[:15])
                 + ("\n..." if len(bad) > 15 else "") + "\nCheck /root/salary-snapshots and the worklog before payroll; nothing was changed automatically.")
        new = {"commit": commit, "snapshot": st["snapshot"] if bad else after, "at": now if not bad else st.get("at", now)}
        if bad:
            new["alerted_commit"] = commit
        if not dry:
            _save(new)
        return f"commit {commit[:8]}: {len(bad)} drops"
    if now - st.get("at", 0) > REFRESH_S:
        st["snapshot"], st["at"] = snap(), now
        if not dry:
            _save(st)
        return "baseline refreshed"
    return "no change"


if __name__ == "__main__":
    print(run(dry="--dry-run" in sys.argv))
