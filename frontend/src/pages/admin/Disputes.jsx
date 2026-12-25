import EmptyState from "../../components/EmptyState.jsx";
import DisputeDayFacts from "../../components/DisputeDayFacts.jsx";
import DisputeHint from "../../components/DisputeHint.jsx";
import { useConfirm } from "../../components/ConfirmDialog.jsx";
import { AddEvidence, AttachmentLinks } from "../../components/EvidenceFiles.jsx";
import ShadowTrial from "../../components/ShadowTrial.jsx";
import { Check, CheckCircle2, ChevronDown, Paperclip, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useOutletContext, useSearchParams } from "react-router-dom";

import { useAuth } from "../../lib/auth.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import api from "../../lib/api.js";
import { formatDate, nextDayIso } from "../../lib/format.js";
import {
  CYCLE_OPTIONS, canBulkApproveDispute, disputeApproveBody, inCycle, isNextDayClaim, notifyQueueChanged,
  useStickyState, useTabGuard, withSelected,
} from "../../lib/queueFilters.js";
import SlidingTabs from "../../components/SlidingTabs.jsx";
import TimeAmPm from "../../components/TimeAmPm.jsx";

const TABS = [
  { key: "pending", label: "Pending" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
];

function RespondBox({ dispute, onDone }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [reopen, setReopen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const { user } = useAuth();
  if (dispute.employee_id === user?.id) return null;
  const send = async () => {
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/disputes/${dispute.id}/respond`, { note, reopen });
      setOpen(false);
      setNote("");
      setReopen(false);
      onDone();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not send the response");
    } finally {
      setBusy(false);
    }
  };
  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} className="text-xs text-jade-700 hover:underline mt-1.5">
        {dispute.hr_response ? "Edit HR response" : "Respond"}
      </button>
    );
  }
  return (
    <div className="mt-2 space-y-2">
      <textarea aria-label="HR response" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Your response to the employee"
        className="w-full rounded-sm border border-ink/15 bg-manila/40 px-3 py-2 text-xs text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 min-h-[64px]" />
      {dispute.status === "rejected" && (
        <label className="flex items-center gap-2 text-xs text-ink/80">
          <input type="checkbox" checked={reopen} onChange={(e) => setReopen(e.target.checked)} /> Reopen for a new decision
        </label>
      )}
      {error && <p className="text-xs text-rust-500">{error}</p>}
      <div className="flex gap-3 items-center">
        <button type="button" disabled={busy || note.trim().length < 3} onClick={send}
          className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-ledger-700 disabled:opacity-50 transition-colors">
          {busy ? "Sending…" : "Send response"}
        </button>
        <button type="button" onClick={() => setOpen(false)} className="text-xs text-ink/70 hover:text-ink">Cancel</button>
      </div>
    </div>
  );
}

function DelayAndResponse({ dispute }) {
  return (
    <>
      {dispute.delay_reason && (
        <p className="text-xs text-ochre-700 mt-1.5"><strong>Reason for delay:</strong> {dispute.delay_reason}</p>
      )}
      {dispute.hr_response && (
        <p className="text-xs text-ink/80 mt-1.5 border-l-2 border-jade-500 pl-2"><strong>HR response:</strong> {dispute.hr_response}</p>
      )}
    </>
  );
}

function ResolveRow({ dispute, onResolved, selectable, picked, onToggle }) {
  const [firstIn, setFirstIn] = useState(dispute.claimed_in?.slice(0, 5) || "");
  const [lastOut, setLastOut] = useState(dispute.claimed_out?.slice(0, 5) || "");
  const [outNextDay, setOutNextDay] = useState(() => isNextDayClaim(dispute));
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const resolve = async (action) => {
    setBusy(true);
    setError("");
    try {
      await api.put(`/api/disputes/${dispute.id}`, {
        action,
        admin_note: note,
        first_in: firstIn ? `${firstIn}:00` : null,
        last_out: lastOut ? `${lastOut}:00` : null,
        last_out_date: lastOut ? nextDayIso(dispute.date, outNextDay) : null,
        status_override: dispute.issue_type === "weekly_off" ? "weekoff" : "present",
      });
      const who = `${dispute.hr_employees?.first_name || ""} ${dispute.hr_employees?.last_name || ""}`.trim();
      notifyQueueChanged();
      onResolved(`${action === "approve" ? "Approved" : "Rejected"} ${who ? `${who}’s` : "the"} dispute for ${formatDate(dispute.date)}.`);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not settle this dispute. Nothing changed, try again.");
    } finally {
      setBusy(false);
    }
  };

  const employee = dispute.hr_employees;
  const { user } = useAuth();
  const isOwn = dispute.employee_id === user?.id;

  return (
    <tr className="border-b border-ink/[0.06] last:border-0 align-top">
      <td className="pl-5 pr-0 py-3.5 w-8">
        {selectable && (
          <input type="checkbox" checked={picked} onChange={() => onToggle(dispute.id)} aria-label={`Select ${employee?.first_name || "dispute"} for bulk approval`} />
        )}
      </td>
      <td className="px-5 py-3.5">
        <span className="text-ink font-medium">{employee?.first_name} {employee?.last_name}</span>
        <div className="text-xs text-ink/70 font-nums">{employee?.employee_code}</div>
      </td>
      <td className="px-5 py-3.5 text-ink/70">{employee?.location || "—"}</td>
      <td className="px-5 py-3.5 font-nums text-ink/70">{formatDate(dispute.date)}</td>
      <td className="px-5 py-3.5 max-w-xs">
        <p className="text-ink/70">{dispute.reason}</p>
        <p className="text-xs text-ink/70 mt-0.5">{dispute.issue_type.replace(/_/g, " ")}</p>
        {dispute.appeal_of && (
          <p className="text-xs text-ochre-700 mt-1"><strong>APPEAL</strong> of a rejection{dispute.appeal_original_by ? ` by ${dispute.appeal_original_by}` : ""}{dispute.appeal_original_note ? `: "${dispute.appeal_original_note}"` : ""}</p>
        )}
        {dispute.photo_url && (
          <a href={dispute.photo_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-jade-700 hover:underline mt-1">
            <Paperclip size={11} /> {dispute.photo_filename || "Photo"}
          </a>
        )}
        <AttachmentLinks attachments={dispute.attachments} />
        <DisputeDayFacts d={dispute} />
        <DisputeHint hint={dispute.hint} />
        <AddEvidence disputeId={dispute.id} canCctv onDone={onResolved} />
        {dispute.claims_store_visit && (
          <div className={`text-[11px] mt-1.5 font-semibold ${dispute.store_visit_verified ? "text-jade-700" : (dispute.movement || []).length ? "text-ochre-700" : "text-rust-500"}`}>
            Claims a store visit: {dispute.store_visit_verified ? "backed by a verified geotag check-in" : (dispute.movement || []).length ? "a check-in exists but was not verified at the store" : "no geotag check-in that day"}
          </div>
        )}
        {(dispute.movement || []).length > 0 && (
          <div className="text-[11px] text-ink/70 mt-1 border-l-2 border-jade-500 pl-2">
            <span className="font-semibold">Geotag check-ins that day:</span>{" "}
            {dispute.movement.map((m) => `${m.visit_type === "check_out" ? "out" : "in"} ${m.place || m.place_type}${m.distance_m != null ? ` (${m.distance_m} m)` : ""}`).join(" · ")}
          </div>
        )}
        <DelayAndResponse dispute={dispute} />
        <RespondBox dispute={dispute} onDone={onResolved} />
      </td>
      <td className="px-5 py-3.5">
        <div className="flex gap-2">
          <div><p className="text-[10.5px] text-ink/60 mb-0.5">In</p><TimeAmPm label="Actual clock-in" compact value={firstIn} onChange={setFirstIn} /></div>
          <div><p className="text-[10.5px] text-ink/60 mb-0.5">Out</p><TimeAmPm label="Actual clock-out" compact value={lastOut} onChange={setLastOut} /></div>
        </div>
        <label className="flex items-center gap-1.5 text-[11px] text-ink/70 mt-1.5">
          <input type="checkbox" checked={outNextDay} onChange={(e) => setOutNextDay(e.target.checked)} aria-label="Clock-out is after midnight" />
          Out time is after midnight (next day)
        </label>
        <p className="text-[10.5px] text-ink/50 mt-1 max-w-[13rem]">Pre-filled from the employee’s claim. Correct them before approving.</p>
      </td>
      <td className="px-5 py-3.5">
        {isOwn ? (
          <p className="text-xs text-ink/70 max-w-[11rem]">Your own dispute. Another reviewer has to settle it.</p>
        ) : (
        <div>
        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          aria-label="Remark (optional)" placeholder="Remark (optional)"
          className="w-56 mb-2 rounded-sm border border-ink/15 bg-manila/40 px-4 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-jade-500"
        />
        <div className="flex gap-6">
          <button
            disabled={busy}
            onClick={() => resolve("approve")}
            className="flex items-center gap-1 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors"
          >
            <Check size={13} /> Approve dispute
          </button>
          <button
            disabled={busy}
            onClick={() => resolve("reject")}
            className="flex items-center gap-1 bg-paper border border-rust-500 text-rust-500 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-rust-50 disabled:opacity-50 transition-colors"
          >
            <X size={13} /> Reject dispute
          </button>
        </div>
        {error && <p role="alert" className="text-xs text-rust-500 mt-2 max-w-[16rem]">{error}</p>}
        </div>
        )}
      </td>
    </tr>
  );
}

const POLL_MS = 20000;

export default function Disputes() {
  const { pendingDisputes: layoutPendingDisputes, pendingLoaded } = useOutletContext() || {};
  // AdminLayout's sidebar-badge poll already fetched this exact list — reuse
  // it for the initial paint instead of an immediately-redundant refetch.
  const hasLayoutData = pendingLoaded && layoutPendingDisputes !== undefined;
  const [tab, setTab] = useState("pending");
  const [disputes, setDisputes] = useState(() => (hasLayoutData ? layoutPendingDisputes : []));
  const [loading, setLoading] = useState(!hasLayoutData);
  // ?q=<employee code> (a link from elsewhere) searches for that person with every other filter open.
  const [params] = useSearchParams();
  const linked = params.get("q") || undefined;
  const [search, setSearch] = useStickyState("disputes.search", "", linked);
  const [location, setLocation] = useStickyState("disputes.location", "all", linked && "all");
  const [department, setDepartment] = useStickyState("disputes.department", "all", linked && "all");
  const [issueType, setIssueType] = useStickyState("disputes.issue", "all", linked && "all");
  const [dateFrom, setDateFrom] = useStickyState("disputes.from", "", linked && "");
  const [dateTo, setDateTo] = useStickyState("disputes.to", "", linked && "");
  const [cycle, setCycle] = useStickyState("disputes.cycle", "all", linked && "all");
  const { user } = useAuth();
  const confirm = useConfirm();
  const [picked, setPicked] = useState(() => new Set());
  const [bulkNote, setBulkNote] = useState("");
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkReport, setBulkReport] = useState(null);
  const [flash, setFlash] = useState("");
  const [moreFilters, setMoreFilters] = useState(false);
  const seeded = useRef(hasLayoutData);

  const startFetch = useTabGuard(tab);
  const load = (silent) => {
    if (!silent) setLoading(true);
    const request = startFetch();
    api.get("/api/disputes", { params: { status: tab } })
      .then(({ data }) => { if (request.accept()) setDisputes(data); })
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
    setSearch(linked); setLocation("all"); setDepartment("all"); setIssueType("all"); setDateFrom(""); setDateTo(""); setCycle("all");
  }, [linked]);

  const locations = useMemo(
    () => [...new Set(disputes.map((d) => d.hr_employees?.location).filter(Boolean))].sort(),
    [disputes],
  );
  const departments = useMemo(
    () => [...new Set(disputes.map((d) => d.hr_employees?.department).filter(Boolean))].sort(),
    [disputes],
  );
  const issueTypes = useMemo(() => [...new Set(disputes.map((d) => d.issue_type).filter(Boolean))].sort(), [disputes]);
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return disputes.filter((d) => {
      const e = d.hr_employees || {};
      if (location !== "all" && e.location !== location) return false;
      if (department !== "all" && e.department !== department) return false;
      if (issueType !== "all" && d.issue_type !== issueType) return false;
      if (dateFrom && d.date < dateFrom) return false;
      if (dateTo && d.date > dateTo) return false;
      if (!inCycle(d.date, d.date, cycle)) return false;
      if (q && !`${e.first_name || ""} ${e.last_name || ""} ${e.employee_code || ""}`.toLowerCase().includes(q)) return false;
      return true;
    }).sort((a, b) => (tab === "pending"
      // Pending: oldest attendance date first, so the ones closest to the
      // payroll cut-off are settled first.
      ? (a.date || "").localeCompare(b.date || "")
      : (b.date || "").localeCompare(a.date || "")));
  }, [tab, disputes, location, department, issueType, dateFrom, dateTo, cycle, search]);
  const advancedActive = department !== "all" || issueType !== "all" || dateFrom || dateTo;
  const hasFilters = search || location !== "all" || department !== "all" || issueType !== "all" || dateFrom || dateTo || cycle !== "all";
  const clearFilters = () => { setSearch(""); setLocation("all"); setDepartment("all"); setIssueType("all"); setDateFrom(""); setDateTo(""); setCycle("all"); };
  const hidden = hasFilters && disputes.length > 0;

  // Bulk approval: only rows on screen can be picked, so changing tab or filter drops the rest.
  const eligible = tab === "pending" && !loading ? filtered.filter((d) => canBulkApproveDispute(d, user?.id)) : [];
  const selected = eligible.filter((d) => picked.has(d.id));
  const eligibleKey = eligible.map((d) => d.id).join(",");
  useEffect(() => {
    setPicked((s) => {
      const visible = new Set(eligibleKey.split(","));
      const next = new Set([...s].filter((id) => visible.has(String(id))));
      return next.size === s.size ? s : next;
    });
  }, [eligibleKey]);
  const toggle = (id) => setPicked((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const who = (d) => `${d.hr_employees?.first_name || ""} ${d.hr_employees?.last_name || ""}`.trim() || "Employee";

  const bulkApprove = async () => {
    const rows = selected;
    const many = rows.length === 1 ? "dispute" : "disputes";
    const message = (
      <span className="block">
        <span className="block mb-2">Approve {rows.length} {many}? The employee’s claimed times will be used.</span>
        <span className="block max-h-56 overflow-y-auto text-xs font-nums">
          {rows.map((d) => <span key={d.id} className="block">{who(d)} · {formatDate(d.date)}</span>)}
        </span>
      </span>
    );
    if (!(await confirm(message, { confirmLabel: "Approve them" }))) return;
    setBulkBusy(true);
    setBulkReport(null);
    setFlash("");
    const report = { approved: 0, skipped: [], stopped: "" };
    for (let i = 0; i < rows.length; i += 1) {
      const d = rows[i];
      try {
        await api.put(`/api/disputes/${d.id}`, disputeApproveBody(d, bulkNote));
        report.approved += 1;
      } catch (err) {
        const detail = err.response?.data?.detail;
        const why = typeof detail === "string" ? detail : err.message || "Could not save";
        const status = err.response?.status;
        if (!status || status >= 500) {
          const left = rows.length - i - 1;
          report.stopped = `Stopped at ${who(d)}, ${formatDate(d.date)}: ${why}. Check that dispute before trying again.${left ? ` ${left} more not sent.` : ""}`;
          break;
        }
        report.skipped.push({ id: d.id, label: `${who(d)}, ${formatDate(d.date)}`, why });
      }
    }
    setPicked(new Set());
    setBulkNote("");
    setBulkReport(report);
    setBulkBusy(false);
    load(true);
    notifyQueueChanged();
  };
  const inputCls = "rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

  return (
    <div>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-6">
        <div>
          <h2 className="font-display text-2xl text-ink">Attendance disputes</h2>
          <p className="text-xs text-ink/70 font-nums mt-0.5">Employee-reported missed punches. Pending ones are listed oldest date first.</p>
        </div>
      </div>

      <ShadowTrial />

      <SlidingTabs
        tabs={TABS.map((t) => (t.key === "pending" && tab === "pending" && !loading ? { ...t, label: `Pending · ${disputes.length}` } : t))}
        value={tab}
        onChange={(t) => { setTab(t); setFlash(""); setBulkReport(null); setPicked(new Set()); }}
        className="flex gap-1 mb-4"
      />

      {flash && (
        <p role="status" className="rise-in flex items-center gap-2 mb-4 rounded-sm border-l-2 border-jade-500 bg-jade-500/10 px-4 py-2.5 text-sm text-jade-700">
          <CheckCircle2 size={15} className="flex-shrink-0" /> {flash}
        </p>
      )}

      <div className="flex flex-wrap items-end gap-4 mb-4">
        <input type="search" aria-label="Search employee" placeholder="Search name or employee code" value={search}
          onChange={(e) => setSearch(e.target.value)} className={`${inputCls} w-64`} />
        <select aria-label="Filter by location" value={location} onChange={(e) => setLocation(e.target.value)} className={inputCls}>
          <option value="all">All locations</option>
          {withSelected(locations, location).map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
        <select aria-label="Filter by pay cycle" value={cycle} onChange={(e) => setCycle(e.target.value)} className={inputCls}>
          {CYCLE_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <button type="button" onClick={() => setMoreFilters((v) => !v)} aria-expanded={moreFilters || !!advancedActive}
          className="flex items-center gap-1 text-sm text-ink/70 hover:text-ink pb-2">
          <ChevronDown size={14} className={`transition-transform ${moreFilters || advancedActive ? "rotate-180" : ""}`} />
          More filters{advancedActive ? " (on)" : ""}
        </button>
        {(moreFilters || advancedActive) && (
          <>
        <select aria-label="Filter by department" value={department} onChange={(e) => setDepartment(e.target.value)} className={inputCls}>
          <option value="all">All departments</option>
          {withSelected(departments, department).map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
        <select aria-label="Filter by issue" value={issueType} onChange={(e) => setIssueType(e.target.value)} className={inputCls}>
          <option value="all">All issues</option>
          {withSelected(issueTypes, issueType).map((x) => <option key={x} value={x}>{x.replace(/_/g, " ")}</option>)}
        </select>
        <label className="text-xs text-ink/70">From <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className={`${inputCls} ml-1`} /></label>
        <label className="text-xs text-ink/70">To <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className={`${inputCls} ml-1`} /></label>
          </>
        )}
        {hasFilters && <button onClick={clearFilters} className="text-sm text-jade-700 hover:underline pb-2">Clear filters</button>}
        {hasFilters && !loading && <span className="text-xs text-ink/60 pb-2.5">Showing {filtered.length} of {disputes.length}</span>}
      </div>

      {bulkReport && (
        <div role="status" className="mb-4 rounded-sm border-l-2 border-jade-500 bg-jade-500/10 px-4 py-2.5 text-sm text-ink">
          <p>Approved {bulkReport.approved}.{bulkReport.skipped.length ? ` Skipped ${bulkReport.skipped.length}.` : ""}</p>
          {bulkReport.skipped.map((s) => <p key={s.id} className="text-xs text-rust-500 mt-0.5">{s.label}: {s.why}</p>)}
          {bulkReport.stopped && <p className="text-xs text-rust-500 mt-0.5">{bulkReport.stopped}</p>}
          <button type="button" onClick={() => setBulkReport(null)} className="text-xs text-jade-700 hover:underline mt-1">Dismiss</button>
        </div>
      )}

      {eligible.length > 0 && (
        <div className="flex flex-wrap items-center gap-3 mb-3 rounded-sm border border-jade-500/30 bg-jade-500/[0.06] px-4 py-2.5 text-sm">
          <span className="text-ink">{eligible.length} backed by records</span>
          <button type="button" disabled={bulkBusy} onClick={() => setPicked(new Set(eligible.map((d) => d.id)))} className="text-xs font-semibold text-jade-700 hover:underline">Select all</button>
          {selected.length > 0 && <button type="button" disabled={bulkBusy} onClick={() => setPicked(new Set())} className="text-xs text-ink/70 hover:underline">Clear</button>}
          <input value={bulkNote} onChange={(e) => setBulkNote(e.target.value)} aria-label="Remark for all selected (optional)" placeholder="Remark for all selected (optional)" className={`${inputCls} ml-auto w-64 max-w-full !py-1.5 text-xs`} />
          <button type="button" disabled={!selected.length || bulkBusy} onClick={bulkApprove}
            className="flex items-center gap-1 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors">
            <Check size={13} /> {bulkBusy ? "Approving…" : `Approve selected (${selected.length})`}
          </button>
        </div>
      )}

      <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              {tab === "pending" && <th className="pl-5 pr-0 py-3 w-8"><span className="sr-only">Select</span></th>}
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Employee</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Location</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Date</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Issue</th>
              {tab === "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Confirm times</th>}
              {tab === "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Action</th>}
              {tab !== "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Status</th>}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-5 py-12 text-ink/70 text-center text-sm" colSpan={7}>Loading ledger…</td></tr>
            ) : filtered.length === 0 ? (
              <tr><td colSpan={7}><EmptyState title={hidden ? "No disputes match these filters" : tab === "pending" ? "All caught up" : `No ${tab} disputes`} action={hidden ? { label: "Clear filters", onClick: clearFilters } : tab !== "pending" ? { label: "Show pending disputes", onClick: () => setTab("pending") } : { label: "Open attendance report", to: "/admin/reports/attendance" }}>{hidden ? `The search or filters are hiding ${disputes.length} ${tab} dispute${disputes.length === 1 ? "" : "s"}.` : tab === "pending" ? "Employees report missed punches from their own attendance page." : `Disputes you ${tab} will be listed here.`}</EmptyState></td></tr>
            ) : tab === "pending" ? (
              filtered.map((d) => (
                <ResolveRow
                  key={d.id}
                  dispute={d}
                  selectable={!bulkBusy && canBulkApproveDispute(d, user?.id)}
                  picked={picked.has(d.id)}
                  onToggle={toggle}
                  onResolved={(msg) => {
                    if (typeof msg === "string") {
                      const left = Math.max(0, disputes.length - 1);
                      setFlash(`${msg} ${left ? `${left} still waiting.` : "That was the last one, the queue is clear."}`);
                    }
                    load(true);
                  }}
                />
              ))
            ) : (
              filtered.map((d) => (
                <tr key={d.id} className="border-b border-ink/[0.06] last:border-0">
                  <td className="px-5 py-3.5">
                    <span className="text-ink font-medium">{d.hr_employees?.first_name} {d.hr_employees?.last_name}</span>
                    <div className="text-xs text-ink/70 font-nums">{d.hr_employees?.employee_code}</div>
                  </td>
                  <td className="px-5 py-3.5 text-ink/70">{d.hr_employees?.location || "—"}</td>
                  <td className="px-5 py-3.5 font-nums text-ink/70">{formatDate(d.date)}</td>
                  <td className="px-5 py-3.5 text-ink/70 max-w-xs">
                    {d.reason}
                    {d.claims_store_visit && (
                      <div className={`text-[11px] mt-1.5 font-semibold ${d.store_visit_verified ? "text-jade-700" : (d.movement || []).length ? "text-ochre-700" : "text-rust-500"}`}>
                        Claims a store visit: {d.store_visit_verified ? "backed by a verified geotag check-in" : (d.movement || []).length ? "a check-in exists but was not verified at the store" : "no geotag check-in that day"}
                      </div>
                    )}
                    {(d.movement || []).length > 0 && (
                      <div className="text-[11px] text-ink/70 mt-1.5 border-l-2 border-jade-500 pl-2">
                        <span className="font-semibold">Geotag check-ins that day:</span>{" "}
                        {d.movement.map((m) => `${m.visit_type === "check_out" ? "out" : "in"} ${m.place || m.place_type} ${new Date(m.captured_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false })}`).join(" · ")}
                      </div>
                    )}
                    {d.photo_url && (
                      <a href={d.photo_url} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-xs text-jade-700 hover:underline mt-1">
                        <Paperclip size={11} /> {d.photo_filename || "Photo"}
                      </a>
                    )}
                    {d.admin_note && <p className="text-xs text-ink/70 mt-1.5"><strong>Decision note:</strong> {d.admin_note}</p>}
                    <DelayAndResponse dispute={d} />
                    <RespondBox dispute={d} onDone={() => { load(true); notifyQueueChanged(); }} />
                  </td>
                  <td className="px-5 py-3.5"><StampBadge status={d.status}>{d.status}</StampBadge>{d.resolved_by_role && <div className="text-[11px] text-ink/60 mt-1">by {d.resolved_by_role === "manager" ? "reporting manager" : d.resolved_by_role === "ai" ? "AI policy review (auto)" : d.resolved_by_role === "policy" ? "attendance policy (auto)" : "HR"}</div>}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
