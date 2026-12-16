import { useEffect, useState } from "react";

import api from "../lib/api.js";
import { friendlyError, withRetry } from "../lib/retry.js";
import { prepareUpload } from "../lib/upload.js";

const labelCls = "block text-xs font-semibold text-ink/70 mb-1.5";
const inputCls = "w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 focus:border-jade-500";
const EMPTY = { vendor_name: "", vendor_email: "", vendor_phone: "", invoice_number: "", amount: "", invoice_date: "", bill_details: "", hod_id: "" };

function Shell({ children }) {
  return (
    <div className="min-h-screen bg-ledger-900 relative overflow-hidden">
      <div className="pointer-events-none absolute inset-0 bg-ledger-weave" />
      <div className="relative max-w-2xl mx-auto px-4 py-12">
        <div className="text-center mb-8">
          <img src="/jade-logo.png" alt="" className="w-20 h-20 mx-auto mb-3" />
          <p className="font-display text-manila text-2xl">Submit an invoice</p>
          <p className="text-manila/60 text-sm mt-1">JADE Lifestyles India · vendor invoice submission</p>
          <a href="#track" className="inline-block mt-3 text-sm font-semibold text-manila underline underline-offset-2">Already submitted? Track your bill</a>
        </div>
        {children}
      </div>
    </div>
  );
}

const STAGE_DOT = { done: "bg-jade-600 text-white", current: "bg-ochre-500 text-white ring-2 ring-ochre-500/30", pending: "bg-ink/10 text-ink/40", stopped: "bg-rust-500 text-white" };

