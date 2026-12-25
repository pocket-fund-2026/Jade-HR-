import { AlertTriangle, ArrowDownUp, CalendarDays, Check, CheckCircle2, ShieldAlert, Users, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useOutletContext, useSearchParams } from "react-router-dom";

import { useConfirm } from "../../components/ConfirmDialog.jsx";

import { LeaveProofLink } from "../../components/LeaveProofField.jsx";
import LeaveRequestModal from "../../components/LeaveRequestModal.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import api from "../../lib/api.js";
import { formatDate } from "../../lib/format.js";
import { LEAVE_LABELS } from "../../lib/leaveTypes.js";
import { CYCLE_OPTIONS, inCycle, notifyQueueChanged, todayIst, useStickyState, useTabGuard, withSelected } from "../../lib/queueFilters.js";
import SlidingTabs from "../../components/SlidingTabs.jsx";

import EmptyState from "../../components/EmptyState.jsx";
const NO_MANAGER = "No reporting manager";
const NO_DEPT = "No department";

const dayCount = (r) => (new Date(r.end_date) - new Date(r.start_date)) / 86400000 + 1;
const fullName = (r) => `${r.hr_employees?.first_name || ""} ${r.hr_employees?.last_name || ""}`.trim();
const OVERDUE_DAYS = 3; // keep in step with routers/leave_reminders.py
const waitingDays = (r) => (r.created_at ? Math.floor((Date.parse(todayIst()) - Date.parse(r.created_at.slice(0, 10))) / 86400000) : 0);
const isOverdue = (r) => r.status === "pending" && waitingDays(r) > OVERDUE_DAYS;
const isPastDate = (r) => r.status === "pending" && r.end_date < todayIst();

