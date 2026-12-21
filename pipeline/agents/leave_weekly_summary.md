# leave_weekly_summary: Friday leave summary for Nehal sir

**Job:** Email Nehal sir (a bills-only login) ONE summary of the leave applications AND attendance disputes made in the last 7 days by the people who report to him, with each one's status. Sent even when nobody applied.
**Code:** `../../leave_weekly_summary_notify.py`; job `leave_weekly_summary`
**Schedule (UTC):** 11:30 Friday = 5:00 PM IST (window 3h)
**Console API:** `POST /api/leave-reminders/weekly-summary`
**Waits for (hand-off):** nothing (time-driven)
**Sends (hand-off):** nothing (result `{sent, total, failed}` is recorded)
**Cost:** none (code only).

## Subagents
| subagent | what it does |
|---|---|
| summary runner | calls the endpoint; the console finds his team and sends the email |

## Rules & failure behaviour
- His login is bills-only: every other leave, WFH, dispute, absence and exit email to him is blocked in `email_service`; this one (kind `leave_weekly_summary`) is the exception.
- Sends email: retried only after a failed attempt.
