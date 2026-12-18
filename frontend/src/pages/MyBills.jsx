import { Receipt } from "lucide-react";
import { useEffect, useState } from "react";

import { BillGuideModal } from "../components/BillGuide.jsx";
import EmptyState from "../components/EmptyState.jsx";
import StampBadge from "../components/StampBadge.jsx";
import api from "../lib/api.js";
import { formatDate } from "../lib/format.js";
import { friendlyError, withRetry } from "../lib/retry.js";
import { prepareUpload } from "../lib/upload.js";

// Self-service bills for every employee (used under /employee and /admin). Submitted bills go to HR for
// review and approval (same Invoices screens as vendor bills); the employee follows status here and by email.
const labelCls = "block text-xs font-semibold text-ink/70 mb-1.5";
const inputCls = "w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 focus:border-jade-500";
const EMPTY = { merchant: "", amount: "", bill_number: "", bill_date: "", category: "Travel", submission_type: "Petty cash expense", bill_details: "" };
const money = (n) => `₹${Number(n).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const BADGE = { pending_verification: "pending", verified: "pending", approved: "approved", paid: "approved", rejected: "rejected", verification_rejected: "rejected" };

export default function MyBills() {
  const [bills, setBills] = useState([]);
  const [cats, setCats] = useState(["Other"]);
  const [subTypes, setSubTypes] = useState(["Petty cash expense"]);
  const [loading, setLoading] = useState(true);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [guide, setGuide] = useState(false);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const load = () => {
    setLoading(true);
    api.get("/api/invoices/mine").then((r) => setBills(r.data)).finally(() => setLoading(false));
  };
  useEffect(() => { load(); api.get("/api/invoices/categories").then((r) => setCats(r.data)).catch(() => {}); api.get("/api/invoices/submission-types").then((r) => setSubTypes(r.data)).catch(() => {}); }, []);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (!file) { setError("Attach the bill (PDF or a clear photo)"); return; }
    setBusy(true);
    try {
      const prepared = await prepareUpload(file);
      const { data: up } = await withRetry(() => api.post("/api/invoices/upload", prepared));
      const { data } = await withRetry(() => api.post("/api/invoices/mine", { ...form, amount: Number(form.amount), bill_date: form.bill_date || null, attachment_path: up.path }));
      setNotice(`Bill sent to HR. Bill number ${data.bill_no || `#${data.reference_no}`}.${data.flagged ? " HR will check it by hand." : ""}`);
      setForm(EMPTY); setFile(null); setOpen(false); load();
    } catch (err) {
      setError(friendlyError(err, "Could not submit, please try again"));
    } finally { setBusy(false); }
  };

  return (
    <div className="max-w-2xl">
      <div className="flex items-start justify-between gap-4 mb-6">
        <div>
          <h2 className="font-display text-2xl text-ink mb-1">My reimbursements</h2>
          <p className="text-sm text-ink/70">Submit a bill for HR to review and approve, then follow it here.</p>
          <button type="button" onClick={() => setGuide(true)} className="text-xs text-jade-700 underline mt-1">How bill submission works</button>
        </div>
        <button type="button" onClick={() => { setOpen(true); setNotice(""); }}
          className="flex items-center gap-1.5 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-jade-700 transition-colors shrink-0">
          <Receipt size={14} /> Submit a bill
        </button>
      </div>
      {guide && <BillGuideModal onClose={() => setGuide(false)} onDone={() => setGuide(false)} />}
      {notice && <p className="text-sm text-jade-700 border-l-2 border-jade-500 pl-2.5 py-0.5 mb-4">{notice}</p>}

      {open && (
        <form onSubmit={submit} className="bg-paper rounded-sm shadow-card p-5 space-y-4 mb-6">
          <div className="grid sm:grid-cols-2 gap-4">
            <div><label htmlFor="mb_merchant" className={labelCls}>Bill from (shop / vendor) *</label><input id="mb_merchant" value={form.merchant} onChange={set("merchant")} className={inputCls} required /></div>
            <div><label htmlFor="mb_amount" className={labelCls}>Amount (₹, incl. tax) *</label><input id="mb_amount" type="number" step="0.01" min="0.01" value={form.amount} onChange={set("amount")} className={inputCls} required /></div>
            <div><label htmlFor="mb_category" className={labelCls}>Category *</label><select id="mb_category" value={form.category} onChange={set("category")} className={inputCls}>{cats.map((c) => <option key={c}>{c}</option>)}</select></div>
            <div className="sm:col-span-2"><label htmlFor="mb_subtype" className={labelCls}>Type of submission *</label><select id="mb_subtype" value={form.submission_type} onChange={set("submission_type")} className={inputCls}>{subTypes.map((c) => <option key={c}>{c}</option>)}</select></div>
            <div><label htmlFor="mb_date" className={labelCls}>Bill date</label><input id="mb_date" type="date" value={form.bill_date} onChange={set("bill_date")} className={inputCls} /></div>
            <div className="sm:col-span-2"><label htmlFor="mb_number" className={labelCls}>Bill / invoice number (leave blank if the receipt has none)</label><input id="mb_number" value={form.bill_number} onChange={set("bill_number")} className={inputCls} /></div>
          </div>
          <div><label htmlFor="mb_details" className={labelCls}>What was it for? *</label><textarea id="mb_details" rows={3} value={form.bill_details} onChange={set("bill_details")} placeholder="Purpose, client or event, who travelled…" className={inputCls} required /></div>
          <div>
            <label htmlFor="mb_file" className={labelCls}>Bill (<abbr className="acr">PDF</abbr> or photo) *</label>
            <input id="mb_file" type="file" accept="application/pdf,image/*" onChange={(e) => setFile(e.target.files?.[0] || null)}
              className="w-full text-xs text-ink/70 file:mr-3 file:rounded-sm file:border-0 file:bg-ledger-800 file:text-manila file:px-3 file:py-2 file:text-xs file:font-semibold file:cursor-pointer" />
            <p className="text-xs text-ink/60 mt-1">The amount and number you type are checked against the document, so make sure they match and the photo is readable.</p>
          </div>
          {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5">{error}</p>}
          <div className="flex gap-3">
            <button disabled={busy} className="rounded-sm bg-jade-600 text-white px-[1.5em] py-[0.625em] text-sm font-semibold hover:bg-jade-700 disabled:opacity-50">{busy ? "Sending…" : "Send to HR"}</button>
            <button type="button" onClick={() => setOpen(false)} className="text-sm text-ink/70 underline">Cancel</button>
          </div>
        </form>
      )}

      {loading ? (
        <p className="text-ink/70 text-sm"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>
      ) : (
        <div className="bg-paper rounded-sm shadow-card divide-y divide-ink/[0.06]">
          {bills.length === 0 ? (
            <EmptyState title="No bills yet" action={{ label: "Submit a bill", onClick: () => setOpen(true) }}>Bills you submit show up here with their status.</EmptyState>
          ) : bills.map((b) => (
            <div key={b.id} className="flex items-start justify-between gap-4 px-5 py-3.5">
              <div className="min-w-0">
                <p className="text-sm text-ink font-medium">{b.vendor_name} · <span className="font-nums">{money(b.amount)}</span></p>
                <p className="text-xs text-ink/70 mt-0.5">{b.bill_no || `#${b.reference_no}`} · {b.category} · {b.invoice_date ? formatDate(b.invoice_date) : formatDate(b.submitted_at)}</p>
                <p className="text-xs text-ink/70 mt-0.5">{b.status_label}{b.status === "paid" && b.payment_ref ? ` · payment ref ${b.payment_ref}` : ""}</p>
                {(b.decision_note || b.verification_note) && <p className="text-xs text-ink/70 mt-0.5">HR note: {b.decision_note || b.verification_note}</p>}
              </div>
              <StampBadge status={BADGE[b.status] || "pending"}>{b.status === "paid" ? "paid" : b.status === "verified" || b.status === "pending_verification" ? "with HR" : b.status}</StampBadge>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
