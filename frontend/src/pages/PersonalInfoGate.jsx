import { HeartPulse } from "lucide-react";
import { useMemo, useState } from "react";

import { useAuth } from "../lib/auth.jsx";
import api from "../lib/api.js";

// First-login steps, in the order App.jsx shows the gates. Each gate only
// appears once the ones before it are done, so earlier steps are always ticked.
function GateSteps({ current }) {
  const { user, policyAck, personalInfo } = useAuth();
  const steps = [
    { key: "policy", label: "Read the policy", done: !policyAck || policyAck.acknowledged },
    { key: "info", label: "Your details", done: !!personalInfo?.complete },
    { key: "password", label: "New password", done: !!user?.password_changed_by_employee },
  ];
  const idx = steps.findIndex((s) => s.key === current);
  return (
    <ol className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-3 text-[11px]" aria-label="Setup steps">
      {steps.map((s, i) => {
        const state = s.key === current ? "current" : i < idx || s.done ? "done" : "todo";
        return (
          <li key={s.key} className={`flex items-center gap-1.5 ${state === "current" ? "text-manila font-semibold" : state === "done" ? "text-manila/70" : "text-manila/45"}`}
            aria-current={state === "current" ? "step" : undefined}>
            <span className={`w-4 h-4 rounded-full flex items-center justify-center text-[9px] font-nums ${state === "current" ? "bg-manila text-ledger-800" : state === "done" ? "bg-jade-500 text-white" : "border border-manila/40"}`}>
              {state === "done" ? "✓" : i + 1}
            </span>
            {s.label}
          </li>
        );
      })}
    </ol>
  );
}

const BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-"];

// mother_name/spouse_name is intentionally NOT in here — exactly one of them
// is required, decided at render time by marital_status (see conditionalField below).
const SECTIONS = [
  {
    label: "Personal",
    fields: [
      { k: "gender", l: "Gender", t: "select", options: ["Male", "Female", "Other"] },
      { k: "date_of_birth", l: "Date of Birth", t: "date", ac: "bday" },
      { k: "marital_status", l: "Marital Status", t: "select", options: ["Single", "Married", "Divorced", "Widowed"] },
      { k: "father_name", l: "Father Name", t: "text" },
      // Mother Name / Spouse Name (whichever applies) is inserted here at
      // render time, right after Father Name — see conditionalField below.
      { k: "personal_email_id", l: "Personal Email", t: "email", ac: "email" },
      { k: "current_address", l: "Current Address", t: "textarea", ac: "street-address" },
    ],
  },
  {
    label: "Government IDs",
    fields: [
      { k: "aadhar_no", l: "Aadhar No", t: "text", im: "numeric", hint: "12 digits, as printed on the card" },
      { k: "pan_no", l: "PAN No", t: "text", caps: true, hint: "10 characters, e.g. ABCDE1234F" },
    ],
  },
  {
    label: "Bank Details",
    fields: [
      { k: "bank_name", l: "Bank Name", t: "text" },
      { k: "bank_account_no", l: "Bank Account No", t: "text", im: "numeric" },
      { k: "bank_ifsc", l: "Bank IFSC", t: "text", caps: true, hint: "11 characters, printed on your cheque book or passbook" },
    ],
  },
  {
    label: "Medical",
    fields: [
      { k: "blood_group", l: "Blood Group", t: "select", options: BLOOD_GROUPS },
      { k: "insurance", l: "Insurance", t: "text", placeholder: "Policy/provider details" },
    ],
  },
  {
    label: "Emergency Contacts",
    fields: [
      { k: "additional_contact_1_name", l: "Additional Contact 1 — Name", t: "text" },
      { k: "additional_contact_1_phone", l: "Additional Contact 1 — Phone", t: "text", im: "tel" },
      { k: "additional_contact_2_name", l: "Additional Contact 2 — Name", t: "text" },
      { k: "additional_contact_2_phone", l: "Additional Contact 2 — Phone", t: "text", im: "tel" },
    ],
  },
  {
    label: "Reporting Manager",
    // Optional (unlike every other section here) — HR matches this free-text
    // name/email to a real employee record afterward rather than it granting
    // anything on its own, so it's fine for it to stay blank meanwhile.
    fields: [
      { k: "reporting_to", l: "Reporting Manager Name", t: "text", optional: true },
      { k: "reporting_to_email", l: "Reporting Manager Email", t: "email", optional: true },
    ],
  },
];

const ALL_KEYS = SECTIONS.flatMap((s) => s.fields.map((f) => f.k));
const REQUIRED_KEYS = SECTIONS.flatMap((s) => s.fields.filter((f) => !f.optional).map((f) => f.k));

