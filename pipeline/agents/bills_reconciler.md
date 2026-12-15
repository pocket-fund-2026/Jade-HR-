# bills_reconciler: bills reconciliation agent

**Job:** Audit every bill (vendor, employee, photoshoot) and tell a person only what needs a person. Read-only: it can alert, never change a bill.
**Code:** `../../bills_reconciler.py` (agent), `../../backend/invoice_audit.py` (rules), endpoint `GET /api/invoices/reconcile/audit`
**Schedule (UTC):** 04:30 daily (window 6h, 3 attempts, 15 min apart)
**Checks:** approval chain skipped (HOD / sign-off), paid without UTR or payer, duplicate UTR, duplicate bill, maker-checker breach, HOD inactive or no longer flagged, sign-off link missing, paid before approved, bank payment on an unpaid bill, amount differs from bank, bank payment with no bill (7+ days), paid but not on a bank line (7+ days).
**Alerts:** new error -> one WhatsApp to Kabir (email fallback); warnings -> Monday digest; fixed -> one all-clear. Never repeats an alert for a problem already reported.
**Fails safe:** an unreadable console or odd answer retries, then exits non-zero (pipeline alerts); it never reports "clean" on a failed read and leaves its state untouched.
**Cost:** none (code only).
