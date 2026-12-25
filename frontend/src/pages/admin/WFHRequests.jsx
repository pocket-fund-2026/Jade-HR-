import { Check, CheckCircle2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { useConfirm } from "../../components/ConfirmDialog.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";
import { formatDate } from "../../lib/format.js";
import { notifyQueueChanged, todayIst, useStickyState, useTabGuard, withSelected } from "../../lib/queueFilters.js";
import SlidingTabs from "../../components/SlidingTabs.jsx";

import EmptyState from "../../components/EmptyState.jsx";
const TABS = [
  { key: "pending", label: "Pending" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
];

function ResolveRow({ request, onResolved, canApprove }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const resolve = async (action) => {
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/wfh-requests/${request.id}/resolve`, { action, note });
      const who = `${request.hr_employees?.first_name || ""} ${request.hr_employees?.last_name || ""}`.trim();
      notifyQueueChanged();
      onResolved(`${action === "approve" ? "Approved" : "Rejected"} ${who ? `${who}’s` : "the"} WFH for ${formatDate(request.start_date)}–${formatDate(request.end_date)}.`);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save this decision. Nothing changed, try again.");
    } finally {
      setBusy(false);
    }
  };

  const employee = request.hr_employees;

  return (
    <tr className="border-b border-ink/[0.06] last:border-0 align-top">
      <td className="px-5 py-3.5">
        <span className="text-ink font-medium">{employee?.first_name} {employee?.last_name}</span>
        <div className="text-xs text-ink/70 font-nums">{employee?.employee_code}</div>
      </td>
      <td className="px-5 py-3.5 text-ink/70">{employee?.location || "—"}</td>
      <td className="px-5 py-3.5 font-nums text-ink/70">{formatDate(request.start_date)}–{formatDate(request.end_date)}</td>
      <td className="px-5 py-3.5 max-w-xs text-ink/70">{request.reason}</td>
      <td className="px-5 py-3.5">
        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          disabled={!canApprove}
          aria-label="Note (optional)" placeholder="Note (optional)"
          className="w-40 rounded-sm border border-ink/15 bg-manila/40 px-4 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-jade-500 disabled:opacity-50"
        />
      </td>
      <td className="px-5 py-3.5">
        {canApprove ? (
          <div>
          <div className="flex gap-6">
            <button
              disabled={busy}
              onClick={() => resolve("approve")}
              className="flex items-center gap-1 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors"
            >
              <Check size={13} /> Approve WFH
            </button>
            <button
              disabled={busy}
              onClick={() => resolve("reject")}
              className="flex items-center gap-1 bg-paper border border-rust-500 text-rust-500 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-rust-50 disabled:opacity-50 transition-colors"
            >
              <X size={13} /> Reject WFH
            </button>
          </div>
            {error && <p role="alert" className="text-xs text-rust-500 mt-2 max-w-[16rem]">{error}</p>}
          </div>
        ) : (
          <span className="text-xs text-ink/70">Senior Management / <abbr className="acr">HR</abbr> Head only</span>
        )}
      </td>
    </tr>
  );
}

// Approved days that are over but nobody has said whether the work was done.
const awaitingConfirmation = (r) => r.status === "approved" && r.work_completed == null && r.end_date < todayIst();

function ConfirmCompletion({ request, onDone }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const confirm = useConfirm();

  const send = async (confirmed) => {
    const who = `${request.hr_employees?.first_name || ""} ${request.hr_employees?.last_name || ""}`.trim() || "this person";
    const dates = `${formatDate(request.start_date)}–${formatDate(request.end_date)}`;
    const question = confirmed
      ? `Mark ${who}’s WFH for ${dates} as completed? It is then paid as work from home.`
      : `Mark ${who}’s WFH for ${dates} as not completed? The day then falls back to the normal attendance rules.`;
    if (!(await confirm(question, { danger: !confirmed, confirmLabel: confirmed ? "Completed" : "Not completed" }))) return;
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/wfh-requests/${request.id}/confirm-completion`, { confirmed, note: "" });
      notifyQueueChanged();
      onDone(`Marked ${who}’s WFH for ${dates} as ${confirmed ? "completed" : "not completed"}.`);
    } catch (err) {
      const detail = err.response?.data?.detail;
      // Someone else decided it first: reload so their decision shows.
      if (err.response?.status === 409) onDone(`Nothing changed for ${who}. ${detail}`);
      else setError(detail || "Could not save. Nothing changed, try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-2">
      <div className="flex gap-3">
        <button type="button" disabled={busy} onClick={() => send(true)}
          className="flex items-center gap-1 bg-jade-600 text-white px-[1.2em] py-[0.5em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors">
          <Check size={13} /> Completed
        </button>
        <button type="button" disabled={busy} onClick={() => send(false)}
          className="flex items-center gap-1 bg-paper border border-rust-500 text-rust-500 px-[1.2em] py-[0.5em] leading-tight rounded-sm text-xs font-semibold hover:bg-rust-50 disabled:opacity-50 transition-colors">
          <X size={13} /> Not completed
        </button>
      </div>
      {error && <p role="alert" className="text-xs text-rust-500 mt-2 max-w-[16rem]">{error}</p>}
    </div>
  );
}

const POLL_MS = 20000;
const inputCls = "rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

export default function WFHRequests() {
  const { can, user } = useAuth();
  const canApprove = can("leave.manage", "wfh.approve");
  const [tab, setTab] = useState("pending");
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [flash, setFlash] = useState("");

  useEffect(() => {
    if (!flash) return undefined;
    const t = setTimeout(() => setFlash(""), 8000);
    return () => clearTimeout(t);
  }, [flash]);

  const [search, setSearch] = useStickyState("wfh.search", "");
  const [location, setLocation] = useStickyState("wfh.location", "all");
  const [onlyAwaiting, setOnlyAwaiting] = useState(false);

  const startFetch = useTabGuard(tab);
  const load = (silent) => {
    if (!silent) setLoading(true);
    const request = startFetch();
    api.get("/api/wfh-requests", { params: { status: tab } })
      .then(({ data }) => { if (request.accept()) setRequests(data); })
      .finally(() => { if (request.sameTab()) setLoading(false); });
  };

  useEffect(() => {
    load();
    if (tab !== "pending") return;
    const interval = setInterval(() => load(true), POLL_MS);
    return () => clearInterval(interval);
  }, [tab]);

  const locations = useMemo(
    () => [...new Set(requests.map((r) => r.hr_employees?.location).filter(Boolean))].sort(),
    [requests],
  );
  const awaitingCount = tab === "approved" ? requests.filter(awaitingConfirmation).length : 0;
  const q = search.trim().toLowerCase();
  const filtered = requests.filter((r) => {
    const e = r.hr_employees || {};
    if (location !== "all" && e.location !== location) return false;
    if (tab === "approved" && onlyAwaiting && !awaitingConfirmation(r)) return false;
    return !q || `${e.first_name || ""} ${e.last_name || ""} ${e.employee_code || ""}`.toLowerCase().includes(q);
  });
  const hasFilters = !!(search || location !== "all" || (tab === "approved" && onlyAwaiting));
  const clearFilters = () => { setSearch(""); setLocation("all"); setOnlyAwaiting(false); };

  return (
    <div>
      <div className="mb-6">
        <h2 className="font-display text-2xl text-ink">Work from home requests</h2>
        <p className="text-xs text-ink/70 font-nums mt-0.5">Senior Management / <abbr className="acr">HR</abbr> Head approval — completion is separately confirmed by the employee’s Reporting Manager</p>
      </div>

      <SlidingTabs
        tabs={TABS.map((t) => (t.key === "pending" && tab === "pending" && !loading ? { ...t, label: `Pending · ${requests.length}` } : t))}
        value={tab}
        onChange={(t) => { setTab(t); setFlash(""); setOnlyAwaiting(false); }}
        className="flex gap-1 mb-4"
      />

      {flash && (
        <p role="status" className="rise-in flex items-center gap-2 mb-4 rounded-sm border-l-2 border-jade-500 bg-jade-500/10 px-4 py-2.5 text-sm text-jade-700">
          <CheckCircle2 size={15} className="flex-shrink-0" /> {flash}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-4 mb-4">
        <input type="search" aria-label="Search employee" placeholder="Search name or employee code" value={search}
          onChange={(e) => setSearch(e.target.value)} className={`${inputCls} w-64`} />
        <select aria-label="Filter by location" value={location} onChange={(e) => setLocation(e.target.value)} className={inputCls}>
          <option value="all">All locations</option>
          {withSelected(locations, location).map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
        {tab === "approved" && !loading && (awaitingCount > 0 || onlyAwaiting) && (
          <button type="button" aria-pressed={onlyAwaiting} onClick={() => setOnlyAwaiting((v) => !v)}
            className={`rounded-sm px-[1.5em] py-[0.625em] leading-tight text-xs font-semibold border transition-colors ${onlyAwaiting ? "bg-ledger-800 text-manila border-ledger-800" : "bg-paper text-ink border-ink/15"}`}>
            Awaiting confirmation · {awaitingCount}
          </button>
        )}
        {hasFilters && <button type="button" onClick={clearFilters} className="text-sm text-jade-700 hover:underline">Clear filters</button>}
        {hasFilters && !loading && <span className="text-xs text-ink/60">Showing {filtered.length} of {requests.length}</span>}
      </div>

      <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Employee</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Location</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Dates</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Reason</th>
              {tab === "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Note</th>}
              {tab === "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Action</th>}
              {tab !== "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Completion</th>}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-5 py-12 text-ink/70 text-center text-sm" colSpan={6}>Loading ledger…</td></tr>
            ) : filtered.length === 0 && hasFilters && requests.length > 0 ? (
              <tr><td colSpan={6}><EmptyState title="No requests match these filters" action={{ label: "Clear filters", onClick: clearFilters }}>The filters are hiding {requests.length} {tab} request{requests.length === 1 ? "" : "s"}.</EmptyState></td></tr>
            ) : requests.length === 0 ? (
              <tr><td colSpan={6}><EmptyState title={tab === "pending" ? "All caught up" : `No ${tab} WFH requests`} action={tab === "pending" ? { label: "View approved", onClick: () => setTab("approved") } : { label: "View pending", onClick: () => setTab("pending") }}>Requests show here once an employee applies.</EmptyState></td></tr>
            ) : tab === "pending" ? (
              filtered.map((r) => (
                <ResolveRow
                  key={r.id}
                  request={r}
                  canApprove={canApprove}
                  onResolved={(msg) => {
                    const left = Math.max(0, requests.length - 1);
                    setFlash(`${msg} ${left ? `${left} still waiting.` : "That was the last one, the queue is clear."}`);
                    load(true);
                  }}
                />
              ))
            ) : (
              filtered.map((r) => (
                <tr key={r.id} className="border-b border-ink/[0.06] last:border-0">
                  <td className="px-5 py-3.5">
                    <span className="text-ink font-medium">{r.hr_employees?.first_name} {r.hr_employees?.last_name}</span>
                    <div className="text-xs text-ink/70 font-nums">{r.hr_employees?.employee_code}</div>
                  </td>
                  <td className="px-5 py-3.5 text-ink/70">{r.hr_employees?.location || "—"}</td>
                  <td className="px-5 py-3.5 font-nums text-ink/70">{formatDate(r.start_date)}–{formatDate(r.end_date)}</td>
                  <td className="px-5 py-3.5 text-ink/70 max-w-xs">{r.reason}</td>
                  {tab === "approved" ? (
                    <td className="px-5 py-3.5">
                      {r.work_completed === true ? (
                        <StampBadge status="approved">Completed — 50% pay</StampBadge>
                      ) : r.work_completed === false ? (
                        <StampBadge status="rejected">Not completed</StampBadge>
                      ) : (
                        <StampBadge status="pending">Awaiting confirmation</StampBadge>
                      )}
                      {can("leave.manage") && awaitingConfirmation(r) && r.employee_id !== user?.id && (
                        <ConfirmCompletion request={r} onDone={(msg) => { setFlash(msg); load(true); }} />
                      )}
                    </td>
                  ) : (
                    <td className="px-5 py-3.5"><StampBadge status={r.status}>{r.status}</StampBadge></td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
