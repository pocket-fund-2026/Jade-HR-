# ops_summary: daily outage summary to Dev

**Job:** Send ONE short email to Dev (`SUMMARY_EMAIL` in the alert env file) with how many outages happened in the last 24 h and 7 days (SmartOffice biometric pull failing) and the current state. Dev no longer receives per-incident error emails.
**Routing rule:** needs a person now -> WhatsApp to Kabir (email fallback to Tina only); everything else -> this daily summary.
**Code:** `../../ops_summary.py`; job `ops_summary`. Source: the biometric sync log.
**Schedule (UTC):** 03:30 daily = 09:00 IST (window 6h). **Cost:** none (code only).
**Preview:** `python3 ops_summary.py --dry-run`
