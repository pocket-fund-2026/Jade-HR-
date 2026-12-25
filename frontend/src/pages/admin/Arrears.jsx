import { Ban, Check, ChevronDown, ChevronRight, Plus, Search } from "lucide-react";
import { Fragment, useEffect, useMemo, useState } from "react";

import AddArrearModal, { ARREAR_REASONS, MONTHS } from "../../components/AddArrearModal.jsx";
import { useConfirm } from "../../components/ConfirmDialog.jsx";
import EmptyState from "../../components/EmptyState.jsx";
import ExportButton from "../../components/ExportButton.jsx";
import SlidingTabs from "../../components/SlidingTabs.jsx";
import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";
import { formatFullDate, formatINR } from "../../lib/format.js";

const STATUS_STYLE = {
  pending: "bg-ochre-500/15 text-ochre-700",
  approved: "bg-jade-500/15 text-jade-700",
  cancelled: "bg-ink/10 text-ink/60",
};
const TABS = [
  { key: "pending", label: "Awaiting approval" },
  { key: "approved", label: "Approved" },
  { key: "cancelled", label: "Cancelled" },
  { key: "all", label: "All" },
];
const th = "px-4 py-3 font-semibold text-[11px] text-ink/70";
const sel = "rounded-sm border border-ink/15 bg-manila/40 px-4 py-1.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";
const monthLabel = (y, m) => `${MONTHS[m - 1]} ${y}`;
const stamp = (iso) => (iso ? formatFullDate(String(iso).slice(0, 10)) : "");

// The pay period (23rd to 22nd) that the next payroll run belongs to.
function currentPayPeriod() {
  const d = new Date();
  return d.getDate() >= 23
    ? (d.getMonth() === 11 ? { year: d.getFullYear() + 1, month: 1 } : { year: d.getFullYear(), month: d.getMonth() + 2 })
    : { year: d.getFullYear(), month: d.getMonth() + 1 };
}

async function exportExcel(rows) {
  const XLSX = await import("xlsx");
  const data = rows.map((r) => ({
    "Employee Code": r.employee_code, "Name": r.name, "Location": r.location,
    "Paid in pay month": monthLabel(r.pay_year, r.pay_month), "Reason": ARREAR_REASONS[r.reason] || r.reason,
    "Relates from": r.period_from || "", "Relates to": r.period_to || "",
    "Days": r.arrear_days ?? "", "Arrear": r.arrear_amount, "TDS": r.tds_amount, "Net payable": r.net_effect, "Status": r.status,
    "Remarks": r.remarks, "Entered by": r.created_by_name, "Entered on": r.created_at ? r.created_at.slice(0, 10) : "",
    "Approved by": r.approved_by_name, "Approved on": r.approved_at ? r.approved_at.slice(0, 10) : "",
    "Cancelled by": r.cancelled_by_name, "Cancel reason": r.cancel_reason || "",
  }));
  const ws = XLSX.utils.json_to_sheet(data);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Arrears");
  XLSX.writeFile(wb, `jade-hr-arrears-${new Date().toISOString().slice(0, 10)}.xlsx`);
}

function Stat({ label, value, sub, accent }) {
  return (
    <div className={`bg-paper rounded-sm shadow-card p-5 border-l-4 ${accent || "border-ink/10"}`}>
      <p className="text-ink/70 text-xs">{label}</p>
      <p className="font-nums font-semibold text-2xl text-ink mt-1">{value}</p>
      {sub && <p className="text-xs text-ink/60 mt-1">{sub}</p>}
    </div>
  );
}

function Detail({ r }) {
  const row = (k, v) => v ? <div className="flex gap-3"><dt className="w-32 flex-shrink-0 text-ink/60">{k}</dt><dd className="text-ink">{v}</dd></div> : null;
  return (
    <dl className="grid sm:grid-cols-2 gap-x-8 gap-y-1.5 text-xs">
      {row("Paid in", `${monthLabel(r.pay_year, r.pay_month)} payroll`)}
      {row("Reason", ARREAR_REASONS[r.reason] || r.reason)}
      {row("Relates to", r.period_from ? `${formatFullDate(r.period_from)}${r.period_to && r.period_to !== r.period_from ? ` to ${formatFullDate(r.period_to)}` : ""}` : "")}
      {row("Days", r.arrear_days ? `${r.arrear_days}` : "")}
      {row("Arrear", r.arrear_amount == null ? "" : formatINR(r.arrear_amount))}
      {row("TDS withheld", r.tds_amount ? formatINR(r.tds_amount) : "")}
      {row("Net payable", r.net_effect == null ? "" : formatINR(r.net_effect))}
      {row("Remarks", r.remarks)}
      {row("Entered", r.created_by_name ? `${r.created_by_name}${r.created_at ? `, ${stamp(r.created_at)}` : ""}` : "")}
      {row("Approved", r.approved_by_name ? `${r.approved_by_name}${r.approved_at ? `, ${stamp(r.approved_at)}` : ""}` : "")}
      {row("Cancelled", r.cancelled_by_name ? `${r.cancelled_by_name}${r.cancelled_at ? `, ${stamp(r.cancelled_at)}` : ""}${r.cancel_reason ? `: ${r.cancel_reason}` : ""}` : "")}
    </dl>
  );
}

