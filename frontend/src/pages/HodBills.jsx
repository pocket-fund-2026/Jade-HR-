import { Check, FileText, X } from "lucide-react";
import { useEffect, useState } from "react";

import EmptyState from "../components/EmptyState.jsx";
import StampBadge from "../components/StampBadge.jsx";
import api from "../lib/api.js";
import { formatDate } from "../lib/format.js";

// Vendor bills routed to this department head. First approval in the chain: HOD -> Accounts -> final sign-off.
const money = (n) => `₹${Number(n).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const inputCls = "w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";
const TONE = { verified: "pending", hod_approved: "approved", approved: "approved", paid: "approved", rejected: "rejected" };

function Bill({ b, onDone }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const act = async (verb) => {
    setBusy(true); setError("");
    try { await api.post(`/api/invoices/hod/${b.id}/${verb}`, { note }); onDone(); }
    catch (e) { setError(e.response?.data?.detail || "That did not go through"); }
    finally { setBusy(false); }
  };
  return (
    <div className="bg-paper rounded-sm shadow-card p-4 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="font-display text-base text-ink leading-tight">{b.vendor_name}</p>
          <p className="text-xs text-ink/60">Invoice {b.invoice_number} · {b.bill_no || `#${b.reference_no}`} · submitted {formatDate(b.submitted_at)}</p>
        </div>
        <StampBadge status={TONE[b.status]}>{b.status_label}</StampBadge>
      </div>
      <p className="font-nums text-lg text-ink">{money(b.amount)}</p>
      {b.bill_details && <p className="text-sm text-ink/80 whitespace-pre-wrap">{b.bill_details}</p>}
      {b.attachment_url && <a href={b.attachment_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-xs text-jade-700 underline"><FileText size={13} /> Open the bill</a>}
      {b.download_url && <a href={b.download_url} download className="inline-flex items-center gap-1.5 text-xs text-jade-700 underline ml-3">Download</a>}
      {b.can_decide && (
        <div className="space-y-2 border-t border-ink/10 pt-3">
          <textarea aria-label="Note or reason" rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (required to reject; the vendor is emailed it)" className={inputCls} />
          <div className="flex gap-2 justify-between">
            <button disabled={busy} onClick={() => act("approve")} className="flex items-center gap-1.5 bg-jade-600 text-white px-3 py-1.5 rounded-sm text-xs font-semibold disabled:opacity-50"><Check size={13} /> Approve</button>
            <button disabled={busy} onClick={() => act("reject")} className="flex items-center gap-1.5 border border-rust-500 text-rust-500 px-3 py-1.5 rounded-sm text-xs font-semibold disabled:opacity-50"><X size={13} /> Reject</button>
          </div>
          {error && <p className="text-sm text-rust-500">{error}</p>}
        </div>
      )}
    </div>
  );
}

// The final approver (Nehal sir) gives the last approval here too, not only from the emailed link.
function SignoffBill({ b, onDone }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const act = async (approve) => {
    setBusy(true); setError("");
    try { await api.post(`/api/invoices/signoff-queue/${b.id}`, { approve, note }); onDone(); }
    catch (e) { setError(e.response?.data?.detail || "That did not go through"); }
    finally { setBusy(false); }
  };
  return (
    <div className="bg-paper rounded-sm shadow-card p-4 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="font-display text-base text-ink leading-tight">{b.vendor_name}</p>
          <p className="text-xs text-ink/60">Invoice {b.invoice_number} · {b.bill_no || `#${b.reference_no}`} · submitted {formatDate(b.submitted_at)}{b.hod_name ? ` · HOD ${b.hod_name}` : ""}</p>
        </div>
        <StampBadge status={b.signed_off ? "approved" : "pending"}>{b.signed_off ? "Signed off" : "Awaiting your sign-off"}</StampBadge>
      </div>
      <p className="font-nums text-lg text-ink">{money(b.amount)}</p>
      {b.bill_details && <p className="text-sm text-ink/80 whitespace-pre-wrap">{b.bill_details}</p>}
      {b.attachment_url && <a href={b.attachment_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-xs text-jade-700 underline"><FileText size={13} /> Open the bill</a>}
      {b.download_url && <a href={b.download_url} download className="inline-flex items-center gap-1.5 text-xs text-jade-700 underline ml-3">Download</a>}
      {!b.signed_off && !b.can_decide && <p className="text-xs text-ink/70">You approved this bill at an earlier step, so someone else has to give the final sign-off.</p>}
      {b.can_decide && (
        <div className="space-y-2 border-t border-ink/10 pt-3">
          <textarea aria-label="Note or reason" rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (required to refuse; the vendor is emailed it)" className={inputCls} />
          <div className="flex gap-2 justify-between">
            <button disabled={busy} onClick={() => act(true)} className="flex items-center gap-1.5 bg-jade-600 text-white px-3 py-1.5 rounded-sm text-xs font-semibold disabled:opacity-50"><Check size={13} /> Give final sign-off</button>
            <button disabled={busy} onClick={() => act(false)} className="flex items-center gap-1.5 border border-rust-500 text-rust-500 px-3 py-1.5 rounded-sm text-xs font-semibold disabled:opacity-50"><X size={13} /> Refuse</button>
          </div>
          {error && <p className="text-sm text-rust-500">{error}</p>}
        </div>
      )}
    </div>
  );
}

export default function HodBills() {
  const [rows, setRows] = useState(null);
  const [so, setSo] = useState({ is_final_approver: false, rows: [] });
  const load = () => {
    api.get("/api/invoices/hod/queue").then((r) => setRows(r.data)).catch(() => setRows([]));
    api.get("/api/invoices/signoff-queue").then((r) => setSo(r.data)).catch(() => {});
  };
  useEffect(() => { load(); }, []);
  const soTodo = so.rows.filter((r) => !r.signed_off);
  const todo = (rows || []).filter((r) => r.can_decide);
  const rest = (rows || []).filter((r) => !r.can_decide);
  return (
    <div className="max-w-3xl">
      <h2 className="font-display text-2xl text-ink mb-1">Bills to approve</h2>
      <p className="text-sm text-ink/70 mb-6">Vendor bills sent to you. After you approve, Accounts reviews it, then it gets a final sign-off before payment.</p>
      {so.is_final_approver && (
        <div className="mb-8">
          <h3 className="font-display text-lg text-ink mb-1">Waiting for your final sign-off</h3>
          <p className="text-sm text-ink/70 mb-3">Approved by the department head and by Accounts. Your sign-off releases the bill for payment. You can also do this from the emailed link.</p>
          {soTodo.length === 0 ? <p className="text-sm text-ink/70">Nothing is waiting for you.</p> : <div className="space-y-4">{soTodo.map((b) => <SignoffBill key={b.id} b={b} onDone={load} />)}</div>}
        </div>
      )}
      {rows === null ? <p className="text-sm text-ink/70">Loading…</p> : rows.length === 0 ? (so.is_final_approver ? null : <EmptyState title="No bills for you">Vendors pick you on the submission form; their bills show up here.</EmptyState>) : (
        <div className="space-y-4">
          {todo.map((b) => <Bill key={b.id} b={b} onDone={load} />)}
          {rest.length > 0 && <p className="text-xs font-semibold text-ink/60 pt-2">Already decided</p>}
          {rest.map((b) => <Bill key={b.id} b={b} onDone={load} />)}
        </div>
      )}
    </div>
  );
}
