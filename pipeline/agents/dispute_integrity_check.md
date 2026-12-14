# dispute_integrity_check: approved requests must show in attendance, for every employee

**Why it exists:** On 14 Dec 2026 Jagdish's approved disputes still read "absent" in the console. Two causes sat behind one symptom: (1) disputes filed after their pay cycle closed are paid as arrears and, by design, never change the closed cycle's attendance; (2) disputes filed 12 Dec were simply still pending. Nobody could tell which from the screen. This agent makes the question answerable for everyone, all the time.

**Job:** Works through the roster slowly, all day. Every 30 minutes it checks the NEXT few employees (about roster/48, so ~2-3 people) using a rotating cursor in its state file, and remembers each person's last result. A full pass over everyone with an approved dispute or approved paid leave in the last 45 days therefore takes about 24 hours and never hits the console with a burst of calls. For each person it reads their attendance the way the console reads it and confirms no approved day reads "absent". Also lists requests that nobody has decided for 3+ days. `--full` checks everyone in one go (by hand, takes ~15 min).
**Code:** `../../dispute_integrity_check.py`; job `dispute_integrity_check`; state `/var/lib/jade-hr-pipeline/dispute_integrity.json`; tests `../tests/test_dispute_integrity.py`
**Schedule (UTC):** every 30 minutes (window 25 min)
**Console API (read-only):** `GET /api/disputes`, `GET /api/leave-requests`, `GET /api/attendance/{employee_id}?from&to` (login as the sync user)
**Cost:** none (code only, no model). Run by hand: `. /etc/jade-hr-sync.env && python3 dispute_integrity_check.py --dry-run [--days 45]`

## What counts as a failure (each is one line in the alert)
| Case | Rule |
|---|---|
| Approved dispute | The day must not be `absent`. `present`, `half_day`, `weekoff`, `holiday` are all fine. |
| Approved paid leave | EVERY day from start to end (up to today, inside the window) must not be `absent`. Unpaid / LOP leave is skipped, it is meant to read absent. Reported as "reads ABSENT though approved leave (check Paid Leave balance)": by design, a Paid Leave day the PL ledger cannot cover (balance too low at that date) is paid as absent (`pl_engine.strip_uncovered_leave`), so this line usually means "no PL balance", sometimes a real miss. Counted in the run line ("N approved leave days not covered by PL balance"), NOT alerted: on 14 Dec 2026 all 41 such days were this by-design case. |
| Day missing | The attendance response has no row for a day that has an approval. |
| Unreadable employee | The attendance call errors for that person. Counted as a failure, never silently skipped. |
| Closed-cycle disputes | These go through the same check: the attendance view overlays them as present (paid as an arrear, note "Approved after the pay cycle closed"). If the overlay ever breaks, this agent catches it. |

## What it reports but does not call a failure
- Pending disputes and leave requests waiting 3+ days, as a count in the same message ("waiting for a decision"). This is the other reason a day stays absent: nobody approved it. A person has to decide; the agent never does.

## Alert rules
- Results persist per employee between runs; the failure set is the union of everyone's last result.
- One message to Kabir on WhatsApp (email fallback to Tina, through `hrpipe.alerts`), only when the SET of failures changes (hash). The same failures are not repeated every 30 minutes.
- One all-clear message when the set goes back to empty.
- Lists the first 25 failures with name, employee code, date and the approval behind it, then "and N more".

## What it never does
- Never writes to the HR system: no approving, no overrides, no arrears, no leave edits. Deciding a request moves pay and belongs to HR or the reporting manager.
- Never calls a model. Code only.
- Never reads payroll or changes a closed pay cycle.

## Known limits (so nobody assumes more than it checks)
- It cannot see the approver's chosen outcome for a dispute (`status_override`) through the API. If HR deliberately approves a dispute as "absent", that day is flagged. Rare; the line names the dispute id so a person can dismiss it by looking.
- Window is 45 days back. An approval older than that is not rechecked.
- It checks the attendance view, not the payslip. Payroll maths has its own tests (`backend/tests/test_payroll.py`).
- A day with an approved dispute AND a rejected-then-reapproved history is judged only on its current state.

## When it alerts, what to do
1. Open the named employee's attendance for that date.
2. If the day has a pending/approved arrear instead (closed cycle), check the overlay deployed (`late_dispute_approved` on the day) and the build is current.
3. If the approval saved but no override exists (`hr_attendance_overrides`) and the dispute was NOT filed after the cycle closed, that is a real bug in `_settle`: fix the cause, then re-save the override through `PUT /api/attendance-overrides/{employee_id}`.
4. Log the cause here under Change history.

## Change history
| Date | Change | Reason |
| --- | --- | --- |
| 2026-12-14 | Prevention at the source: Leave page now has Withdraw on Approved leave (PUT /leave-requests/{id}/withdraw, HR only, reason required, logged) and approving a Paid Leave warns when the PL ledger cannot cover it. | Ayesha Halim case: no way to undo an approved leave without a developer, and an uncovered PL approval was silent. |
| 2026-12-14 | Switched to a slow rotating pass (next ~roster/48 employees every 30 min). |  User: run slowly through each employee profile throughout the day. |
| 2026-12-14 | Built. | Approved disputes/leave showed as absent for Jagdish; no way to see it across the roster. |
