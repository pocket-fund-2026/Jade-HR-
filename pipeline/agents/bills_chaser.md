# bills_chaser: stuck-bills nudge

**Job:** Email HR the bills (vendor invoices and employee bills) waiting 2+ days for verification/approval, and Accounts the approved bills unpaid 5+ days. Sends nothing when nothing is stuck.
**Code:** `../../bills_chaser.py`; job `bills_chaser`; endpoint `POST /api/invoices/chase` (`?dry_run=true` previews)
**Schedule (UTC):** 05:00 Mon-Sat (window 6h)
**Cost:** none (code only).
