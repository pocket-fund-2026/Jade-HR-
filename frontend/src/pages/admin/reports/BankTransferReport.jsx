import { ArrowLeft } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import MonthPicker, { usePayMonth } from "../../../components/MonthPicker.jsx";
import ExportButton from "../../../components/ExportButton.jsx";
import ReportFilter, { useReportFilter } from "../../../components/ReportFilter.jsx";
import api from "../../../lib/api.js";
import { formatINR } from "../../../lib/format.js";

import EmptyState from "../../../components/EmptyState.jsx";
const MONTH_NAMES = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

const byTransferMode = (r) => !r.payment_mode || r.payment_mode === "Bank Transfer";

// Why someone is not in the transfer file; an empty list means they are paid by it.
function reasonsLeftOut(r, includeHeld) {
  if (r.calc_error) return ["Pay could not be calculated"];
  if (!byTransferMode(r)) return [`Paid by ${r.payment_mode}`];
  const reasons = [];
  if (r.total_payable < 0) reasons.push("Net pay is negative");
  else if (!(r.total_payable > 0)) reasons.push("Nothing to pay");
  const flag = (r.pay_checks || []).find((f) => f.key === "bank_details");
  if (flag) reasons.push(`Bank details: ${flag.detail}`);
  else if (!r.bank_account_no || !r.bank_ifsc) reasons.push("Bank details missing");
  if (r.salary_hold && !includeHeld) reasons.push("Salary on hold");
  return reasons;
}

async function exportExcel(rows, leftOut, year, month, suffix) {
  const XLSX = await import("xlsx");
  const data = rows.map((r) => ({
    "Employee Code": r.employee_code,
    "Name": r.name,
    "Bank Name": r.bank_name,
    "Account Number": r.bank_account_no,
    "IFSC": r.bank_ifsc,
    "Net Salary": r.total_payable,
  }));
  const notInFile = leftOut.map((r) => ({
    "Employee Code": r.employee_code,
    "Name": r.name,
    "Payment Mode": r.payment_mode || "Bank Transfer",
    "Net Salary": r.calc_error ? "" : r.total_payable,
    "Reason": r.reasons.join("; "),
  }));
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, XLSX.utils.json_to_sheet(data), "Bank Transfer");
  XLSX.utils.book_append_sheet(
    wb,
    XLSX.utils.json_to_sheet(notInFile, { header: ["Employee Code", "Name", "Payment Mode", "Net Salary", "Reason"] }),
    "Not in file",
  );
  XLSX.writeFile(wb, `jade-hr-bank-transfer-${MONTH_NAMES[month - 1]}-${year}${suffix}.xlsx`);
}

export default function BankTransferReport() {
  const [year, month, setPeriod] = usePayMonth();
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  // Deliberately not remembered: paying held salaries has to be chosen each time.
  const [includeHeld, setIncludeHeld] = useState(false);

  useEffect(() => {
    let live = true;
    setLoading(true);
    setError("");
    setIncludeHeld(false);
    api.get("/api/payroll", { params: { year, month } })
      .then(({ data }) => live && setRows(data))
      .catch(() => { if (live) { setRows([]); setError("Could not load this month"); } })
      .finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [year, month]);

  const filter = useReportFilter(rows);
  const checked = filter.filtered.map((r) => ({ ...r, reasons: reasonsLeftOut(r, includeHeld) }));
  const inFile = checked.filter((r) => !r.reasons.length);
  const leftOut = checked.filter((r) => r.reasons.length);
  const allInFile = rows.filter((r) => !reasonsLeftOut(r, includeHeld).length).length;
  const heldCount = filter.filtered.filter((r) => r.salary_hold).length;
  const total = inFile.reduce((s, r) => s + r.total_payable, 0);

  return (
    <div>
      <Link to="/admin/reports" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink transition-colors">
        <ArrowLeft size={13} /> Back to reports
      </Link>
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 mt-2 mb-6">
        <h2 className="font-display text-2xl text-ink">Bank Transfer — Salary</h2>
        <div className="flex flex-wrap items-center gap-4">
          <MonthPicker year={year} month={month} onChange={setPeriod} />
          <ExportButton
            onExport={() => exportExcel(inFile, leftOut, year, month, filter.fileSuffix)}
            disabled={loading || !inFile.length}
            label={filter.exportLabel(inFile.length, allInFile)}
          />
        </div>
      </div>

      <ReportFilter filter={filter} />
      {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mb-4">{error}</p>}

      <div className="flex flex-wrap items-end gap-6 mb-6">
        <div className="bg-paper rounded-sm shadow-card px-5 py-4 border-t-2 border-jade-500 max-w-xs">
          <p className="text-[11px] font-semibold text-ink/70">Total to transfer ({inFile.length} employees)</p>
          <p className="font-display text-2xl text-jade-700 mt-1">{formatINR(total)}</p>
        </div>
        <label className="flex items-center gap-2 text-sm text-ink/70">
          <input type="checkbox" checked={includeHeld} onChange={(e) => setIncludeHeld(e.target.checked)} className="w-4 h-4 accent-jade-600" />
          Include people on salary hold ({heldCount})
        </label>
      </div>

      <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto mb-6">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Employee</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Bank</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Account no</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70"><abbr className="acr">IFSC</abbr></th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Net salary</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-4 py-8 text-ink/70 text-center" colSpan={5}><span className="t-shimmer" data-text="Loading…">Loading…</span></td></tr>
            ) : inFile.length === 0 ? (
              <tr><td colSpan={5}><EmptyState title="Nobody to transfer" action={filter.active ? { label: "Clear filters", onClick: filter.clear } : { label: "Open payroll", to: "/admin/payroll" }}>Anyone left out is listed below with the reason.</EmptyState></td></tr>
            ) : (
              inFile.map((r) => (
                <tr key={r.employee_id} className="border-b border-ink/[0.06] last:border-0 hover:bg-manila/50 transition-colors">
                  <td className="px-4 py-3">
                    <span className="text-ink font-medium">{r.name}</span>
                    {r.salary_hold && <span className="ml-1.5 text-[10px] font-semibold text-rust-500 bg-rust-50 border border-rust-500/40 rounded-sm px-1.5 py-0.5">On hold</span>}
                    <div className="text-xs text-ink/70 font-nums">{r.employee_code}</div>
                  </td>
                  <td className="px-4 py-3 text-ink/80">{r.bank_name || "—"}</td>
                  <td className="px-4 py-3 font-nums text-ink/80">{r.bank_account_no}</td>
                  <td className="px-4 py-3 font-nums text-ink/80">{r.bank_ifsc}</td>
                  <td className="px-4 py-3 font-nums font-semibold text-jade-700">{formatINR(r.total_payable)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {!loading && leftOut.length > 0 && (
        <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
          <p className="px-4 pt-3 pb-2 text-xs font-semibold text-ink/70">Not in the transfer file ({leftOut.length})</p>
          <table className="w-full text-sm tabular-nums">
            <tbody>
              {leftOut.map((r) => (
                <tr key={r.employee_id} className="border-t border-ink/[0.06]">
                  <td className="px-4 py-2.5 text-ink font-medium">{r.name} <span className="text-ink/70 font-nums text-xs">({r.employee_code})</span></td>
                  <td className="px-4 py-2.5 text-ink/70">{r.reasons.join("; ")}</td>
                  <td className="px-4 py-2.5 font-nums text-right">{r.calc_error ? "—" : formatINR(r.total_payable)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
