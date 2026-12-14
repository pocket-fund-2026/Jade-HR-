# ops_summary: daily outage summary to Dev

**Job:** Send ONE short email to Dev (`SUMMARY_EMAIL` in /etc/hr-ha-monitor.env) with how many outages happened in the last 24 h and 7 days (SmartOffice unreachable, HR running on Supabase, office database/tunnel, app health, replication lag) and the current state. Dev no longer receives per-incident error emails.
**Routing rule:** needs a person now -> WhatsApp to Kabir (email fallback to Tina only); everything else -> this daily summary.
**Code:** `../../ops_summary.py`; job `ops_summary`. Sources: HA monitor log (`/var/log/hr-ha-monitor.log`) and the biometric sync log.
**Schedule (UTC):** 03:30 daily = 09:00 IST (window 6h). **Cost:** none (code only).
**Preview:** `python3 ops_summary.py --dry-run`
