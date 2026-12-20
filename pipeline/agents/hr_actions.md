# hr_actions: daily list of what still needs a person

**Job:** Email HR the few things that still need a person: AIP decisions with a prepared recommendation, and leave or disputes stuck with an approver; also escalates stuck leave to the approver's manager.
**Code:** `../../hr_actions_notify.py`; backend `POST /api/hr-actions/digest`; job `hr_actions` in `../hrpipe/config.py`
**Schedule (UTC):** 05:00 (window 6 h). Gate: attendance data fresh.
**Waits for (hand-off):** `attendance_synced` within 360 min.
**Sends:** one email. Result line `hr-actions: N items on <date>, emailed=...`.
**Cost:** none (code only).

## Rules & failure behaviour
- Applies nothing itself: it prepares and lists, a person clicks.
- Not idempotent for mail: retried only after a failed attempt (max 4, every 10 min). Off when mail is disabled.
