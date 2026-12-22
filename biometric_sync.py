"""
JADE HR biometric sync — all Jade retail/office locations.

Pulls punch logs from the SmartOffice biometric API and pushes them into
jade-hr via /api/biometric/ingest. Mirrors the pattern used by jade-tts's
biometric_relay.py. Runs as a cron job on this VPS (/etc/cron.d/jade-hr-sync).

The Madhu-Estate-specific API key SmartOffice showed us never authenticated
(confirmed rejected 5 different ways). This account's SmartOffice server is
shared across all Jade locations, so we use the same key jade-tts already
uses for Kolkata and filter to each location's device serial instead.
Locations covered by default (see DEVICE_SERIALS below): Madhu Estate,
Pedder Road, Mehrauli/Ambawatta, Emporio, Ahmedabad, Kolkata — identified by
cross-referencing employee codes per SmartOffice department against which
serial their punches land on (see backend/config.py's SERIAL_TO_LOCATION,
which must be kept in sync with this list).

Manual usage:
  python biometric_sync.py                          # last 7 days (default; a long SmartOffice outage is still backfilled)
  python biometric_sync.py 2026-07-01                # from date to today
  python biometric_sync.py 2026-07-01 2026-07-08      # specific range
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta

# ── CONFIG ────────────────────────────────────────────────────────────────

SMARTOFFICE_URL = os.environ.get(
    "SMARTOFFICE_URL", "http://122.179.138.219:92/api/v2/WebAPI/GetDeviceLogs"
)
# Account key lives in /etc/jade-hr-sync.env (SMARTOFFICE_API_KEY), never in the repo.
# The old shared key (120612...) was rotated by SmartOffice on/before 2026-12-16.
SMARTOFFICE_API_KEY = os.environ.get("SMARTOFFICE_API_KEY", "")
# Keep in sync with backend/config.py's SERIAL_TO_LOCATION.
# Kolkata's device serial (CK5O223960664) was removed 2026-07-11 — its team
# was removed from jade-hr and must never be re-synced (the ingest endpoint
# also hard-rejects it independently, in backend/config.py's EXCLUDED_SERIALS).
ALL_JADE_SERIALS = ",".join([
    "C2696422DF0E2832",  # Madhu Estate, Mumbai
    "C2684450831C3B32",  # Pedder Road, Mumbai
    "C26238441B160C2E",  # Mehrauli (Ambawatta), Delhi
    "C2600831C32B1034",  # Emporio, Delhi
    "C2625841D724172A",  # Ahmedabad
    "JJA1262400582",  # Pedder Road, 2nd device (from 20 Nov 2026); unknown codes on it are ignored server-side
    "C26458A457301731",  # Kala Ghoda ("Botawal Ground flr" in SmartOffice, from 8 Dec 2026); only active staff are pushed
])
# Keep in sync with backend/config.py's EXCLUDED_SERIAL_ALLOWED_CODES.
EXCLUDED_SERIAL_ALLOWED_CODES = {"CK5O223960664": {"14817"}}
DEVICE_SERIALS = set(filter(None, os.environ.get("DEVICE_SERIALS", ALL_JADE_SERIALS).split(",")))

JADE_HR_URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
JADE_HR_USER = os.environ.get("JADE_HR_USER", "")  # set via /etc/jade-hr-sync.env, not hardcoded
JADE_HR_PASS = os.environ.get("JADE_HR_PASS", "")

LOOKBACK_DAYS = 7

# Kala Ghoda staff re-enrolled under new device numbers after the Botawala 1st floor device stopped (28 Nov 2026);
# their HRMS records keep the 200xx codes. Device-scoped, because short numbers repeat across other devices.
CODE_ALIASES = {"201": "20001", "10004": "20002", "1005": "20004", "10012": "20006"}
ALIAS_SERIALS = {"C26458A457301731", "C2684450831C3B32"}


def _apply_aliases(records: list) -> list:
    out = []
    for r in records:
        code = str(r.get("EmployeeCode", "")).strip()
        if r.get("SerialNumber", "") in ALIAS_SERIALS and code in CODE_ALIASES:
            r = {**r, "EmployeeCode": CODE_ALIASES[code]}
        out.append(r)
    return out


# ── AUTH ──────────────────────────────────────────────────────────────────

def _get_token() -> str:
    payload = json.dumps({"employee_code": JADE_HR_USER, "password": JADE_HR_PASS}).encode()
    req = urllib.request.Request(
        f"{JADE_HR_URL}/api/auth/login",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())["access_token"]


def _active_codes(token: str) -> set:
    """Employee codes of everyone currently active in the jade-hr console (inactive staff are hidden by default)."""
    req = urllib.request.Request(f"{JADE_HR_URL}/api/employees", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        emps = json.loads(resp.read())
    return {str(e["employee_code"]).strip() for e in emps if e.get("is_active", True)}


def _service_codes(token: str) -> set:
    """Biometric codes of agency (service) staff registered in the Service staff section. Their punches are stored the
    same way as employees' so the Service staff page shows attendance; they are never turned into employees."""
    try:
        req = urllib.request.Request(f"{JADE_HR_URL}/api/service-staff/codes", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return {str(c).strip() for c in json.loads(resp.read())}
    except Exception as e:   # employees still sync; service staff catch up on the next run (7-day lookback)
        print(f"  WARN: could not read service-staff codes ({e})", file=sys.stderr)
        return set()


# ── FETCH ─────────────────────────────────────────────────────────────────

def _to_smartoffice_fmt(d: str) -> str:
    """Convert yyyy-MM-dd (or yyyy-MM-dd HH:MM:SS) to MM/dd/yyyy — what this
    SmartOffice server's GetDeviceLogs actually expects (confirmed by hand)."""
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(d, fmt).strftime("%m/%d/%Y")
        except ValueError:
            continue
    return d


def _fetch_punches(from_dt: str, to_dt: str) -> list:
    from_dt, to_dt = _to_smartoffice_fmt(from_dt), _to_smartoffice_fmt(to_dt)
    url = (
        f"{SMARTOFFICE_URL}"
        f"?APIKey={SMARTOFFICE_API_KEY}"
        f"&FromDate={urllib.parse.quote(from_dt)}"
        f"&ToDate={urllib.parse.quote(to_dt)}"
    )
    print(f"  Calling: {url.replace(SMARTOFFICE_API_KEY, '***') if SMARTOFFICE_API_KEY else url}")
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = json.loads(resp.read())
    if not isinstance(data, list):
        raise RuntimeError(f"Unexpected SmartOffice response: {data}")
    return data


# ── PUSH ──────────────────────────────────────────────────────────────────

def _push_punches(records: list, token: str) -> dict:
    payload = json.dumps(records).encode()
    req = urllib.request.Request(
        f"{JADE_HR_URL}/api/biometric/ingest",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())


# ── MAIN ──────────────────────────────────────────────────────────────────

def main():
    today = date.today()

    if len(sys.argv) == 3:
        from_date_str, to_date_str = sys.argv[1], sys.argv[2]
    elif len(sys.argv) == 2:
        from_date_str, to_date_str = sys.argv[1], str(today)
    else:
        from_date_str = str(today - timedelta(days=LOOKBACK_DAYS - 1))
        to_date_str = str(today)

    from_dt = f"{from_date_str} 00:00:00"
    to_dt = f"{to_date_str} 23:59:59"

    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] JADE HR biometric sync starting")
    print(f"  Date range: {from_dt} -> {to_dt}")

    if not SMARTOFFICE_API_KEY:
        print("ERROR: SMARTOFFICE_API_KEY not set (see /etc/jade-hr-sync.env)", file=sys.stderr)
        sys.exit(1)
    if not JADE_HR_USER or not JADE_HR_PASS:
        print("ERROR: JADE_HR_USER / JADE_HR_PASS not set (see /etc/jade-hr-sync.env)", file=sys.stderr)
        sys.exit(1)

    print("Fetching SmartOffice punch logs ...")
    try:
        records = _apply_aliases(_fetch_punches(from_dt, to_dt))
    except Exception as e:
        print(f"ERROR fetching from SmartOffice: {e}", file=sys.stderr)
        sys.exit(1)

    if DEVICE_SERIALS:
        records = [
            r for r in records
            if r.get("SerialNumber", "") in DEVICE_SERIALS
            # Named JADE HR employees who punch on an excluded device (the
            # ingest endpoint enforces the same list, see backend/config.py).
            or str(r.get("EmployeeCode", "")).strip() in EXCLUDED_SERIAL_ALLOWED_CODES.get(r.get("SerialNumber", ""), ())
        ]

    print(f"  Got {len(records)} records")
    if not records:
        print("Nothing to push.")
        return

    print("Authenticating with jade-hr ...")
    try:
        token = _get_token()
    except Exception as e:
        print(f"ERROR logging into jade-hr: {e}", file=sys.stderr)
        sys.exit(1)

    # Only live employees: punches for anyone not currently active in the console (deactivated, left,
    # absconded, or never created) are dropped here and never auto-provisioned. Fails closed: if the
    # active list cannot be read we stop rather than push everything.
    try:
        active = _active_codes(token)
    except Exception as e:
        print(f"ERROR reading active employees from jade-hr: {e}", file=sys.stderr)
        sys.exit(1)
    if not active:
        print("ERROR: jade-hr returned no active employees; refusing to push", file=sys.stderr)
        sys.exit(1)
    before = len(records)
    service = _service_codes(token)
    records = [r for r in records if str(r.get("EmployeeCode", "")).strip() in active | service]
    print(f"  Active-employee filter: kept {len(records)} of {before} (dropped {before - len(records)} for inactive/unknown codes; {len(service)} service-staff codes registered)")
    if not records:
        print("Nothing to push.")
        return

    for serial, count in Counter(r.get("SerialNumber", "unknown") for r in records).items():
        print(f"    Device {serial}: {count} punches")

    print(f"Pushing {len(records)} records to jade-hr ...")
    try:
        result = _push_punches(records, token)
    except urllib.error.HTTPError as e:
        print(f"ERROR pushing to jade-hr: {e.code} {e.read().decode()[:300]}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"ERROR pushing to jade-hr: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"  Done — inserted={result['inserted']}  skipped={result['skipped']}  total={result['total']}  auto_provisioned={result.get('auto_provisioned', 0)}")
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] Sync complete")


if __name__ == "__main__":
    main()
