"""
JADE HR employee roster sync — all Jade retail/office locations.

Logs into the SmartOffice web UI (the API has no employee-master endpoint,
only punch logs), exports the company-wide employee master CSV, filters to
each known department (see DEPARTMENTS below), and reconciles against jade-hr:
  - updates real names on existing employees
  - deactivates anyone whose SmartOffice status isn't "Working" (resigned etc.)
  - creates employees who are Working but have no punch history yet

Requires Playwright + a Chromium binary (uses the system google-chrome).
Run as a cron job on this VPS (/etc/cron.d/jade-hr-sync). Salary fields
(Basic/HRA/Conveyance) aren't in SmartOffice at all — this never touches
them, they stay whatever an admin has set via the UI.

Manual usage:
  python employee_roster_sync.py             # full nightly reconcile
  python employee_roster_sync.py --new-only  # fast: create new joiners + heal placeholder names only
"""

import csv
import io
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from backend.initial_passwords import initial_employee_password

# HR-approved exact names (code -> full name). SmartOffice spellings differ, so
# the sync must never overwrite these (sheet supplied 2026-12-16).
_NAME_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "employee_name_overrides.json")
try:
    NAME_OVERRIDES = json.load(open(_NAME_FILE, encoding="utf-8"))
except (OSError, ValueError):
    NAME_OVERRIDES = {}


def _roster_name(code, smartoffice_name):
    return NAME_OVERRIDES.get(str(code)) or smartoffice_name

# ── CONFIG ────────────────────────────────────────────────────────────────

SMARTOFFICE_BASE = os.environ.get("SMARTOFFICE_BASE", "http://122.179.138.219:92")
SMARTOFFICE_WEB_USER = os.environ.get("SMARTOFFICE_WEB_USER", "")  # set via /etc/jade-hr-sync.env
SMARTOFFICE_WEB_PASS = os.environ.get("SMARTOFFICE_WEB_PASS", "")
# Client-side AES key/IV the SmartOffice login page uses to encrypt the
# password before POSTing (see Default.aspx's onSubmit() function).
_AES_KEY = b"absf1245mm12wsdf"
_AES_IV = b"absf1245mm12wsdf"

# SmartOffice department name -> (jade-hr location, password prefix).
# Keep in sync with backend/config.py's SERIAL_TO_LOCATION.
# "Kolkatta" was removed 2026-07-11 — its team was removed from jade-hr, so
# this must never sync/recreate Kolkata employees again.
DEPARTMENTS = {
    "Mumbai-Madhu Estate Staff": ("Madhu Estate, Mumbai", "Madhu"),
    "Mumbai Pedder Road": ("Pedder Road, Mumbai", "Jade"),
    "Delhi Mehrauli Store": ("Mehrauli (Ambawatta), Delhi", "Jade"),
    "Delhi Emporio Store": ("Emporio, Delhi", "Jade"),
    "Ahmedabad Retail Store": ("Ahmedabad", "Jade"),
}

JADE_HR_URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
JADE_HR_USER = os.environ.get("JADE_HR_USER", "")  # set via /etc/jade-hr-sync.env, not hardcoded
JADE_HR_PASS = os.environ.get("JADE_HR_PASS", "")

CHROME_PATH = os.environ.get("CHROME_PATH", "/usr/bin/google-chrome")


def _encrypt_password(plaintext: str) -> str:
    import base64

    padder = padding.PKCS7(128).padder()
    padded = padder.update(plaintext.encode("utf-8")) + padder.finalize()
    encryptor = Cipher(algorithms.AES(_AES_KEY), modes.CBC(_AES_IV)).encryptor()
    ct = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(ct).decode("ascii")


# After SmartOffice rejects the web login, stop retrying for a while: repeating a bad password every 10-15 minutes
# (roster sync + new-joiner pickup) is what locks the account, and nothing gets fixed by trying again.
LOGIN_BLOCK_FILE = os.environ.get("ROSTER_LOGIN_BLOCK_FILE", "/var/lib/jade-hr-pipeline/smartoffice_login_block")
LOGIN_BLOCK_HOURS = 6


