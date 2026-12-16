import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";

import api from "../lib/api.js";
import { formatDate } from "../lib/format.js";

// Final sign-off, opened from the emailed link. The long random token in the URL is the credential.
const money = (n) => `₹${Number(n).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const inputCls = "w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

export default function InvoiceSignoff() {
  const { token } = useParams();
  const [inv, setInv] = useState(null);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState("");
  useEffect(() => { api.get(`/api/invoices/signoff/${token}`, { skipAuthRedirect: true }).then((r) => setInv(r.data)).catch((e) => setError(e.response?.data?.detail || "This link is not valid")); }, [token]);

  const decide = async (approve) => {
    setBusy(true); setError("");
    try { const { data } = await api.post(`/api/invoices/signoff/${token}`, { approve, note, name }, { skipAuthRedirect: true }); setResult(data.status); }
    catch (e) { setError(e.response?.data?.detail || "That did not go through"); }
    finally { setBusy(false); }
  };

  return (
    <div className="min-h-screen bg-ledger-900 flex items-start justify-center px-4 py-12">
      <div className="bg-paper rounded-sm shadow-stamp w-full max-w-xl p-6 space-y-4">
        <p className="font-display text-xl text-ink">Final sign-off</p>
        {!inv && !error && <p className="text-sm text-ink/70">Loading…</p>}
        {error && !inv && <p className="text-sm text-rust-500">{error}</p>}
        {inv && (
          <>
            <dl className="grid grid-cols-2 gap-3 text-sm">
              <div><dt className="text-xs text-ink/60">Vendor</dt><dd className="text-ink">{inv.vendor_name}</dd></div>
              <div><dt className="text-xs text-ink/60">Amount</dt><dd className="text-ink font-nums">{money(inv.amount)}</dd></div>
              <div><dt className="text-xs text-ink/60">Invoice</dt><dd className="text-ink font-nums">{inv.invoice_number} · {inv.bill_no || `#${inv.reference_no}`}</dd></div>
              <div><dt className="text-xs text-ink/60">Submitted</dt><dd className="text-ink">{formatDate(inv.submitted_at)}</dd></div>
              <div><dt className="text-xs text-ink/60">HOD approved</dt><dd className="text-ink">{inv.hod_approved_at ? formatDate(inv.hod_approved_at) : "—"}</dd></div>
              <div><dt className="text-xs text-ink/60">Accounts approved</dt><dd className="text-ink">{inv.approved_at ? formatDate(inv.approved_at) : "—"}</dd></div>
            </dl>
            {inv.bill_details && <p className="text-sm text-ink/80 whitespace-pre-wrap">{inv.bill_details}</p>}
            {inv.attachment_url && <a href={inv.attachment_url} target="_blank" rel="noreferrer" className="text-xs text-jade-700 underline">Open the bill</a>}
            {result ? (
              <p className="text-sm font-semibold text-jade-700">{result === "signed_off" ? "Signed off. Accounts has been told to pay." : "Rejected. Accounts and the vendor have been told."}</p>
            ) : inv.signed_off || inv.status !== "approved" ? (
              <p className="text-sm text-ink/70">{inv.signed_off ? `Already signed off on ${formatDate(inv.signed_off_at)}.` : `This bill is "${inv.status_label}" and is not waiting for sign-off.`}</p>
            ) : (
              <div className="space-y-3 border-t border-ink/10 pt-4">
                <input aria-label="Your name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Your name" className={inputCls} />
                <textarea aria-label="Note or reason" rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (required to reject)" className={inputCls} />
                <div className="flex gap-2 justify-between">
                  <button disabled={busy} onClick={() => decide(true)} className="bg-jade-600 text-white px-4 py-2 rounded-sm text-sm font-semibold disabled:opacity-50">Sign off</button>
                  <button disabled={busy} onClick={() => decide(false)} className="border border-rust-500 text-rust-500 px-4 py-2 rounded-sm text-sm font-semibold disabled:opacity-50">Reject</button>
                </div>
                {error && <p className="text-sm text-rust-500">{error}</p>}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
