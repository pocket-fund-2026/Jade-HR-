import { ArrowLeft, FileSpreadsheet, SlidersHorizontal } from "lucide-react";
import { Fragment, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import api from "../../../lib/api.js";
import { formatDate } from "../../../lib/format.js";

const today = new Date();

const ddmmyyyy = (iso) => { const [y, m, d] = String(iso).slice(0, 10).split("-"); return `${d}-${m}-${y}`; };

// The sheet layout: Emp Code | Emp Name | Leave Type | Date | Description | Cr | Debit | Adjusted in Payslip | Leave Approved,
// per person, then a TOTAL row and a CLOSING BALANCE row.
function sheetRows(reports) {
  const out = [];
  for (const rep of reports) {
    const base = { "Emp Code": rep.employee_code, "Emp Name": rep.employee_name, "Leave Type": "PL" };
    if (rep.opening_balance) out.push({ ...base, Date: `01-01-${rep.year}`, Description: "Opening Balance (carried forward)", Cr: rep.opening_balance, Debit: "", "Adjusted in Payslip": "", "Leave Approved": "" });
    for (const r of rep.rows) out.push({ ...base, Date: ddmmyyyy(r.date), Description: r.description, Cr: r.cr || "", Debit: r.debit || "", "Adjusted in Payslip": r.adjusted_in_payslip || "", "Leave Approved": r.leave_approved || "" });
    const end = `31-12-${rep.year}`;
    out.push({ ...base, Date: end, Description: "TOTAL- >", Cr: rep.total_cr + (rep.opening_balance || 0), Debit: rep.total_debit || "", "Adjusted in Payslip": rep.total_adjusted_in_payslip || "", "Leave Approved": rep.total_leave_approved || "" });
    out.push({ ...base, Date: end, Description: "CLOSING BALANCE (higher value taken between Approved and Payslip)", Cr: rep.closing_balance, Debit: "", "Adjusted in Payslip": "", "Leave Approved": "" });
  }
  return out;
}

async function exportExcel(reports, year) {
  const XLSX = await import("xlsx");
  const ws = XLSX.utils.json_to_sheet(sheetRows(reports), { header: ["Emp Code", "Emp Name", "Leave Type", "Date", "Description", "Cr", "Debit", "Adjusted in Payslip", "Leave Approved"] });
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, `Table ${year}`);
  XLSX.writeFile(wb, `jade-hr-leave-ledger-${year}.xlsx`);
}

const todayIso = () => new Date().toISOString().slice(0, 10);

