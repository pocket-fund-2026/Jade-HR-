# so_watch: roster / SmartOffice health

**Job:** When the employee roster feed is older than 36 h, send one alert a day saying why (SmartOffice's own login message from the roster log). From 3 days before a Quarter Red Card day (23 Mar/Jun/Sep/Dec) it says the job will be held.
**Code:** `../../smartoffice_health_watch.py`; job `so_watch`; state `/var/lib/jade-hr-pipeline/so_watch.json`
**Schedule (UTC):** 04:30 daily (window 6 h)
**Console API:** `GET /api/data-readiness` (feed ages only)
**Cost:** none. It never logs in to SmartOffice, so it cannot cause a lockout.

## Rules & failure behaviour
- Known cause on 2026-12-10: SmartOffice licence limit ("Device count is exceeding then number of licensed employee"). Fix is with the vendor; afterwards run `employee_roster_sync.py` once with `ROSTER_FORCE=1` or edit `/etc/jade-hr-sync.env` to lift the 6 h login pause.
