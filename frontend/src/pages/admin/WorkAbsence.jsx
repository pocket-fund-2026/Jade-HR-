import { Check, CheckCircle2, Paperclip, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useOutletContext, useSearchParams } from "react-router-dom";

import StampBadge from "../../components/StampBadge.jsx";
import api from "../../lib/api.js";
import { formatDate } from "../../lib/format.js";
import { notifyQueueChanged, useStickyState, useTabGuard, withSelected } from "../../lib/queueFilters.js";
import SlidingTabs from "../../components/SlidingTabs.jsx";

import EmptyState from "../../components/EmptyState.jsx";
const TABS = [
  { key: "pending", label: "Pending" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
];

function ResolveRow({ request, onResolved }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const resolve = async (action) => {
    setBusy(true);
    setError("");
    try {
      await api.put(`/api/absence-requests/${request.id}`, { action, admin_note: note });
      const who = `${request.hr_employees?.first_name || request.first_name || ""} ${request.hr_employees?.last_name || request.last_name || ""}`.trim();
      notifyQueueChanged();
      onResolved(`${action === "approve" ? "Approved" : "Rejected"} ${who ? `${who}’s` : "the"} work absence for ${formatDate(request.start_date)}–${formatDate(request.end_date)}.`);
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
        <span className="text-ink font-medium">{employee?.first_name || request.first_name} {employee?.last_name || request.last_name}</span>
        <div className="text-xs text-ink/70 font-nums">{request.employee_code}</div>
      </td>
      <td className="px-5 py-3.5 text-ink/70">{request.department || "—"}</td>
      <td className="px-5 py-3.5 font-nums text-ink/70">
        {formatDate(request.start_date)}–{formatDate(request.end_date)}
        <div className="text-xs text-ink/70">{request.number_of_days} day{request.number_of_days === 1 ? "" : "s"}</div>
      </td>
      <td className="px-5 py-3.5 max-w-xs text-ink/70">
        {request.details}
        {request.attachment_url && (
          <a href={request.attachment_url} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-jade-600 hover:underline mt-1 text-xs">
            <Paperclip size={11} /> {request.attachment_filename || "Attachment"}
          </a>
        )}
      </td>
      <td className="px-5 py-3.5 text-ink/70">
        {request.approver_name}
        <div className="text-xs text-ink/70">{request.approver_email}</div>
      </td>
      <td className="px-5 py-3.5">
        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          aria-label="Remark (optional)" placeholder="Remark (optional)"
          className="w-48 rounded-sm border border-ink/15 bg-manila/40 px-4 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-jade-500"
        />
      </td>
      <td className="px-5 py-3.5">
        <div className="flex gap-6">
          <button
            disabled={busy}
            onClick={() => resolve("approve")}
            className="flex items-center gap-1 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors"
          >
            <Check size={13} /> Approve absence
          </button>
          <button
            disabled={busy}
            onClick={() => resolve("reject")}
            className="flex items-center gap-1 bg-paper border border-rust-500 text-rust-500 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-rust-50 disabled:opacity-50 transition-colors"
          >
            <X size={13} /> Reject absence
          </button>
        </div>
        {error && <p role="alert" className="text-xs text-rust-500 mt-2 max-w-[16rem]">{error}</p>}
      </td>
    </tr>
  );
}

const POLL_MS = 20000;

export default function WorkAbsence() {
  const { pendingWorkAbsence: layoutPending, pendingLoaded } = useOutletContext() || {};
  const hasLayoutData = pendingLoaded && layoutPending !== undefined;
  const [tab, setTab] = useState("pending");
  const [requests, setRequests] = useState(() => (hasLayoutData ? layoutPending : []));
  const [loading, setLoading] = useState(!hasLayoutData);
  // ?q=<employee code> (a link from elsewhere) searches for that person with every other filter open.
  const [params] = useSearchParams();
  const linked = params.get("q") || undefined;
  const [search, setSearch] = useStickyState("absence.search", "", linked);
  const [location, setLocation] = useStickyState("absence.location", "all", linked && "all");
  const [flash, setFlash] = useState("");
  const seeded = useRef(hasLayoutData);

  const startFetch = useTabGuard(tab);
  const load = (silent) => {
    if (!silent) setLoading(true);
    const request = startFetch();
    api.get("/api/absence-requests", { params: { status: tab } })
      .then(({ data }) => { if (request.accept()) setRequests(data); })
      .finally(() => { if (request.sameTab()) setLoading(false); });
  };

  // The layout's copy gives the first paint; always fetch on mount so decided rows do not linger.
  useEffect(() => {
    load(seeded.current);
    seeded.current = false;
    if (tab !== "pending") return;
    const interval = setInterval(() => load(true), POLL_MS);
    return () => clearInterval(interval);
  }, [tab]);

  useEffect(() => {
    if (!flash) return undefined;
    const t = setTimeout(() => setFlash(""), 8000);
    return () => clearTimeout(t);
  }, [flash]);

  useEffect(() => {
    if (!linked) return;
    setSearch(linked); setLocation("all");
  }, [linked]);

  const locations = useMemo(
    () => [...new Set(requests.map((r) => r.hr_employees?.location).filter(Boolean))].sort(),
    [requests],
  );
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return requests.filter((r) => {
      const e = r.hr_employees || {};
      if (location !== "all" && e.location !== location) return false;
      return !q || `${e.first_name || r.first_name || ""} ${e.last_name || r.last_name || ""} ${r.employee_code || e.employee_code || ""}`.toLowerCase().includes(q);
    });
  }, [requests, location, search]);
  const hasFilters = !!(search || location !== "all");
  const clearFilters = () => { setSearch(""); setLocation("all"); };

  return (
    <div>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-6">
        <div>
          <h2 className="font-display text-2xl text-ink">Work absence requests</h2>
          <p className="text-xs text-ink/70 font-nums mt-0.5">Work-related absences, notified to the employee’s own named approver</p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
        <input type="search" aria-label="Search employee" placeholder="Search name or employee code" value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="w-64 rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500" />
        <select
          aria-label="Filter by location"
          value={location}
          onChange={(e) => setLocation(e.target.value)}
          className="rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
        >
          <option value="all">All locations</option>
          {withSelected(locations, location).map((loc) => (
            <option key={loc} value={loc}>{loc}</option>
          ))}
        </select>
        {hasFilters && <button type="button" onClick={clearFilters} className="text-sm text-jade-700 hover:underline">Clear filters</button>}
        {hasFilters && !loading && <span className="text-xs text-ink/60">Showing {filtered.length} of {requests.length}</span>}
        </div>
      </div>

      <SlidingTabs
        tabs={TABS.map((t) => (t.key === "pending" && tab === "pending" && !loading ? { ...t, label: `Pending · ${requests.length}` } : t))}
        value={tab}
        onChange={(t) => { setTab(t); setFlash(""); }}
        className="flex gap-1 mb-4"
      />

      {flash && (
        <p role="status" className="rise-in flex items-center gap-2 mb-4 rounded-sm border-l-2 border-jade-500 bg-jade-500/10 px-4 py-2.5 text-sm text-jade-700">
          <CheckCircle2 size={15} className="flex-shrink-0" /> {flash}
        </p>
      )}

      <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Employee</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Dept.</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Dates</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Details</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Approver</th>
              {tab === "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Note</th>}
              {tab === "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Action</th>}
              {tab !== "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Status</th>}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-5 py-12 text-ink/70 text-center text-sm" colSpan={7}><span className="t-shimmer" data-text="Loading…">Loading…</span></td></tr>
            ) : filtered.length === 0 ? (
              <tr><td colSpan={7}>{hasFilters && requests.length > 0 ? (
                <EmptyState title="No requests match these filters" action={{ label: "Clear filters", onClick: clearFilters }}>The search or location filter is hiding {requests.length} {tab} request{requests.length === 1 ? "" : "s"}.</EmptyState>
              ) : (
                <EmptyState title={tab === "pending" ? "All caught up" : `No ${tab} absence requests`} action={tab === "pending" ? { label: "View approved", onClick: () => setTab("approved") } : { label: "View pending", onClick: () => setTab("pending") }}>Requests show here once an employee files one.</EmptyState>
              )}</td></tr>
            ) : tab === "pending" ? (
              filtered.map((r) => (
                <ResolveRow
                  key={r.id}
                  request={r}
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
                    <span className="text-ink font-medium">{r.hr_employees?.first_name || r.first_name} {r.hr_employees?.last_name || r.last_name}</span>
                    <div className="text-xs text-ink/70 font-nums">{r.employee_code}</div>
                  </td>
                  <td className="px-5 py-3.5 text-ink/70">{r.department || "—"}</td>
                  <td className="px-5 py-3.5 font-nums text-ink/70">{formatDate(r.start_date)}–{formatDate(r.end_date)}</td>
                  <td className="px-5 py-3.5 text-ink/70 max-w-xs">{r.details}</td>
                  <td className="px-5 py-3.5 text-ink/70">{r.approver_name}</td>
                  <td className="px-5 py-3.5"><StampBadge status={r.status}>{r.status}</StampBadge></td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
