import { ChevronDown, Wallet } from "lucide-react";
import { useState } from "react";

import api from "../lib/api.js";
import { useAuth } from "../lib/auth.jsx";
import RequestSheet, {
  ErrorNote, FilingAs, QuickPick, SectionLabel, SubmitRow, inputCls,
} from "./RequestSheet.jsx";

const MONTH_OPTIONS = [1, 2, 3, 6, 12];

// Same bottom-sheet shell as the other request forms. Name, code and
// department are shown as one "Filing as" line instead of three greyed-out
// boxes; they are still sent exactly as before.
export default function LoanRequestModal({ onClose, onSubmitted }) {
  const { user } = useAuth();
  const [amount, setAmount] = useState("");
  const [repaymentMonths, setRepaymentMonths] = useState(1);
  const [reason, setReason] = useState("");
  const [guarantorName, setGuarantorName] = useState("");
  const [guarantorEmployeeCode, setGuarantorEmployeeCode] = useState("");
  const [guarantorDetails, setGuarantorDetails] = useState("");
  const [pdcDetails, setPdcDetails] = useState("");
  const [showPdc, setShowPdc] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (Number(amount) <= 0) {
      setError("Amount must be greater than 0");
      return;
    }
    setBusy(true);
    try {
      await api.post("/api/me/loan-requests", {
        department: user?.department || "",
        amount: Number(amount),
        repayment_months: Number(repaymentMonths),
        reason,
        guarantor_name: guarantorName,
        guarantor_employee_code: guarantorEmployeeCode,
        guarantor_details: guarantorDetails,
        pdc_details: pdcDetails,
      });
      setDone(true);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not submit — try again");
    } finally {
      setBusy(false);
    }
  };

  const months = Number(repaymentMonths);

  return (
    <RequestSheet
      icon={Wallet}
      eyebrow="Salary advance"
      title="Loan request"
      onClose={onClose}
      progress={{ done: (Number(amount) > 0 ? 1 : 0) + (months > 0 ? 1 : 0) + (reason.trim() ? 1 : 0), total: 3 }}
      done={done && {
        title: "Your loan request is in",
        text: `₹${Number(amount).toLocaleString("en-IN")} over ${months} month${months === 1 ? "" : "s"}.`,
        next: [
          "HR reviews the request.",
          "You'll see the decision and any note under My requests.",
        ],
        onDone: onSubmitted,
      }}
      footer={<SubmitRow form="loan-form" onCancel={onClose} busy={busy} label="Submit loan request" />}
    >
      <form id="loan-form" onSubmit={submit}>
        <FilingAs person={user} extra={user?.department && <> · {user.department}</>} />

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-4">
          <div>
            <SectionLabel htmlFor="loan_amount" required>Amount (₹)</SectionLabel>
            <input id="loan_amount" type="number" inputMode="numeric" min="1" step="1" required
              className={`${inputCls} font-nums`} value={amount} onChange={(e) => setAmount(e.target.value)} />
          </div>
          <div>
            <SectionLabel htmlFor="loan_months" required>Repay over (months)</SectionLabel>
            <input id="loan_months" type="number" inputMode="numeric" min="1" step="1" required
              className={`${inputCls} font-nums`} value={repaymentMonths} onChange={(e) => setRepaymentMonths(e.target.value)} />
          </div>
        </div>
        <div className="mb-5 -mt-2">
          <QuickPick
            value={months}
            onPick={setRepaymentMonths}
            options={MONTH_OPTIONS.map((m) => ({ value: m, label: `${m} mo` }))}
          />
        </div>

        <SectionLabel htmlFor="loan_reason" required>Reason</SectionLabel>
        <textarea id="loan_reason" required rows={2} className={`${inputCls} mb-5`}
          value={reason} onChange={(e) => setReason(e.target.value)} />

        <fieldset className="rounded-sm border border-ink/10 p-3 space-y-3">
          <legend className="px-1 text-xs font-semibold text-ink/75">Guarantor</legend>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label htmlFor="loan_g_name" className="block text-[11px] text-ink/60 mb-1">Name</label>
              <input id="loan_g_name" className={inputCls} value={guarantorName} onChange={(e) => setGuarantorName(e.target.value)} />
            </div>
            <div>
              <label htmlFor="loan_g_code" className="block text-[11px] text-ink/60 mb-1">Employee code</label>
              <input id="loan_g_code" className={`${inputCls} font-nums`} value={guarantorEmployeeCode} onChange={(e) => setGuarantorEmployeeCode(e.target.value)} />
            </div>
          </div>
          <div>
            <label htmlFor="loan_g_details" className="block text-[11px] text-ink/60 mb-1">Department / contact</label>
            <input id="loan_g_details" className={inputCls} value={guarantorDetails} onChange={(e) => setGuarantorDetails(e.target.value)} />
          </div>
        </fieldset>

        <button type="button" onClick={() => setShowPdc((v) => !v)} aria-expanded={showPdc}
          className="flex items-center gap-1 min-h-[44px] mt-2 text-xs font-semibold text-jade-700 hover:underline">
          <ChevronDown size={14} className={`transition-transform ${showPdc ? "rotate-180" : ""}`} />
          {showPdc ? "Hide cheque security" : "Add PDC / cheque security details (optional)"}
        </button>
        {showPdc && (
          <div>
            <label htmlFor="loan_pdc" className="sr-only">PDC / cheque security details</label>
            <input id="loan_pdc" className={inputCls} placeholder="Cheque number, bank" value={pdcDetails} onChange={(e) => setPdcDetails(e.target.value)} />
          </div>
        )}

        <ErrorNote>{error}</ErrorNote>
      </form>
    </RequestSheet>
  );
}