export default function Arrears() {
  const { can } = useAuth();
  const canAddDays = can("arrears.add_days");
  const canSeeMoney = can("payroll.view");
  // Same rule as the server: a days-only person is held to days even if HR's role default has salary.edit on.
  const canEdit = can("salary.edit") && (canSeeMoney || !canAddDays);
  const next = currentPayPeriod();
  const [tab, setTab] = useState("pending");
  const [payYear, setPayYear] = useState("");
  const [payMonth, setPayMonth] = useState("");
  const [reason, setReason] = useState("");
  const [location, setLocation] = useState("");
  const [search, setSearch] = useState("");
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [employees, setEmployees] = useState([]);
  const [showAdd, setShowAdd] = useState(false);
  const [open, setOpen] = useState(null);
  const [cancelling, setCancelling] = useState(null);
  const [cancelReason, setCancelReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState(() => new Set());
  const [bulkResult, setBulkResult] = useState("");
  const confirm = useConfirm();

  const load = () => {
    setLoading(true);
    api.get("/api/arrears")
      .then(({ data }) => setRows(data))
      .catch(() => setError("Could not load arrears"))
      .finally(() => setLoading(false));
  };
  useEffect(load, []);
  useEffect(() => { api.get("/api/employees", { params: { lite: true } }).then(({ data }) => setEmployees(data)).catch(() => {}); }, []);

  const locations = useMemo(() => [...new Set(rows.map((r) => r.location).filter(Boolean))].sort(), [rows]);
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return rows.filter((r) =>
      (!payYear || String(r.pay_year) === payYear) && (!payMonth || String(r.pay_month) === payMonth)
      && (!reason || r.reason === reason) && (!location || r.location === location)
      && (!q || `${r.name} ${r.employee_code}`.toLowerCase().includes(q)));
  }, [rows, payYear, payMonth, reason, location, search]);
  const shown = useMemo(() => (tab === "all" ? filtered : filtered.filter((r) => r.status === tab)), [filtered, tab]);

  // Only what is on screen: a row the filters or tab hide is never part of a bulk approval.
  const pendingShown = canEdit ? shown.filter((r) => r.status === "pending") : [];
  const picked = pendingShown.filter((r) => selected.has(r.id));
  const allPicked = pendingShown.length > 0 && picked.length === pendingShown.length;
  const toggle = (id) => setSelected((prev) => {
    const next_ = new Set(prev);
    if (!next_.delete(id)) next_.add(id);
    return next_;
  });
  const columns = 8 + (canEdit ? 2 : 0);

  const sum = (list, st) => list.filter((r) => r.status === st).reduce((s, r) => s + r.net_effect, 0);
  const cnt = (list, st) => list.filter((r) => r.status === st).length;
  const nextRows = filtered.filter((r) => r.pay_year === next.year && r.pay_month === next.month);

  const byMonth = useMemo(() => {
    const m = new Map();
    for (const r of filtered) {
      if (r.status === "cancelled") continue;
      const k = `${r.pay_year}-${String(r.pay_month).padStart(2, "0")}`;
      const g = m.get(k) || { key: k, year: r.pay_year, month: r.pay_month, pending: 0, approved: 0, n: 0 };
      g.n += 1;
      g[r.status] += r.net_effect;
      m.set(k, g);
    }
    return [...m.values()].sort((a, b) => b.key.localeCompare(a.key));
  }, [filtered]);
  const byReason = useMemo(() => {
    const m = {};
    for (const r of filtered) if (r.status !== "cancelled") m[r.reason] = (m[r.reason] || 0) + 1;
    return Object.entries(m).sort((a, b) => b[1] - a[1]);
  }, [filtered]);

  const approve = async (r) => {
    setError(""); setBusy(true);
    try { await api.post(`/api/arrears/${r.id}/approve`, {}); load(); } catch (err) { setError(err.response?.data?.detail || "Could not approve"); } finally { setBusy(false); }
  };
  const approveSelected = async () => {
    const list = picked;
    const net = canSeeMoney ? `, net total ${formatINR(list.reduce((s, r) => s + (r.net_effect || 0), 0))}` : "";
    const ok = await confirm(`Approve ${list.length} arrear${list.length === 1 ? "" : "s"}${net}? Approved arrears are paid in their pay month.`, { confirmLabel: "Approve" });
    if (!ok) return;
    setError(""); setBulkResult(""); setBusy(true);
    let approved = 0;
    const skipped = [];
    let stopped = "";
    for (const r of list) {
      try {
        await api.post(`/api/arrears/${r.id}/approve`, {});
        approved += 1;
      } catch (err) {
        const status = err.response?.status;
        const why = err.response?.data?.detail || "Could not approve";
        // No answer, no permission or a server fault would fail the rest too; anything else is about this one row.
        if (!status || status === 403 || status >= 500) { stopped = `${r.name} (${r.employee_code}): ${why}`; break; }
        skipped.push(`${r.name} (${r.employee_code}): ${why}`);
      }
    }
    setBulkResult(`Approved ${approved} of ${list.length}.${skipped.length ? ` Skipped ${skipped.length}: ${skipped.join("; ")}.` : ""}`);
    if (stopped) setError(`Stopped at ${stopped}`);
    setSelected(new Set());
    setBusy(false);
    load();
    window.dispatchEvent(new Event("jadehr:queue-changed"));
  };
  const confirmCancel = async () => {
    setError(""); setBusy(true);
    try { await api.post(`/api/arrears/${cancelling.id}/cancel`, { reason: cancelReason }); setCancelling(null); setCancelReason(""); load(); }
    catch (err) { setError(err.response?.data?.detail || "Could not cancel"); } finally { setBusy(false); }
  };
  const clear = () => { setPayYear(""); setPayMonth(""); setReason(""); setLocation(""); setSearch(""); };
  const years = [new Date().getFullYear() - 1, new Date().getFullYear(), new Date().getFullYear() + 1];

  return (
    <div>
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 mb-6">
        <div>
          <h2 className="font-display text-2xl text-ink">Arrears</h2>
          <p className="text-xs text-ink/70 mt-1 max-w-2xl">
            Money owed to someone from an earlier period. Only <b>approved</b> arrears are paid, in the pay month shown, and they reach the payslip, Salary Sheet and bank file. Late attendance disputes (filed after their pay cycle closed on the 22nd) appear here as pending arrears when a reviewer approves them.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          {(canEdit || canAddDays) && <button onClick={() => setShowAdd(true)} className="flex items-center gap-2 bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 transition-colors"><Plus size={15} /> {canEdit ? "Add arrear" : "Add arrear (days)"}</button>}
          <ExportButton onExport={() => exportExcel(shown)} disabled={!shown.length} variant="secondary" />
        </div>
      </div>

      {canSeeMoney && <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4 mb-6">
        <Stat label={`Awaiting approval (${cnt(filtered, "pending")})`} value={formatINR(sum(filtered, "pending"))} accent="border-ochre-500" />
        <Stat label={`Approved, to be paid (${cnt(filtered, "approved")})`} value={formatINR(sum(filtered, "approved"))} accent="border-jade-500" />
        <Stat label={`Next payroll: ${monthLabel(next.year, next.month)}`} value={formatINR(sum(nextRows, "approved"))} sub={`${cnt(nextRows, "approved")} approved · ${formatINR(sum(nextRows, "pending"))} still pending`} />
        <Stat label="Cancelled" value={cnt(filtered, "cancelled")} sub="not paid" />
      </div>}

      {canSeeMoney && (byMonth.length > 0 || byReason.length > 0) && (
        <div className="grid lg:grid-cols-3 gap-4 mb-6">
          <div className="lg:col-span-2 bg-paper rounded-sm shadow-card overflow-x-auto">
            <p className="px-4 pt-3 text-xs font-semibold text-ink/70">By pay month (cancelled excluded)</p>
            <table className="w-full text-sm tabular-nums">
              <thead><tr className="text-left border-b border-ink/10"><th className={th}>Paid in</th><th className={`${th} text-right`}>Entries</th><th className={`${th} text-right`}>Awaiting</th><th className={`${th} text-right`}>Approved</th></tr></thead>
              <tbody>
                {byMonth.map((g) => (
                  <tr key={g.key} className="border-b border-ink/[0.06] last:border-0">
                    <td className="px-4 py-2 font-nums">{monthLabel(g.year, g.month)}</td>
                    <td className="px-4 py-2 text-right font-nums">{g.n}</td>
                    <td className="px-4 py-2 text-right font-nums text-ochre-700">{formatINR(g.pending)}</td>
                    <td className="px-4 py-2 text-right font-nums font-semibold text-jade-700">{formatINR(g.approved)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="bg-paper rounded-sm shadow-card p-4">
            <p className="text-xs font-semibold text-ink/70 mb-2">By reason</p>
            <ul className="space-y-1.5 text-sm">
              {byReason.map(([k, n]) => <li key={k} className="flex justify-between gap-3"><span>{ARREAR_REASONS[k] || k}</span><span className="font-nums font-semibold">{n}</span></li>)}
            </ul>
          </div>
        </div>
      )}

      <SlidingTabs tabs={TABS.map((t) => ({ ...t, label: `${t.label}${t.key === "all" ? "" : ` (${cnt(filtered, t.key)})`}` }))} value={tab} onChange={setTab} className="flex gap-1 mb-4" />

      <div className="flex flex-wrap items-center gap-4 mb-4">
        <label className="flex items-center gap-2 bg-paper rounded-sm shadow-card px-3 py-2 text-xs text-ink/70 font-medium">
          Paid in
          <select value={payMonth} onChange={(e) => setPayMonth(e.target.value)} className={sel} aria-label="Pay month"><option value="">All months</option>{MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}</select>
          <select value={payYear} onChange={(e) => setPayYear(e.target.value)} className={sel} aria-label="Pay year"><option value="">All years</option>{years.map((y) => <option key={y} value={y}>{y}</option>)}</select>
        </label>
        <label className="flex items-center gap-2 bg-paper rounded-sm shadow-card px-3 py-2 text-xs text-ink/70 font-medium">
          Reason
          <select value={reason} onChange={(e) => setReason(e.target.value)} className={sel}><option value="">All</option>{Object.entries(ARREAR_REASONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        </label>
        {locations.length > 1 && (
          <label className="flex items-center gap-2 bg-paper rounded-sm shadow-card px-3 py-2 text-xs text-ink/70 font-medium">
            Location
            <select value={location} onChange={(e) => setLocation(e.target.value)} className={sel}><option value="">All</option>{locations.map((l) => <option key={l} value={l}>{l}</option>)}</select>
          </label>
        )}
        <label className="flex items-center gap-2 bg-paper rounded-sm shadow-card px-3 py-2">
          <Search size={14} className="text-ink/50" />
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Name or code…" aria-label="Search" className="bg-transparent text-sm focus:outline-none" />
        </label>
      </div>

      {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mb-3">{error}</p>}
      {bulkResult && <p role="status" className="text-sm text-ink/80 border-l-2 border-jade-500 pl-2.5 py-0.5 mb-3">{bulkResult}</p>}

      {pendingShown.length > 0 && (
        <div className="flex flex-wrap items-center gap-4 mb-3">
          <label className="flex items-center gap-2 text-sm text-ink/70">
            <input type="checkbox" checked={allPicked} disabled={busy} onChange={() => setSelected(allPicked ? new Set() : new Set(pendingShown.map((r) => r.id)))} className="w-4 h-4 accent-jade-600" />
            Select all shown ({pendingShown.length})
          </label>
          <button type="button" onClick={approveSelected} disabled={busy || loading || !picked.length} className="flex items-center gap-2 bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 transition-colors disabled:opacity-40">
            <Check size={15} /> Approve selected ({picked.length})
          </button>
        </div>
      )}

      <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              {canEdit && <th className={th}><span className="sr-only">Select</span></th>}
              <th className={th}></th><th className={th}>Employee</th><th className={th}>Relates to</th><th className={th}>Paid in</th><th className={th}>Reason</th>
              <th className={`${th} text-right`}>Arrear</th><th className={`${th} text-right`}>Net</th><th className={th}>Status</th>{canEdit && <th className={th}></th>}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-4 py-8 text-ink/70 text-center" colSpan={columns}>Loading…</td></tr>
            ) : shown.length === 0 ? (
              <tr><td colSpan={columns}><EmptyState title={tab === "pending" ? "Nothing awaiting approval" : "No arrears match these filters"} action={{ label: "Clear filters", onClick: () => { clear(); setTab("all"); } }}>{tab === "pending" ? "New arrears, including approved late attendance disputes, appear here for approval." : "Try a different month, reason or name."}</EmptyState></td></tr>
            ) : shown.map((r) => (
              <Fragment key={r.id}>
                <tr className="border-b border-ink/[0.06] hover:bg-manila/50 transition-colors align-top">
                  {canEdit && (
                    <td className="pl-3 py-3">
                      {r.status === "pending" && <input type="checkbox" checked={selected.has(r.id)} disabled={busy} onChange={() => toggle(r.id)} aria-label={`Select arrear for ${r.name}`} className="w-4 h-4 accent-jade-600 cursor-pointer" />}
                    </td>
                  )}
                  <td className="pl-3 py-3"><button type="button" aria-label={open === r.id ? "Hide details" : "Show details"} onClick={() => setOpen(open === r.id ? null : r.id)} className="text-ink/50 hover:text-ink">{open === r.id ? <ChevronDown size={16} /> : <ChevronRight size={16} />}</button></td>
                  <td className="px-4 py-3"><span className="text-ink font-medium">{r.name}</span><div className="text-xs text-ink/70 font-nums">{r.employee_code} · {r.location}</div></td>
                  <td className="px-4 py-3 text-xs">{r.period_from ? `${formatFullDate(r.period_from)}${r.period_to && r.period_to !== r.period_from ? ` – ${formatFullDate(r.period_to)}` : ""}` : "—"}</td>
                  <td className="px-4 py-3 font-nums">{monthLabel(r.pay_year, r.pay_month)}</td>
                  <td className="px-4 py-3">{ARREAR_REASONS[r.reason] || r.reason}</td>
                  <td className="px-4 py-3 text-right font-nums font-semibold">{r.arrear_amount == null ? (r.arrear_days ? `${r.arrear_days} day${r.arrear_days === 1 ? "" : "s"}` : "—") : <>{formatINR(r.arrear_amount)}{r.arrear_days ? <span className="block text-[11px] font-normal text-ink/60">{r.arrear_days} day{r.arrear_days === 1 ? "" : "s"}</span> : null}</>}</td>
                  <td className="px-4 py-3 text-right font-nums font-semibold text-jade-700">{r.net_effect == null ? "—" : formatINR(r.net_effect)}</td>
                  <td className="px-4 py-3"><span className={`inline-block px-2 py-0.5 rounded-sm text-xs font-semibold capitalize ${STATUS_STYLE[r.status]}`}>{r.status}</span></td>
                  {canEdit && (
                    <td className="px-4 py-3 whitespace-nowrap">
                      {r.status === "pending" && <button disabled={busy} onClick={() => approve(r)} className="inline-flex items-center gap-1 text-jade-700 hover:underline text-xs font-semibold mr-6 disabled:opacity-50"><Check size={13} /> Approve</button>}
                      {r.status !== "cancelled" && <button onClick={() => { setCancelling(r); setCancelReason(""); }} className="inline-flex items-center gap-1 text-rust-500 hover:underline text-xs font-semibold"><Ban size={13} /> Cancel</button>}
                    </td>
                  )}
                </tr>
                {open === r.id && <tr className="border-b border-ink/[0.06] bg-manila/30">{canEdit && <td></td>}<td></td><td colSpan={columns - (canEdit ? 2 : 1)} className="px-4 py-3"><Detail r={r} /></td></tr>}
                {cancelling?.id === r.id && (
                  <tr className="border-b border-ink/[0.06] bg-rust-50/40">{canEdit && <td></td>}<td></td><td colSpan={columns - (canEdit ? 2 : 1)} className="px-4 py-3">
                    <p className="text-xs text-ink/80 mb-2">Cancel the {r.arrear_amount == null ? "" : formatINR(r.arrear_amount) + " "}arrear for {r.name}? It will not be paid.</p>
                    <div className="flex flex-wrap gap-3 items-center">
                      <input aria-label="Cancel reason" value={cancelReason} onChange={(e) => setCancelReason(e.target.value)} placeholder="Reason (optional)" className="flex-1 min-w-[220px] rounded-sm border border-ink/15 bg-paper px-3 py-1.5 text-sm" />
                      <button disabled={busy} onClick={confirmCancel} className="text-sm font-semibold text-rust-500 hover:underline disabled:opacity-50">Cancel arrear</button>
                      <button onClick={() => setCancelling(null)} className="text-sm text-ink/70 hover:underline">Keep it</button>
                    </div>
                  </td></tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>

      {showAdd && <AddArrearModal employees={employees} daysOnly={!canEdit} onClose={() => setShowAdd(false)} onSaved={() => { setShowAdd(false); load(); }} />}
    </div>
  );
}
