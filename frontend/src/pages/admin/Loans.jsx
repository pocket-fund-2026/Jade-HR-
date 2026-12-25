import { Check, CircleCheck, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

import StampBadge from "../../components/StampBadge.jsx";
import api from "../../lib/api.js";
import { formatDate } from "../../lib/format.js";
import { notifyQueueChanged, useStickyState, useTabGuard, withSelected } from "../../lib/queueFilters.js";
import SlidingTabs from "../../components/SlidingTabs.jsx";

import EmptyState from "../../components/EmptyState.jsx";
const TABS = [
  { key: "running", label: "Running loans" },
  { key: "pending", label: "Pending" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
];

function ResolveRow({ request, onResolved }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const employee = request.hr_employees;

  const resolve = async (action) => {
    setBusy(true);
    setError("");
    try {
      await api.put(`/api/loan-requests/${request.id}`, { action, admin_note: note });
      notifyQueueChanged();
      onResolved({
        action,
        name: `${employee?.first_name || request.first_name || ""} ${employee?.last_name || request.last_name || ""}`.trim() || request.employee_code || "Employee",
        amount: request.amount,
      });
    } catch (e) {
      setError(typeof e?.response?.data?.detail === "string" ? e.response.data.detail : "Could not save. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <tr className="border-b border-ink/[0.06] last:border-0 align-top">
      <td className="px-5 py-3.5">
        <span className="text-ink font-medium">{employee?.first_name || request.first_name} {employee?.last_name || request.last_name}</span>
        <div className="text-xs text-ink/70 font-nums">{request.employee_code}</div>
      </td>
      <td className="px-5 py-3.5 text-ink/70">{request.department || "—"}</td>
      <td className="px-5 py-3.5 font-nums text-ink/70">
        ₹{Number(request.amount).toLocaleString("en-IN")}
        <div className="text-xs text-ink/70">{request.repayment_months} mo</div>
      </td>
      <td className="px-5 py-3.5 max-w-xs text-ink/70">{request.reason}</td>
      <td className="px-5 py-3.5 text-ink/70">
        {request.guarantor_name || "—"}
        {request.guarantor_employee_code && <div className="text-xs text-ink/70 font-nums">{request.guarantor_employee_code}</div>}
      </td>
      <td className="px-5 py-3.5">
        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          aria-label="Note (optional)" placeholder="Note (optional)"
          className="w-40 rounded-sm border border-ink/15 bg-manila/40 px-4 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-jade-500"
        />
      </td>
      <td className="px-5 py-3.5">
        <div className="flex gap-3">
          <button
            disabled={busy}
            onClick={() => resolve("approve")}
            className="flex items-center gap-1 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors"
          >
            <Check size={13} /> Approve loan
          </button>
          <button
            disabled={busy}
            onClick={() => resolve("reject")}
            className="flex items-center gap-1 bg-paper border border-rust-500 text-rust-500 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-rust-50 disabled:opacity-50 transition-colors"
          >
            <X size={13} /> Reject loan
          </button>
        </div>
        {error && <p role="alert" className="text-xs text-rust-500 mt-1.5">{error}</p>}
      </td>
    </tr>
  );
}

const inr = (n) => `₹${Number(n || 0).toLocaleString("en-IN")}`;

function previewEmi(principal, rate, months) {
  const p = Number(principal), m = Number(months), r = Number(rate) / 12 / 100;
  if (!(p > 0) || !(m > 0)) return 0;
  if (!r) return Math.round((p / m) * 100) / 100;
  const f = Math.pow(1 + r, m);
  return Math.round(((p * r * f) / (f - 1)) * 100) / 100;
}

function LoanEditor({ row, onClose, onSaved }) {
  const [f, setF] = useState({
    loan_principal: row.loan_principal || "",
    loan_interest_rate: row.loan_interest_rate ?? 0,
    loan_tenure_months: row.loan_tenure_months || "",
    loan_start_date: row.loan_start_date || "",
    loan_note: row.loan_note || "",
    emi: row.standing_loan_emi || "",
  });
  const [emiTouched, setEmiTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (k, v) => setF((p) => {
    const n = { ...p, [k]: v };
    if (!emiTouched && k !== "emi" && k !== "loan_note" && k !== "loan_start_date") {
      const e = previewEmi(n.loan_principal, n.loan_interest_rate, n.loan_tenure_months);
      n.emi = e || n.emi;
    }
    return n;
  });
  const save = async () => {
    setBusy(true); setError("");
    try {
      await api.put(`/api/loans/employee/${row.id}`, {
        loan_principal: Number(f.loan_principal) || 0,
        loan_interest_rate: Number(f.loan_interest_rate) || 0,
        loan_tenure_months: Number(f.loan_tenure_months) || 0,
        loan_start_date: f.loan_start_date || null,
        loan_note: f.loan_note,
        emi: f.emi === "" ? null : Number(f.emi),
      });
      onSaved();
    } catch (e) {
      setError(typeof e?.response?.data?.detail === "string" ? e.response.data.detail : "Could not save. Try again.");
    } finally { setBusy(false); }
  };
  const inp = "w-full rounded-sm border border-ink/15 bg-manila/40 px-3 py-1.5 text-sm font-nums focus:outline-none focus:ring-2 focus:ring-jade-500";
  const lab = "block text-[11px] font-semibold text-ink/70 mb-1";
  return (
    <div className="bg-paper rounded-sm shadow-card p-5 mb-4 border border-jade-500/30">
      <div className="flex items-center justify-between mb-3">
        <h3 className="font-display text-lg text-ink">{row.first_name} {row.last_name} <span className="text-xs text-ink/70 font-nums">{row.employee_code}</span></h3>
        <button type="button" onClick={onClose} aria-label="Close" className="text-ink/60 hover:text-ink"><X size={16} /></button>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
        <label><span className={lab}>Loan amount (₹)</span><input type="number" min="0" className={inp} value={f.loan_principal} onChange={(e) => set("loan_principal", e.target.value)} /></label>
        <label><span className={lab}>Interest rate (% per year)</span><input type="number" min="0" max="100" step="0.01" className={inp} value={f.loan_interest_rate} onChange={(e) => set("loan_interest_rate", e.target.value)} /></label>
        <label><span className={lab}>Repayment (months)</span><input type="number" min="0" className={inp} value={f.loan_tenure_months} onChange={(e) => set("loan_tenure_months", e.target.value)} /></label>
        <label><span className={lab}>Monthly EMI (₹) — deducted in payroll</span><input type="number" min="0" step="0.01" className={inp} value={f.emi} onChange={(e) => { setEmiTouched(true); setF((p) => ({ ...p, emi: e.target.value })); }} /></label>
        <label><span className={lab}>Start date</span><input type="date" className={inp} value={f.loan_start_date} onChange={(e) => set("loan_start_date", e.target.value)} /></label>
        <label><span className={lab}>Note</span><input className={inp} value={f.loan_note} onChange={(e) => set("loan_note", e.target.value)} /></label>
      </div>
      <p className="text-xs text-ink/70 mt-3">EMI is worked out from amount, rate and months (reducing balance); type over it to set your own. Setting EMI to 0 stops the deduction.</p>
      {error && <p role="alert" className="text-xs text-rust-500 mt-2">{error}</p>}
      <div className="flex gap-3 mt-4">
        <button disabled={busy} onClick={save} className="flex items-center gap-1 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors"><Check size={13} /> Save loan</button>
        <button disabled={busy} onClick={onClose} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold border border-ink/20 text-ink/70 hover:bg-ink/5">Cancel</button>
      </div>
    </div>
  );
}

// Running-loan rows carry `location` themselves; request rows carry it on the joined employee.
const locationOf = (r) => r.location || r.hr_employees?.location || "";
const nameAndCode = (r) => `${r.first_name || r.hr_employees?.first_name || ""} ${r.last_name || r.hr_employees?.last_name || ""} ${r.employee_code || r.hr_employees?.employee_code || ""}`.toLowerCase();

function applyFilters(rows, { search, location }) {
  const q = search.trim().toLowerCase();
  return rows.filter((r) => (location === "all" || locationOf(r) === location) && (!q || nameAndCode(r).includes(q)));
}

function LoanFilters({ rows, shown, loading, filters }) {
  const { search, setSearch, location, setLocation, hasFilters, clear } = filters;
  const locations = [...new Set(rows.map(locationOf).filter(Boolean))].sort();
  const cls = "rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";
  return (
    <div className="flex flex-wrap items-center gap-4 mb-4">
      <input type="search" aria-label="Search employee" placeholder="Search name or employee code" value={search}
        onChange={(e) => setSearch(e.target.value)} className={`${cls} w-64`} />
      <select aria-label="Filter by location" value={location} onChange={(e) => setLocation(e.target.value)} className={cls}>
        <option value="all">All locations</option>
        {withSelected(locations, location).map((x) => <option key={x} value={x}>{x}</option>)}
      </select>
      {hasFilters && <button type="button" onClick={clear} className="text-sm text-jade-700 hover:underline">Clear filters</button>}
      {hasFilters && !loading && <span className="text-xs text-ink/60">Showing {shown} of {rows.length}</span>}
    </div>
  );
}

function RunningLoans({ filters }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState(null);
  const [picker, setPicker] = useState([]);
  const [saved, setSaved] = useState("");
  // Only the first load shows "Loading…"; after a save the table refreshes in place.
  const load = () => { api.get("/api/loans/active").then(({ data }) => setRows(data)).finally(() => setLoading(false)); };
  useEffect(() => { load(); api.get("/api/loans/employees").then(({ data }) => setPicker(data)); }, []);
  const onSaved = () => { setSaved(`Saved ${editing?.first_name || ""}’s loan.`); setEditing(null); load(); };
  const addFor = (id) => { const e = picker.find((p) => p.id === id); if (e) setEditing({ ...e, standing_loan_emi: 0 }); };

  const filtered = applyFilters(rows, filters);

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 mb-4">
        <select aria-label="Add a loan for…" value="" onChange={(e) => addFor(e.target.value)}
          className="rounded-sm border border-ink/15 bg-paper px-3 py-1.5 text-xs">
          <option value="">+ Add a loan for…</option>
          {picker.map((p) => <option key={p.id} value={p.id}>{p.first_name} {p.last_name} ({p.employee_code})</option>)}
        </select>
        {saved && <span role="status" className="text-xs text-jade-600 font-semibold">{saved}</span>}
      </div>
      {editing && <LoanEditor key={editing.id} row={editing} onClose={() => setEditing(null)} onSaved={onSaved} />}
      <LoanFilters rows={rows} shown={filtered.length} loading={loading} filters={filters} />
      <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              {["Employee", "Location", "Loan amount", "Interest", "Months", "Monthly EMI", "Start", "Note", ""].map((h) => <th key={h} className="px-5 py-3 font-semibold text-[11px] text-ink/70">{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-5 py-12 text-ink/70 text-center text-sm" colSpan={9}>Loading…</td></tr>
            ) : rows.length === 0 ? (
              <tr><td className="px-5 py-12 text-ink/70 text-center text-sm" colSpan={9}>No running loans. Use “Add a loan for…” above.</td></tr>
            ) : filtered.length === 0 ? (
              <tr><td colSpan={9}><EmptyState title="No loans match these filters" action={{ label: "Clear filters", onClick: filters.clear }}>The search or location filter is hiding {rows.length} running loan{rows.length === 1 ? "" : "s"}.</EmptyState></td></tr>
            ) : filtered.map((r) => (
              <tr key={r.id} className="border-b border-ink/[0.06] last:border-0">
                <td className="px-5 py-3.5"><span className="text-ink font-medium">{r.first_name} {r.last_name}</span><div className="text-xs text-ink/70 font-nums">{r.employee_code}</div></td>
                <td className="px-5 py-3.5 text-ink/70">{r.location || "—"}</td>
                <td className="px-5 py-3.5 font-nums text-ink/70">{r.loan_principal ? inr(r.loan_principal) : "—"}</td>
                <td className="px-5 py-3.5 font-nums text-ink/70">{r.loan_interest_rate ? `${r.loan_interest_rate}%` : "0%"}</td>
                <td className="px-5 py-3.5 font-nums text-ink/70">{r.loan_tenure_months || "—"}</td>
                <td className="px-5 py-3.5 font-nums text-ink">{inr(r.standing_loan_emi)}</td>
                <td className="px-5 py-3.5 text-ink/70">{r.loan_start_date ? formatDate(r.loan_start_date) : "—"}</td>
                <td className="px-5 py-3.5 text-ink/70 max-w-xs">{r.loan_note || ""}</td>
                <td className="px-5 py-3.5"><button onClick={() => { setSaved(""); setEditing(r); window.scrollTo({ top: 0, behavior: "smooth" }); }} className="text-xs font-semibold text-jade-600 hover:text-jade-700 hover:underline">Edit</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function Loans() {
  // ?q=<employee code> (a link from elsewhere) opens Pending, searches for that person and opens the location filter.
  const [params] = useSearchParams();
  const linked = params.get("q") || undefined;
  const [tab, setTab] = useState(linked ? "pending" : "running");
  const [search, setSearch] = useStickyState("loans.search", "", linked);
  const [location, setLocation] = useStickyState("loans.location", "all", linked && "all");
  const filters = {
    search, setSearch, location, setLocation,
    hasFilters: !!(search || location !== "all"),
    clear: () => { setSearch(""); setLocation("all"); },
  };
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [lastDone, setLastDone] = useState(null);

  const startFetch = useTabGuard(tab);
  const load = (silent) => {
    if (tab === "running") { setLoading(false); return; }
    if (!silent) setLoading(true);
    const request = startFetch();
    api.get("/api/loan-requests", { params: { status: tab } })
      .then(({ data }) => { if (request.accept()) setRequests(data); })
      .finally(() => { if (request.sameTab()) setLoading(false); });
  };

  useEffect(() => { load(); }, [tab]);
  useEffect(() => {
    if (!linked) return;
    setTab("pending"); setSearch(linked); setLocation("all");
  }, [linked]);
  const filtered = applyFilters(requests, filters);

  const onResolved = (done) => {
    setLastDone(done);
    load(true);
  };

  return (
    <div>
      <div className="mb-6">
        <h2 className="font-display text-2xl text-ink">Loan requests</h2>
        <p className="text-xs text-ink/70 font-nums mt-0.5">Employee salary advance / loan requests</p>
      </div>

      <SlidingTabs tabs={TABS} value={tab} onChange={(t) => { setLastDone(null); setTab(t); }} className="flex gap-1 mb-4" />

      {lastDone && (
        <div role="status" className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-sm border border-jade-500/40 bg-paper px-4 py-3 text-sm text-ink shadow-card">
          <CircleCheck size={16} className={lastDone.action === "approve" ? "text-jade-600" : "text-rust-500"} />
          <span>
            {lastDone.action === "approve" ? "Approved" : "Rejected"} {lastDone.name}’s loan request for <span className="font-nums">₹{Number(lastDone.amount).toLocaleString("en-IN")}</span>.
          </span>
          <button type="button" onClick={() => { setLastDone(null); setTab(lastDone.action === "approve" ? "approved" : "rejected"); }}
            className="text-xs font-semibold text-jade-600 hover:text-jade-700 hover:underline">
            View {lastDone.action === "approve" ? "approved" : "rejected"}
          </button>
        </div>
      )}

      {tab === "running" && <RunningLoans filters={filters} />}

      {tab !== "running" && <LoanFilters rows={requests} shown={filtered.length} loading={loading} filters={filters} />}

      {tab !== "running" && <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Employee</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Dept.</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Amount</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Reason</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Guarantor</th>
              {tab === "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Note</th>}
              {tab === "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Action</th>}
              {tab !== "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Status</th>}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-5 py-12 text-ink/70 text-center text-sm" colSpan={7}><span className="t-shimmer" data-text="Loading…">Loading…</span></td></tr>
            ) : filtered.length === 0 && requests.length > 0 ? (
              <tr><td colSpan={7}><EmptyState title="No loan requests match these filters" action={{ label: "Clear filters", onClick: filters.clear }}>The search or location filter is hiding {requests.length} {tab} request{requests.length === 1 ? "" : "s"}.</EmptyState></td></tr>
            ) : requests.length === 0 ? (
              <tr><td colSpan={7}><EmptyState title={`No ${tab} loan requests`} action={tab === "pending" ? { label: "View approved", onClick: () => setTab("approved") } : { label: "View pending", onClick: () => setTab("pending") }}>Loan requests show here once an employee applies.</EmptyState></td></tr>
            ) : tab === "pending" ? (
              filtered.map((r) => <ResolveRow key={r.id} request={r} onResolved={onResolved} />)
            ) : (
              filtered.map((r) => (
                <tr key={r.id} className="border-b border-ink/[0.06] last:border-0">
                  <td className="px-5 py-3.5">
                    <span className="text-ink font-medium">{r.hr_employees?.first_name || r.first_name} {r.hr_employees?.last_name || r.last_name}</span>
                    <div className="text-xs text-ink/70 font-nums">{r.employee_code}</div>
                  </td>
                  <td className="px-5 py-3.5 text-ink/70">{r.department || "—"}</td>
                  <td className="px-5 py-3.5 font-nums text-ink/70">₹{Number(r.amount).toLocaleString("en-IN")}<div className="text-xs text-ink/70">{r.repayment_months} mo</div></td>
                  <td className="px-5 py-3.5 text-ink/70 max-w-xs">{r.reason}</td>
                  <td className="px-5 py-3.5 text-ink/70">{r.guarantor_name || "—"}</td>
                  <td className="px-5 py-3.5"><StampBadge status={r.status}>{r.status}</StampBadge>{r.admin_note && <div className="text-xs text-ink/70 mt-1">{r.admin_note}</div>}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>}
    </div>
  );
}
