# celebrations: birthday and work-anniversary greetings

**Job:** Email each active employee (every location) whose birthday or work anniversary (1+ completed years) is today a warm note from Tina. One email per person per kind per day.
**Code:** `../../celebrations_notify.py`; job `celebrations`
**Schedule (UTC):** 03:30 daily = 09:00 IST (window 6h)
**Console API:** `POST /api/celebrations/send` (`?dry_run=true` previews, sends nothing)
**Waits for (hand-off):** nothing (time-driven)
**Sends (hand-off):** nothing (result `{birthdays, anniversaries, sent, already_sent, no_email, failed}` is recorded)
**Cost:** none (code only; the wording is templated, no model call).

## Subagents
| subagent | what it does |
|---|---|
| greeting runner | calls the endpoint; the console finds today's celebrants, writes each note and sends it through Tina's mailbox |

## Rules & failure behaviour
- Sends email, so it is retried only after a failed attempt. The endpoint also skips anyone already greeted today (hr_email_log), so a retry cannot double-send.
- Work email is used; personal email only when there is no work email. Employees with neither are counted as `no_email`, never guessed.
- 29 Feb birthdays/anniversaries are greeted on 28 Feb in non-leap years.
