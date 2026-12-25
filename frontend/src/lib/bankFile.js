// Who goes into the salary bank transfer file. Shared so "mark as paid" never counts someone the file leaves out.
const byTransferMode = (r) => !r.payment_mode || r.payment_mode === "Bank Transfer";

// Why someone is not in the transfer file; an empty list means they are paid by it.
export function reasonsLeftOut(r, includeHeld) {
  if (r.calc_error) return ["Pay could not be calculated"];
  if (!byTransferMode(r)) return [`Paid by ${r.payment_mode}`];
  const reasons = [];
  if (r.total_payable < 0) reasons.push("Net pay is negative");
  else if (!(r.total_payable > 0)) reasons.push("Nothing to pay");
  const flag = (r.pay_checks || []).find((f) => f.key === "bank_details");
  if (flag) reasons.push(`Bank details: ${flag.detail}`);
  else if (!r.bank_account_no || !r.bank_ifsc) reasons.push("Bank details missing");
  if (r.salary_hold && !includeHeld) reasons.push("Salary on hold");
  return reasons;
}
