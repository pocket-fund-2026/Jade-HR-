import { ArrowLeft, Calculator, ChevronDown, ChevronRight, RotateCcw, Save } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import EmptyState from "../../components/EmptyState.jsx";
import api from "../../lib/api.js";
import { formatINR } from "../../lib/format.js";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const FIELD = "w-full rounded-sm border border-ink/15 bg-paper px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-jade-500";
const LABEL = "block text-[11px] font-semibold text-ink/50 mb-1";

// The pay period labelled "November" runs 23 Oct - 22 Nov, so from the 23rd the current period is next month's.
function currentPeriod() {
  const t = new Date();
  let y = t.getFullYear(), m = t.getMonth() + 1;
  if (t.getDate() >= 23) { m += 1; if (m > 12) { m = 1; y += 1; } }
  return { y, m };
}

function DeclarationEditor({ row, financialYear, onSaved }) {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  useEffect(() => {
    api.get(`/api/tds/declaration/${row.employee_id}`, { params: { financial_year: financialYear } }).then(({ data }) => setD(data));
  }, [row.employee_id, financialYear]);
  if (!d) return <p className="text-xs text-ink/60 p-3">Loading declaration…</p>;
  const num = (k, label) => (
    <label className="block"><span className={LABEL}>{label}</span>
      <input type="number" min="0" step="1" value={d[k] ?? 0} onChange={(e) => setD({ ...d, [k]: e.target.value })} className={FIELD} /></label>
  );
  const save = async () => {
    setBusy(true); setMsg("");
    try {
      await api.put(`/api/tds/declaration/${row.employee_id}`, {
        financial_year: financialYear, regime: d.regime || "new", landlord_pan: d.landlord_pan || "",
        rent_paid_annual: Number(d.rent_paid_annual) || 0, section_80c: Number(d.section_80c) || 0, section_80d: Number(d.section_80d) || 0,
        home_loan_interest: Number(d.home_loan_interest) || 0, other_deductions: Number(d.other_deductions) || 0,
      });
      setMsg("Saved. The projected TDS above now uses this declaration."); onSaved();
    } catch (e) { setMsg(e.response?.data?.detail || "Could not save"); } finally { setBusy(false); }
  };
  return (
    <div className="p-4 bg-ink/[0.03] border-t border-ink/10">
      <p className="text-xs text-ink/70 mb-3">Tax declaration for <strong>{financialYear}</strong>. This feeds the projected TDS; a manual amount above still wins for its month.</p>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <label className="block"><span className={LABEL}>Regime</span>
          <select value={d.regime || "new"} onChange={(e) => setD({ ...d, regime: e.target.value })} className={FIELD}><option value="new">New</option><option value="old">Old</option></select></label>
        {num("rent_paid_annual", "Rent paid a year")}
        <label className="block"><span className={LABEL}>Landlord PAN</span><input value={d.landlord_pan || ""} onChange={(e) => setD({ ...d, landlord_pan: e.target.value.toUpperCase() })} className={FIELD} /></label>
        {num("section_80c", "Section 80C")}
        {num("section_80d", "Section 80D")}
        {num("home_loan_interest", "Home loan interest")}
        {num("other_deductions", "Other deductions")}
      </div>
      <div className="mt-3 flex items-center gap-3">
        <button type="button" disabled={busy} onClick={save} className="px-3 py-1.5 rounded-sm text-xs font-semibold bg-jade-600 text-white hover:bg-jade-700 disabled:opacity-50">Save declaration</button>
        {msg && <span className="text-xs text-ink/70">{msg}</span>}
      </div>
    </div>
  );
}

