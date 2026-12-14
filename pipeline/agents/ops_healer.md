# ops_healer: self-healing agent for the HR stack

**Job:** Probe SmartOffice (:92), the office database through the tunnel, HA authority (Supabase `hr_ha.control`), nginx on this VPS and Tina's WhatsApp bridge. Heal what is fixable here (restart nginx; run the attendance backfill the moment SmartOffice returns). Send ONE consolidated alert per state change (max one per 15 min), including a "ready for failback" alert with the exact commands once the office DB has been healthy 60 min while HR still runs from Supabase.
**Never does:** run failback (takes HR offline, runs on the office server), re-pair WhatsApp (needs a terminal), touch the roster login (licence-limit lockouts).
**Code:** `../../ops_healer.py`; job `ops_healer`; state `/var/lib/jade-hr-pipeline/ops_healer.json`
**Schedule (UTC):** every 5 minutes (window 4 min)
**Cost:** none (code only, no model).
**Run by hand:** `python3 ops_healer.py --dry-run`

- 2026-12-14: also alerts (once, plus a recovery note) if the approved-request integrity agent has not finished a run for 2 hours (state file age).
