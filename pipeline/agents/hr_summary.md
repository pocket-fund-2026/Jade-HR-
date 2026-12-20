# hr_summary: one summary of held routine mail

**Job:** Send HR ONE email listing the routine mails held back during the day (leave requests, digests, reminders). Urgent mail is never held.
**Code:** `../../hr_summary_notify.py`; backend `POST /api/hr-actions/summary`; job `hr_summary` in `../hrpipe/config.py`
**Schedule (UTC):** 12:00 (= 17:30 IST, window 6 h). No gate.
**Sends:** one email, none on a day when nothing was held. Result line `hr-summary: N held, emailed=...`.
**Cost:** none (code only).

## Rules & failure behaviour
- Not idempotent for mail: retried only after a failed attempt (max 4, every 10 min). Off when mail is disabled.
