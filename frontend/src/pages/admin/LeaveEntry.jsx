import { CheckCircle2, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { useConfirm } from "../../components/ConfirmDialog.jsx";
import api from "../../lib/api.js";
import { formatDate } from "../../lib/format.js";
import { LEAVE_LABELS, selectableLeaveTypes } from "../../lib/leaveTypes.js";

import EmptyState from "../../components/EmptyState.jsx";
const TRANSACTION_TYPES = [
  { value: "credit", label: "Credit" },
  { value: "debit", label: "Debit" },
  { value: "adjustment", label: "Adjustment" },
  { value: "auto_credit", label: "Auto Credit" },
];

const today = () => new Date().toISOString().slice(0, 10);

function EntryForm({ employees, onAdded }) {
  const [employeeId, setEmployeeId] = useState("");
  const [leaveType, setLeaveType] = useState("paid");
  const [transactionType, setTransactionType] = useState("adjustment");
  const [amount, setAmount] = useState("");
  const [remarks, setRemarks] = useState("");
  const [entryDate, setEntryDate] = useState(today());
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const selectedEmployee = employees.find((e) => e.id === employeeId);
  const isCorporate = selectedEmployee?.employee_category === "corporate";
  // Manual ledger entries are Paid Leave only: comp-off has its own ledger and statutory leave has no balance.
  const availableTypes = selectableLeaveTypes(isCorporate).filter((t) => t === "paid");

  useEffect(() => {
    if (!availableTypes.includes(leaveType)) setLeaveType("paid");
  }, [employeeId]);

  const submit = async (e) => {
    e.preventDefault();
    if (!employeeId || amount === "") {
      setError("Employee and Leave Credit are required.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const amt = Number(amount);
      await api.post("/api/leave-ledger", {
        employee_id: employeeId,
        leave_type: leaveType,
        transaction_type: transactionType,
        amount: amt,
        remarks,
        entry_date: entryDate,
      });
      setAmount("");
      setRemarks("");
      onAdded(`Added ${amt > 0 ? "+" : ""}${amt.toFixed(2)} ${LEAVE_LABELS[leaveType] || leaveType} for ${selectedEmployee ? `${selectedEmployee.first_name} ${selectedEmployee.last_name || ""}`.trim() : "the employee"}.`);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not add entry");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={submit} className="bg-paper rounded-sm shadow-card p-6 mb-6">
      <p className="font-display text-lg text-ink mb-4">Leave transaction entry</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        <div>
          <label htmlFor="fld-69" className="block text-xs font-semibold text-ink/70 mb-1.5">Employee name</label>
          <select id="fld-69"
            value={employeeId}
            onChange={(e) => setEmployeeId(e.target.value)}
            className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
          >
            <option value="">Select an employee…</option>
            {employees.map((e) => (
              <option key={e.id} value={e.id}>
                {e.employee_code} — {e.first_name} {e.last_name}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="fld-84" className="block text-xs font-semibold text-ink/70 mb-1.5">Leave type</label>
          <select id="fld-84"
            value={leaveType}
            onChange={(e) => setLeaveType(e.target.value)}
            className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
          >
            {availableTypes.map((v) => <option key={v} value={v}>{LEAVE_LABELS[v]}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="fld-94" className="block text-xs font-semibold text-ink/70 mb-1.5">Transaction type</label>
          <select id="fld-94"
            value={transactionType}
            onChange={(e) => setTransactionType(e.target.value)}
            className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
          >
            {TRANSACTION_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="fld-104" className="block text-xs font-semibold text-ink/70 mb-1.5">Entry date</label>
          <input id="fld-104"
            type="date"
            value={entryDate}
            onChange={(e) => setEntryDate(e.target.value)}
            className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
          />
        </div>
        <div>
          <label htmlFor="fld-113" className="block text-xs font-semibold text-ink/70 mb-1.5">Leave credit</label>
          <input id="fld-113"
            type="number" step="0.5"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            placeholder="e.g. 2.00 or -2.00"
            aria-describedby="fld-113-hint"
            className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink font-nums focus:outline-none focus:ring-2 focus:ring-jade-500"
          />
          <p id="fld-113-hint" className="text-[11px] text-ink/55 mt-1">Positive adds days to the balance, negative takes them away. Half days allowed.</p>
        </div>
        <div>
          <label htmlFor="fld-123" className="block text-xs font-semibold text-ink/70 mb-1.5">Remarks</label>
          <input id="fld-123" required
            placeholder="Why, for the audit trail"
            value={remarks}
            onChange={(e) => setRemarks(e.target.value)}
            className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
          />
        </div>
      </div>
      {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mt-4">{error}</p>}
      <div className="flex justify-end mt-4">
        <button
          disabled={saving}
          className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50 transition-colors"
        >
          {saving ? "Adding…" : "Add Entry"}
        </button>
      </div>
    </form>
  );
}

const PAGE_SIZES = [20, 50, 100];

export default function LeaveEntry() {
  const confirm = useConfirm();
  const [employees, setEmployees] = useState([]);
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  // Active employees by default: entries for people who have left are rarely
  // looked at, and the toggle is one click away.
  const [status, setStatus] = useState("active");
  const [flash, setFlash] = useState("");
  const [employeeFilter, setEmployeeFilter] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  useEffect(() => {
    // Inactive people are needed for the ledger filter below; the entry form only offers active ones.
    api.get("/api/employees", { params: { lite: true, include_inactive: true } }).then(({ data }) => {
      setEmployees([...data].sort((a, b) => (a.is_active === b.is_active ? 0 : a.is_active ? -1 : 1)));
    });
  }, []);

  const load = () => {
    setLoading(true);
    api.get("/api/leave-ledger", {
      params: { status, employee_id: employeeFilter || undefined, page, page_size: pageSize },
    }).then(({ data }) => {
      setRows(data.rows);
      setTotal(data.total);
    }).finally(() => setLoading(false));
  };

  useEffect(load, [status, employeeFilter, page, pageSize]);
  useEffect(() => {
    if (!flash) return undefined;
    const t = setTimeout(() => setFlash(""), 8000);
    return () => clearTimeout(t);
  }, [flash]);

  const remove = async (id) => {
    if (!(await confirm("Delete this leave transaction entry?", { danger: true, confirmLabel: "Delete" }))) return;
    await api.delete(`/api/leave-ledger/${id}`);
    setFlash("Entry deleted. The balance no longer counts it.");
    load();
  };

  const activeEmployees = useMemo(() => employees.filter((e) => e.is_active), [employees]);
  const listed = useMemo(
    () => (status === "both" ? employees : employees.filter((e) => e.is_active === (status === "active"))),
    [employees, status],
  );

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div>
      <h2 className="font-display text-2xl text-ink mb-1">Leave entry</h2>
      <p className="text-sm text-ink/70 mb-6">Manually credit, debit, or adjust an employee’s leave balance.</p>

      <EntryForm employees={activeEmployees} onAdded={(msg) => { setFlash(msg); setPage(1); load(); }} />

      {flash && (
        <p role="status" className="rise-in flex items-center gap-2 mb-4 rounded-sm border-l-2 border-jade-500 bg-jade-500/10 px-4 py-2.5 text-sm text-jade-700">
          <CheckCircle2 size={15} className="flex-shrink-0" /> {flash}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-4 mb-4">
        <p className="font-display text-lg text-ink">
          Leave transaction log
          {!loading && <span className="ml-2 font-sans text-xs text-ink/55 font-nums">{total} entr{total === 1 ? "y" : "ies"}</span>}
        </p>
        <div className="flex flex-wrap items-center gap-4">
          <div className="flex rounded-sm border border-ink/15 overflow-hidden text-xs">
            {["active", "inactive", "both"].map((s) => (
              <button
                key={s}
                onClick={() => {
                  setStatus(s);
                  setPage(1);
                  // Drop a chosen person who is not in the newly selected group.
                  const chosen = employees.find((e) => e.id === employeeFilter);
                  if (chosen && s !== "both" && chosen.is_active !== (s === "active")) setEmployeeFilter("");
                }}
                className={`px-3 py-1.5 font-semibold capitalize transition-colors ${status === s ? "bg-ledger-800 text-manila" : "bg-paper text-ink/70 hover:text-ink"}`}
              >
                {s}
              </button>
            ))}
          </div>
          <select aria-label="Filter by employee"
            value={employeeFilter}
            onChange={(e) => { setEmployeeFilter(e.target.value); setPage(1); }}
            className="rounded-sm border border-ink/15 bg-paper px-4 py-2 text-xs text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
          >
            <option value="">All employees</option>
            {listed.map((e) => (
              <option key={e.id} value={e.id}>{e.employee_code} — {e.first_name} {e.last_name}</option>
            ))}
          </select>
          <select aria-label="Entries per page"
            value={pageSize}
            onChange={(e) => { setPageSize(Number(e.target.value)); setPage(1); }}
            className="rounded-sm border border-ink/15 bg-paper px-4 py-2 text-xs text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
          >
            {PAGE_SIZES.map((n) => <option key={n} value={n}>{n} / page</option>)}
          </select>
        </div>
      </div>

      <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Employee</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Emp code</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Leave type</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Transaction type</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Remarks</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Entry date</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Leave cr</th>
              <th className="px-4 py-3"></th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-4 py-8 text-ink/70 text-center" colSpan={8}><span className="t-shimmer" data-text="Loading…">Loading…</span></td></tr>
            ) : rows.length === 0 ? (
              <tr><td colSpan={8}><EmptyState title="No leave entries match" action={{ label: "Clear filters", onClick: () => { setStatus("both"); setEmployeeFilter(""); setPage(1); } }}>Try a different status or employee.</EmptyState></td></tr>
            ) : (
              rows.map((r) => (
                <tr key={r.id} className="border-b border-ink/[0.06] last:border-0 hover:bg-manila/50 transition-colors">
                  <td className="px-4 py-3 text-ink">{r.hr_employees?.first_name} {r.hr_employees?.last_name}</td>
                  <td className="px-4 py-3 text-ink/70 font-nums">{r.hr_employees?.employee_code}</td>
                  <td className="px-4 py-3 text-ink/70">{LEAVE_LABELS[r.leave_type] || r.leave_type}</td>
                  <td className="px-4 py-3 text-ink/70 capitalize">{r.transaction_type.replace("_", " ")}</td>
                  <td className="px-4 py-3 text-ink/70">{r.remarks || "—"}</td>
                  <td className="px-4 py-3 text-ink/70 font-nums">{formatDate(r.entry_date)}</td>
                  <td className={`px-4 py-3 font-nums font-semibold ${r.amount < 0 ? "text-rust-500" : "text-jade-700"}`}>
                    {r.amount > 0 ? "+" : ""}{Number(r.amount).toFixed(2)}
                  </td>
                  <td className="px-4 py-3">
                    <button onClick={() => remove(r.id)} aria-label="Delete entry" className="text-ink/70 hover:text-rust-500 transition-colors">
                      <Trash2 size={15} />
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {totalPages > 1 && (
        <div className="flex items-center justify-center gap-1.5 mt-4">
          {/* First, last and a window around the current page, so a long
              ledger does not render dozens of page buttons. */}
          {Array.from({ length: totalPages }, (_, i) => i + 1)
            .filter((p) => p === 1 || p === totalPages || Math.abs(p - page) <= 2)
            .map((p, i, arr) => (
            <span key={p} className="flex items-center gap-1.5">
            {i > 0 && p - arr[i - 1] > 1 && <span className="text-ink/40 text-xs px-0.5">…</span>}
            <button
              onClick={() => setPage(p)}
              aria-current={p === page ? "page" : undefined}
              className={`w-8 h-8 rounded-sm text-xs font-semibold transition-colors ${p === page ? "bg-ledger-800 text-manila" : "bg-paper border border-ink/15 text-ink/70 hover:border-jade-500"}`}
            >
              {p}
            </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
