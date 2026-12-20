# aip_enforce: Attendance Improvement Plan enforcement

**Job:** Start an AIP automatically at Red Card, flag a second late arrival on an active AIP, and email HR (and each affected reporting manager).
**Code:** `../../aip_enforce_notify.py`; backend `POST /api/late-policy/v3/aip/enforce`; job `aip_enforce` in `../hrpipe/config.py`
**Schedule (UTC):** 08:15 (window 6 h). Gate: attendance data fresh.
**Waits for (hand-off):** `attendance_synced` within 240 min.
**Sends:** email only when something started or was flagged. Result line `aip-enforce: N started, M flagged ...`.
**Cost:** none (code only).

## Rules & failure behaviour
- **Paused until 23 Dec 2026** (`AIP_ENFORCE_FROM`): the endpoint returns `paused_until` and changes nothing before that date, so the daily run is harmless.
- Not idempotent for mail: retried only after a failed attempt (max 6, every 10 min).
- Needs mail enabled (`MAIL_ENABLED`); without it the job is off.
