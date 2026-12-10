# console_smoke_check: is the console answering?

**Job:** Every 30 minutes call the key read endpoints (readiness, employees, disputes, leave, leave ledger, CTC report, absconding, selfie check-ins, permissions) with the service login. A 5xx or unreachable answer raises one alert per endpoint per day; 4xx (permission/data answers) are ignored. Read-only.
**Code:** `../../console_smoke_check.py`; job `console_smoke_check`; state `/var/lib/jade-hr-pipeline/smoke_check.json`
**Schedule (UTC):** every 30 minutes (window 25 min)
**Cost:** none (code only).

## Rules & failure behaviour
- An endpoint that heals is forgotten, so a later failure alerts again.
- Typical cause of a 503 "needs sql/..." is a migration not yet applied on the PRIMARY database (see `ops/ha/primary_*.sql`).
