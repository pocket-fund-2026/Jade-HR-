"""Payroll-eve check (read-only). Run before the 22nd cut-off: lists what would make payroll wrong or late.
Counts active staff with CTC 0, pending disputes / leave / absence requests, and the data-readiness decision.

    . /etc/jade-hr-sync.env && python3 payroll_eve_check.py [--dry-run]
"""
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline"))
URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")


def _call(path, token=None, body=None):
    h = {"Content-Type": "application/json", "User-Agent": "jade-hr-payroll-eve/1"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(URL + path, json.dumps(body).encode() if body is not None else None, h, method="POST" if body is not None else "GET")
    return json.loads(urllib.request.urlopen(req, timeout=120).read())


def collect() -> dict:
    t = _call("/api/auth/login", body={"employee_code": os.environ["JADE_HR_USER"], "password": os.environ["JADE_HR_PASS"]})["access_token"]
    ctc = _call("/api/reports/ctc-as-per-salary", t)
    return {
        "no_salary": [f"{r.get('name')} ({r.get('employee_code')})" for r in ctc if float(r.get("ctc_monthly") or 0) <= 0],
        "disputes": len(_call("/api/disputes?status=pending", t)),
        "leave": len(_call("/api/leave-requests?status=pending", t)),
        "absence": len(_call("/api/absence-requests?status=pending", t)),
        "readiness": _call("/api/data-readiness", t).get("decision"),
    }


def build(d: dict) -> tuple[str, list[str]]:
    issues = []
    if d["no_salary"]:
        issues.append(f"{len(d['no_salary'])} active staff have no salary set, e.g. " + ", ".join(d["no_salary"][:5]))
    for k, label in (("disputes", "attendance disputes"), ("leave", "leave requests"), ("absence", "absence requests")):
        if d[k]:
            issues.append(f"{d[k]} pending {label}")
    if d["readiness"] not in ("ready", "ready_with_controls"):
        issues.append(f"data readiness is '{d['readiness']}'")
    return ("Payroll eve check: " + (f"{len(issues)} item(s) to clear" if issues else "all clear")), issues


def run(dry=False, collect_fn=None, send=None) -> str:
    subject, issues = build((collect_fn or collect)())
    if send is None:
        from hrpipe import alerts
        send = lambda s, t: alerts.send(s, t, dry_run=dry)  # noqa: E731
    send(subject, "\n".join(issues) or "Nothing blocking payroll.")
    return subject


if __name__ == "__main__":
    print(run(dry="--dry-run" in sys.argv))
