import { ArrowLeft } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import MonthPicker, { usePayMonth } from "../../../components/MonthPicker.jsx";
import ExportButton from "../../../components/ExportButton.jsx";
import ReportFilter, { useReportFilter } from "../../../components/ReportFilter.jsx";
import api from "../../../lib/api.js";
import { useAuth } from "../../../lib/auth.jsx";
import { formatINR } from "../../../lib/format.js";

import EmptyState from "../../../components/EmptyState.jsx";
const MONTH_NAMES = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

// Read key (from /api/payroll) vs. write key (hr_salary_structure column,
// see backend/routers/salary_structure.py's LUMPSUM_FIELDS) only differ for
// Arrear. The summary's "arrear" also holds approved arrears, so only its
// structure share ("structure_arrear") is edited and saved here.
const EDITABLE_COLUMNS = [
  { readKey: "structure_arrear", writeKey: "earn_arrear", label: "Arrear" },
  { readKey: "earn_bonus", writeKey: "earn_bonus", label: "Bonus" },
  { readKey: "earn_leave_encash", writeKey: "earn_leave_encash", label: "Leave Encash" },
  { readKey: "earn_performance_linked_pay", writeKey: "earn_performance_linked_pay", label: "Performance Linked Pay (variable)" },
  { readKey: "ded_loan_int", writeKey: "ded_loan_int", label: "Loan_Int" },
  { readKey: "ded_other_ded", writeKey: "ded_other_ded", label: "OtherDed" },
  { readKey: "ded_salary_advance", writeKey: "ded_salary_advance", label: "Salary Advance" },
  { readKey: "ded_pf_arrear", writeKey: "ded_pf_arrear", label: "PF_Arrear" },
];

// Without the structure share (an older server) an edit could write approved arrears back, so the row is read-only.
const isLocked = (r) => r.structure_arrear === undefined;

// Worked out once on load, so typing in the Arrear cell never moves the approved figure.
const withApproved = (r) => ({
  ...r,
  approved_arrear: isLocked(r) ? undefined : Math.round(((r.arrear || 0) - r.structure_arrear) * 100) / 100,
});

async function exportExcel(rows, year, month, suffix = "") {
  const XLSX = await import("xlsx");
  const data = rows.map((r) => {
    const row = { "Emp Code": r.employee_code, "Emp Name": r.name };
    for (const c of EDITABLE_COLUMNS) row[c.label] = r[c.readKey] ?? (c.readKey === "structure_arrear" ? "" : 0);
    row["Approved arrears"] = r.approved_arrear ?? "";
    row["TDS"] = r.ded_tds ?? 0;
    return row;
  });
  const ws = XLSX.utils.json_to_sheet(data);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Lumpsum");
  XLSX.writeFile(wb, `jade-hr-lumpsum-${MONTH_NAMES[month - 1]}-${year}${suffix}.xlsx`);
}

