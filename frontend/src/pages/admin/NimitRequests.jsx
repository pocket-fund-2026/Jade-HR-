import { useEffect, useMemo, useState } from "react";
import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";

import DisputeDayFacts from "../../components/DisputeDayFacts.jsx";
import DisputeHint from "../../components/DisputeHint.jsx";
import EmptyState from "../../components/EmptyState.jsx";
import { AttachmentLinks } from "../../components/EvidenceFiles.jsx";
import { nextDayIso } from "../../lib/format.js";
import { CYCLE_OPTIONS, inCycle, isNextDayClaim, notifyQueueChanged, useStickyState, withSelected } from "../../lib/queueFilters.js";
import TimeAmPm from "../../components/TimeAmPm.jsx";
const PAGE = 100;
const TABS = [["leave", "Leave requests"], ["absence", "Work absences"], ["disputes", "Attendance disputes"]];
const dateLabel = (v) => v ? new Date(`${v.slice(0, 10)}T12:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—";
const employeeName = (r) => `${r.hr_employees?.first_name || r.employee_name || "Employee"} ${r.hr_employees?.last_name || ""}`.trim();

export default function NimitRequests() {
  const { user, can } = useAuth();
  const allowed = user?.employee_code === "14456" || can("requests.view_all");
  const [tab, setTab] = useState("leave");
  const [filter, setFilter] = useState("pending");
  const [query, setQuery] = useState("");
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [notes, setNotes] = useState({});
  const [times, setTimes] = useState({});
  const [busy, setBusy] = useState(null);
  const [message, setMessage] = useState("");
  const [location, setLocation] = useStickyState("requests.location", "all");
  const [cycle, setCycle] = useStickyState("requests.cycle", "all");
  const [limit, setLimit] = useState(PAGE);
  const [nextDay, setNextDay] = useState({});
  const outNextDay = (row) => nextDay[row.id] ?? isNextDayClaim(row);
  const timeValue = (row, key, claimed) => times[row.id]?.[key] ?? claimed?.slice(0, 5) ?? "";
  const reload = async () => {
    const { data: result } = await api.get("/api/nimit/requests");
    setData(result);
    return result;
  };
  const resolve = async (row, action) => {
    setBusy(row.id);
    setMessage("");
    const path = tab === "leave" ? `/api/leave-requests/${row.id}`
      : tab === "absence" ? `/api/absence-requests/${row.id}` : `/api/disputes/${row.id}`;
    const body = { action, admin_note: notes[row.id] || "" };
    if (tab === "disputes") {
      const firstIn = timeValue(row, "first_in", row.claimed_in);
      const lastOut = timeValue(row, "last_out", row.claimed_out);
      body.first_in = firstIn ? `${firstIn}:00` : null;
      body.last_out = lastOut ? `${lastOut}:00` : null;
      body.last_out_date = lastOut ? nextDayIso(row.date, outNextDay(row)) : null;
      body.status_override = row.issue_type === "weekly_off" ? "weekoff" : "present";
    }
    try {
      await api.put(path, body);
      await reload();
      notifyQueueChanged();
      setMessage(`${action === "approve" ? "Approved" : "Rejected"} ${employeeName(row)}'s request.`);
    } catch (err) {
      // HA can report a standby-sync error after the primary has committed.
      // Read the resulting status before telling Nimit the decision failed.
      try {
        const updated = await reload();
        const current = updated[tab]?.find((item) => item.id === row.id);
        if (current?.status === (action === "approve" ? "approved" : "rejected")) {
          notifyQueueChanged();
          setMessage(`${action === "approve" ? "Approved" : "Rejected"} ${employeeName(row)}'s request.`);
        } else {
          setMessage(err.response?.data?.detail || "Could not save the decision. Please try again.");
        }
      } catch {
        setMessage("Could not confirm the decision. Refresh before trying again.");
      }
    } finally {
      setBusy(null);
    }
  };
  useEffect(() => {
    if (!allowed) return;
    let cancelled = false;
    api.get("/api/nimit/requests").then(({ data: result }) => { if (!cancelled) setData(result); })
      .catch(() => { if (!cancelled) setError("Could not load requests. Please refresh to try again."); });
    return () => { cancelled = true; };
  }, [allowed]);
  // Status, location and pay cycle apply to the tab counts too, so a badge matches the rows on its tab.
  const inFilters = (row) => (filter === "all" || row.status === filter)
    && (location === "all" || row.hr_employees?.location === location)
    && inCycle(row.start_date || row.date, row.end_date || row.date, cycle);
  const locations = useMemo(
    () => [...new Set(TABS.flatMap(([key]) => data?.[key] || []).map((r) => r.hr_employees?.location).filter(Boolean))].sort(),
    [data],
  );
  useEffect(() => { setLimit(PAGE); }, [tab, filter, query, location, cycle]);
  const rows = useMemo(() => (data?.[tab] || []).filter((row) => {
    if (!inFilters(row)) return false;
    return [employeeName(row), row.hr_employees?.employee_code, row.hr_employees?.location,
      row.hr_employees?.reporting_manager, row.leave_type, row.issue_type, row.reason, row.details]
      .join(" ").toLowerCase().includes(query.trim().toLowerCase());
  }), [data, tab, filter, query, location, cycle]);
  if (!allowed) return <p className="text-ink/70">You do not have access to this section.</p>;
  return <div className="space-y-5">
    <div><p className="text-xs font-semibold text-jade-600">Company-wide visibility</p>
      <h1 className="font-display text-3xl text-ink mt-1">All requests</h1>
      <p className="text-sm text-ink/70 mt-1">Review and decide leave, work absences, and attendance disputes across every location.</p></div>
    {message && <p role="status" className="bg-manila px-4 py-3 text-sm text-ink">{message}</p>}
    <div className="flex flex-wrap gap-2" role="tablist" aria-label="Request type">
      {TABS.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key}
        onClick={() => { setTab(key); setFilter("pending"); }}
        className={`px-4 py-2 text-sm rounded-sm border ${tab === key ? "bg-ledger-800 text-manila border-ledger-800" : "bg-paper text-ink border-ink/15"}`}>
        {label} {data && <span className="font-nums ml-1">{(data[key] || []).filter(inFilters).length}</span>}
      </button>)}</div>
    <div className="flex flex-wrap gap-4 items-center">
      <select aria-label="Status" value={filter} onChange={(e) => setFilter(e.target.value)} className="border border-ink/20 bg-paper px-3 py-2 text-sm rounded-sm">
        <option value="pending">Pending</option><option value="approved">Approved</option><option value="rejected">Rejected</option><option value="all">All statuses</option></select>
      <select aria-label="Filter by location" value={location} onChange={(e) => setLocation(e.target.value)} className="border border-ink/20 bg-paper px-3 py-2 text-sm rounded-sm">
        <option value="all">All locations</option>
        {withSelected(locations, location).map((x) => <option key={x} value={x}>{x}</option>)}</select>
      <select aria-label="Filter by pay cycle" value={cycle} onChange={(e) => setCycle(e.target.value)} className="border border-ink/20 bg-paper px-3 py-2 text-sm rounded-sm">
        {CYCLE_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
      <input aria-label="Search requests" placeholder="Search employee, code, location, reason…" value={query}
        onChange={(e) => setQuery(e.target.value)} className="min-w-[240px] flex-1 border border-ink/20 bg-paper px-3 py-2 text-sm rounded-sm" /></div>
    {error && <p role="alert" className="text-red-700">{error}</p>}
    {!data && !error && <p className="text-ink/70">Loading requests…</p>}
    {data && <div className="space-y-4"><p className="text-xs text-ink/60 font-nums">{rows.length} shown</p>
      {rows.length === 0 && <EmptyState title="No matching requests" action={{ label: "Show all requests", onClick: () => { setFilter("all"); setQuery(""); setLocation("all"); setCycle("all"); } }}>The status, location, pay cycle or search filters leave nothing to show.</EmptyState>}
      {rows.slice(0, limit).map((row) => <article key={row.id} className="bg-paper border border-ink/10 p-4 md:p-5 rounded-sm">
        <div className="flex flex-wrap justify-between gap-2"><div>
          <h2 className="font-semibold text-ink">{employeeName(row)} <span className="font-nums text-ink/60 text-sm">{row.hr_employees?.employee_code || ""}</span></h2>
          <p className="text-xs text-ink/60 mt-0.5">{row.hr_employees?.location || ""}{row.hr_employees?.reporting_manager ? ` · Reports to ${row.hr_employees.reporting_manager}` : ""}</p></div>
          <span className="text-xs text-jade-700 font-semibold">{row.status || "Unknown"}</span></div>
        <p className="text-sm text-ink mt-3">{tab === "leave" ? row.leave_type?.replaceAll("_", " ") : tab === "disputes" ? row.issue_type?.replaceAll("_", " ") : "Work absence"}
          {" · "}{dateLabel(row.start_date || row.date)}{row.end_date && row.end_date !== row.start_date ? ` – ${dateLabel(row.end_date)}` : ""}</p>
        {(row.reason || row.details) && <p className="text-sm text-ink/80 mt-2 whitespace-pre-wrap">{row.reason || row.details}</p>}
        {tab === "disputes" && (row.claimed_in || row.claimed_out) && <p className="text-xs text-ink/65 mt-2">Claimed time: {row.claimed_in || "—"} – {row.claimed_out || "—"}</p>}
        {(row.attachment_url || row.photo_url) && <a href={row.attachment_url || row.photo_url} target="_blank" rel="noreferrer" className="text-sm text-jade-700 underline mt-2 inline-block">View attachment</a>}
        {tab === "disputes" && <>
          <AttachmentLinks attachments={row.attachments} />
          <DisputeDayFacts d={row} />
          <DisputeHint hint={row.hint} />
        </>}
        {row.status === "pending" && <div className="mt-4 pt-4 border-t border-ink/10 space-y-4">
          {tab === "disputes" && <div className="flex flex-wrap gap-4">
            <div className="text-xs text-ink/70">Corrected in <div className="mt-1"><TimeAmPm label="Corrected in" compact value={timeValue(row, "first_in", row.claimed_in)}
              onChange={(v) => setTimes((current) => ({ ...current, [row.id]: { ...current[row.id], first_in: v } }))} /></div></div>
            <div className="text-xs text-ink/70">Corrected out <div className="mt-1"><TimeAmPm label="Corrected out" compact value={timeValue(row, "last_out", row.claimed_out)}
              onChange={(v) => setTimes((current) => ({ ...current, [row.id]: { ...current[row.id], last_out: v } }))} /></div></div>
            <label className="flex items-center gap-1.5 self-end text-xs text-ink/70 pb-2">
              <input type="checkbox" checked={outNextDay(row)} onChange={(e) => setNextDay((current) => ({ ...current, [row.id]: e.target.checked }))} />
              Out time is after midnight (next day)
            </label>
          </div>}
          <input aria-label={`Note for ${employeeName(row)}`} placeholder="Decision note (optional)" value={notes[row.id] || ""}
            onChange={(e) => setNotes((current) => ({ ...current, [row.id]: e.target.value }))}
            className="w-full border border-ink/20 bg-paper px-3 py-2 text-sm rounded-sm" />
          <div className="flex gap-2">
            <button type="button" disabled={busy === row.id} onClick={() => resolve(row, "approve")}
              className="bg-jade-700 text-white px-4 py-2 text-sm rounded-sm disabled:opacity-50">Approve request</button>
            <button type="button" disabled={busy === row.id} onClick={() => resolve(row, "reject")}
              className="border border-red-700 text-red-700 px-4 py-2 text-sm rounded-sm disabled:opacity-50">Reject request</button>
          </div>
        </div>}
        {row.admin_note && <p className="text-xs text-ink/65 mt-2">Note: {row.admin_note}</p>}
        <p className="text-xs text-ink/50 mt-3">Requested {dateLabel(row.created_at)}</p>
      </article>)}
      {rows.length > limit && <button type="button" onClick={() => setLimit((n) => n + PAGE)}
        className="border border-ink/20 bg-paper px-4 py-2 text-sm rounded-sm text-ink">Show 100 more ({rows.length - limit} left)</button>}
      </div>}
  </div>;
}