// Everyone at a glance: Paid Leave balance as of today, with an inline Adjust form (writes the same ledger entry the
// Leave Entry page does, so balances, payslips and each person's ledger report all move together).
function AllBalances({ onOpen }) {
  const [data, setData] = useState(null);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(null);
  const [form, setForm] = useState({ amount: "", remarks: "", entry_date: todayIso() });
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const load = () => api.get("/api/leave-ledger/balances").then(({ data: d }) => setData(d)).catch((err) => setError(err.response?.data?.detail || "Could not load balances"));
  useEffect(() => { load(); }, []);

  const save = async (row) => {
    const amount = Number(form.amount);
    if (!amount || !form.remarks.trim()) { setError("Enter a non-zero number of days and a reason."); return; }
    setSaving(true); setError("");
    try {
      await api.post("/api/leave-ledger", {
        employee_id: row.id, leave_type: "paid", transaction_type: "adjustment",
        amount, remarks: form.remarks.trim(), entry_date: form.entry_date,
      });
      setMsg(`${amount > 0 ? "+" : ""}${amount} day(s) recorded for ${row.name}.`);
      setOpen(null); setForm({ amount: "", remarks: "", entry_date: todayIso() });
      await load();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save the adjustment");
    } finally { setSaving(false); }
  };

  if (!data) return <p className="text-ink/70">{error || "Loading balances…"}</p>;
  const rows = data.rows.filter((r) => `${r.employee_code} ${r.name} ${r.location || ""}`.toLowerCase().includes(q.toLowerCase()));
  const inputCls = "rounded-sm border border-ink/15 bg-paper px-3 py-1.5 text-sm text-ink font-nums focus:outline-none focus:ring-2 focus:ring-jade-500";

  return (
    <div className="bg-paper rounded-sm shadow-card p-6">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <p className="text-sm text-ink"><span className="font-semibold">Paid Leave balance of everyone</span> as of {formatDate(data.as_of)} ({rows.length} of {data.rows.length})</p>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name, code or location" aria-label="Search employees" className={`${inputCls} w-64`} />
      </div>
      {msg && <p className="text-sm text-jade-700 border-l-2 border-jade-500 pl-2.5 py-0.5 mb-3">{msg}</p>}
      {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mb-3">{error}</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              {["Code", "Name", "Location", "Balance (days)", ""].map((h, i) => <th key={i} className={`px-3 py-2.5 font-semibold text-[11px] text-ink/70 ${i === 3 ? "text-right" : ""}`}>{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <Fragment key={r.id}>
                <tr className="border-b border-ink/[0.06] hover:bg-manila/50 transition-colors">
                  <td className="px-3 py-2 font-nums text-ink/70">{r.employee_code}</td>
                  <td className="px-3 py-2 text-ink">{r.name}{!r.is_active ? " (Inactive)" : ""}</td>
                  <td className="px-3 py-2 text-ink/70">{r.location || "—"}</td>
                  <td className="px-3 py-2 font-nums text-right font-semibold">{r.balance}</td>
                  <td className="px-3 py-2 text-right whitespace-nowrap">
                    <button onClick={() => onOpen(r.id)} className="text-xs text-jade-700 hover:underline mr-3">View ledger</button>
                    <button onClick={() => { setOpen(open === r.id ? null : r.id); setError(""); setMsg(""); }} className="inline-flex items-center gap-1 text-xs font-semibold text-ink hover:text-jade-700">
                      <SlidersHorizontal size={12} /> Adjust
                    </button>
                  </td>
                </tr>
                {open === r.id && (
                  <tr className="bg-manila/40 border-b border-ink/[0.06]">
                    <td colSpan={5} className="px-3 py-3">
                      <div className="flex flex-wrap items-end gap-3">
                        <label className="text-xs font-semibold text-ink/70">Days (+ adds, − removes)
                          <input type="number" step="0.5" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} className={`${inputCls} block w-28 mt-1`} />
                        </label>
                        <label className="text-xs font-semibold text-ink/70">Date
                          <input type="date" value={form.entry_date} onChange={(e) => setForm({ ...form, entry_date: e.target.value })} className={`${inputCls} block mt-1`} />
                        </label>
                        <label className="text-xs font-semibold text-ink/70 flex-1 min-w-[14rem]">Reason (kept in the audit trail)
                          <input value={form.remarks} onChange={(e) => setForm({ ...form, remarks: e.target.value })} className={`${inputCls} block w-full mt-1`} />
                        </label>
                        <button disabled={saving} onClick={() => save(r)} className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 transition-colors disabled:opacity-50">
                          {saving ? "Saving…" : "Save adjustment"}
                        </button>
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function LeaveLedgerReport() {
  const [tab, setTab] = useState("ledger");
  const [year, setYear] = useState(today.getFullYear());
  const [status, setStatus] = useState("active");
  const [q, setQ] = useState("");
  const [reports, setReports] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setReports(null); setError("");
    api.get("/api/leave-ledger/report-all", { params: { year, status } })
      .then(({ data }) => setReports(data.reports))
      .catch((err) => setError(err.response?.data?.detail || "Could not load the leave ledger"));
  }, [year, status]);

  const needle = q.trim().toLowerCase();
  const shown = (reports || []).filter((r) => !needle || `${r.employee_code} ${r.employee_name} ${r.location || ""}`.toLowerCase().includes(needle));
  const inputCls = "rounded-sm border border-ink/15 bg-paper px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";
  const th = "px-3 py-2.5 font-semibold text-[11px] text-ink/70";

  return (
    <div>
      <Link to="/admin/reports" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink transition-colors">
        <ArrowLeft size={13} /> Back to reports
      </Link>
      <h2 className="font-display text-2xl text-ink mt-2 mb-6">Leave Ledger</h2>

      <div className="flex gap-1 mb-4">
        {[["ledger", "Ledger (sheet format)"], ["balances", "Balances today"]].map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} className={`px-4 py-2 text-sm rounded-sm font-semibold ${tab === k ? "bg-ledger-800 text-manila" : "bg-paper border border-ink/15 text-ink/70 hover:text-ink"}`}>{l}</button>
        ))}
      </div>

      {tab === "balances" && <AllBalances onOpen={(id) => { api.get("/api/leave-ledger/balances").then(({ data }) => { const r = data.rows.find((x) => x.id === id); if (r) setQ(r.employee_code); setTab("ledger"); }); }} />}

      {tab === "ledger" && (
        <div className="bg-paper rounded-sm shadow-card p-5">
          <div className="flex flex-wrap items-end gap-4 mb-4">
            <label className="text-xs font-semibold text-ink/70 flex-1 min-w-[16rem]">Search by name, code or location
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type to find someone…" aria-label="Search employees" className={`${inputCls} block w-full mt-1`} />
            </label>
            <label className="text-xs font-semibold text-ink/70">Year
              <input type="number" value={year} onChange={(e) => setYear(Number(e.target.value))} className={`${inputCls} block w-28 mt-1 font-nums`} />
            </label>
            <label className="text-xs font-semibold text-ink/70">Show
              <select value={status} onChange={(e) => setStatus(e.target.value)} className={`${inputCls} block mt-1`}>
                <option value="active">Active staff</option>
                <option value="both">Active + inactive</option>
                <option value="inactive">Inactive only</option>
              </select>
            </label>
            <button disabled={!shown.length} onClick={() => exportExcel(shown, year)} className="flex items-center gap-2 bg-paper border border-ink/15 text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:border-jade-500 transition-colors disabled:opacity-50">
              <FileSpreadsheet size={15} /> Excel ({shown.length})
            </button>
          </div>
          {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mb-3">{error}</p>}
          {!reports && !error && <p className="text-ink/70"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>}
          {reports && shown.length === 0 && <p className="text-sm text-ink/70">No one matches.</p>}
          {reports && shown.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-sm tabular-nums">
                <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
                  <tr className="border-b-2 border-ink/10">
                    {["Emp Code", "Emp Name", "Leave Type", "Date", "Description", "Cr", "Debit", "Adjusted in Payslip", "Leave Approved"].map((h, i) => <th key={h} className={`${th} ${i >= 5 ? "text-right" : ""}`}>{h}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {shown.map((rep) => (
                    <Fragment key={rep.employee_id}>
                      {rep.opening_balance ? (
                        <tr className="border-b border-ink/[0.06]">
                          <td className="px-3 py-1.5 font-nums text-ink/70">{rep.employee_code}</td><td className="px-3 py-1.5">{rep.employee_name}</td><td className="px-3 py-1.5">PL</td>
                          <td className="px-3 py-1.5 font-nums text-ink/70">01-01-{rep.year}</td><td className="px-3 py-1.5">Opening Balance (carried forward)</td>
                          <td className="px-3 py-1.5 font-nums text-right">{rep.opening_balance}</td><td colSpan={3}></td>
                        </tr>
                      ) : null}
                      {rep.rows.map((r, i) => (
                        <tr key={i} className="border-b border-ink/[0.06] hover:bg-manila/50 transition-colors">
                          <td className="px-3 py-1.5 font-nums text-ink/70">{rep.employee_code}</td><td className="px-3 py-1.5">{rep.employee_name}</td><td className="px-3 py-1.5">PL</td>
                          <td className="px-3 py-1.5 font-nums text-ink/70">{ddmmyyyy(r.date)}</td><td className="px-3 py-1.5">{r.description}</td>
                          <td className="px-3 py-1.5 font-nums text-right">{r.cr || ""}</td><td className="px-3 py-1.5 font-nums text-right">{r.debit || ""}</td>
                          <td className="px-3 py-1.5 font-nums text-right">{r.adjusted_in_payslip || ""}</td><td className="px-3 py-1.5 font-nums text-right">{r.leave_approved || ""}</td>
                        </tr>
                      ))}
                      <tr className="border-t-2 border-ink/10 font-semibold bg-manila/30">
                        <td className="px-3 py-2">{rep.employee_code}</td><td className="px-3 py-2">{rep.employee_name}</td><td className="px-3 py-2">PL</td>
                        <td className="px-3 py-2 font-nums">31-12-{rep.year}</td><td className="px-3 py-2">TOTAL- &gt;</td>
                        <td className="px-3 py-2 font-nums text-right">{rep.total_cr + (rep.opening_balance || 0)}</td><td className="px-3 py-2 font-nums text-right">{rep.total_debit || ""}</td>
                        <td className="px-3 py-2 font-nums text-right">{rep.total_adjusted_in_payslip || ""}</td><td className="px-3 py-2 font-nums text-right">{rep.total_leave_approved || ""}</td>
                      </tr>
                      <tr className="font-semibold text-jade-700 border-b-4 border-ink/10">
                        <td className="px-3 py-2">{rep.employee_code}</td><td className="px-3 py-2">{rep.employee_name}</td><td className="px-3 py-2">PL</td>
                        <td className="px-3 py-2 font-nums">31-12-{rep.year}</td>
                        <td className="px-3 py-2">CLOSING BALANCE<div className="text-[11px] font-normal text-ink/70">(higher value taken between Approved and Payslip)</div></td>
                        <td className="px-3 py-2 font-nums text-right">{rep.closing_balance}</td><td colSpan={3}></td>
                      </tr>
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
