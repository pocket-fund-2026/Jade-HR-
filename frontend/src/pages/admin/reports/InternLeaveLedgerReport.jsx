import { ArrowLeft, FileSpreadsheet, Pencil, Plus, Trash2 } from "lucide-react";
import { Fragment, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import api from "../../../lib/api.js";
import { useAuth } from "../../../lib/auth.jsx";

const ddmmyyyy = (iso) => { const [y, m, d] = String(iso).slice(0, 10).split("-"); return `${d}-${m}-${y}`; };
const todayIso = () => new Date().toISOString().slice(0, 10);
const inputCls = "rounded-sm border border-ink/15 bg-paper px-3 py-1.5 text-sm text-ink font-nums focus:outline-none focus:ring-2 focus:ring-jade-500";

async function exportExcel(interns) {
  const XLSX = await import("xlsx");
  const rows = [];
  for (const i of interns) {
    const base = { "Emp Code": i.employee_code, "Emp Name": i.name, "Leave Type": "Intern leave" };
    for (const e of i.entries) rows.push({ ...base, Date: ddmmyyyy(e.entry_date), Description: e.remarks, Cr: e.amount > 0 ? e.amount : "", Debit: e.amount < 0 ? -e.amount : "", Balance: e.balance });
    rows.push({ ...base, Date: "", Description: "TOTAL- >", Cr: i.total_cr || "", Debit: i.total_debit || "", Balance: "" });
    rows.push({ ...base, Date: "", Description: "CLOSING BALANCE", Cr: i.balance, Debit: "", Balance: "" });
  }
  const ws = XLSX.utils.json_to_sheet(rows, { header: ["Emp Code", "Emp Name", "Leave Type", "Date", "Description", "Cr", "Debit", "Balance"] });
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Intern Leave Ledger");
  XLSX.writeFile(wb, "jade-hr-intern-leave-ledger.xlsx");
}

function EntryForm({ initial, onSave, onCancel, busy }) {
  const [f, setF] = useState(initial);
  return (
    <div className="flex flex-wrap items-end gap-3">
      <label className="text-xs font-semibold text-ink/70">Days (+ adds, − removes)
        <input type="number" step="0.5" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} className={`${inputCls} block w-28 mt-1`} />
      </label>
      <label className="text-xs font-semibold text-ink/70">Date
        <input type="date" value={f.entry_date} onChange={(e) => setF({ ...f, entry_date: e.target.value })} className={`${inputCls} block mt-1`} />
      </label>
      <label className="text-xs font-semibold text-ink/70 flex-1 min-w-[14rem]">Description
        <input value={f.remarks} onChange={(e) => setF({ ...f, remarks: e.target.value })} className={`${inputCls} block w-full mt-1`} />
      </label>
      <button disabled={busy} onClick={() => onSave(f)} className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50">{busy ? "Saving…" : "Save"}</button>
      <button onClick={onCancel} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold border border-ink/20 text-ink/70">Cancel</button>
    </div>
  );
}