export default function PersonalInfoGate() {
  const { user, personalInfo, reloadPersonalInfo } = useAuth();
  const [form, setForm] = useState(() => {
    const initial = Object.fromEntries(ALL_KEYS.map((k) => [k, personalInfo?.[k] || ""]));
    initial.mother_name = personalInfo?.mother_name || "";
    initial.spouse_name = personalInfo?.spouse_name || "";
    return initial;
  });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const set = (k, v) => setForm((prev) => ({ ...prev, [k]: v }));

  // Exactly one of Mother Name / Spouse Name is required, chosen by the
  // marital status the employee is filling in right now (not the server's
  // stale copy), so the form updates live as they pick it.
  const conditionalField = useMemo(
    () => (form.marital_status === "Married"
      ? { k: "spouse_name", l: "Spouse Name" }
      : { k: "mother_name", l: "Mother Name" }),
    [form.marital_status],
  );

  const allFilled =
    REQUIRED_KEYS.every((k) => form[k]?.trim()) && form[conditionalField.k]?.trim();
  const requiredTotal = REQUIRED_KEYS.length + 1;
  const requiredDone = REQUIRED_KEYS.filter((k) => form[k]?.trim()).length + (form[conditionalField.k]?.trim() ? 1 : 0);
  const sectionKeys = (section) => [
    ...section.fields.filter((f) => !f.optional).map((f) => f.k),
    ...(section.fields.some((f) => f.k === "father_name") ? [conditionalField.k] : []),
  ];

  const submit = async (e) => {
    e.preventDefault();
    if (!allFilled) return;
    setSubmitting(true);
    setError("");
    try {
      // Only send the conditional field that actually applies — no point
      // writing a stray value into the other one.
      const { mother_name, spouse_name, ...rest } = form;
      const payload = { ...rest, [conditionalField.k]: form[conditionalField.k] };
      await api.put("/api/me/personal-info", payload);
      // Flips the gate in AuthProvider, letting the router through to the
      // console the user was originally headed for.
      await reloadPersonalInfo();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save your details — please try again.");
      setSubmitting(false);
    }
  };

  const fieldCls = "mt-1 w-full min-h-[44px] rounded-sm border border-ink/15 bg-manila/40 px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 focus:border-jade-500";

  const renderField = (f) => (
    <label key={f.k} className="block">
      <span className="text-sm font-medium text-ink">
        {f.l}
        {f.optional && <span className="font-normal text-ink/50"> (optional)</span>}
      </span>
      {f.hint && <span className="block text-[11px] text-ink/55">{f.hint}</span>}
      {f.t === "select" ? (
        <select
          value={form[f.k]}
          onChange={(e) => set(f.k, e.target.value)}
          required
          className={fieldCls}
        >
          <option value="" disabled>Select…</option>
          {f.options.map((o) => (
            <option key={o} value={o}>{o}</option>
          ))}
        </select>
      ) : f.t === "textarea" ? (
        <textarea
          value={form[f.k]}
          onChange={(e) => set(f.k, e.target.value)}
          required
          rows={2}
          autoComplete={f.ac}
          className={fieldCls}
        />
      ) : (
        <input
          type={f.t === "date" ? "date" : f.t === "email" ? "email" : "text"}
          value={form[f.k]}
          onChange={(e) => set(f.k, e.target.value)}
          placeholder={f.placeholder}
          required={!f.optional}
          autoComplete={f.ac}
          inputMode={f.im}
          autoCapitalize={f.caps ? "characters" : undefined}
          spellCheck={f.im || f.caps ? false : undefined}
          className={`${fieldCls}${f.im || f.caps ? " font-nums" : ""}`}
        />
      )}
    </label>
  );

  return (
    <div className="min-h-screen bg-manila flex flex-col">
      <header className="bg-ledger-800 text-manila px-5 sm:px-8 py-5">
        <div className="max-w-2xl mx-auto">
          <div className="flex items-center gap-2">
            <HeartPulse size={20} className="text-manila/80" />
            <h1 className="font-display text-xl sm:text-2xl">Personal information</h1>
          </div>
          <p className="text-sm text-manila/70 mt-1.5">
            {user?.name ? `${user.name}, before` : "Before"} you use the HR Console, please fill in your personal,
            ID, bank, medical and emergency contact details. This is required once and is stored on your employee record.
          </p>
          <GateSteps current="info" />
        </div>
      </header>

      <div className="flex-1 max-w-2xl w-full mx-auto px-5 sm:px-8 py-6">
        <form onSubmit={submit} className="bg-paper rounded-sm shadow-card p-5 space-y-6">
          {SECTIONS.map((section) => {
            const keys = sectionKeys(section);
            const filled = keys.filter((k) => form[k]?.trim()).length;
            return (
            <fieldset key={section.label} className="space-y-4 border-t border-ink/10 pt-4 first:border-0 first:pt-0">
              <legend className="w-full flex items-center justify-between gap-2 text-xs font-semibold text-ink/60">
                <span>{section.label}</span>
                {keys.length > 0 ? (
                  <span className={`font-nums font-normal ${filled === keys.length ? "text-jade-700" : "text-ink/50"}`}>
                    {filled === keys.length ? "✓ Complete" : `${filled} of ${keys.length}`}
                  </span>
                ) : <span className="font-normal text-ink/50">Optional</span>}
              </legend>
              {section.fields.map((f) => (
                <div key={f.k} className="space-y-4">
                  {renderField(f)}
                  {f.k === "father_name" && renderField({ ...conditionalField, t: "text" })}
                </div>
              ))}
            </fieldset>
            );
          })}

          {error && <p role="alert" className="text-sm text-rust-500">{error}</p>}
          <div className="sticky bottom-0 -mx-5 -mb-5 px-5 py-3 bg-paper border-t border-ink/10 flex flex-col sm:flex-row sm:items-center gap-3 rounded-b-sm">
          <div className="flex-1 min-w-0">
            <div className="h-1 rounded-sm bg-ink/[0.08] overflow-hidden" aria-hidden>
              <div className="h-full bg-jade-600 transition-all duration-300" style={{ width: `${Math.round((requiredDone / requiredTotal) * 100)}%` }} />
            </div>
            <p className="text-[11px] text-ink/60 mt-1 font-nums" aria-live="polite">
              {allFilled ? "All required details filled in." : `${requiredTotal - requiredDone} required field${requiredTotal - requiredDone === 1 ? "" : "s"} left`}
            </p>
          </div>
          <button
            type="submit"
            disabled={!allFilled || submitting}
            className="w-full sm:w-auto min-h-[44px] flex items-center justify-center gap-1.5 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-jade-700 disabled:opacity-40 transition-colors"
          >
            <HeartPulse size={15} />
            {submitting ? "Saving…" : "Save and continue"}
          </button>
          </div>
        </form>
      </div>
    </div>
  );
}
