# payroll_eve_check: what would make payroll wrong or late

**Job:** On the 20th (cycle closes on the 22nd) list active staff with no salary, pending attendance disputes, leave and absence requests, and the data-readiness decision.
**Code:** `../../payroll_eve_check.py`; job `payroll_eve_check`
**Schedule (UTC):** 04:20 on the 20th (window 6 h)
**Console API:** read-only GETs (ctc report, disputes, leave-requests, absence-requests, data-readiness)
**Cost:** none. Applies nothing; a person clears the items.
