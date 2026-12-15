"""bills_reconciler: the bills reconciliation agent (pipeline job, code only, READ-ONLY).

Once a day it asks the console for the integrity audit of every bill (GET /api/invoices/reconcile/audit) and tells a person only what
needs a person:
  - a NEW error (approval chain skipped, paid without UTR, duplicate UTR, maker-checker breach, HOD gone, ...) -> one WhatsApp alert now;
  - warnings (paid but not on a bank line, amount differs, unmatched bank payment, possible duplicate) -> in the Monday digest;
  - everything fixed -> one all-clear.
It never marks anything paid, never changes a bill, never emails vendors or staff: it can only alert, so it cannot break the money flow.
If the console cannot be read it retries, then exits non-zero (the pipeline retries and alerts); it never reports "all clear" on a failed read.

    . /etc/jade-hr-sync.env && python3 bills_reconciler.py [--dry-run]
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline"))

URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
STATE = os.environ.get("BILLS_RECON_STATE", "/var/lib/jade-hr-pipeline/bills_reconciler.json")
MAX_LINES = 15


def _call(path, token=None, body=None, tries=3):
    h = {"Content-Type": "application/json", "User-Agent": "jade-hr-bills-reconciler/1"}
    if token:
        h["Authorization"] = "Bearer " + token
    err = None
    for i in range(tries):
        try:
            req = urllib.request.Request(URL + path, json.dumps(body).encode() if body is not None else None, h, method="POST" if body is not None else "GET")
            return json.loads(urllib.request.urlopen(req, timeout=120).read())
        except urllib.error.HTTPError as e:
            err = e
            if e.code < 500:           # 4xx will not fix itself on retry
                break
        except Exception as e:         # network blips, timeouts
            err = e
        time.sleep(3 * (i + 1))
    raise RuntimeError(f"{path}: {type(err).__name__} {str(err)[:120]}")


def _load():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {"errors": [], "had_problems": False, "digest_week": None}


def _save(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    json.dump(st, open(tmp, "w"))
    os.replace(tmp, STATE)


def _lines(findings):
    out = [f"- {f['text']}" for f in findings[:MAX_LINES]]
    if len(findings) > MAX_LINES:
        out.append(f"- ...and {len(findings) - MAX_LINES} more (see Invoices > Reconcile in the HR console)")
    return "\n".join(out)


def decide(state: dict, report: dict, today: date) -> tuple[list[tuple[str, str]], dict]:
    """Pure. -> ([(subject, text)], new_state). Alerts on NEW errors only, one all-clear, warnings once a week (Monday)."""
    findings = report["findings"]
    errors = [f for f in findings if f["severity"] == "error"]
    warns = [f for f in findings if f["severity"] == "warn"]
    known = set(state.get("errors", []))
    new_errors = [f for f in errors if f["key"] not in known]
    msgs: list[tuple[str, str]] = []
    if new_errors:
        msgs.append((f"Bills: {len(new_errors)} new problem(s) need a person",
                     _lines(new_errors) + (f"\n\n{len(errors)} open in total." if len(errors) > len(new_errors) else "")))
    week = today.isocalendar()[:2]
    week_key = f"{week[0]}-{week[1]}"
    if today.weekday() == 0 and warns and state.get("digest_week") != week_key:
        msgs.append((f"Bills weekly check: {len(warns)} item(s) to tidy", _lines(warns)))
        state = {**state, "digest_week": week_key}
    problems = bool(errors)
    if not problems and state.get("had_problems"):
        msgs.append(("Bills: earlier problems are resolved", "Every bill problem reported before has been fixed. The audit is clean."))
    return msgs, {**state, "errors": sorted(f["key"] for f in errors), "had_problems": problems}


def run(dry=False, send=None, today=None, fetch=None) -> str:
    today = today or date.today()
    if fetch is None:
        user, pw = os.environ.get("JADE_HR_USER", ""), os.environ.get("JADE_HR_PASS", "")
        if not user or not pw:
            raise RuntimeError("JADE_HR_USER / JADE_HR_PASS not set (see /etc/jade-hr-sync.env)")
        tok = _call("/api/auth/login", body={"employee_code": user, "password": pw})["access_token"]
        fetch = lambda: _call("/api/invoices/reconcile/audit", tok)  # noqa: E731
    if send is None:
        from hrpipe import alerts
        send = lambda s, t: alerts.send(s, t, dry_run=dry)  # noqa: E731
    report = fetch()
    if not isinstance(report, dict) or "findings" not in report:
        raise RuntimeError("audit returned an unexpected answer")
    st = _load()
    msgs, new_state = decide(st, report, today)
    for subject, text in msgs:
        send(subject, text)
    if not dry:
        _save(new_state)
    c = report.get("checked", {})
    return (f"bills_reconciler: {c.get('bills', '?')} bills, {c.get('bank_payments', '?')} bank payments checked, "
            f"{report.get('errors', 0)} errors, {report.get('warnings', 0)} warnings, {len(msgs)} alert(s){' (dry run)' if dry else ''}")


if __name__ == "__main__":
    try:
        print(run(dry="--dry-run" in sys.argv), flush=True)
    except Exception as e:
        print(f"bills_reconciler FAILED: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
