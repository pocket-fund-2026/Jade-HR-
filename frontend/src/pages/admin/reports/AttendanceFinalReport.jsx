import { ArrowLeft, FileSpreadsheet } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import EmptyState from "../../../components/EmptyState.jsx";
import api from "../../../lib/api.js";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const FIELD = "rounded-sm border border-ink/15 bg-paper px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";
// Columns in the order HR asked for them.
const COLS = [
  ["present", "Present days (after deductions)"], ["weekoff", "Week off"], ["pl", "PL"], ["holiday", "Holiday"], ["comp_off", "Comp-off taken"],
  ["half_day", "Half day"], ["deductions", "Deductions (days)"], ["absent", "Absent days"], ["total_attendance", "Total attendance (paid days)"],
  ["ot_hours", "OT (hours)"],
];
const fmt = (n) => (Number.isInteger(n) ? String(n) : (Math.round(n * 100) / 100).toString());

// The pay period labelled "November" runs 23 Oct - 22 Nov: from the 23rd the current period is next month's.
function currentPeriod() {
  const t = new Date();
  let y = t.getFullYear(), m = t.getMonth() + 1;
  if (t.getDate() >= 23) { m += 1; if (m > 12) { m = 1; y += 1; } }
  return { y, m };
}

async function exportExcel(rows, year, month) {
  const XLSX = await import("xlsx");
  const data = rows.map((r) => ({
    "Employee Code": r.employee_code, "Employee Name": r.name, Location: r.location,
    ...Object.fromEntries(COLS.map(([k, label]) => [label, r[k]])),
  }));
  const ws = XLSX.utils.json_to_sheet(data);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Attendance Final Sheet");
  XLSX.writeFile(wb, `jade-hr-attendance-final-sheet-${year}-${String(month).padStart(2, "0")}.xlsx`);
}

export default function AttendanceFinalReport() {
  const start = currentPeriod();
  const [year, setYear] = useState(start.y);
  const [month, setMonth] = useState(start.m);
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [loc, setLoc] = useState("");

  useEffect(() => {
    setData(null); setErr("");
    api.get("/api/reports/attendance-final", { params: { year, month } }).then(({ data: d }) => setData(d)).catch((e) => setErr(e.response?.data?.detail || "Could not load the report"));
  }, [year, month]);

  const locations = useMemo(() => [...new Set((data?.rows || []).map((r) => r.location).filter(Boolean))].sort(), [data]);
  const rows = useMemo(() => {
    const s = q.trim().toLowerCase();
    return (data?.rows || []).filter((r) => (!loc || r.location === loc) && (!s || `${r.name} ${r.employee_code}`.toLowerCase().includes(s)));
  }, [data, q, loc]);
  const totals = useMemo(() => Object.fromEntries(COLS.map(([k]) => [k, Math.round(rows.reduce((a, r) => a + (Number(r[k]) || 0), 0) * 100) / 100])), [rows]);
  const years = [start.y - 1, start.y, start.y + 1];

  return (
    <div>
      <Link to="/admin/reports" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink transition-colors"><ArrowLeft size={13} /> Back to reports</Link>
      <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4 mt-2 mb-5">
        <div>
          <h2 className="font-display text-2xl text-ink">Attendance Final Sheet</h2>
          <p className="text-xs text-ink/70 mt-0.5">
            One row per active employee for the pay cycle{data ? ` ${data.period_start} to ${data.period_end}` : ""}. Counts come from the same days the payslip uses, so Total attendance is the paid days on the payslip.
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <label className="block"><span className="block text-[11px] font-semibold text-ink/50 mb-1">Pay period</span>
            <select aria-label="Month" value={month} onChange={(e) => setMonth(Number(e.target.value))} className={FIELD}>{MONTHS.map((n, i) => <option key={n} value={i + 1}>{n}</option>)}</select></label>
          <label className="block"><span className="block text-[11px] font-semibold text-ink/50 mb-1">Year</span>
            <select aria-label="Year" value={year} onChange={(e) => setYear(Number(e.target.value))} className={FIELD}>{years.map((y) => <option key={y}>{y}</option>)}</select></label>
          <button type="button" onClick={() => exportExcel(rows, year, month)} disabled={!rows.length}
            className="flex items-center gap-2 bg-paper border border-ink/15 text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:border-jade-600 disabled:opacity-40">
            <FileSpreadsheet size={15} /> Export Excel
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 mb-3">
        <input type="search" aria-label="Search name or code" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name or code" className={`${FIELD} w-64`} />
        <select aria-label="Location" value={loc} onChange={(e) => setLoc(e.target.value)} className={FIELD}>
          <option value="">All locations</option>{locations.map((l) => <option key={l}>{l}</option>)}
        </select>
        {data && <span className="text-xs text-ink/60 ml-auto">{rows.length} of {data.rows.length} employees</span>}
      </div>
      {err && <p className="mb-3 text-sm text-rust-600">{err}</p>}

      <div className="bg-paper rounded-sm shadow-card overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              <th className="px-3 py-3 font-semibold text-[11px] text-ink/70">Code</th>
              <th className="px-3 py-3 font-semibold text-[11px] text-ink/70">Employee</th>
              {COLS.map(([k, label]) => <th key={k} className={`px-3 py-3 font-semibold text-[11px] text-right ${k === "total_attendance" ? "text-ink" : "text-ink/70"}`}>{label}</th>)}
            </tr>
          </thead>
          <tbody>
            {!data && !err && <tr><td colSpan={COLS.length + 2} className="px-4 py-8 text-center text-ink/70">Loading…</td></tr>}
            {data && rows.length === 0 && <tr><td colSpan={COLS.length + 2}><EmptyState title="Nobody matches">Try another name, code or location.</EmptyState></td></tr>}
            {rows.map((r) => (
              <tr key={r.employee_code} className="border-b border-ink/[0.06] last:border-0 hover:bg-manila/50 transition-colors">
                <td className="px-3 py-2.5 font-nums text-ink/80">{r.employee_code}</td>
                <td className="px-3 py-2.5"><span className="text-ink font-medium">{r.name}</span><div className="text-xs text-ink/60">{r.location}</div></td>
                {COLS.map(([k]) => (
                  <td key={k} className={`px-3 py-2.5 text-right font-nums ${k === "total_attendance" ? "font-semibold text-jade-700" : k === "absent" && r[k] > 0 ? "text-rust-600" : (r[k] === 0 ? "text-ink/35" : "")}`}>{fmt(r[k])}</td>
                ))}
              </tr>
            ))}
          </tbody>
          {data && rows.length > 0 && (
            <tfoot><tr className="border-t-2 border-ink/10 bg-manila/40 font-semibold">
              <td className="px-3 py-3" colSpan={2}>Total ({rows.length})</td>
              {COLS.map(([k]) => <td key={k} className="px-3 py-3 text-right font-nums">{fmt(totals[k])}</td>)}
            </tr></tfoot>
          )}
        </table>
      </div>
      <p className="mt-3 text-xs text-ink/60 max-w-3xl">
        Total attendance = Present + Week off + Holiday + PL + Comp-off + half of the Half days. Present is already after the late-coming deduction, so
        Present 6 with 0.5 deducted shows 5.5, and Deductions shows the 0.5. PL holds every paid leave type except comp-off. Half day counts half days and
        work-from-home days, which are paid half. Absent counts absent days, unpaid leave and the unpaid half of each half day. Present includes weekly offs worked.
        OT (hours) is the overtime hours on the payslip for the cycle. It is separate from the day counts and is not part of Total attendance.
      </p>
    </div>
  );
}
