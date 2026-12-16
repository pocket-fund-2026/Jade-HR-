import { Search, UserMinus, UserPlus } from "lucide-react";
import { useEffect, useState } from "react";

import EmptyState from "../../components/EmptyState.jsx";
import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";

// Who vendors can pick as the department head who approves their bill. Head-office HODs for now (HR meeting, 16 Dec 2026);
// store managers are added here later. Only Nehal, Nimit and the jadehr login can change the list (enforced by the server too).
const ADMINS = ["jadehr", "nehal", "14456"];
const inputCls = "w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-jade-500";

export default function BillApprovers() {
  const { user } = useAuth();
  const allowed = ADMINS.includes(String(user?.employee_code || "").toLowerCase());
  const [list, setList] = useState(null);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState([]);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => api.get("/api/invoices/approvers").then((r) => setList(r.data)).catch((e) => setError(e.response?.data?.detail || "Could not load the list"));
  useEffect(() => { if (allowed) load(); }, [allowed]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (q.trim().length < 2) { setHits([]); return undefined; }
    const t = setTimeout(() => api.get("/api/invoices/approvers/search", { params: { q } }).then((r) => setHits(r.data)).catch(() => setHits([])), 250);
    return () => clearTimeout(t);
  }, [q]);

  const run = async (fn, done) => {
    setBusy(true); setError(""); setMsg("");
    try { await fn(); setMsg(done); await load(); setHits([]); setQ(""); }
    catch (err) { setError(err.response?.data?.detail || "That did not go through"); }
    finally { setBusy(false); }
  };

  if (!allowed) return <EmptyState title="Not available">Only Nehal, Nimit and the jadehr login manage the bill approvers.</EmptyState>;

  return (
    <div className="max-w-3xl">
      <h2 className="font-display text-2xl text-ink mb-1">Bill approvers</h2>
      <p className="text-sm text-ink/70 mb-5">The department heads a vendor can pick on the invoice form. Only people on this list can approve a bill as HOD. Head office for now; add store managers when they should start.</p>

      <div className="bg-paper rounded-sm shadow-card p-5 mb-5">
        <label htmlFor="ba_q" className="block text-xs font-semibold text-ink/70 mb-1.5">Add a person by name or email</label>
        <div className="relative">
          <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink/40" />
          <input id="ba_q" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Start typing a name or email…" className={`${inputCls} pl-9`} autoComplete="off" />
        </div>
        {hits.length > 0 && (
          <ul className="mt-2 divide-y divide-ink/[0.06] border border-ink/10 rounded-sm">
            {hits.map((h) => (
              <li key={h.id} className="flex items-center justify-between gap-3 px-3 py-2">
                <div className="min-w-0">
                  <p className="text-sm text-ink">{h.name} <span className="text-ink/50">· {h.employee_code}</span></p>
                  <p className="text-xs text-ink/60 truncate">{h.email || "no email on file"}{h.department ? ` · ${h.department}` : ""}{h.location ? ` · ${h.location}` : ""}</p>
                </div>
                {h.already ? <span className="text-xs text-ink/50">Already an approver</span> : (
                  <button disabled={busy || !h.email} onClick={() => run(() => api.post(`/api/invoices/approvers/${h.id}`), `${h.name} can now approve bills as HOD.`)}
                    className="flex items-center gap-1.5 bg-ledger-800 text-manila px-3 py-1.5 rounded-sm text-xs font-semibold disabled:opacity-50"><UserPlus size={13} /> Add</button>
                )}
              </li>
            ))}
          </ul>
        )}
        {q.trim().length >= 2 && hits.length === 0 && <p className="text-xs text-ink/60 mt-2">No active employee matches that.</p>}
      </div>

      {msg && <p className="text-sm text-jade-700 border-l-2 border-jade-500 pl-2.5 py-0.5 mb-3">{msg}</p>}
      {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mb-3">{error}</p>}

      <div className="bg-paper rounded-sm shadow-card divide-y divide-ink/[0.06]">
        {list === null ? <p className="p-5 text-sm text-ink/70">Loading…</p> : list.length === 0 ? <EmptyState title="No approvers yet">Add the department heads above.</EmptyState> : list.map((a) => (
          <div key={a.id} className="flex items-center justify-between gap-3 px-5 py-3">
            <div className="min-w-0">
              <p className="text-sm text-ink font-medium">{a.name}</p>
              <p className="text-xs text-ink/60 truncate">{a.email}{a.department ? ` · ${a.department}` : ""}{a.location ? ` · ${a.location}` : ""}</p>
            </div>
            <button disabled={busy} onClick={() => { if (window.confirm(`Remove ${a.name} as a bill approver? Bills already with them stay with them.`)) run(() => api.delete(`/api/invoices/approvers/${a.id}`), `${a.name} removed.`); }}
              className="flex items-center gap-1.5 border border-rust-500 text-rust-500 px-3 py-1.5 rounded-sm text-xs font-semibold disabled:opacity-50"><UserMinus size={13} /> Remove</button>
          </div>
        ))}
      </div>
    </div>
  );
}
