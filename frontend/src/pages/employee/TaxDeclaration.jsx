import { useEffect, useState } from "react";

import api from "../../lib/api.js";
import { formatINR } from "../../lib/format.js";

function currentFinancialYear() {
  const today = new Date();
  const startYear = today.getMonth() + 1 >= 4 ? today.getFullYear() : today.getFullYear() - 1;
  return `${startYear}-${String(startYear + 1).slice(2)}`;
}

const EMPTY = {
  financial_year: currentFinancialYear(),
  regime: "new",
  rent_paid_annual: 0,
  landlord_pan: "",
  section_80c: 0,
  section_80d: 0,
  home_loan_interest: 0,
  other_deductions: 0,
};

export default function TaxDeclaration() {
  const [form, setForm] = useState(EMPTY);
  const [projection, setProjection] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [saveError, setSaveError] = useState("");

  const load = () => {
    setLoading(true);
    api.get("/api/me/tax-declaration", { params: { financial_year: EMPTY.financial_year } })
      .then(({ data }) => setForm({ ...EMPTY, ...data }))
      .finally(() => setLoading(false));
  };

  useEffect(load, []);

  useEffect(() => {
    // Skip while `load()` is still in flight — otherwise this fires once
    // with the EMPTY placeholder values, then again the moment the real
    // declaration arrives, doubling this call on every visit.
    if (loading) return;
    api.get("/api/me/tax-projection", { params: { financial_year: form.financial_year } })
      .then(({ data }) => setProjection(data))
      .catch(() => setProjection(null));
  }, [loading, form.financial_year, form.regime, form.rent_paid_annual, form.section_80c, form.section_80d, form.home_loan_interest, form.other_deductions]);

  const setField = (k, v) => { setForm((f) => ({ ...f, [k]: v })); setSaved(false); setDirty(true); setSaveError(""); };

  const save = async () => {
    setSaving(true);
    setSaveError("");
    try {
      await api.put("/api/me/tax-declaration", form);
      setSaved(true);
      setDirty(false);
    } catch (err) {
      // Failures used to be silent, so people thought it had saved.
      setSaveError(err.response?.data?.detail || "Could not save — please try again.");
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <p className="text-ink/70"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>;

  const inputClass = "w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-3 min-h-[44px] text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

  return (
    <div className="max-w-2xl">
      <h2 className="font-display text-2xl text-ink mb-1">Tax declaration</h2>
      <p className="text-xs text-ink/70 font-nums mb-6">FY {form.financial_year} — determines the TDS deducted from your monthly payslip</p>

      <div className="bg-paper rounded-sm shadow-card p-6 space-y-5">
        <div>
          <p className="block text-xs font-semibold text-ink/70 mb-2" id="tax_regime_label">Tax regime</p>
          <div className="flex gap-4" role="radiogroup" aria-labelledby="tax_regime_label">
            <label className="flex items-center gap-2 min-h-[44px] text-sm text-ink cursor-pointer">
              <input type="radio" name="regime" checked={form.regime === "new"} onChange={() => setField("regime", "new")} className="accent-jade-600" />
              New Regime (default)
            </label>
            <label className="flex items-center gap-2 min-h-[44px] text-sm text-ink cursor-pointer">
              <input type="radio" name="regime" checked={form.regime === "old"} onChange={() => setField("regime", "old")} className="accent-jade-600" />
              Old regime
            </label>
          </div>
          <p className="text-[11px] text-ink/65 mt-1.5">New Regime has lower slab rates but no HRA/80C/80D/home-loan-interest deductions. Old Regime lets you claim those below, but at higher slab rates.</p>
        </div>

        {form.regime === "old" && (
          <div className="border-t border-ink/10 pt-5 space-y-4">
            <p className="text-xs font-semibold text-ochre-700">Old regime declarations</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label htmlFor="tax_rent" className="block text-xs font-semibold text-ink/70 mb-1.5">Annual Rent Paid (₹)</label>
                <input id="tax_rent" type="number" inputMode="numeric" className={inputClass} value={form.rent_paid_annual} onChange={(e) => setField("rent_paid_annual", Number(e.target.value))} />
              </div>
              <div>
                <label htmlFor="tax_pan" className="block text-xs font-semibold text-ink/70 mb-1.5">Landlord <abbr className="acr">PAN</abbr> (if rent &gt; ₹1L/yr)</label>
                <input id="tax_pan" autoCapitalize="characters" spellCheck={false} className={`${inputClass} font-nums`} value={form.landlord_pan} onChange={(e) => setField("landlord_pan", e.target.value)} />
              </div>
              <div>
                <label htmlFor="tax_80c" className="block text-xs font-semibold text-ink/70 mb-1.5">Section 80C (<abbr className="acr">PF</abbr>/ELSS/Insurance/PPF)</label>
                <input id="tax_80c" type="number" inputMode="numeric" className={inputClass} value={form.section_80c} onChange={(e) => setField("section_80c", Number(e.target.value))} />
                <p className="text-[11px] text-ink/65 mt-1">Capped at ₹1,50,000</p>
              </div>
              <div>
                <label htmlFor="tax_80d" className="block text-xs font-semibold text-ink/70 mb-1.5">Section 80D (Health Insurance)</label>
                <input id="tax_80d" type="number" inputMode="numeric" className={inputClass} value={form.section_80d} onChange={(e) => setField("section_80d", Number(e.target.value))} />
                <p className="text-[11px] text-ink/65 mt-1">Capped at ₹1,00,000</p>
              </div>
              <div>
                <label htmlFor="tax_hli" className="block text-xs font-semibold text-ink/70 mb-1.5">Home Loan Interest (Sec 24b)</label>
                <input id="tax_hli" type="number" inputMode="numeric" className={inputClass} value={form.home_loan_interest} onChange={(e) => setField("home_loan_interest", Number(e.target.value))} />
                <p className="text-[11px] text-ink/65 mt-1">Capped at ₹2,00,000 (self-occupied)</p>
              </div>
              <div>
                <label htmlFor="tax_other" className="block text-xs font-semibold text-ink/70 mb-1.5">Other deductions</label>
                <input id="tax_other" type="number" inputMode="numeric" className={inputClass} value={form.other_deductions} onChange={(e) => setField("other_deductions", Number(e.target.value))} />
                <p className="text-[11px] text-ink/65 mt-1">e.g. 80CCD(1B) NPS, 80E education loan interest</p>
              </div>
            </div>
          </div>
        )}

        {saveError && <p role="alert" className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5">{saveError}</p>}
        <div className="flex flex-col-reverse sm:flex-row sm:items-center sm:justify-end gap-3">
          <p className="text-xs sm:mr-auto" aria-live="polite">
            {saved
              ? <span className="text-jade-700 font-semibold">Saved. Your monthly TDS is worked out from this.</span>
              : dirty ? <span className="text-ochre-700">You have unsaved changes</span> : null}
          </p>
          <button
            onClick={save}
            disabled={saving}
            className="min-h-[44px] bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50 transition-colors"
          >
            {saving ? "Saving…" : "Save tax declaration"}
          </button>
        </div>
      </div>

      {projection && (
        <div className="bg-paper rounded-sm shadow-card p-6 mt-6">
          <p className="text-xs font-semibold text-ink/70 mb-4">Projected Tax (live preview)</p>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-4">
            <div>
              <p className="text-[11px] text-ink/70">Projected annual gross</p>
              <p className="font-nums text-ink font-semibold">{formatINR(projection.projected_annual_gross)}</p>
            </div>
            <div>
              <p className="text-[11px] text-ink/70">Taxable income</p>
              <p className="font-nums text-ink font-semibold">{formatINR(projection.taxable_income)}</p>
            </div>
            <div>
              <p className="text-[11px] text-ink/70">Annual Tax (incl. cess)</p>
              <p className="font-nums text-ink font-semibold">{formatINR(projection.annual_tax)}</p>
            </div>
            <div>
              <p className="text-[11px] text-ink/70">Months Remaining (FY)</p>
              <p className="font-nums text-ink font-semibold">{projection.months_remaining}</p>
            </div>
            <div className="col-span-2 sm:col-span-1">
              <p className="text-[11px] text-ink/70">Monthly <abbr className="acr">TDS</abbr></p>
              <p className="font-nums text-jade-700 font-semibold text-lg">{formatINR(projection.monthly_tds)}</p>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