function Track({ initial }) {
  // The tracking link in the vendor's emails opens this page already filled in (?ref=...&email=...);
  // right after submitting, the reference and email just entered are used instead.
  const q = new URLSearchParams(typeof window !== "undefined" ? window.location.search : "");
  const [ref, setRef] = useState(initial?.ref ? String(initial.ref) : (q.get("ref") || ""));
  const [email, setEmail] = useState(initial?.email || q.get("email") || "");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const lookup = async (r, em) => {
    setError(""); setResult(null);
    try {
      const { data } = await api.get("/api/invoices/track", { params: { reference_no: String(r).trim(), email: em } });
      setResult(data);
    } catch (err) { setError(err.response?.data?.detail || "Could not look that up"); }
  };
  const look = (e) => { e.preventDefault(); lookup(ref, email); };
  useEffect(() => { if (ref && email) lookup(ref, email); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <form id="track" onSubmit={look} className="bg-paper rounded-sm shadow-card p-5 sm:p-6 mt-5 space-y-4">
      <h3 className="font-display text-lg text-ink">Track an invoice</h3>
      <div className="grid sm:grid-cols-2 gap-4">
        <div><label htmlFor="trk_ref" className={labelCls}>Bill number</label><input id="trk_ref" value={ref} onChange={(e) => setRef(e.target.value)} placeholder="e.g. JADE-INV-2026-5011" className={inputCls} required /></div>
        <div><label htmlFor="trk_email" className={labelCls}>Email you submitted with</label><input id="trk_email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} className={inputCls} required /></div>
      </div>
      <button className="rounded-sm border border-ink/20 px-[1.5em] py-[0.625em] leading-tight text-sm font-semibold text-ink hover:border-jade-500">Check status</button>
      {error && <p className="text-sm text-rust-500">{error}</p>}
      {result && (
        <div className="text-sm text-ink/80 bg-manila/40 rounded-sm p-3 space-y-1">
          <p><span className="font-semibold font-nums">{result.bill_no || `#${result.reference_no}`}</span> · Invoice {result.invoice_number}</p>
          <p>Status: <span className="font-semibold text-jade-700">{result.status_label}</span></p>
          {result.stages && (
            <ol className="my-2 space-y-2" aria-label="Progress">
              {result.stages.map((st, i) => (
                <li key={i} className="flex items-center gap-3">
                  <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold ${STAGE_DOT[st.state]}`}>{st.state === "done" ? "✓" : st.state === "stopped" ? "!" : i + 1}</span>
                  <span className={st.state === "pending" ? "text-ink/50" : "text-ink"}>{st.label}{st.at ? ` · ${new Date(st.at).toLocaleDateString()}` : ""}{st.state === "current" ? " · in progress" : ""}</span>
                </li>
              ))}
            </ol>
          )}
          <p>Submitted: {new Date(result.submitted_at).toLocaleDateString()}{result.approved_on ? ` · Approved: ${new Date(result.approved_on).toLocaleDateString()}${result.days_to_approval != null ? ` (${result.days_to_approval} days)` : ""}` : ""}</p>
          {result.utr && <p>Payment UTR: <span className="font-nums font-semibold text-ink">{result.utr}</span>{result.paid_at ? ` · paid ${new Date(result.paid_at).toLocaleDateString()}` : ""}</p>}
          {(result.verification_note || result.decision_note) && <p>Note: {result.verification_note || result.decision_note}</p>}
        </div>
      )}
    </form>
  );
}

export default function InvoiceSubmit() {
  const [form, setForm] = useState(EMPTY);
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(null);
  const [hods, setHods] = useState([]);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  useEffect(() => { api.get("/api/invoices/hods").then((r) => setHods(r.data)).catch(() => {}); }, []);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (!file) { setError("Please attach the invoice (PDF or image)"); return; }
    setBusy(true);
    try {
      const prepared = await prepareUpload(file);
      const { data: up } = await withRetry(() => api.post("/api/invoices/upload", prepared));
      const { data } = await withRetry(() => api.post("/api/invoices/submit", {
        ...form, amount: Number(form.amount), invoice_date: form.invoice_date || null, attachment_path: up.path,
      }));
      setDone(data);
      window.scrollTo(0, 0);
    } catch (err) {
      setError(friendlyError(err, "Submission failed, please try again"));
    } finally { setBusy(false); }
  };

  if (done) {
    const rejected = done.status === "verification_rejected";
    return (
      <Shell>
        <div className={`bg-paper rounded-sm shadow-stamp p-8 text-center border-t-4 ${rejected ? "border-rust-500" : "border-jade-500"}`}>
          <p className="font-display text-ink text-xl mb-2">{rejected ? "We couldn’t verify this invoice" : "Invoice received"}</p>
          <p className="text-sm text-ink/70">Your bill number <span className="font-nums font-semibold text-jade-700">{done.bill_no || `#${done.reference_no}`}</span></p>
          <p className="text-xs text-ink/60 mt-1">Keep it. You need it, with your email address, to track the bill. We have also emailed it to you.</p>
          <p className="text-sm text-ink/70 mt-1">Status: {done.status_label}</p>
          {rejected && <p className="text-sm text-rust-500 mt-3">{done.reason}</p>}
          <button onClick={() => { setDone(null); setForm(EMPTY); setFile(null); }} className="mt-5 text-sm text-jade-700 font-semibold underline">Submit another invoice</button>
        </div>
        <Track key={`done-${done.reference_no}`} initial={{ ref: done.bill_no || done.reference_no, email: form.vendor_email }} />
      </Shell>
    );
  }

  return (
    <Shell>
      <form onSubmit={submit} className="bg-paper rounded-sm shadow-card p-5 sm:p-6 space-y-4">
        <div className="grid sm:grid-cols-2 gap-4">
          <div><label htmlFor="inv_vendor_name" className={labelCls}>Vendor name *</label><input id="inv_vendor_name" value={form.vendor_name} onChange={set("vendor_name")} className={inputCls} required /></div>
          <div><label htmlFor="inv_vendor_email" className={labelCls}>Email ID *</label><input type="email" id="inv_vendor_email" value={form.vendor_email} onChange={set("vendor_email")} className={inputCls} required /></div>
          <div><label htmlFor="inv_vendor_phone" className={labelCls}>Phone number *</label><input id="inv_vendor_phone" value={form.vendor_phone} onChange={set("vendor_phone")} className={inputCls} required /></div>
          <div><label htmlFor="inv_invoice_number" className={labelCls}>Invoice number *</label><input id="inv_invoice_number" value={form.invoice_number} onChange={set("invoice_number")} className={inputCls} required /></div>
          <div><label htmlFor="inv_amount" className={labelCls}>Amount (₹, incl. tax) *</label><input type="number" step="0.01" min="0.01" id="inv_amount" value={form.amount} onChange={set("amount")} className={inputCls} required /></div>
          <div><label htmlFor="inv_invoice_date" className={labelCls}>Invoice date</label><input type="date" id="inv_invoice_date" value={form.invoice_date} onChange={set("invoice_date")} className={inputCls} /></div>
        </div>
        <div>
          <label htmlFor="inv_hod" className={labelCls}>Department head who will approve this bill *</label>
          <select id="inv_hod" value={form.hod_id} onChange={set("hod_id")} className={inputCls} required>
            <option value="">Select the department head…</option>
            {hods.map((h) => <option key={h.id} value={h.id}>{h.name}{h.department ? ` · ${h.department}` : ""}{h.location ? ` · ${h.location}` : ""}</option>)}
          </select>
          <p className="text-xs text-ink/60 mt-1">Only this person, JADE HR and Accounts can see your bill.</p>
        </div>
        <div><label htmlFor="inv_bill_details" className={labelCls}>Bill details</label><textarea rows={3} id="inv_bill_details" value={form.bill_details} onChange={set("bill_details")} placeholder="What is this invoice for?" className={inputCls} /></div>
        <div>
          <label htmlFor="inv_file" className={labelCls}>Invoice attachment (<abbr className="acr">PDF</abbr> or image) *</label>
          <input id="inv_file" type="file" accept="application/pdf,image/*" onChange={(e) => setFile(e.target.files?.[0] || null)}
            className="w-full text-xs text-ink/70 file:mr-3 file:rounded-sm file:border-0 file:bg-ledger-800 file:text-manila file:px-3 file:py-2 file:text-xs file:font-semibold file:cursor-pointer" />
          <p className="text-xs text-ink/60 mt-1">The invoice number and amount you enter are checked against the document, so please make sure they match.</p>
        </div>
        {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5">{error}</p>}
        <button disabled={busy} className="w-full rounded-sm bg-jade-600 text-white py-3 font-semibold hover:bg-jade-700 disabled:opacity-50">{busy ? "Submitting…" : "Submit invoice"}</button>
      </form>
      <Track />
    </Shell>
  );
}
