# arrears_auto

**Does:** for CLOSED pay cycles. (1) The night after a cycle closes it freezes what was paid (`hr_payroll_baseline`: paid days and day rate per employee, never overwritten). (2) Every night it recalculates the last three closed cycles and, for anyone who now has MORE paid days than were paid, raises a PENDING arrear (reason attendance_correction, tagged `[AUTO-CYCLE yyyy-mm]`) for the next open cycle.
**Never:** approves or pays anything; deducts anything (fewer paid days is only listed in the log for a person to review); raises the same money twice; raises again after Accounts cancelled one.
**Code only, no model.** **Slot:** 20:40 UTC (02:10 IST). **Code:** `arrears_auto_job.py`; backend `POST /api/arrears/auto/baseline`, `POST /api/arrears/auto/scan?dry_run=`, `backend/arrears_auto.py`.
**Needs:** sql/119 applied. Nov 2026 baseline was seeded from the code live on 19 Dec (source `seed_19dec_code`); from 23 Dec each cycle is baselined by the job itself (source `cycle_close`).
