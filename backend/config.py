import os
from datetime import timedelta, timezone

from dotenv import load_dotenv

load_dotenv()

# All Jade locations are in India. SmartOffice punch timestamps and admin
# time-entry are both IST wall-clock — stored converted to true UTC in the
# DB, converted back for display.
IST = timezone(timedelta(hours=5, minutes=30))

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_SERVICE_KEY = os.environ["SUPABASE_SERVICE_KEY"]

JWT_SECRET = os.environ["JWT_SECRET"]
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days

ALLOWED_ORIGINS = os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173").split(",")

# The session cookie must be Secure in production (HTTPS-only, via Vercel). Local
# dev talks to the backend over plain http through the vite proxy, so only there
# set COOKIE_SECURE=false in backend/.env — never in a deployed environment.
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "true").lower() != "false"

# Used by biometric_sync.py to authenticate against /api/biometric/ingest
BIOMETRIC_SYNC_SECRET = os.environ.get("BIOMETRIC_SYNC_SECRET", "")

# jade-careers' own admin API (separate Express+SQLite app, /root/jade-careers)
# — routers/careers.py proxies to it so the Careers admin console lives inside
# JADE HR instead of behind its own separate login. Reachable at this VPS's
# public IP:port (the same address jade-careers' own Vercel frontend proxies
# to, per its build.sh) since this backend also runs as Vercel serverless and
# can't reach the VPS's localhost. CAREERS_JWT_SECRET must match
# /etc/jade-careers.env's JWT_SECRET so tokens minted here verify there.
CAREERS_API_BASE = os.environ.get("CAREERS_API_BASE", "http://167.233.42.43:8893")
CAREERS_JWT_SECRET = os.environ.get("CAREERS_JWT_SECRET", "")

# SmartOffice device serial -> Jade location. Identified by cross-referencing
# employee codes per department (from the SmartOffice employee-master export)
# against which serial their punches actually land on.
SERIAL_TO_LOCATION = {
    "C2696422DF0E2832": "Madhu Estate, Mumbai",
    "C2684450831C3B32": "Pedder Road, Mumbai",
    "C26238441B160C2E": "Mehrauli (Ambawatta), Delhi",
    "C2600831C32B1034": "Emporio, Delhi",
    "C2625841D724172A": "Ahmedabad",
    # Second Pedder Road device (live from 20 Nov 2026): every known employee on it is Pedder Road staff.
    "JJA1262400582": "Pedder Road, Mumbai",
    # Kala Ghoda store ("Botawal Ground flr" in SmartOffice, live from 8 Dec 2026).
    "C26458A457301731": "Kala Ghoda, Mumbai",
}

# Devices whose punches are only taken for people already on the roster: an unknown code on them is ignored,
# never auto-created (JJA1262400582 also carries ~19 codes, 200xx, that are not in jade-hr).
# C26458A457301731 (Kala Ghoda) likewise carries many codes that are not in jade-hr.
NO_AUTO_PROVISION_SERIALS = {"JJA1262400582", "C26458A457301731"}

# Kolkata's team was removed from jade-hr on 2026-07-11 — its device serial
# must never ingest punches again (auto-provisioning would silently recreate
# blank employee stubs the next time this serial's data syncs). Enforced in
# routers/biometric.py's ingest() regardless of what biometric_sync.py sends.
EXCLUDED_SERIALS = {"CK5O223960664"}

# Named exceptions: JADE HR employees who punch on an excluded device. Only
# these exact codes pass; every other code on that device stays rejected.
# Per-device, because codes are reused across devices (Kolkata's "1" is not
# Ahmedabad's "1"), so "any active employee" would mix two people's punches.
# 14817 Surabhishah: on the JADE HR roster, punches only on the Kolkata
# device (HR, 24 Nov 2026).
EXCLUDED_SERIAL_ALLOWED_CODES = {"CK5O223960664": {"14817"}}
EXCLUDED_SERIAL_LABELS = {"CK5O223960664": "Kolkata"}


def serial_allowed(serial: str, employee_code: str) -> bool:
    if serial not in EXCLUDED_SERIALS:
        return True
    return employee_code in EXCLUDED_SERIAL_ALLOWED_CODES.get(serial, set())

# Exit form answers are confidential: only these people (employee codes, comma separated, e.g. the two named
# in the form) may read them in the console. Everyone else, HR and Accounts included, sees only that it was submitted.
EXIT_FORM_VIEWERS = {c.strip().lower() for c in os.environ.get("EXIT_FORM_VIEWERS", "").split(",") if c.strip()}
