import { ArrowLeft, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import AddArrearModal from "../../../components/AddArrearModal.jsx";
import { useConfirm } from "../../../components/ConfirmDialog.jsx";
import MonthPicker, { usePayMonth } from "../../../components/MonthPicker.jsx";
import ReportFilter, { useReportFilter } from "../../../components/ReportFilter.jsx";
import api from "../../../lib/api.js";
import { reasonsLeftOut } from "../../../lib/bankFile.js";
import { formatDate } from "../../../lib/format.js";

import EmptyState from "../../../components/EmptyState.jsx";

export default function SalaryPaidReport() {
  const [year, month, setPeriod] = usePayMonth();
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [arrearFor, setArrearFor] = useState(null);

  const [error, setError] = useState("");
  const [unpaidOnly, setUnpaidOnly] = useState(false);
  const [marking, setMarking] = useState(false);
  const confirm = useConfirm();
  // The month on screen right now, so a slow reply for another month is never applied to it.
  const period = `${year}-${month}`;
  const shownPeriod = useRef(period);
  shownPeriod.current = period;

  const load = () => {
    setLoading(true);
    setError("");
    api.get("/api/reports/salary-paid", { params: { year, month } })
      .then(({ data }) => { if (shownPeriod.current === period) setRows(data); })
      .catch(() => { if (shownPeriod.current === period) { setRows([]); setError("Could not load this month"); } })
      .finally(() => { if (shownPeriod.current === period) setLoading(false); });
  };

  useEffect(load, [year, month]);

  const setPaid = (employeeId, paid) => {
    if (shownPeriod.current !== period) return;
    setRows((rs) => rs.map((r) => (r.employee_id === employeeId ? { ...r, paid } : r)));
  };
  const save = (row, paid) => api.put(`/api/reports/salary-paid/${row.employee_id}`, { year, month, paid });
  const failure = (row, err) => `Could not save ${row.name} (${row.employee_code})${err.response?.data?.detail ? `: ${err.response.data.detail}` : ""}`;

  const togglePaid = async (row) => {
    setError("");
    setPaid(row.employee_id, !row.paid);
    try {
      await save(row, !row.paid);
    } catch (err) {
      setPaid(row.employee_id, row.paid);
      setError(failure(row, err));
    }
  };

  const filter = useReportFilter(rows);
  const view = unpaidOnly ? filter.filtered.filter((r) => !r.paid) : filter.filtered;
  const toMark = view.filter((r) => !r.paid && !r.salary_hold);
  const paidCount = filter.filtered.filter((r) => r.paid).length;
  const monthName = new Date(year, month - 1, 1).toLocaleString("en-IN", { month: "long", year: "numeric" });

  // Only people the bank transfer file would carry, as payroll stands now. Everyone else is ticked one by one.
  // One at a time, stopping at the first failure, so it is always clear how far it got.
  const markShown = async () => {
    setError("");
    setMarking(true);
    let payroll;
    try {
      payroll = (await api.get("/api/payroll", { params: { year, month } })).data;
    } catch {
      setError("Could not check these people against payroll, so nobody was marked. Try again.");
      setMarking(false);
      return;
    }
    setMarking(false);
    if (shownPeriod.current !== period) return;
    const payrollById = new Map(payroll.map((p) => [p.employee_id, p]));
    const list = [];
    const left = [];
    for (const row of toMark) {
      const pay = payrollById.get(row.employee_id);
      const reasons = pay ? reasonsLeftOut(pay, false) : ["Not in payroll for this month"];
      if (reasons.length) left.push(`${row.name} (${reasons.join("; ")})`);
      else list.push(row);
    }
    if (!list.length) {
      setError(`Nobody shown is in the bank transfer file, so nobody was marked. Tick these one by one once paid: ${left.join(", ")}.`);
      return;
    }
    const ok = await confirm(
      <span className="block">
        <span className="block">Mark {list.length} {list.length === 1 ? "person" : "people"} as paid for {monthName}? This is checked against payroll as it stands now, not against a file you downloaded earlier.</span>
        {left.length > 0 && <span className="block max-h-48 overflow-y-auto mt-2 text-xs">Not marked ({left.length}): {left.join(", ")}.</span>}
      </span>,
      { confirmLabel: "Mark as paid" },
    );
    if (!ok || shownPeriod.current !== period) return;
    setError("");
    setMarking(true);
    let done = 0;
    for (const row of list) {
      try {
        await save(row, true);
        done += 1;
        setPaid(row.employee_id, true);
      } catch (err) {
        setError(`${failure(row, err)}. Stopped after ${done} of ${list.length}.`);
        break;
      }
    }
    setMarking(false);
  };

  return (
    <div>
      <Link to="/admin/reports" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink transition-colors">
        <ArrowLeft size={13} /> Back to reports
      </Link>
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 mt-2 mb-2">
        <div>
          <h2 className="font-display text-2xl text-ink">Salary paid report</h2>
          <p className="text-xs text-ink/70 font-nums mt-0.5">
            Check off each employee once their salary for the month is paid out. If a past month wasn’t paid, add it as an arrear.
          </p>
        </div>
        <MonthPicker year={year} month={month} onChange={setPeriod} />
      </div>

      <ReportFilter filter={filter} />

      <div className="flex flex-wrap items-center gap-4 mb-4">
        <label className="flex items-center gap-2 text-sm text-ink/70">
          <input type="checkbox" checked={unpaidOnly} onChange={(e) => setUnpaidOnly(e.target.checked)} className="w-4 h-4 accent-jade-600" />
          Unpaid only
        </label>
        <button
          type="button"
          onClick={markShown}
          disabled={loading || marking || !toMark.length}
          className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 transition-colors disabled:opacity-40"
        >
          {marking ? "Working…" : "Mark shown bank transfers as paid"}
        </button>
      </div>

      {error && <p role="alert" className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mb-4">{error}</p>}

      <div className="bg-ledger-800 rounded-sm shadow-card p-6 relative overflow-hidden mb-6">
        <div className="pointer-events-none absolute inset-0 bg-ledger-weave" />
        <div className="relative flex justify-between items-baseline">
          <span className="font-display text-manila text-lg">Paid this month</span>
          <span className="font-nums font-semibold text-3xl text-manila">{paidCount} / {filter.filtered.length}</span>
        </div>
      </div>

      <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Employee</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Location</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Arrear this pay month</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Marked</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70 text-center">Paid</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-4 py-8 text-ink/70 text-center" colSpan={6}><span className="t-shimmer" data-text="Loading…">Loading…</span></td></tr>
            ) : rows.length > 0 && view.length === 0 ? (
              <tr><td colSpan={6}><EmptyState title={unpaidOnly && filter.filtered.length ? "Everyone shown is paid" : "No employees match"} action={{ label: "Show everyone", onClick: () => { filter.clear(); setUnpaidOnly(false); } }}>Change the name, location or Unpaid only choice.</EmptyState></td></tr>
            ) : rows.length === 0 ? (
              <tr><td colSpan={6}><EmptyState title="No active employees" action={{ label: "Open employees", to: "/admin/employees" }}>Employees show here once they are added and active.</EmptyState></td></tr>
            ) : (
              view.map((r) => (
                <tr key={r.employee_id} className={`border-b border-ink/[0.06] last:border-0 hover:bg-manila/50 transition-colors ${!r.paid ? "bg-rust-50/40" : ""}`}>
                  <td className="px-4 py-3">
                    <span className="text-ink font-medium">{r.name}</span>
                    {r.salary_hold && <span className="ml-1.5 text-[10px] font-semibold text-rust-500 bg-rust-50 border border-rust-500/40 rounded-sm px-1.5 py-0.5">On hold</span>}
                    <div className="text-xs text-ink/70 font-nums">{r.employee_code}</div>
                  </td>
                  <td className="px-4 py-3 text-ink/70">{r.location || "—"}</td>
                  <td className="px-4 py-3 font-nums">
                    {r.arrear_this_month ? (
                      <span className="text-jade-700 font-semibold">₹{r.arrear_this_month.toLocaleString("en-IN")}</span>
                    ) : (
                      <span className="text-ink/40">—</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-ink/70 text-xs">{r.marked_at ? formatDate(r.marked_at) : "—"}</td>
                  <td className="px-4 py-3 text-center">
                    <input
                      type="checkbox"
                      checked={r.paid}
                      onChange={() => togglePaid(r)}
                      disabled={marking}
                      aria-label={`Mark ${r.name} paid for this month`}
                      className="w-4 h-4 accent-jade-600 cursor-pointer"
                    />
                  </td>
                  <td className="px-4 py-3">
                    {!r.paid && (
                      <button
                        onClick={() => setArrearFor(r)}
                        className="flex items-center gap-1 text-ochre-700 hover:text-ochre-800 hover:underline text-xs font-medium"
                      >
                        <Plus size={12} /> Add arrear
                      </button>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {arrearFor && (
        <AddArrearModal
          employee={arrearFor}
          defaultPeriod={{ year, month }}
          onClose={() => setArrearFor(null)}
          onSaved={() => { setArrearFor(null); load(); }}
        />
      )}
    </div>
  );
}
