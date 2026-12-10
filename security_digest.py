"""Weekly security digest (read-only). Reports who holds the powerful permissions and what changed since last week,
plus every console login (hr/accounts role). Alerts via WhatsApp (email fallback) through the pipeline alert channel.

    . /etc/jade-hr-sync.env && python3 security_digest.py [--dry-run]
"""
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline"))

URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
STATE = os.environ.get("SEC_DIGEST_STATE", "/var/lib/jade-hr-pipeline/security_digest.json")
SENSITIVE = ("roles.manage", "policy.manage", "employees.manage", "permissions.manage", "salary.edit")


def _call(path, token=None, body=None):
    h = {"Content-Type": "application/json", "User-Agent": "jade-hr-security-digest/1"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(URL + path, json.dumps(body).encode() if body is not None else None, h, method="POST" if body is not None else "GET")
    return json.loads(urllib.request.urlopen(req, timeout=120).read())


def collect() -> dict:
    tok = _call("/api/auth/login", body={"employee_code": os.environ["JADE_HR_USER"], "password": os.environ["JADE_HR_PASS"]})["access_token"]
    emps = _call("/api/employees?lite=true", tok)
    grants = _call("/api/permissions/overrides", tok)
    name = lambda e: f"{e.get('first_name', '')} {e.get('last_name', '')}".strip() + f" ({e.get('employee_code')})"  # noqa: E731
    console = sorted(name(e) + f" [{e.get('role')}]" for e in emps if e.get("role") in ("hr", "accounts") and e.get("is_active", True))
    holders = {}
    for g in grants:
        if g.get("permission_key") in SENSITIVE and g.get("granted"):
            e = g.get("hr_employees") or {}
            holders.setdefault(g["permission_key"], []).append(name(e))
    return {"console": console, "holders": {k: sorted(v) for k, v in holders.items()}}


def diff(prev: dict, cur: dict) -> list[str]:
    out = []
    for key in sorted(set(prev.get("holders", {})) | set(cur["holders"])):
        a, b = set(prev.get("holders", {}).get(key, [])), set(cur["holders"].get(key, []))
        out += [f"+ {key}: {x}" for x in sorted(b - a)] + [f"- {key}: {x}" for x in sorted(a - b)]
    out += [f"+ console login: {x}" for x in sorted(set(cur["console"]) - set(prev.get("console", [])))]
    out += [f"- console login: {x}" for x in sorted(set(prev.get("console", [])) - set(cur["console"]))]
    return out


def run(dry=False, collect_fn=None, send=None, now=None) -> str:
    cur = (collect_fn or collect)()
    try:
        prev = json.load(open(STATE))
    except (OSError, ValueError):
        prev = None
    changes = diff(prev, cur) if prev else []
    lines = [f"Console logins: {len(cur['console'])}"] + [f"  {x}" for x in cur["console"]]
    for k, v in cur["holders"].items():
        lines.append(f"{k}: {', '.join(v)}")
    lines.append("Changes since last week:" if prev else "First run: baseline stored.")
    lines += [f"  {c}" for c in changes] if changes else (["  none"] if prev else [])
    if send is None:
        from hrpipe import alerts
        send = lambda s, t: alerts.send(s, t, dry_run=dry)  # noqa: E731
    send("Weekly security digest" + (" - CHANGES" if changes else ""), "\n".join(lines))
    if not dry:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        json.dump(cur, open(STATE, "w"))
    return f"sent, {len(changes)} changes"


if __name__ == "__main__":
    print(run(dry="--dry-run" in sys.argv))
