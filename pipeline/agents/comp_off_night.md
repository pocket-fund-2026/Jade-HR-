# comp_off_night: late-night comp-off accrual

**Job:** Credit the comp-off earned by clocking out past midnight as soon as the night's punches are in (the same scan as `comp_off_accrual`, run early).
**Code:** `../../comp_off_accrual.py`; backend `POST /api/comp-off/accrual-scan`; job `comp_off_night` in `../hrpipe/config.py`
**Schedule (UTC):** 21:00 (= 02:30 IST, window 4 h). No gate.
**Sends:** nothing. Result line `comp-off accrual: N credited, M already on file`.
**Cost:** none (code only).

## Rules & failure behaviour
- Corporate non-OT staff who clock out after 12:00 AM earn 1 day from 20 Dec 2026 (12:30 AM before). OT-eligible staff earn none (they get OT); manual grants are refused for them too.
- Idempotent: the ledger is unique per employee and earned date, so re-runs and the 08:10 run never double-credit.
- Retried up to 4 times, 15 min apart.