export default function Tds() {
  const start = currentPeriod();
  const [year, setYear] = useState(start.y);
  const [month, setMonth] = useState(start.m);
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [edits, setEdits] = useState({});
  const [open, setOpen] = useState(null);
  const [busyId, setBusyId] = useState(null);

  const load = () => {
    setErr("");
    return api.get("/api/tds", { params: { year, month } }).then(({ data: d }) => { setData(d); setEdits({}); }).catch((e) => setErr(e.response?.data?.detail || "Could not load TDS"));
  };
  useEffect(() => { setData(null); load(); }, [year, month]);

  const rows = useMemo(() => {
    const s = q.trim().toLowerCase();
    return (data?.rows || []).filter((r) => !s || `${r.name} ${r.employee_code}`.toLowerCase().includes(s));
  }, [data, q]);

  const setEdit = (id, patch, r) => setEdits((e) => ({ ...e, [id]: { amount: r.manual ?? "", note: r.note || "", ...e[id], ...patch } }));
  const save = async (r) => {
    const e = edits[r.employee_id]; if (!e || e.amount === "" || Number.isNaN(Number(e.amount))) return;
    setBusyId(r.employee_id); setErr("");
    try { await api.put(`/api/tds/overrides/${r.employee_id}`, { year, month, amount: Number(e.amount), note: e.note || "" }); await load(); }
    catch (x) { setErr(x.response?.data?.detail || "Could not save"); } finally { setBusyId(null); }
  };
  const reset = async (r) => {
    setBusyId(r.employee_id); setErr("");
    try { await api.delete(`/api/tds/overrides/${r.employee_id}`, { params: { year, month } }); await load(); }
    catch (x) { setErr(x.response?.data?.detail || "Could not reset"); } finally { setBusyId(null); }
  };

  const years = [start.y - 1, start.y, start.y + 1];
  return (
    <div>
      <Link to="/admin/reports" className="inline-flex items-center gap-1 text-xs text-ink/60 hover:text-ink mb-3"><ArrowLeft size={13} /> Reports</Link>
      <div className="mb-4 flex items-end justify-between gap-4 flex-wrap">
        <div>
          <h2 className="font-display text-2xl text-ink flex items-center gap-2"><Calculator size={20} /> TDS</h2>
          <p className="text-xs text-ink/70 mt-0.5">Set the TDS deducted on a payslip by hand for one pay period, or change anyone's tax declaration. Leave an amount empty to use the projected figure.</p>
        </div>
        <div className="flex gap-2 items-end">
          <label className="block"><span className={LABEL}>Pay period</span>
            <select value={month} onChange={(e) => setMonth(Number(e.target.value))} className={FIELD}>{MONTHS.map((n, i) => <option key={n} value={i + 1}>{n}</option>)}</select></label>
          <label className="block"><span className={LABEL}>Year</span>
            <select value={year} onChange={(e) => setYear(Number(e.target.value))} className={FIELD}>{years.map((y) => <option key={y}>{y}</option>)}</select></label>
        </div>
      </div>
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name or code" aria-label="Search" className={`${FIELD} mb-3 max-w-xs`} />
      {err && <p className="mb-3 text-sm text-rust-600">{err}</p>}
      {!data && !err && <p className="text-sm text-ink/60">Loading…</p>}
      {data && !rows.length && <EmptyState title="Nobody matches">Try another name or code.</EmptyState>}
      {data && rows.length > 0 && (
        <div className="bg-paper rounded-sm shadow-card overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="text-left text-[11px] font-semibold text-ink/50 border-b border-ink/10">
              <th className="px-3 py-2" /><th className="px-3 py-2">Employee</th><th className="px-3 py-2">Regime</th>
              <th className="px-3 py-2 text-right">Projected</th><th className="px-3 py-2">Manual TDS</th><th className="px-3 py-2">Note</th>
              <th className="px-3 py-2 text-right">Deducted</th><th className="px-3 py-2" />
            </tr></thead>
            <tbody>
              {rows.map((r) => {
                const e = edits[r.employee_id];
                const dirty = e && (String(e.amount) !== String(r.manual ?? "") || (e.note || "") !== (r.note || ""));
                return (
                  <FragmentRow key={r.employee_id}>
                    <tr className="border-b border-ink/5 align-middle">
                      <td className="px-2"><button type="button" aria-label="Tax declaration" onClick={() => setOpen(open === r.employee_id ? null : r.employee_id)} className="p-1 text-ink/50 hover:text-ink">{open === r.employee_id ? <ChevronDown size={16} /> : <ChevronRight size={16} />}</button></td>
                      <td className="px-3 py-2"><div className="font-semibold text-ink">{r.name}</div><div className="text-xs text-ink/55 font-nums">{r.employee_code} · {r.location}</div></td>
                      <td className="px-3 py-2 capitalize">{r.regime}</td>
                      <td className="px-3 py-2 text-right font-nums">{r.projected == null ? "—" : formatINR(r.projected)}</td>
                      <td className="px-3 py-2"><input type="number" min="0" step="1" inputMode="decimal" aria-label={`Manual TDS for ${r.name}`} value={e ? e.amount : r.manual ?? ""} placeholder="use projected" onChange={(ev) => setEdit(r.employee_id, { amount: ev.target.value }, r)} className={`${FIELD} w-32`} /></td>
                      <td className="px-3 py-2"><input aria-label={`Note for ${r.name}`} value={e ? e.note : r.note || ""} placeholder="why" onChange={(ev) => setEdit(r.employee_id, { note: ev.target.value }, r)} className={`${FIELD} w-44`} /></td>
                      <td className="px-3 py-2 text-right font-nums font-semibold">{r.effective == null ? "—" : formatINR(r.effective)}{r.manual != null && <span className="ml-1 text-[10px] font-semibold text-jade-700">MANUAL</span>}</td>
                      <td className="px-3 py-2 whitespace-nowrap">
                        <button type="button" disabled={!dirty || busyId === r.employee_id} onClick={() => save(r)} className="inline-flex items-center gap-1 px-2.5 py-1 rounded-sm text-xs font-semibold bg-jade-600 text-white hover:bg-jade-700 disabled:opacity-30"><Save size={12} /> Save</button>
                        {r.manual != null && <button type="button" disabled={busyId === r.employee_id} onClick={() => reset(r)} className="ml-1.5 inline-flex items-center gap-1 px-2.5 py-1 rounded-sm text-xs font-semibold border border-ink/20 hover:bg-ink/5 disabled:opacity-30"><RotateCcw size={12} /> Use projected</button>}
                      </td>
                    </tr>
                    {open === r.employee_id && <tr><td colSpan={8} className="p-0"><DeclarationEditor row={r} financialYear={data.financial_year} onSaved={load} /></td></tr>}
                  </FragmentRow>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function FragmentRow({ children }) { return <>{children}</>; }
