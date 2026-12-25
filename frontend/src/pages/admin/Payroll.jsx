import { Check, Columns3, Search } from "lucide-react";
import { Fragment, useEffect, useMemo, useState } from "react";
import { Link, useOutletContext, useSearchParams } from "react-router-dom";

import ExportButton from "../../components/ExportButton.jsx";
import MonthPicker, { usePayMonth } from "../../components/MonthPicker.jsx";
import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";
import { formatHoursMins, formatINR } from "../../lib/format.js";

import EmptyState from "../../components/EmptyState.jsx";
const MONTH_NAMES = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

async function exportExcel(rows, year, month, suffix) {
  const XLSX = await import("xlsx");
  const data = rows.map((r) => ({
    "Employee Code": r.employee_code,
    "Name": r.name,
    "Location": r.location,
    "Base Day": r.days_in_month,
    "Present": r.present_days,
    "Weekoff": r.weekoff_days,
    "PL": r.pl_days,
    "Absent": r.absent_days,
    "WFH": r.wfh_days,
    "Paid Days": r.paid_days,
    "Late": r.late_days,
    "On Time": r.on_time_days,
    "Gross (Basic+HRA+Conveyance)": r.basic + r.hra + r.conveyance,
    "Per Day Salary": r.per_day_salary,
    "Per Hour Salary": r.per_hour_salary,
    "OT Hours": formatHoursMins(r.total_ot_hours),
    "OT Amount": r.ot_amount,
    "Total Payable": r.calc_error ? "CALC FAILED" : r.total_payable,
  }));
  const ws = XLSX.utils.json_to_sheet(data);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Payroll");
  XLSX.writeFile(wb, `jade-hr-payroll-${MONTH_NAMES[month - 1]}-${year}${suffix}.xlsx`);
}

// Location and search survive opening someone's Details and coming back (this tab only).
const FILTERS_KEY = "jadehr.payroll.filters";
function readFilters() {
  try {
    const { location, query } = JSON.parse(window.sessionStorage.getItem(FILTERS_KEY)) || {};
    return { location: typeof location === "string" ? location : "all", query: typeof query === "string" ? query : "" };
  } catch { return { location: "all", query: "" }; }
}

// On-screen columns, in the same order as before. `extra` columns are the
// supporting detail (rates, week-offs, WFH...) — hidden until HR asks for
// them, so the default view reads attendance -> OT -> payable at a glance.
// The Excel export always carries every column regardless of this toggle.
const TH = "px-5 py-3 font-semibold text-[11px] text-ink/70";
const TD = "px-5 py-3.5 font-nums";
const COLUMNS = [
  { key: "base", extra: true, head: "Base day", cell: (r) => <td className={`${TD} text-ink/70`}>{r.days_in_month}</td> },
  { key: "present", head: "Present", cell: (r) => <td className={`${TD} text-jade-700`}>{r.present_days}</td> },
  { key: "weekoff", extra: true, head: "Weekoff", cell: (r) => <td className={`${TD} text-ink/70`}>{r.weekoff_days}</td> },
  { key: "pl", head: "PL", cell: (r) => <td className={`${TD} text-ink/70`}>{r.pl_days}</td> },
  { key: "absent", head: "Absent", cell: (r) => <td className={`${TD} text-rust-500`}>{r.absent_days}</td> },
  { key: "wfh", extra: true, head: <abbr className="acr">WFH</abbr>, cell: (r) => <td className={`${TD} text-ink/70`}>{r.wfh_days}</td> },
  { key: "paid", head: "Paid days", cell: (r) => <td className={`${TD} font-semibold text-ink`}>{r.paid_days}</td> },
  { key: "late", head: "Late", cell: (r) => <td className={`${TD} text-rust-500`}>{r.late_days}</td> },
  { key: "ontime", extra: true, head: "On time", cell: (r) => <td className={`${TD} text-jade-700`}>{r.on_time_days}</td> },
  { key: "gross", head: "Gross (B+H+C)", cell: (r) => <td className={TD}>{formatINR(r.basic + r.hra + r.conveyance)}</td> },
  { key: "perday", extra: true, head: "Per day", cell: (r) => <td className={`${TD} text-ink/70`}>{formatINR(r.per_day_salary)}</td> },
  { key: "perhour", extra: true, head: "Per hour", cell: (r) => <td className={`${TD} text-ink/70`}>{formatINR(r.per_hour_salary)}</td> },
  { key: "othours", head: <><abbr className="acr">OT</abbr> Hours</>, cell: (r) => <td className={TD}>{formatHoursMins(r.total_ot_hours)}</td> },
  { key: "otamount", head: <><abbr className="acr">OT</abbr> Amount</>, cell: (r) => <td className={`${TD} font-semibold text-ochre-700`}>{formatINR(r.ot_amount)}</td> },
  { key: "payable", head: "Total payable", cell: (r) => <td className={`${TD} font-semibold text-ink`}>{r.calc_error ? <span className="text-rust-500">—</span> : formatINR(r.total_payable)}</td> },
];
const EXTRA_COUNT = COLUMNS.filter((c) => c.extra).length;

