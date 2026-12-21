import { X } from "lucide-react";
import { useState } from "react";

import api from "../lib/api.js";

// The JADE exit form (confidential: answers readable only by the named viewers, HR sees submitted/not). Three questions, mapped onto the existing
// hr_exit_interviews columns so no migration is needed:
//   reason_other              = the single biggest reason for leaving (required)
//   retention_insight         = what they would change about how the company works, and why
//   work_environment_feedback = anything else they want management to know
// `mandatory` (last working day reached, not yet submitted) removes every way out.

const inputCls =
  "w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

function Field({ label, id, required, children }) {
  return (
    <div>
      <label htmlFor={id} className="block text-xs font-semibold text-ink/70 mb-1.5">
        {label}{required && <span className="text-rust-500"> *</span>}
      </label>
      {children}
    </div>
  );
}

export default function ExitInterviewModal({ existing, employeeCode = "", lastWorkingDay = "", mandatory = false, onClose, onSubmitted }) {
  const [form, setForm] = useState(() => ({
    reason_other: existing?.reason_other || "",
    retention_insight: existing?.retention_insight || "",
    work_environment_feedback: existing?.work_environment_feedback || "",
  }));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const setField = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (!form.reason_other.trim()) {
      setError("Please tell us the single biggest reason for leaving.");
      return;
    }
    setBusy(true);
    try {
      await api.post("/api/me/exit-interview", form);
      onSubmitted();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not submit. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-ledger-900/60 flex items-center justify-center px-4 z-[200] overflow-y-auto py-8">
      <div className="bg-paper rounded-sm shadow-stamp w-full max-w-lg p-6 border-t-4 border-jade-500 relative my-auto">
        {!mandatory && (
          <button onClick={onClose} aria-label="Close" className="absolute top-4 right-4 text-ink/70 hover:text-ink transition-colors">
            <X size={18} />
          </button>
        )}
        <p className="text-xs font-semibold text-jade-600 mb-1">{mandatory ? "Your last working day" : "Before you go"}</p>
        <p className="font-display text-lg text-ink mb-1">JADE exit form</p>
        <p className="text-xs text-ink/70 mb-3">
          This is confidential. Only NVS and MNS see your answers. No one else does, including HR, your reporting
          manager or your department. This form asks for your employee code, because that is what matches it to your
          settlement file.
        </p>
        <p className="text-xs text-ink/70 mb-4">
          Nothing you write here affects your pay, your appraisal or your full and final settlement. The settlement is
          processed once this form is submitted, whatever you write in it.
        </p>
        <p className="text-xs font-semibold text-ink/70 mb-3">If you are leaving</p>
        {mandatory && (
          <p className="text-xs text-ink border-l-2 border-jade-500 pl-2.5 py-0.5 mb-4">
            It is your last working day. Please submit this form to continue.
          </p>
        )}

        <form onSubmit={submit} className="space-y-5">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Employee code" id="exit_code">
              <input id="exit_code" className={`${inputCls} opacity-70`} value={employeeCode} readOnly />
            </Field>
            <Field label="Last working day" id="exit_lwd">
              <input id="exit_lwd" className={`${inputCls} opacity-70`} value={lastWorkingDay} readOnly />
            </Field>
          </div>

          <Field label="What is the single biggest reason for leaving, in your words?" id="exit_reason" required>
            <textarea id="exit_reason" className={`${inputCls} min-h-[80px]`} value={form.reason_other}
              onChange={(e) => setField("reason_other", e.target.value)} />
          </Field>
          <Field label="What would you change about the way the company works, and why?" id="exit_change">
            <textarea id="exit_change" className={`${inputCls} min-h-[80px]`} value={form.retention_insight}
              onChange={(e) => setField("retention_insight", e.target.value)} />
          </Field>
          <Field label="Anything else you want management to know" id="exit_else">
            <textarea id="exit_else" className={`${inputCls} min-h-[80px]`} value={form.work_environment_feedback}
              onChange={(e) => setField("work_environment_feedback", e.target.value)} />
          </Field>

          {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5">{error}</p>}

          <div className="flex justify-end gap-4 pt-1">
            {!mandatory && <button type="button" onClick={onClose} className="text-sm text-ink/70 hover:text-ink px-2">Cancel</button>}
            <button
              type="submit"
              disabled={busy}
              className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50 transition-colors"
            >
              {busy ? "Submitting…" : existing ? "Save updated answers" : "Submit exit form"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