function AgeFlags({ request }) {
  const waited = waitingDays(request);
  if (request.status !== "pending") return null;
  return (
    <div className="flex flex-wrap gap-1 mt-1">
      {isPastDate(request) && (
        <span className="rounded-full bg-rust-500/15 text-rust-500 px-2 py-0.5 text-[10px] font-semibold whitespace-nowrap">Dates passed</span>
      )}
      <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold whitespace-nowrap ${
        waited > 7 ? "bg-rust-500/15 text-rust-500" : waited > OVERDUE_DAYS ? "bg-ochre-500/15 text-ochre-700" : "bg-ink/[0.06] text-ink/60"}`}>
        {waited <= 0 ? "Requested today" : `Waiting ${waited} day${waited === 1 ? "" : "s"}`}
      </span>
    </div>
  );
}

const managerOf = (r) => r.hr_employees?.reporting_manager || NO_MANAGER;
const deptOf = (r) => r.hr_employees?.department || NO_DEPT;

const SORTS = {
  newest: { label: "Most recent first", cmp: (a, b) => (b.created_at || "").localeCompare(a.created_at || "") },
  oldest: { label: "Oldest first (waiting longest)", cmp: (a, b) => (a.created_at || "").localeCompare(b.created_at || "") },
  starts: { label: "Leave starts soonest", cmp: (a, b) => a.start_date.localeCompare(b.start_date) },
  longest: { label: "Most days first", cmp: (a, b) => dayCount(b) - dayCount(a) },
  employee: { label: "Employee A–Z", cmp: (a, b) => fullName(a).localeCompare(fullName(b)) },
  manager: { label: "Reporting manager A–Z", cmp: (a, b) => managerOf(a).localeCompare(managerOf(b)) || fullName(a).localeCompare(fullName(b)) },
  type: { label: "Leave type", cmp: (a, b) => (LEAVE_LABELS[a.leave_type] || "").localeCompare(LEAVE_LABELS[b.leave_type] || "") },
};

const filterCls = "rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

// Per-team (reporting manager or department) roll-up of the requests in
// view; a card click filters the table to that team.
function TeamSummary({ requests, groupBy, setGroupBy, active, onPick }) {
  const teams = useMemo(() => {
    const today = todayIst();
    const byTeam = new Map();
    requests.forEach((r) => {
      const key = groupBy === "manager" ? managerOf(r) : deptOf(r);
      const t = byTeam.get(key) || { key, email: groupBy === "manager" ? r.hr_employees?.reporting_manager_email : null, overdue: 0, past: 0, requests: 0, days: 0, people: new Set(), onLeaveToday: new Set(), types: {} };
      t.requests += 1;
      if (isOverdue(r)) t.overdue += 1;
      if (isPastDate(r)) t.past += 1;
      t.days += dayCount(r);
      t.people.add(r.employee_id);
      if (r.status === "approved" && r.start_date <= today && r.end_date >= today) t.onLeaveToday.add(r.employee_id);
      const label = LEAVE_LABELS[r.leave_type] || r.leave_type;
      t.types[label] = (t.types[label] || 0) + 1;
      byTeam.set(key, t);
    });
    const none = groupBy === "manager" ? NO_MANAGER : NO_DEPT;
    return [...byTeam.values()].sort((a, b) => (a.key === none) - (b.key === none) || b.requests - a.requests || a.key.localeCompare(b.key));
  }, [requests, groupBy]);

  if (!requests.length) return null;
  return (
    <div className="mb-4">
      <div className="flex items-center justify-between gap-4 mb-2">
        <p className="text-[11px] font-semibold text-ink/70 flex items-center gap-1.5">
          <Users size={12} /> {teams.length} team{teams.length === 1 ? "" : "s"} · {requests.length} request{requests.length === 1 ? "" : "s"}
        </p>
        <div className="flex rounded-sm border border-ink/15 overflow-hidden text-xs">
          {[["manager", "By reporting manager"], ["department", "By department"]].map(([v, l]) => (
            <button key={v} onClick={() => setGroupBy(v)} className={`px-2.5 py-1.5 ${groupBy === v ? "bg-jade-500 text-white" : "bg-paper text-ink"}`}>{l}</button>
          ))}
        </div>
      </div>
      <div className="flex gap-2 overflow-x-auto pb-1">
        {teams.map((t) => {
          const isActive = active === t.key;
          const isNone = t.key === NO_MANAGER || t.key === NO_DEPT;
          return (
            <button
              key={t.key} type="button" onClick={() => onPick(isActive ? "" : t.key)}
              className={`flex-shrink-0 w-52 text-left bg-paper rounded-sm shadow-card px-3.5 py-3 border-t-2 transition-colors ${isActive ? "border-jade-500 ring-1 ring-jade-500/40" : "border-ink/10 hover:border-ink/30"}`}
            >
              <p className={`text-sm font-medium truncate ${isNone ? "text-ink/50 italic" : "text-ink"}`}>{t.key}</p>
              {groupBy === "manager" && !isNone && (
                <p className={`text-[11px] truncate ${t.email ? "text-jade-700" : "text-ochre-700"}`}>{t.email || "No email on file"}</p>
              )}
              <p className="text-xs text-ink/70 mt-1 font-nums">
                <span className="text-ink font-semibold">{t.requests}</span> request{t.requests === 1 ? "" : "s"} · {t.days} day{t.days === 1 ? "" : "s"} · {t.people.size} {t.people.size === 1 ? "person" : "people"}
              </p>
              <p className="text-[11px] text-ink/55 mt-0.5 truncate">
                {Object.entries(t.types).map(([k, n]) => `${n} ${k}`).join(" · ")}
              </p>
              {(t.overdue > 0 || t.past > 0) && (
                <p className="text-[11px] text-rust-500 mt-0.5">
                  {[t.overdue && `${t.overdue} waiting >${OVERDUE_DAYS}d`, t.past && `${t.past} dates passed`].filter(Boolean).join(" · ")}
                </p>
              )}
              {t.onLeaveToday.size > 0 && (
                <p className="text-[11px] text-ochre-700 mt-0.5">{t.onLeaveToday.size} on leave today</p>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}

const TABS = [
  { key: "pending", label: "Pending" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
];

function ReportsTo({ name, email }) {
  return (
    <div className={`text-xs mt-0.5 min-w-[210px] max-w-[260px] ${name ? "text-ink/70" : "text-ink/40 italic"}`}>
      {name ? <>Reports to <span className="text-ink/90">{name}</span></> : "No reporting manager"}
      {name && (email
        ? <a href={`mailto:${email}`} title={email} className="block text-[11px] text-jade-700 hover:underline truncate">{email}</a>
        : <span className="block text-[11px] text-ochre-700">No manager email on file</span>)}
    </div>
  );
}

// What the approver needs before deciding: balance after this leave, who else is off, and any warning.
function Insight({ insight }) {
  if (!insight) return null;
  const bal = insight.balance_kind
    ? `${insight.balance_kind === "paid" ? "Paid leave" : "Comp-off"}: ${insight.balance_before} now, ${insight.balance_after} after`
    : null;
  return (
    <div className="mt-1.5 space-y-0.5 text-[11px]">
      {bal && <p className={insight.enough === false ? "text-rust-500 font-semibold" : "text-ink/65"}>{bal}</p>}
      {insight.clash_count > 0 && (
        <p className={insight.clash_count >= 2 ? "text-ochre-700 font-semibold" : "text-ink/65"} title={insight.clashes.join(", ")}>
          Also off: {insight.clashes.slice(0, 3).join(", ")}{insight.clash_count > 3 ? ` +${insight.clash_count - 3} more` : ""}
        </p>
      )}
      {insight.clean && <p className="text-jade-700">Clean: enough balance, no team clash</p>}
    </div>
  );
}

function WithdrawCell({ request, onDone }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const withdraw = async () => {
    const reason = window.prompt("Why are you withdrawing this approved leave? (required, at least 5 characters)");
    if (!reason || reason.trim().length < 5) return;
    setBusy(true);
    setError("");
    try {
      const { data } = await api.put(`/api/leave-requests/${request.id}/withdraw`, { action: "withdraw", admin_note: reason.trim() });
      onDone(`Withdrew ${fullName(request) ? `${fullName(request)}’s` : "the"} ${LEAVE_LABELS[request.leave_type] || "leave"} (${formatDate(request.start_date)}–${formatDate(request.end_date)}).${data?.note ? ` ${data.note}` : ""}`);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not withdraw this leave. Nothing changed, try again.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <td className="px-5 py-3.5">
      <button disabled={busy} onClick={withdraw} className="flex items-center gap-1 bg-paper border border-rust-500 text-rust-500 px-[1.2em] py-[0.5em] leading-tight rounded-sm text-xs font-semibold hover:bg-rust-50 disabled:opacity-50 transition-colors">
        <X size={13} /> Withdraw
      </button>
      {error && <p role="alert" className="text-xs text-rust-500 mt-2 max-w-[16rem]">{error}</p>}
    </td>
  );
}

function ResolveRow({ request, onResolved, picked, onToggle }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const resolve = async (action) => {
    setBusy(true);
    setError("");
    try {
      const { data } = await api.put(`/api/leave-requests/${request.id}`, { action, admin_note: note });
      notifyQueueChanged();
      onResolved(`${action === "approve" ? "Approved" : "Rejected"} ${fullName(request) ? `${fullName(request)}’s` : "the"} ${LEAVE_LABELS[request.leave_type] || "leave"} (${formatDate(request.start_date)}–${formatDate(request.end_date)}).${data?.pl_warning ? ` WARNING: ${data.pl_warning}` : ""}`);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save this decision. Nothing changed, try again.");
    } finally {
      setBusy(false);
    }
  };

  const employee = request.hr_employees;
  const days = dayCount(request);

  return (
    <tr className="border-b border-ink/[0.06] last:border-0 align-top">
      <td className="pl-5 pr-0 py-3.5 w-8">
        {request.insight?.clean && (
          <input type="checkbox" checked={!!picked} onChange={() => onToggle(request.id)} aria-label={`Select ${employee?.first_name || "request"} for bulk approval`} />
        )}
      </td>
      <td className="px-5 py-3.5">
        <span className="text-ink font-medium">{employee?.first_name} {employee?.last_name}</span>
        <div className="text-xs text-ink/70 font-nums">{employee?.employee_code}</div>
        <ReportsTo name={employee?.reporting_manager} email={employee?.reporting_manager_email} />
      </td>
      <td className="px-5 py-3.5 text-ink/70">{employee?.location || "—"}</td>
      <td className="px-5 py-3.5 text-ink/70">{LEAVE_LABELS[request.leave_type]}</td>
      <td className="px-5 py-3.5 font-nums text-ink/70">
        {formatDate(request.start_date)}–{formatDate(request.end_date)}
        <div className="text-xs text-ink/70">{days} day{days > 1 ? "s" : ""}</div>
        <AgeFlags request={request} />
        <Insight insight={request.insight} />
      </td>
      <td className="px-5 py-3.5 max-w-xs text-ink/70">
        {request.reason}
        <LeaveProofLink request={request} />
        {request.created_at && <div className="text-[11px] text-ink/50 mt-0.5 font-nums">Requested {formatDate(request.created_at)}</div>}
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
            <Check size={13} /> Approve leave
          </button>
          <button
            disabled={busy}
            onClick={() => resolve("reject")}
            className="flex items-center gap-1 bg-paper border border-rust-500 text-rust-500 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-rust-50 disabled:opacity-50 transition-colors"
          >
            <X size={13} /> Reject leave
          </button>
        </div>
        {error && <p role="alert" className="text-xs text-rust-500 mt-2 max-w-[16rem]">{error}</p>}
      </td>
    </tr>
  );
}

// HR's override for the Red Card leave-request block (policy allows "a
// documented medical emergency or approved exception by Management") — no
// employee self-service path can reach this; filing it here IS the exception.
function RedCardExceptionTrigger({ onFiled }) {
  const [employees, setEmployees] = useState([]);
  const [employeeId, setEmployeeId] = useState("");
  const [modalOpen, setModalOpen] = useState(false);

  useEffect(() => {
    api.get("/api/employees", { params: { lite: true } }).then(({ data }) => setEmployees(data));
  }, []);

  const corporateEmployees = useMemo(
    () => employees.filter((e) => e.employee_category === "corporate" && e.is_active)
      .sort((a, b) => a.first_name.localeCompare(b.first_name)),
    [employees],
  );
  const target = corporateEmployees.find((e) => e.id === employeeId);

  return (
    <div className="flex items-center gap-2">
      <select
        aria-label="Employee to file a Red Card exception for"
        value={employeeId}
        onChange={(e) => setEmployeeId(e.target.value)}
        className="rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
      >
        <option value="">File Red Card exception for…</option>
        {corporateEmployees.map((e) => (
          <option key={e.id} value={e.id}>{e.first_name} {e.last_name} ({e.employee_code})</option>
        ))}
      </select>
      <button
        type="button"
        disabled={!target}
        onClick={() => setModalOpen(true)}
        className="flex items-center gap-1.5 bg-paper border border-ochre-500 text-ochre-700 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ochre-50 disabled:opacity-40 transition-colors"
      >
        <ShieldAlert size={15} /> File exception
      </button>
      {modalOpen && target && (
        <LeaveRequestModal
          onBehalfOf={target}
          onClose={() => setModalOpen(false)}
          onSubmitted={() => { setModalOpen(false); setEmployeeId(""); onFiled(); }}
        />
      )}
    </div>
  );
}

const POLL_MS = 20000;

export default function Leave() {
  const { pendingLeave: layoutPendingLeave, pendingLoaded } = useOutletContext() || {};
  const hasLayoutData = pendingLoaded && layoutPendingLeave !== undefined;
  const [tab, setTab] = useState("pending");
  const [requests, setRequests] = useState(() => (hasLayoutData ? layoutPendingLeave : []));
  const [loading, setLoading] = useState(!hasLayoutData);
  // ?q=<employee code> (a link from elsewhere) searches for that person with every other filter open.
  const [params] = useSearchParams();
  const linked = params.get("q") || undefined;
  const [location, setLocation] = useStickyState("leave.location", "all", linked && "all");
  const [cycle, setCycle] = useStickyState("leave.cycle", "all", linked && "all");
  // Pending opens oldest-first (waiting longest = most urgent); decided tabs
  // open most-recent-first. Each keeps its own choice.
  const [pendingSort, setPendingSort] = useStickyState("leave.sort", "oldest");
  const [decidedSort, setDecidedSort] = useStickyState("leave.sortDecided", "newest");
  const sort = tab === "pending" ? pendingSort : decidedSort;
  const setSort = tab === "pending" ? setPendingSort : setDecidedSort;
  const [flash, setFlash] = useState("");
  const [groupBy, setGroupBy] = useStickyState("leave.groupBy", "manager");
  const [team, setTeam] = useState("");
  const [q, setQ] = useStickyState("leave.search", "", linked);
  const [attention, setAttention] = useState("");
  const seeded = useRef(hasLayoutData);
  const confirm = useConfirm();
  const [picked, setPicked] = useState(() => new Set());
  const [bulkBusy, setBulkBusy] = useState(false);

  useEffect(() => {
    if (!flash) return undefined;
    const t = setTimeout(() => setFlash(""), 8000);
    return () => clearTimeout(t);
  }, [flash]);

  const startFetch = useTabGuard(tab);
  const load = (silent) => {
    if (!silent) setLoading(true);
    const request = startFetch();
    api.get("/api/leave-requests", { params: { status: tab } })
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
    if (!linked) return;
    setQ(linked); setLocation("all"); setCycle("all"); setTeam(""); setAttention("");
  }, [linked]);

  const locations = useMemo(
    () => [...new Set(requests.map((r) => r.hr_employees?.location).filter(Boolean))].sort(),
    [requests],
  );
  // Location and pay cycle narrow everything on the page, including the team cards and the attention counts.
  const byLocation = useMemo(
    () => requests.filter((r) => (location === "all" || r.hr_employees?.location === location) && inCycle(r.start_date, r.end_date, cycle)),
    [requests, location, cycle],
  );
  const filtered = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    return byLocation
      .filter((r) => !team || (groupBy === "manager" ? managerOf(r) : deptOf(r)) === team)
      .filter((r) => !attention || (attention === "overdue" ? isOverdue(r) : isPastDate(r)))
      .filter((r) => {
        if (!words.length) return true;
        const hay = `${fullName(r)} ${r.hr_employees?.employee_code || ""} ${managerOf(r)} ${deptOf(r)} ${LEAVE_LABELS[r.leave_type] || ""} ${r.reason || ""}`.toLowerCase();
        return words.every((w) => hay.includes(w));
      })
      .slice()
      .sort(SORTS[sort].cmp);
  }, [byLocation, team, groupBy, q, sort, attention]);
  const overdueCount = byLocation.filter(isOverdue).length;
  const pastCount = byLocation.filter(isPastDate).length;
  const changeGroupBy = (v) => { setGroupBy(v); setTeam(""); };
  const hasFilters = !!(q || team || attention || location !== "all" || cycle !== "all");
  const clearFilters = () => { setTeam(""); setQ(""); setAttention(""); setLocation("all"); setCycle("all"); };
  const cleanIds = filtered.filter((r) => r.insight?.clean).map((r) => r.id);
  const pickedVisible = cleanIds.filter((id) => picked.has(id));

  const bulkApprove = async () => {
    if (!(await confirm(`Approve ${pickedVisible.length} clean leave request${pickedVisible.length === 1 ? "" : "s"}? Each is checked again on the server first; anything that is no longer clean is skipped.`, { confirmLabel: "Approve them" }))) return;
    setBulkBusy(true);
    try {
      const { data } = await api.post("/api/leave-requests/bulk-approve", { ids: pickedVisible });
      setFlash(`Approved ${data.approved.length}.${data.skipped.length ? ` Skipped ${data.skipped.length}: ${data.skipped.map((s) => s.why).slice(0, 2).join("; ")}` : ""}`);
      setPicked(new Set());
      load(true);
      notifyQueueChanged();
    } catch (err) {
      setFlash(err.response?.data?.detail || "Bulk approval failed. Nothing was changed.");
    } finally { setBulkBusy(false); }
  };

  return (
    <div>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-6">
        <div>
          <h2 className="font-display text-2xl text-ink">Leave requests</h2>
          <p className="text-xs text-ink/70 font-nums mt-0.5">Paid leave, comp-off, maternity, paternity & compassionate leave</p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          <select
            aria-label="Filter by location"
            value={location}
            onChange={(e) => { setLocation(e.target.value); setTeam(""); }}
            className={filterCls}
          >
            <option value="all">All locations</option>
            {withSelected(locations, location).map((loc) => (
              <option key={loc} value={loc}>{loc}</option>
            ))}
          </select>
          <select aria-label="Filter by pay cycle" value={cycle} onChange={(e) => { setCycle(e.target.value); setTeam(""); }} className={filterCls}>
            {CYCLE_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <Link to="/admin/leave-calendar" className="inline-flex items-center gap-1.5 text-sm font-semibold text-jade-700 hover:underline"><CalendarDays size={15} /> Leave calendar</Link>
          <RedCardExceptionTrigger onFiled={() => load(true)} />
        </div>
      </div>

      <SlidingTabs
        tabs={TABS.map((t) => (t.key === "pending" && tab === "pending" && !loading ? { ...t, label: `Pending · ${requests.length}` } : t))}
        value={tab}
        onChange={(t) => { setTab(t); setTeam(""); setAttention(""); setFlash(""); }}
        className="flex gap-1 mb-4"
      />

      {flash && (
        <p role="status" className="rise-in flex items-center gap-2 mb-4 rounded-sm border-l-2 border-jade-500 bg-jade-500/10 px-4 py-2.5 text-sm text-jade-700">
          <CheckCircle2 size={15} className="flex-shrink-0" /> {flash}
        </p>
      )}

      {tab === "pending" && (overdueCount > 0 || pastCount > 0) && (
        <div className="flex flex-wrap items-center gap-2 mb-4 rounded-sm border border-rust-500/30 bg-rust-500/[0.05] px-4 py-3 text-sm">
          <span className="text-ink mr-1">Needs attention:</span>
          {[["overdue", `${overdueCount} waiting more than ${OVERDUE_DAYS} days`, overdueCount], ["past", `${pastCount} with dates already passed`, pastCount]]
            .filter(([, , n]) => n > 0)
            .map(([key, label]) => (
              <button key={key} onClick={() => setAttention(attention === key ? "" : key)}
                className={`rounded-sm px-[1.5em] py-[0.625em] leading-tight text-xs font-semibold border transition-colors ${attention === key ? "bg-rust-500 text-white border-rust-500" : "bg-paper text-rust-500 border-rust-500/40 hover:bg-rust-500/10"}`}>
                {label}
              </button>
            ))}
          <span className="text-xs text-ink/60">Managers get a reminder email each morning; <abbr className="acr">HR</abbr> gets the summary.</span>
        </div>
      )}

      <TeamSummary requests={byLocation} groupBy={groupBy} setGroupBy={changeGroupBy} active={team} onPick={setTeam} />

      <div className="flex flex-wrap items-center gap-2 mb-3">
        <input
          value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search leave requests"
          placeholder="Search employee, manager, type, reason…" className={`${filterCls} w-72 max-w-full`}
        />
        <label className="flex items-center gap-1.5 text-sm text-ink/70">
          <ArrowDownUp size={14} />
          <select aria-label="Sort leave requests" value={sort} onChange={(e) => setSort(e.target.value)} className={filterCls}>
            {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
        </label>
        {team && (
          <span className="inline-flex items-center gap-1.5 rounded-sm bg-ledger-800 text-manila px-3 py-2 text-sm">
            {groupBy === "manager" ? "Team" : "Department"}: {team}
            <button onClick={() => setTeam("")} aria-label="Clear team filter"><X size={14} /></button>
          </span>
        )}
        {hasFilters && <button type="button" onClick={clearFilters} className="text-sm text-jade-700 hover:underline">Clear filters</button>}
        {hasFilters && !loading && <span className="text-xs text-ink/60">Showing {filtered.length} of {requests.length}</span>}
      </div>

      {tab === "pending" && cleanIds.length > 0 && (
        <div className="flex flex-wrap items-center gap-3 mb-3 rounded-sm border border-jade-500/30 bg-jade-500/[0.06] px-4 py-2.5 text-sm">
          <span className="text-ink">{cleanIds.length} clean request{cleanIds.length === 1 ? "" : "s"} (enough balance, no team clash)</span>
          <button type="button" onClick={() => setPicked(new Set(cleanIds))} className="text-xs font-semibold text-jade-700 hover:underline">Select all clean</button>
          {pickedVisible.length > 0 && <button type="button" onClick={() => setPicked(new Set())} className="text-xs text-ink/70 hover:underline">Clear</button>}
          <button type="button" disabled={!pickedVisible.length || bulkBusy} onClick={bulkApprove}
            className="ml-auto flex items-center gap-1 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors">
            <Check size={13} /> {bulkBusy ? "Approving…" : `Approve selected (${pickedVisible.length})`}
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
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Type</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Dates</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Reason</th>
              {tab === "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Note</th>}
              {tab === "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Action</th>}
              {tab !== "pending" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Status</th>}
              {tab === "approved" && <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Action</th>}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-5 py-12 text-ink/70 text-center text-sm" colSpan={8}>Loading ledger…</td></tr>
            ) : filtered.length === 0 ? (
              <tr><td colSpan={8}>{hasFilters && requests.length > 0 ? (
                <EmptyState title="No leave requests match" action={{ label: "Clear filters", onClick: clearFilters }}>The search or filters are hiding {requests.length} {tab} request{requests.length === 1 ? "" : "s"}.</EmptyState>
              ) : tab === "pending" ? (
                <EmptyState title="All caught up" action={{ label: "View approved", onClick: () => setTab("approved") }}>No leave request is waiting for a decision.</EmptyState>
              ) : (
                <EmptyState title={`No ${tab} leave requests`} action={{ label: "View pending", onClick: () => setTab("pending") }}>Requests show here once an employee applies.</EmptyState>
              )}</td></tr>
            ) : tab === "pending" ? (
              filtered.map((r) => (
                <ResolveRow
                  key={r.id}
                  request={r}
                  picked={picked.has(r.id)}
                  onToggle={(id) => setPicked((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; })}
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
                    <ReportsTo name={r.hr_employees?.reporting_manager} email={r.hr_employees?.reporting_manager_email} />
                  </td>
                  <td className="px-5 py-3.5 text-ink/70">{r.hr_employees?.location || "—"}</td>
                  <td className="px-5 py-3.5 text-ink/70">{LEAVE_LABELS[r.leave_type]}</td>
                  <td className="px-5 py-3.5 font-nums text-ink/70">{formatDate(r.start_date)}–{formatDate(r.end_date)}</td>
                  <td className="px-5 py-3.5 text-ink/70 max-w-xs">{r.reason}<LeaveProofLink request={r} /></td>
                  <td className="px-5 py-3.5"><StampBadge status={r.status}>{r.status}</StampBadge></td>
                  {tab === "approved" && r.leave_type !== "comp_off" && (
                    <WithdrawCell request={r} onDone={(msg) => { setFlash(msg); load(true); }} />
                  )}
                  {tab === "approved" && r.leave_type === "comp_off" && <td className="px-5 py-3.5 text-xs text-ink/50">—</td>}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