def login_block_remaining_min(now: float | None = None) -> int:
    """Minutes left on the pause after a rejected SmartOffice login (0 = free to try). ROSTER_FORCE=1 ignores it."""
    import time
    if os.environ.get("ROSTER_FORCE") == "1":
        return 0
    try:
        blocked_at = float(open(LOGIN_BLOCK_FILE).read().strip())
    except (OSError, ValueError):
        return 0
    try:  # credentials edited after the failure: whoever fixed them wants it tried at once
        if os.path.getmtime(os.environ.get("ROSTER_ENV_FILE", "/etc/jade-hr-sync.env")) > blocked_at:
            return 0
    except OSError:
        pass
    left = blocked_at + LOGIN_BLOCK_HOURS * 3600 - (now if now is not None else time.time())
    return max(0, int(left // 60))


def _login_block_set(on: bool) -> None:
    import time
    try:
        if on:
            os.makedirs(os.path.dirname(LOGIN_BLOCK_FILE), exist_ok=True)
            with open(LOGIN_BLOCK_FILE, "w") as f:
                f.write(str(time.time()))
        elif os.path.exists(LOGIN_BLOCK_FILE):
            os.remove(LOGIN_BLOCK_FILE)
    except OSError:
        pass


def export_employee_master_csv() -> str:
    """Logs into SmartOffice and returns the raw CSV text of the employee export."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=CHROME_PATH)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()
        popups = []  # SmartOffice reports login problems (licence limit, bad password) only in an alert() popup
        page.on("dialog", lambda d: (popups.append(d.message.strip()), d.dismiss()))
        page.goto(f"{SMARTOFFICE_BASE}/Default.aspx", timeout=30000)
        page.fill("#txt_Login", SMARTOFFICE_WEB_USER)
        page.fill("#txt_Password", SMARTOFFICE_WEB_PASS)
        page.click("#btn_Login")
        page.wait_for_load_state("networkidle", timeout=30000)

        if "Default.aspx" in page.url:
            browser.close()
            said = "; ".join(m for m in popups if m)
            raise RuntimeError("SmartOffice web login failed: " + (f"SmartOffice says \"{said}\"" if said else "no message (check SMARTOFFICE_WEB_USER/PASS)"))

        with page.expect_download(timeout=30000) as download_info:
            try:
                page.goto(
                    f"{SMARTOFFICE_BASE}/ExportEmployeeDetails.aspx?ActionName=ExportEmployeeDetails",
                    timeout=30000,
                )
            except Exception:
                pass  # goto always raises for direct downloads — expected
        download = download_info.value
        path = download.path()
        with open(path, "r", encoding="utf-8-sig") as f:
            csv_text = f.read()
        browser.close()
        return csv_text


def _get_jade_hr_token() -> str:
    payload = json.dumps({"employee_code": JADE_HR_USER, "password": JADE_HR_PASS}).encode()
    req = urllib.request.Request(
        f"{JADE_HR_URL}/api/auth/login", data=payload, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())["access_token"]


def _api(token: str, method: str, path: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{JADE_HR_URL}{path}", data=data, method=method,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.status, json.loads(resp.read())


# A "Working" match resets this to 0; each consecutive miss increments it.
# Reaching this threshold means the employee_code has been completely absent
# from the SmartOffice export (not just marked resigned — that's the
# is_working PUT above) for that many consecutive nightly runs, so a single
# bad/truncated export can't wipe out real active employees.
REMOVED_FROM_BIOMETRICS_THRESHOLD = 2

# Guards on the destructive half of the sync (a person is deleted permanently, with payroll, leave and punches):
#  - the export must still contain at least this share of the people we already know from it (an empty, truncated or
#    wrong-page export would otherwise mark everybody missing);
#  - a missed day counts once per calendar day, however many times the job is retried that night;
#  - never delete more than MAX_DELETES_PER_RUN people in one run.
MIN_EXPORT_MATCH_SHARE = 0.9
MAX_DELETES_PER_RUN = 3
STREAK_DAY_FILE = os.environ.get("ROSTER_STREAK_DAY_FILE", "/var/lib/jade-hr-pipeline/roster_streak_day.txt")


def _streak_day_taken(today: str) -> bool:
    try:
        with open(STREAK_DAY_FILE) as f:
            return f.read().strip() == today
    except OSError:
        return False


def _streak_day_mark(today: str) -> None:
    try:
        os.makedirs(os.path.dirname(STREAK_DAY_FILE), exist_ok=True)
        with open(STREAK_DAY_FILE, "w") as f:
            f.write(today)
    except OSError:
        pass


def export_is_complete(existing_by_code: dict, tracked: dict) -> tuple[bool, str]:
    """Pure: does the export still look like the whole roster? Compared with the console employees we have matched before."""
    known = [c for c, e in existing_by_code.items() if e.get("role") == "employee" and e.get("roster_last_seen_at")]
    if len(known) < 10:
        return True, ""
    present = sum(1 for c in known if c in tracked)
    if present < MIN_EXPORT_MATCH_SHARE * len(known):
        return False, f"export contains only {present} of {len(known)} known employees (< {int(MIN_EXPORT_MATCH_SHARE * 100)}%)"
    return True, ""

# Placeholder name biometric.py:_auto_provision_employees stamps on a bare
# record created from an employee's very first punch, before this script
# has ever seen their real name in the SmartOffice export.
AUTO_PROVISIONED_LAST_NAME = "(auto-added from biometric)"


def _normalize_name(name: str) -> str:
    return " ".join((name or "").strip().lower().split())


def _name_tokens(name: str) -> frozenset:
    return frozenset(_normalize_name(name).split(" "))


def _match_onboarding_submission(pending_subs: list, matched_ids: set, full_name: str, location: str) -> str | None:
    """Finds the one pending onboarding submission (the new-joinee form,
    filled in before any employee_code exists) that describes this
    SmartOffice master row. Tries progressively looser tiers — exact
    name+location, then exact name regardless of location (the onboarding
    form's location dropdown and SmartOffice's department mapping don't
    always agree), then same name *tokens* regardless of order (covers
    "Last First" vs "First Last" and a dropped middle name) — but at every
    tier, a name that isn't uniquely identifying (0 or 2+ candidates) is
    left for HR to resolve manually in /admin/onboarding rather than
    guessing and cross-wiring one person's bank/Aadhaar details onto
    someone else's employee record."""
    unclaimed = [s for s in pending_subs if s["id"] not in matched_ids]
    norm_name = _normalize_name(full_name)

    tier1 = [s for s in unclaimed if _normalize_name(s.get("full_name")) == norm_name and s.get("place_of_work") == location]
    if len(tier1) == 1:
        return tier1[0]["id"]

    # Name-only matches (tiers 2 and 3) are left for HR unless ROSTER_AUTOLINK_LOOSE=1: the joining form is public, so a
    # form under someone else's name must not attach itself to a real employee record without a person confirming.
    if os.environ.get("ROSTER_AUTOLINK_LOOSE") != "1":
        return None

    tier2 = [s for s in unclaimed if _normalize_name(s.get("full_name")) == norm_name]
    if len(tier2) == 1:
        return tier2[0]["id"]

    tokens = _name_tokens(full_name)
    tier3 = [s for s in unclaimed if _name_tokens(s.get("full_name")) == tokens]
    if len(tier3) == 1:
        return tier3[0]["id"]

    return None


def _auto_resolve_onboarding(token: str, submission_id: str, employee_code: str) -> bool:
    status, _ = _api(token, "PUT", f"/api/onboarding/submissions/{submission_id}", {
        "action": "approve",
        "employee_code": employee_code,
        "admin_note": "Auto-resolved by nightly roster sync — matched by name",
    })
    return status == 200


def reconcile(csv_text: str, token: str, new_only: bool = False):
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    # employee_code -> (master row, location, password_prefix), across all known departments
    tracked = {}
    for r in rows:
        dept = DEPARTMENTS.get(r["Department"])
        if dept:
            tracked[r["EmployeeCode"].strip()] = (r, dept[0], dept[1])

    _, existing = _api(token, "GET", "/api/employees")
    existing_by_code = {e["employee_code"]: e for e in existing}

    try:
        _, pending_subs = _api(token, "GET", "/api/onboarding/submissions?status=pending")
    except Exception:
        pending_subs = []  # onboarding matching is best-effort — never block the roster sync on it
    matched_submission_ids = set()

    updated = deactivated = created = unmatched = permanently_deleted = onboarding_linked = 0
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    complete, why = export_is_complete(existing_by_code, tracked)
    count_misses = complete and not new_only and not _streak_day_taken(today)
    if not complete:
        print(f"  GUARD: {why}; no employee will be counted as missing or deleted in this run")
    elif not new_only and not count_misses:
        print("  GUARD: today's missed-roster count was already taken; not counting again")
    elif count_misses:
        _streak_day_mark(today)
    leaver_ids = []  # newly gone from the roster this run; HR gets one access-revocation email
    now_iso = datetime.now(timezone.utc).isoformat()

    for code, emp in existing_by_code.items():
        if code == JADE_HR_USER:
            continue
        entry = tracked.get(code)
        # new_only (frequent daytime run): only heal first-punch placeholder
        # names. Never touch deactivation or the missing-streak counter here —
        # that streak is meant to count *nightly* runs, not 30-min ones.
        if new_only and emp.get("last_name") != AUTO_PROVISIONED_LAST_NAME:
            continue
        if not entry:
            unmatched += 1
            # Only rank-and-file employees who've been confirmed present in a
            # past export are eligible — never console (hr/accounts) logins,
            # and never someone this sync has never actually matched (they
            # may simply not be a SmartOffice-tracked role at all).
            if count_misses and emp.get("role") == "employee" and emp.get("roster_last_seen_at"):
                streak = (emp.get("roster_unmatched_streak") or 0) + 1
                if streak >= REMOVED_FROM_BIOMETRICS_THRESHOLD and permanently_deleted >= MAX_DELETES_PER_RUN:
                    print(f"  GUARD: delete cap ({MAX_DELETES_PER_RUN}) reached; {emp.get('employee_code')} left for a person to review")
                elif streak >= REMOVED_FROM_BIOMETRICS_THRESHOLD:
                    # Alert first: once deleted there is no name left to put in the email.
                    if emp.get("is_active", True):
                        leaver_ids.append(emp["id"])
                    status, _ = _api(token, "DELETE", f"/api/employees/{emp['id']}/permanent")
                    if status == 200:
                        permanently_deleted += 1
                else:
                    _api(token, "PUT", f"/api/employees/{emp['id']}", {"roster_unmatched_streak": streak})
            continue
        master, location, _ = entry
        was_auto_provisioned = emp.get("last_name") == AUTO_PROVISIONED_LAST_NAME
        parts = _roster_name(code, master["EmployeeName"]).strip().split(" ", 1)
        first, last = parts[0], (parts[1] if len(parts) > 1 else "")
        is_working = master["Status"] == "Working"
        body = {
            "first_name": first, "last_name": last, "location": location,
            "roster_last_seen_at": now_iso, "roster_unmatched_streak": 0,
        }
        # One-way: SmartOffice may DEACTIVATE someone, but must never re-activate
        # them. HR deactivates ex-employees in jade-hr, and SmartOffice often still
        # lists them as "Working", so writing is_active=True here silently brought
        # them back every night. Rehires are re-activated by HR on purpose.
        if not is_working:
            body["is_active"] = False
        doj = master.get("DOJ", "")
        if doj and doj not in ("1900-01-01", "3000-01-01", ""):
            body["date_of_joining"] = doj
        status, _ = _api(token, "PUT", f"/api/employees/{emp['id']}", body)
        if status == 200:
            updated += 1
            if not is_working:
                deactivated += 1
                if emp.get("is_active", True):  # only the active -> not working change, once
                    leaver_ids.append(emp["id"])
            # This is the first time a real name has landed on this row — the
            # moment a biometric first-punch stub becomes matchable to a
            # pending onboarding submission.
            if was_auto_provisioned and is_working:
                sub_id = _match_onboarding_submission(
                    pending_subs, matched_submission_ids, master["EmployeeName"], location
                )
                if sub_id and _auto_resolve_onboarding(token, sub_id, code):
                    matched_submission_ids.add(sub_id)
                    onboarding_linked += 1

    existing_codes = set(existing_by_code.keys())
    # /api/employees hides inactive staff. A person SmartOffice still lists as "Working" but who is already an
    # inactive record here must NOT be re-created (that returns 409 and used to abort the whole sync). Reactivating
    # someone is an HR decision, never done by this job.
    try:
        _, all_emps = _api(token, "GET", "/api/employees?include_inactive=true")
        existing_codes |= {e["employee_code"] for e in all_emps}
    except Exception as e:
        print(f"  WARN: could not list inactive employees ({e}); relying on 409 handling", file=sys.stderr)
    try:   # third-party (service) staff are never employees: skip their codes
        _, service_codes = _api(token, "GET", "/api/service-staff/codes")
        service_codes = set(service_codes)
    except Exception as e:
        print(f"  WARN: could not list service-staff codes ({e}); relying on the SV prefix only", file=sys.stderr)
        service_codes = set()
    for code, (master, location, pw_prefix) in tracked.items():
        if master["Status"] != "Working" or code in existing_codes:
            continue
        if code in service_codes or (len(code) > 2 and code[:2].upper() == "SV" and code[2:].isdigit()):
            continue  # service staff, kept in the Service staff section
        if str(code).isdigit() and len(str(code)) <= 4:
            continue  # device test enrolment, not an employee
        parts = _roster_name(code, master["EmployeeName"]).strip().split(" ", 1)
        first, last = parts[0], (parts[1] if len(parts) > 1 else "")
        body = {
            "employee_code": code, "first_name": first, "last_name": last,
            "location": location, "role": "employee",
            # "Jade@<last 3 digits of employee code>" — the scheme HR
            # actually communicates to employees (2026-09-25 go-ahead).
            # Deliberately ignores pw_prefix/location and the old
            # "!2026" suffix from the previous scheme (both broke login
            # for anyone told the "Jade@xxx" version instead).
            "password": initial_employee_password(code),
        }
        doj = master.get("DOJ", "")
        if doj and doj not in ("1900-01-01", "3000-01-01", ""):
            body["date_of_joining"] = doj
        try:
            status, _ = _api(token, "POST", "/api/employees", body)
        except urllib.error.HTTPError as e:
            if e.code == 409:  # code or name already on file: skip this person, keep syncing the rest
                print(f"  SKIP create {code}: {e.read().decode()[:120]}", file=sys.stderr)
                continue
            raise
        if status == 200:
            created += 1
            sub_id = _match_onboarding_submission(
                pending_subs, matched_submission_ids, master["EmployeeName"], location
            )
            if sub_id and _auto_resolve_onboarding(token, sub_id, code):
                matched_submission_ids.add(sub_id)
                onboarding_linked += 1

    leaver_alert_sent = False
    if leaver_ids:
        try:
            _, res = _api(token, "POST", "/api/exit-records/leaver-alert", {"employee_ids": leaver_ids})
            leaver_alert_sent = bool(res.get("emailed"))
        except Exception as e:  # never fail the sync because the alert failed
            print(f"leaver alert failed: {e}", file=sys.stderr)

    return {
        "leavers": len(leaver_ids), "leaver_alert_sent": leaver_alert_sent,
        "updated": updated, "deactivated": deactivated, "created": created,
        "unmatched": unmatched, "permanently_deleted": permanently_deleted,
        "onboarding_linked": onboarding_linked,
    }


def main():
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] JADE HR roster sync starting")
    missing = [
        n for n, v in [
            ("SMARTOFFICE_WEB_USER", SMARTOFFICE_WEB_USER), ("SMARTOFFICE_WEB_PASS", SMARTOFFICE_WEB_PASS),
            ("JADE_HR_USER", JADE_HR_USER), ("JADE_HR_PASS", JADE_HR_PASS),
        ] if not v
    ]
    if missing:
        print(f"ERROR: missing env vars (see /etc/jade-hr-sync.env): {', '.join(missing)}", file=sys.stderr)
        sys.exit(1)
    wait = login_block_remaining_min()
    if wait:
        print(f"ERROR exporting from SmartOffice: SmartOffice web login failed earlier; paused for {wait} more min (see the first "
              f"failure above for SmartOffice's own message). Once it is fixed, run once with ROSTER_FORCE=1 or edit /etc/jade-hr-sync.env.", file=sys.stderr)
        sys.exit(1)
    try:
        csv_text = export_employee_master_csv()
        _login_block_set(False)
    except Exception as e:
        if "web login failed" in str(e):
            _login_block_set(True)
        print(f"ERROR exporting from SmartOffice: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        token = _get_jade_hr_token()
    except Exception as e:
        print(f"ERROR logging into jade-hr: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        result = reconcile(csv_text, token, new_only="--new-only" in sys.argv)
    except urllib.error.HTTPError as e:
        print(f"ERROR reconciling: {e.code} {e.read().decode()[:300]}", file=sys.stderr)
        sys.exit(1)

    print(f"  Updated: {result['updated']} (of which deactivated: {result['deactivated']})")
    print(f"  Created: {result['created']}")
    print(f"  Unmatched (not found in any tracked department's master): {result['unmatched']}")
    print(f"  Permanently deleted (missing {REMOVED_FROM_BIOMETRICS_THRESHOLD}+ consecutive runs): {result['permanently_deleted']}")
    print(f"  Onboarding submissions auto-resolved (matched by name + location): {result['onboarding_linked']}")
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] Roster sync complete")


if __name__ == "__main__":
    main()
