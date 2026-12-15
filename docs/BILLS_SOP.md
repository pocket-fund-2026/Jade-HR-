# Bills submission: where it is and how to use it

## Where it is
- **Employees:** HR console > **My bills** (left menu; `/employee/my-bills`, or `/admin/my-bills` for HR and Accounts logins).
- **HR / Accounts review:** **Invoices** (Payroll & Finance group). Employee bills carry an "Employee · name" tag; vendor invoices come from the public link `/invoices/submit`.

## The process
1. **Employee** opens My bills > Submit a bill. Fills: who the bill is from, amount (incl. tax), category, date, bill number (blank if the receipt has none), what it was for, and attaches the bill (PDF or clear photo, under 3 MB; photos are shrunk automatically).
2. **Automatic check** compares the amount and bill number with the document.
   - Everything matches: status **Awaiting approval**.
   - Photo or scan that cannot be read, no bill number, mismatch, or possible duplicate: status **With HR**, flagged for a person to look. The employee is never bounced.
3. **HR** opens the bill in Invoices, looks at the attachment and the flags, then **Verify** (if it was held) and **Approve** or **Reject** (a reason is required to reject).
4. **Accounts** pays approved bills and marks them **Paid** with the payment reference. Bank-statement reconcile matches payments to bills.
5. **Emails:** the employee gets one when the bill is received, approved, rejected (with the reason) and paid (with the reference). HR gets one per new bill.
6. **Chaser** (daily, Mon-Sat): HR is emailed bills waiting 2+ days for review; Accounts is emailed approved bills unpaid 5+ days.

Every step is written to the bill's audit trail with who did it.

## Do
- Attach the original bill, clear and fully in frame (all four edges, amount and bill number visible).
- Type the amount exactly as on the bill, including tax.
- Pick the right category and say what the bill was for (client, event, route).
- Submit within a week of the bill date.
- Check the reference number and follow status under My bills.

## Don't
- Don't submit the same bill twice (it is flagged and HR will question it). If you need to correct one, ask HR to reject it, then resubmit.
- Don't submit personal expenses, or bills with no business purpose.
- Don't split one bill into several smaller ones.
- Don't edit, crop out or alter a bill.
- Don't upload card slips or UPI screenshots as the bill; upload the actual bill or invoice.

## HR checklist when approving
- Does the document match the amount, date and merchant?
- Is it business-related and within policy for the category?
- Was it flagged as a possible duplicate? Check the other bill.
- Reject with a clear reason so the employee can fix it. Payment stays with Accounts.

## Who can do what
| Action | Role |
| --- | --- |
| Submit a bill, see own bills | Every employee |
| View, verify, approve, reject | HR (needs sql/105 applied) and Accounts |
| Mark paid, bank reconcile | Accounts only |

## Test plan before going live
1. Submit a clean PDF bill: expect "Awaiting approval" and two emails (employee, HR).
2. Submit a phone photo with no bill number: expect "With HR", no rejection.
3. Submit the same bill again: expect a duplicate flag.
4. HR approves one and rejects one (with reason): check both emails.
5. Accounts marks one paid: check the employee's My bills shows the payment reference.
6. Log in as a second employee: confirm they cannot see the first employee's bills.

## Vendor bills: the HOD chain (from 2026-12-14)

Vendors use the public link (`/invoices/submit`) and **must pick the department head** who will approve the bill. Only that HOD, HR and Accounts can see it.

1. **Verification** (automatic, or HR by hand if the file is unreadable).
2. **HOD approves** under *Bills to approve*. A rejection needs a reason and the vendor is emailed it.
3. **Accounts approves** under *Invoices*. Not possible before the HOD.
4. **Final sign-off** by the final approver (Nehal sir) from the emailed one-time link. Not possible before Accounts.
5. **Accounts pays** and must enter the **UTR**. Not possible before the sign-off. The vendor sees the UTR on the tracking page.

Submission date, each approval date and the days from submission to final approval show on the invoice and on the vendor's tracking page.

**Reminders (daily, bills_chaser):** each holder is emailed about bills waiting 2+ days (the HOD, Accounts, the final approver); Accounts is also told about fully approved bills unpaid for 5+ days. HR is not nagged about bills only a HOD can move.

**Setup the admin must keep right**
- A person only appears in the vendor dropdown if **Head of Department** is ticked on their employee record.
- The final approver's email: set `INVOICE_FINAL_APPROVER_EMAIL`, otherwise the active employee whose first name is Nehal is used, otherwise the Accounts address.
- Employee reimbursement bills do not use the HOD chain (HR approves, Accounts pays).

## Safeguards (from 2026-12-15)
- Files are checked by their real contents: only genuine PDF/PNG/JPG/WEBP are accepted, whatever the file is named.
- One uploaded file can belong to one bill only.
- Nobody approves, pays or reconciles their own bill. The HOD cannot also give the Accounts approval on the same bill.
- Marking a vendor bill paid, by the Pay button or by bank reconciliation, needs the final sign-off and a UTR.
- Employee and photoshoot bills never appear on the public vendor tracking page.
- **bills_reconciler** (daily, read-only) audits every bill and alerts Kabir on WhatsApp about any new problem; warnings come in a Monday digest. It cannot change a bill.

## Tracking and the final approver (from 2026-12-15)
- **Vendors** follow a bill on the submission page ("Track an invoice"): reference number plus the email used. It shows the steps (Submitted, Verified, department head, Accounts, final sign-off, Paid) with dates, and the UTR once paid. The vendor is emailed at each approval, and the first email carries a link that opens the tracking page already filled in.
- **Final approver (Nehal sir)** can give the sign-off two ways: the emailed link, or by logging in and opening **Bills to approve > Waiting for your final sign-off**. Both do the same thing and are logged. He cannot also give the Accounts approval on a bill, and cannot sign off one he approved at an earlier step.

- **Wrong HOD picked?** HR or Accounts open the invoice and use *Wrong department head? Send it to another one* (only before a HOD has decided). The new HOD is emailed and the move is in the audit trail.
- The vendor form's HOD list shows each HOD's department and store/office so the right person is easy to pick.