const COLS_KEY = "jadehr.payroll.allColumns";
function readShowAll() {
  try { return window.localStorage.getItem(COLS_KEY) === "1"; } catch { return false; }
}
function writeShowAll(v) {
  try { window.localStorage.setItem(COLS_KEY, v ? "1" : "0"); } catch { /* per-viewer convenience only */ }
}

// The monthly close at a glance: which steps for this pay month are done and
// which are still open. Only steps the app actually tracks get a done/open
// state; the rest are plain links so nothing claims progress it can't see.
function CloseProgress({ year, month, rows, loading, failedCount }) {
  const { can } = useAuth();
  const { pendingPayslipApprovals, pendingLoaded } = useOutletContext() || {};
  const [paid, setPaid] = useState(null);

  useEffect(() => {
    let live = true;
    setPaid(null);
    api.get("/api/reports/salary-paid", { params: { year, month } })
      .then(({ data }) => { if (live) setPaid({ done: data.filter((r) => r.paid).length, total: data.length }); })
      .catch(() => { if (live) setPaid(null); });
    return () => { live = false; };
  }, [year, month]);

  const showApprovals = can("payslip_approvals.manage") && pendingLoaded;
  const pendingForMonth = showApprovals
    ? (pendingPayslipApprovals || []).filter((a) => a.period_year === year && a.period_month === month).length
    : 0;

  const steps = [
    {
      label: "Payroll calculated",
      tracked: true,
      done: !loading && rows.length > 0 && failedCount === 0,
      warn: failedCount > 0,
      note: loading ? "Checking…" : failedCount > 0 ? `${failedCount} failed` : rows.length ? `${rows.length} employees` : "No rows yet",
    },
    showApprovals && {
      label: "HR payslips signed off",
      tracked: true,
      done: pendingForMonth === 0,
      note: pendingForMonth ? `${pendingForMonth} pending` : "None pending",
      to: "/admin/payslip-approvals",
    },
    { label: "Bank transfer file", tracked: false, note: "Export the file", to: "/admin/reports/bank-transfer" },
    paid && {
      label: "Salaries marked paid",
      tracked: true,
      done: paid.total > 0 && paid.done === paid.total,
      note: `${paid.done} / ${paid.total}`,
      to: "/admin/reports/salary-paid",
    },
    { label: "Statutory challans", tracked: false, note: "PF · ESIC · PT", to: "/admin/reports/pf" },
  ].filter(Boolean);

  const tracked = steps.filter((s) => s.tracked);
  const doneCount = tracked.filter((s) => s.done).length;

  return (
    <section aria-label="Monthly payroll close" className="bg-paper rounded-sm shadow-card px-5 py-4 mb-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2 mb-3">
        <p className="text-xs font-semibold text-ink/70">{MONTH_NAMES[month - 1]} {year} close</p>
        <p className="text-xs font-nums text-ink/70">{doneCount} of {tracked.length} tracked steps done</p>
      </div>
      <div className="h-1 bg-ink/10 rounded-sm mb-4 overflow-hidden" aria-hidden="true">
        <div className="h-full bg-ledger-800 transition-all" style={{ width: `${tracked.length ? (doneCount / tracked.length) * 100 : 0}%` }} />
      </div>
      <ol className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
        {steps.map((s, i) => {
          const dot = s.done
            ? "bg-jade-600 text-white"
            : s.warn
              ? "bg-rust-500 text-white"
              : s.tracked ? "bg-ochre-700/15 text-ochre-700" : "bg-ink/10 text-ink/70";
          const body = (
            <>
              <span className={`w-5 h-5 flex-shrink-0 rounded-full flex items-center justify-center text-[10px] font-semibold ${dot}`}>
                {s.done ? <Check size={11} /> : i + 1}
              </span>
              <span className="leading-tight min-w-0">
                <span className="block text-xs font-semibold text-ink">{s.label}</span>
                <span className={`block text-[11px] font-nums ${s.warn ? "text-rust-500" : "text-ink/70"}`}>{s.note}</span>
              </span>
            </>
          );
          return (
            <li key={s.label}>
              {s.to ? (
                <Link to={s.to} className="flex items-start gap-2 rounded-sm -m-1 p-1 hover:bg-manila/60 transition-colors">{body}</Link>
              ) : (
                <div className="flex items-start gap-2">{body}</div>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

const PAY_CHECKS = [
  { key: "negative_pay", label: "Negative pay" },
  { key: "zero_paid_days", label: "Salaried, but 0 paid days" },
  { key: "punches_no_salary", label: "Punches, but no salary entered" },
  { key: "bank_details", label: "Bank details missing or invalid" },
];

// Read-only: what Accounts should look at before paying this month. Covers everyone, whatever the page filters say.
function CheckBeforePaying({ rows, year, month }) {
  const { can } = useAuth();
  const groups = PAY_CHECKS.map((c) => ({
    ...c,
    people: rows.flatMap((r) => (r.pay_checks || []).filter((f) => f.key === c.key).map((f) => ({ ...r, detail: f.detail }))),
  })).filter((g) => g.people.length);
  if (!groups.length) return null;
  const linkFor = (r) => (can("employees.view")
    ? `/admin/employees/${r.employee_id}`
    : `/admin/payroll/${r.employee_id}?year=${year}&month=${month}`);
  return (
    <section aria-label="Check before paying" className="bg-paper rounded-sm shadow-card border-t-2 border-rust-500 px-5 py-4 mb-6">
      <p className="text-xs font-semibold text-ink/70 mb-2">Check before paying</p>
      {groups.map((g) => (
        <details key={g.key} className="border-t border-ink/[0.06] first-of-type:border-0 py-2">
          <summary className="cursor-pointer text-sm font-semibold text-ink">
            {g.label} <span className="font-nums text-rust-500">({g.people.length})</span>
          </summary>
          <ul className="mt-2 grid sm:grid-cols-2 lg:grid-cols-3 gap-x-4 gap-y-1">
            {g.people.map((r) => (
              <li key={r.employee_id} className="text-sm">
                <Link to={linkFor(r)} className="text-jade-600 hover:text-jade-700 hover:underline">{r.name}</Link>
                <span className="text-xs text-ink/70 font-nums"> {r.employee_code}{r.detail ? ` · ${r.detail}` : ""}</span>
              </li>
            ))}
          </ul>
        </details>
      ))}
    </section>
  );
}

export default function Payroll() {
  const [params] = useSearchParams();
  const [year, month, setPeriod] = usePayMonth();
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [location, setLocation] = useState(() => readFilters().location);
  const [query, setQuery] = useState(() => readFilters().query);
  const [showAll, setShowAll] = useState(readShowAll);

  // Arriving from "Back to payroll" (or a shared link) with ?year&month opens
  // that exact cycle rather than whatever was last picked.
  useEffect(() => {
    const y = Number(params.get("year"));
    const m = Number(params.get("month"));
    if (y && m >= 1 && m <= 12 && (y !== year || m !== month)) setPeriod(y, m);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    setLoading(true);
    api
      .get("/api/payroll", { params: { year, month } })
      .then(({ data }) => setRows(data))
      .finally(() => setLoading(false));
  }, [year, month]);

  useEffect(() => {
    try {
      window.sessionStorage.setItem(FILTERS_KEY, JSON.stringify({ location, query }));
    } catch { /* storage unavailable: nothing to remember */ }
  }, [location, query]);

  // The saved location stays in the list even before rows arrive, or in a month where nobody is there.
  const locations = useMemo(
    () => [...new Set([...rows.map((r) => r.location), location === "all" ? "" : location].filter(Boolean))].sort(),
    [rows, location],
  );
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return rows.filter((r) => {
      if (location !== "all" && r.location !== location) return false;
      if (!q) return true;
      return r.name.toLowerCase().includes(q) || r.employee_code.toLowerCase().includes(q);
    });
  }, [rows, location, query]);

  const failedRows = useMemo(() => rows.filter((r) => r.calc_error), [rows]);
  const columns = showAll ? COLUMNS : COLUMNS.filter((c) => !c.extra);
  const colSpan = columns.length + 2;
  const toggleColumns = () => setShowAll((v) => { writeShowAll(!v); return !v; });

  return (
    <div>
      {failedRows.length > 0 && (
        <div role="alert" className="mb-4 rounded-sm border border-rust-500/40 bg-rust-50 px-4 py-3 text-sm text-rust-500">
          <strong>Payroll could not be calculated for {failedRows.length} employee{failedRows.length > 1 ? "s" : ""}:</strong>{" "}
          {failedRows.map((r) => `${r.name} (${r.employee_code})`).join(", ")}.
          Their rows show zero — do not pay from them. Check their salary/compliance data and refresh.
        </div>
      )}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 mb-6">
        <div>
          <h2 className="font-display text-2xl text-ink">Payroll &amp; <abbr className="acr">OT</abbr></h2>
          <p className="text-xs text-ink/70 font-nums mt-0.5">
            OT = (Basic + HRA + Conveyance) &divide; days in month &divide; hours &times; OT hours
          </p>
        </div>
        <MonthPicker year={year} month={month} onChange={setPeriod} />
      </div>

      <CloseProgress year={year} month={month} rows={rows} loading={loading} failedCount={failedRows.length} />

      {!loading && <CheckBeforePaying rows={rows} year={year} month={month} />}

      <div className="flex flex-wrap items-center gap-4 mb-4">
        <div className="relative">
          <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink/65" />
          <input
            aria-label="Search employees by name or code"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search name or code"
            className="rounded-sm border border-ink/15 bg-paper pl-9 pr-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 focus:border-jade-500"
          />
        </div>
        <select
          aria-label="Filter by location"
          value={location}
          onChange={(e) => setLocation(e.target.value)}
          className="rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
        >
          <option value="all">All locations</option>
          {locations.map((loc) => (
            <option key={loc} value={loc}>{loc}</option>
          ))}
        </select>
        <button
          type="button"
          onClick={toggleColumns}
          aria-pressed={showAll}
          title="Base day, Weekoff, WFH, On time, Per day and Per hour"
          className={`flex items-center gap-2 rounded-sm border px-4 py-2 text-sm transition-colors ${showAll ? "bg-ledger-800 border-ledger-800 text-manila" : "bg-paper border-ink/15 text-ink hover:border-jade-500"}`}
        >
          <Columns3 size={15} /> {showAll ? "Fewer columns" : `All columns (+${EXTRA_COUNT})`}
        </button>
        {!loading && (
          <span className="text-xs text-ink/70 font-nums">
            {filtered.length === rows.length ? `${rows.length} employees` : `${filtered.length} of ${rows.length} employees`}
          </span>
        )}
        <div className="lg:ml-auto">
          <ExportButton
            onExport={() => exportExcel(filtered, year, month, filtered.length < rows.length ? "-filtered" : "")}
            disabled={!filtered.length}
            rowCount={filtered.length}
            label={filtered.length < rows.length ? `Export filtered (${filtered.length} of ${rows.length})` : undefined}
          />
        </div>
      </div>

      <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              <th className={TH}>Employee</th>
              {columns.map((c) => <th key={c.key} className={TH}>{c.head}</th>)}
              <th></th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-5 py-12 text-ink/70 text-center text-sm" colSpan={colSpan}>Loading ledger…</td></tr>
            ) : filtered.length === 0 ? (
              <tr><td colSpan={colSpan}><EmptyState title="No employees match" action={{ label: "Clear filters", onClick: () => { setQuery(""); setLocation("all"); } }}>Try a different name or location.</EmptyState></td></tr>
            ) : (
              filtered.map((r) => (
                <tr key={r.employee_id} className="border-b border-ink/[0.06] last:border-0 hover:bg-manila/50 transition-colors">
                  <td className="px-5 py-3.5">
                    <span className="text-ink font-medium">{r.name}</span>
                    {r.calc_error ? (
                      <span title={r.calc_error}
                        className="ml-1.5 text-[10px] font-semibold text-rust-500 bg-rust-50 border border-rust-500/40 rounded-sm px-1.5 py-0.5">
                        Calc failed
                      </span>
                    ) : null}
                    {r.red_card ? (
                      <span title={r.late_policy_version === 3 ? `${r.late_mark_count} Yellow Cards this cycle (7 = Red Card)` : `${r.late_mark_count} late marks this cycle`}
                        className="ml-1.5 text-[10px] font-semibold text-rust-500 bg-rust-50 border border-rust-500/40 rounded-sm px-1.5 py-0.5">
                        Red card
                      </span>
                    ) : r.yellow_card ? (
                      <span title={r.late_policy_version === 3 ? `${r.late_mark_count} of 7 Yellow Cards (7 = Red Card)` : `${r.late_mark_count} of 3 free late marks used`}
                        className="ml-1.5 text-[10px] font-semibold text-ink/70 bg-manila border border-ink/20 rounded-sm px-1.5 py-0.5">
                        Yellow
                      </span>
                    ) : null}
                    <div className="text-xs text-ink/70 font-nums">{r.employee_code}</div>
                  </td>
                  {columns.map((c) => <Fragment key={c.key}>{c.cell(r)}</Fragment>)}
                  <td className="px-5 py-3.5">
                    <Link
                      to={`/admin/payroll/${r.employee_id}?year=${year}&month=${month}`}
                      className="text-jade-600 hover:text-jade-700 hover:underline text-xs font-medium"
                    >
                      Details
                    </Link>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
