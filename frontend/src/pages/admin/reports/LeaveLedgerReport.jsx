import { ArrowLeft, FileSpreadsheet, SlidersHorizontal } from "lucide-react";
import { Fragment, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import api from "../../../lib/api.js";
import { formatDate } from "../../../lib/format.js";
import { LEAVE_LABELS } from "../../../lib/leaveTypes.js";

const today = new Date();

async function exportExcel(report) {
  const XLSX = await import("xlsx");
  const data = report.rows.map((r) => ({
    Date: r.date,
    Description: r.description,
    Cr: r.cr || "",
    Debit: r.debit || "",
    "Adjusted in Payslip": r.adjusted_in_payslip || "",
    "Leave Approved": r.leave_approved || "",
  }));
  data.push({ Date: "", Description: "TOTAL ->", Cr: report.total_cr, Debit: report.total_debit, "Adjusted in Payslip": report.total_adjusted_in_payslip, "Leave Approved": report.total_leave_approved });
  data.push({ Date: "", Description: "CLOSING BALANCE", Cr: report.closing_balance, Debit: "", "Adjusted in Payslip": "", "Leave Approved": "" });
  const ws = XLSX.utils.json_to_sheet(data);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Leave Ledger");
  XLSX.writeFile(wb, `jade-hr-leave-ledger-${report.employee_code}-${report.year}.xlsx`);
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
  const [employees, setEmployees] = useState([]);
  const [employeeId, setEmployeeId] = useState("");
  const [leaveType, setLeaveType] = useState("paid");
  const [year, setYear] = useState(today.getFullYear());
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api.get("/api/employees", { params: { lite: true } }).then(({ data }) => setEmployees(data));
  }, []);

  // The employee list already leaves out deactivated people until they are reactivated.
  const filteredEmployees = employees;

  const openLedger = (id) => {
    setLoading(true);
    setError("");
    api.get(`/api/leave-ledger/report/${id}`, { params: { leave_type: leaveType, year } })
      .then(({ data }) => setReport(data))
      .catch((err) => setError(err.response?.data?.detail || "Could not load report"))
      .finally(() => setLoading(false));
  };

  const search = () => {
    if (!employeeId) {
      setReport(null);
      setError("");
      return;
    }
    setLoading(true);
    setError("");
    api.get(`/api/leave-ledger/report/${employeeId}`, { params: { leave_type: leaveType, year } })
      .then(({ data }) => setReport(data))
      .catch((err) => setError(err.response?.data?.detail || "Could not load report"))
      .finally(() => setLoading(false));
  };

  return (
    <div>
      <Link to="/admin/reports" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink transition-colors">
        <ArrowLeft size={13} /> Back to reports
      </Link>
      <h2 className="font-display text-2xl text-ink mt-2 mb-6">Leave Ledger — Leave Detailed Report</h2>

      <div className="bg-paper rounded-sm shadow-card p-5 mb-6">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div>
            <label htmlFor="fld-83" className="block text-xs font-semibold text-ink/70 mb-1.5">Employee</label>
            <select id="fld-83"
              value={employeeId}
              onChange={(e) => setEmployeeId(e.target.value)}
              className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
            >
              <option value="">All employees (balances overview)</option>
              {filteredEmployees.map((e) => (
                <option key={e.id} value={e.id}>{e.employee_code} — {e.first_name} {e.last_name}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="fld-96" className="block text-xs font-semibold text-ink/70 mb-1.5">Leave type</label>
            <select id="fld-96"
              value={leaveType}
              onChange={(e) => setLeaveType(e.target.value)}
              className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
            >
              {Object.entries(LEAVE_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="fld-106" className="block text-xs font-semibold text-ink/70 mb-1.5">Year</label>
            <input id="fld-106"
              type="number"
              value={year}
              onChange={(e) => setYear(Number(e.target.value))}
              className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink font-nums focus:outline-none focus:ring-2 focus:ring-jade-500"
            />
          </div>
        </div>
        <div className="flex justify-end mt-4">
          <button
            onClick={search}
            className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 transition-colors"
          >
            Search
          </button>
        </div>
        {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mt-3">{error}</p>}
      </div>

      {!employeeId && !loading && <AllBalances onOpen={(id) => { setEmployeeId(id); openLedger(id); }} />}

      {loading && <p className="text-ink/70"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>}

      {employeeId && report && !loading && (
        <div className="bg-paper rounded-sm shadow-card p-6">
          <div className="flex flex-wrap items-center justify-between gap-4 mb-4">
            <p className="text-sm text-ink">
              <span className="font-semibold">Emp Code:</span> {report.employee_code}
              <span className="ml-4 font-semibold">Emp Name:</span> {report.employee_name}
              <span className="ml-4 font-semibold">Leave Type:</span> {LEAVE_LABELS[report.leave_type] || report.leave_type}
            </p>
            <button
              onClick={() => exportExcel(report)}
              className="flex items-center gap-2 bg-paper border border-ink/15 text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:border-jade-500 transition-colors"
            >
              <FileSpreadsheet size={15} /> Excel
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm tabular-nums">
              <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
                <tr className="border-b-2 border-ink/10">
                  <th className="px-3 py-2.5 font-semibold text-[11px] text-ink/70">Date</th>
                  <th className="px-3 py-2.5 font-semibold text-[11px] text-ink/70">Description</th>
                  <th className="px-3 py-2.5 font-semibold text-[11px] text-ink/70 text-right">Cr</th>
                  <th className="px-3 py-2.5 font-semibold text-[11px] text-ink/70 text-right">Debit</th>
                  <th className="px-3 py-2.5 font-semibold text-[11px] text-ink/70 text-right">Adjusted in payslip</th>
                  <th className="px-3 py-2.5 font-semibold text-[11px] text-ink/70 text-right">Leave approved</th>
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-ink/[0.06]">
                  <td className="px-3 py-2 font-nums text-ink/70">01-Jan-{report.year}</td>
                  <td className="px-3 py-2 text-ink">Opening balance</td>
                  <td className="px-3 py-2 font-nums text-right">{report.opening_balance}</td>
                  <td className="px-3 py-2 font-nums text-right">—</td>
                  <td className="px-3 py-2 font-nums text-right">—</td>
                  <td className="px-3 py-2 font-nums text-right">—</td>
                </tr>
                {report.rows.map((r, i) => (
                  <tr key={i} className="border-b border-ink/[0.06] last:border-0 hover:bg-manila/50 transition-colors">
                    <td className="px-3 py-2 font-nums text-ink/70">{formatDate(r.date)}</td>
                    <td className="px-3 py-2 text-ink">{r.description}</td>
                    <td className="px-3 py-2 font-nums text-right">{r.cr || "—"}</td>
                    <td className="px-3 py-2 font-nums text-right">{r.debit || "—"}</td>
                    <td className="px-3 py-2 font-nums text-right">{r.adjusted_in_payslip || "—"}</td>
                    <td className="px-3 py-2 font-nums text-right">{r.leave_approved || "—"}</td>
                  </tr>
                ))}
                <tr className="border-t-2 border-ink/10 font-semibold">
                  <td className="px-3 py-2.5"></td>
                  <td className="px-3 py-2.5">TOTAL -&gt;</td>
                  <td className="px-3 py-2.5 font-nums text-right">{report.total_cr}</td>
                  <td className="px-3 py-2.5 font-nums text-right">{report.total_debit}</td>
                  <td className="px-3 py-2.5 font-nums text-right">{report.total_adjusted_in_payslip}</td>
                  <td className="px-3 py-2.5 font-nums text-right">{report.total_leave_approved}</td>
                </tr>
                <tr className="font-semibold text-jade-700">
                  <td className="px-3 py-2.5"></td>
                  <td className="px-3 py-2.5">
                    CLOSING BALANCE
                    <div className="text-[11px] font-normal text-ink/70">(higher value taken between Approved and Payslip)</div>
                  </td>
                  <td className="px-3 py-2.5 font-nums text-right" colSpan={4}>{report.closing_balance}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