export default function InternLeaveLedgerReport() {
  const { can } = useAuth();
  const canEdit = can("intern_ledger.edit");
  const [status, setStatus] = useState("active");
  const [q, setQ] = useState("");
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [adding, setAdding] = useState(null);   // intern id
  const [editing, setEditing] = useState(null); // entry id
  const [busy, setBusy] = useState(false);

  const load = () => api.get("/api/intern-ledger", { params: { status } }).then(({ data: d }) => setData(d.interns)).catch((e) => setError(e.response?.data?.detail || "Could not load"));
  useEffect(() => { setData(null); setError(""); load(); }, [status]);

  const run = async (fn, ok) => {
    setBusy(true); setError(""); setMsg("");
    try { await fn(); setMsg(ok); setAdding(null); setEditing(null); await load(); }
    catch (e) { setError(typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Could not save"); }
    finally { setBusy(false); }
  };
  const payload = (f, internId) => ({ employee_id: internId, transaction_type: Number(f.amount) < 0 ? "debit" : "credit", amount: Number(f.amount), remarks: f.remarks, entry_date: f.entry_date });

  const needle = q.trim().toLowerCase();
  const shown = (data || []).filter((i) => !needle || `${i.employee_code} ${i.name} ${i.department || ""}`.toLowerCase().includes(needle));

  return (
    <div>
      <Link to="/admin/reports" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink transition-colors"><ArrowLeft size={13} /> Back to reports</Link>
      <h2 className="font-display text-2xl text-ink mt-2 mb-1">Intern Leave Ledger</h2>
      <p className="text-xs text-ink/70 mb-5">Separate from the staff Paid Leave ledger. {canEdit ? "You can add, edit and delete entries." : "View only — Accounts, Nimit and the Accounts logins can edit."}</p>

      <div className="bg-paper rounded-sm shadow-card p-5">
        <div className="flex flex-wrap items-end gap-4 mb-4">
          <label className="text-xs font-semibold text-ink/70 flex-1 min-w-[16rem]">Search by name, code or department
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type to find an intern…" className={`${inputCls} block w-full mt-1`} />
          </label>
          <label className="text-xs font-semibold text-ink/70">Show
            <select value={status} onChange={(e) => setStatus(e.target.value)} className={`${inputCls} block mt-1`}>
              <option value="active">Active interns</option><option value="both">Active + inactive</option><option value="inactive">Inactive only</option>
            </select>
          </label>
          <button disabled={!shown.length} onClick={() => exportExcel(shown)} className="flex items-center gap-2 bg-paper border border-ink/15 text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:border-jade-500 disabled:opacity-50"><FileSpreadsheet size={15} /> Excel</button>
        </div>
        {msg && <p className="text-sm text-jade-700 border-l-2 border-jade-500 pl-2.5 py-0.5 mb-3">{msg}</p>}
        {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mb-3">{error}</p>}
        {!data && !error && <p className="text-ink/70">Loading…</p>}
        {data && shown.length === 0 && <p className="text-sm text-ink/70">No interns found.</p>}
        {shown.map((i) => (
          <div key={i.id} className="mb-6 border border-ink/10 rounded-sm">
            <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 bg-manila/40">
              <p className="text-sm text-ink"><span className="font-semibold">{i.name}</span> <span className="font-nums text-ink/70">{i.employee_code}</span>{i.department ? <span className="text-ink/70"> · {i.department}</span> : null}{!i.is_active ? " (Inactive)" : ""}</p>
              <div className="flex items-center gap-4">
                <span className="text-sm">Balance: <span className="font-nums font-semibold text-jade-700">{i.balance}</span> day(s)</span>
                {canEdit && <button onClick={() => { setAdding(adding === i.id ? null : i.id); setEditing(null); }} className="inline-flex items-center gap-1 text-xs font-semibold text-jade-700 hover:underline"><Plus size={13} /> Add entry</button>}
              </div>
            </div>
            {adding === i.id && (
              <div className="px-4 py-3 border-b border-ink/10"><EntryForm busy={busy} initial={{ amount: "", entry_date: todayIso(), remarks: "" }} onCancel={() => setAdding(null)}
                onSave={(f) => run(() => api.post("/api/intern-ledger", payload(f, i.id)), `Entry added for ${i.name}.`)} /></div>
            )}
            <table className="w-full text-sm tabular-nums">
              <thead className="text-left"><tr className="border-b border-ink/10">
                {["Date", "Description", "Cr", "Debit", "Balance", ""].map((h, k) => <th key={k} className={`px-4 py-2 font-semibold text-[11px] text-ink/70 ${k >= 2 && k <= 4 ? "text-right" : ""}`}>{h}</th>)}
              </tr></thead>
              <tbody>
                {i.entries.length === 0 && <tr><td colSpan={6} className="px-4 py-3 text-ink/70">No entries yet.</td></tr>}
                {i.entries.map((e) => (
                  <Fragment key={e.id}>
                    <tr className="border-b border-ink/[0.06]">
                      <td className="px-4 py-1.5 font-nums text-ink/70">{ddmmyyyy(e.entry_date)}</td>
                      <td className="px-4 py-1.5">{e.remarks}</td>
                      <td className="px-4 py-1.5 font-nums text-right">{e.amount > 0 ? e.amount : ""}</td>
                      <td className="px-4 py-1.5 font-nums text-right">{e.amount < 0 ? -e.amount : ""}</td>
                      <td className="px-4 py-1.5 font-nums text-right font-semibold">{e.balance}</td>
                      <td className="px-4 py-1.5 text-right whitespace-nowrap">
                        {canEdit && <>
                          <button aria-label="Edit entry" onClick={() => { setEditing(editing === e.id ? null : e.id); setAdding(null); }} className="text-ink/60 hover:text-jade-700 mr-3"><Pencil size={14} /></button>
                          <button aria-label="Delete entry" disabled={busy} onClick={() => { if (window.confirm("Delete this entry?")) run(() => api.delete(`/api/intern-ledger/${e.id}`), "Entry deleted."); }} className="text-ink/60 hover:text-rust-500"><Trash2 size={14} /></button>
                        </>}
                      </td>
                    </tr>
                    {editing === e.id && (
                      <tr className="bg-manila/40"><td colSpan={6} className="px-4 py-3"><EntryForm busy={busy} initial={{ amount: e.amount, entry_date: e.entry_date, remarks: e.remarks }} onCancel={() => setEditing(null)}
                        onSave={(f) => run(() => api.put(`/api/intern-ledger/${e.id}`, payload(f, i.id)), "Entry updated.")} /></td></tr>
                    )}
                  </Fragment>
                ))}
                <tr className="border-t-2 border-ink/10 font-semibold"><td className="px-4 py-2"></td><td className="px-4 py-2">TOTAL- &gt;</td><td className="px-4 py-2 font-nums text-right">{i.total_cr || ""}</td><td className="px-4 py-2 font-nums text-right">{i.total_debit || ""}</td><td colSpan={2}></td></tr>
                <tr className="font-semibold text-jade-700"><td className="px-4 py-2"></td><td className="px-4 py-2">CLOSING BALANCE</td><td className="px-4 py-2 font-nums text-right" colSpan={3}>{i.balance}</td><td></td></tr>
              </tbody>
            </table>
          </div>
        ))}
      </div>
    </div>
  );
}