export default function LumpsumReport() {
  const { can } = useAuth();
  const canEdit = can("salary.edit");
  const [year, month, setPeriod] = usePayMonth();
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [savingId, setSavingId] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    setLoading(true);
    setError("");
    api.get("/api/payroll", { params: { year, month } })
      .then(({ data }) => live && setRows(data.map(withApproved)))
      .catch(() => { if (live) { setRows([]); setError("Could not load this month"); } })
      .finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [year, month]);

  const filter = useReportFilter(rows);
  const shown = filter.filtered;
  // The cell's value when it was focused: a blur saves only if it really changed.
  const focused = useRef(null);

  const setCell = (employeeId, readKey, value) => {
    setRows((prev) => prev.map((r) => (r.employee_id === employeeId ? { ...r, [readKey]: value } : r)));
  };

  const saveRow = async (row, readKey) => {
    const before = focused.current;
    if (!before || before.employeeId !== row.employee_id || before.readKey !== readKey) return;
    focused.current = null;
    if ((Number(row[readKey]) || 0) === (Number(before.value) || 0)) return;
    setSavingId(row.employee_id);
    setError("");
    try {
      const body = { period_year: year, period_month: month };
      for (const c of EDITABLE_COLUMNS) body[c.writeKey] = Number(row[c.readKey]) || 0;
      await api.put(`/api/employees/${row.employee_id}/lumpsum`, body);
    } catch (err) {
      setCell(row.employee_id, readKey, before.value); // show what is actually stored
      setError(err.response?.data?.detail || `Could not save ${row.name}`);
    } finally {
      setSavingId(null);
    }
  };

  return (
    <div>
      <Link to="/admin/reports" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink transition-colors">
        <ArrowLeft size={13} /> Back to reports
      </Link>
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 mt-2 mb-6">
        <div>
          <h2 className="font-display text-2xl text-ink">Lumpsum report</h2>
          <p className="text-xs text-ink/70 font-nums mt-0.5">
            {canEdit ? "One-off salary adjustments for this pay period — click a figure to edit, it saves on blur." : "One-off salary adjustments for this pay period."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          <MonthPicker year={year} month={month} onChange={setPeriod} />
          <ExportButton onExport={() => exportExcel(shown, year, month, filter.fileSuffix)} disabled={loading || !shown.length} label={filter.exportLabel()} />
        </div>
      </div>

      {error && <p className="text-sm text-rust-600 mb-4">{error}</p>}

      <ReportFilter filter={filter} />

      <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Employee</th>
              {EDITABLE_COLUMNS.map((c) => (
                <th key={c.readKey} className="px-3 py-3 font-semibold text-[11px] text-ink/70 text-right">{c.label}</th>
              ))}
              <th className="px-3 py-3 font-semibold text-[11px] text-ink/70 text-right">
                Approved arrears
                <span className="block normal-case font-normal text-ink/70 text-[10px]">from Arrears page</span>
              </th>
              <th className="px-3 py-3 font-semibold text-[11px] text-ink/70 text-right">
                TDS
                <span className="block normal-case font-normal text-ink/70 text-[10px]">from Tax Declaration</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-4 py-8 text-ink/70 text-center" colSpan={EDITABLE_COLUMNS.length + 3}><span className="t-shimmer" data-text="Loading…">Loading…</span></td></tr>
            ) : shown.length === 0 && filter.active ? (
              <tr><td colSpan={EDITABLE_COLUMNS.length + 3}><EmptyState title="No employees match" action={{ label: "Clear filters", onClick: filter.clear }}>Try a different name or location.</EmptyState></td></tr>
            ) : rows.length === 0 ? (
              <tr><td colSpan={EDITABLE_COLUMNS.length + 3}><EmptyState title="No employees found" action={{ label: "Open employees", to: "/admin/employees" }}>Employees show here once they are added and active.</EmptyState></td></tr>
            ) : (
              shown.map((r) => (
                <tr key={r.employee_id} className="border-b border-ink/[0.06] last:border-0 hover:bg-manila/50 transition-colors">
                  <td className="px-4 py-3">
                    <span className="text-ink font-medium">{r.name}</span>
                    <div className="text-xs text-ink/70 font-nums">{r.employee_code}</div>
                  </td>
                  {EDITABLE_COLUMNS.map((c) => (
                    <td key={c.readKey} className="px-2 py-2 text-right">
                      {canEdit && !isLocked(r) ? (
                        <input aria-label="Amount"
                          type="number"
                          className="w-28 rounded-sm border border-ink/15 bg-manila/40 px-4 py-1.5 text-sm font-nums text-right text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 disabled:opacity-50"
                          value={r[c.readKey] ?? 0}
                          disabled={savingId === r.employee_id}
                          onChange={(e) => setCell(r.employee_id, c.readKey, e.target.value)}
                          onFocus={() => { focused.current = { employeeId: r.employee_id, readKey: c.readKey, value: r[c.readKey] }; }}
                          onBlur={() => saveRow(r, c.readKey)}
                        />
                      ) : (
                        <span className="font-nums pr-2">{r[c.readKey] === undefined && isLocked(r) ? "—" : formatINR(r[c.readKey] ?? 0)}</span>
                      )}
                    </td>
                  ))}
                  <td className="px-4 py-3 font-nums text-right text-ink/70">{isLocked(r) ? "—" : formatINR(r.approved_arrear)}</td>
                  <td className="px-4 py-3 font-nums text-right text-ink/70">{formatINR(r.ded_tds ?? 0)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
