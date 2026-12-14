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
