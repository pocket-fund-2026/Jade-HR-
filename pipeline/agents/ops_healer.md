# ops_healer: self-healing agent for the HR stack

**Job:** Probe SmartOffice (:92), stale biometric punches, Tina's WhatsApp bridge, bills, HR email failures, bill approvers and the approved-request integrity agent; raise lagging reference counters on Supabase. Heal what is fixable here (run the attendance backfill the moment SmartOffice returns). Send ONE consolidated alert per state change (max one per 15 min). Supabase is the only database: there is no second database to probe or fail over to.
**Never does:** re-pair WhatsApp (needs a terminal), touch the roster login (licence-limit lockouts), restart any service.
**Code:** `../../ops_healer.py`; job `ops_healer`; state `/var/lib/jade-hr-pipeline/ops_healer.json`
**Schedule (UTC):** every 5 minutes (window 4 min)
**Cost:** none (code only, no model).
**Run by hand:** `python3 ops_healer.py --dry-run`

- 2026-12-14: also alerts (once, plus a recovery note) if the approved-request integrity agent has not finished a run for 2 hours (state file age).
