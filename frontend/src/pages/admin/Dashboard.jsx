import LettersAwaitingSignature from "../../components/LettersAwaitingSignature.jsx";
import { Award, Briefcase, Cake, CalendarPlus, CheckCircle2, Clock, FileSpreadsheet, Inbox, LogOut, ShieldAlert, UserCheck, X } from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";

import EmptyState from "../../components/EmptyState.jsx";
import MonthPicker from "../../components/MonthPicker.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import LateTodayPanel from "../../components/LateTodayPanel.jsx";
import PresentTodayPanel from "../../components/PresentTodayPanel.jsx";
import StatCard from "../../components/StatCard.jsx";
import api from "../../lib/api.js";
import { exportAttendanceExcel, exportAttendanceTimingsExcel } from "../../lib/attendanceExport.js";
import { useAuth } from "../../lib/auth.jsx";
import { daysUntilAnnualDate, formatDate, formatHoursMins, formatINR, nextAnniversary } from "../../lib/format.js";
import OfferNotices from "../../components/OfferNotices.jsx";
import { NOTIFICATION_TYPES, TONES, itemTime, markAllSeen, readSeenAt } from "../../lib/notifications.js";

// recharts is a heavy dependency (~380KB) — split out of the main bundle
// the same way Payroll.jsx lazy-imports xlsx for its Excel export.
const OtTrendChart = lazy(() => import("../../components/OtTrendChart.jsx"));

const today = new Date();
const todayIso = today.toISOString().slice(0, 10);
// Dismissal is by calendar date, not a growing "seen" set like disputes/leave
// above — a birthday banner should reappear each new day it's still true,
// not stay silenced forever after the first dismiss.
const SHORT_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function urgencyClass(days) {
  if (days < 0) return "text-rust-500";
  if (days <= 3) return "text-rust-500";
  if (days <= 10) return "text-ochre-700";
  return "text-ink/60";
}

function daysLabel(days) {
  if (days < 0) return `${Math.abs(days)}d overdue`;
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  return `in ${days}d`;
}

function ClockColumn({ icon: Icon, title, rows, empty, emptyAction, renderMeta, linkTo }) {
  return (
    <div>
      <p className="text-[11px] font-semibold text-ink/70 mb-3 flex items-center gap-1.5">
        <Icon size={13} /> {title} {rows.length > 0 && <span className="text-ink/40 normal-case font-normal">({rows.length})</span>}
      </p>
      {rows.length === 0 ? (
        <EmptyState title={empty} action={emptyAction} />
      ) : (
        <div className="space-y-2.5">
          {rows.slice(0, 5).map((r) => (
            <Link
              key={r.employee_id}
              to={linkTo ? linkTo(r) : `/admin/employees/${r.employee_id}`}
              className="flex items-center justify-between gap-2 group"
            >
              <div className="min-w-0">
                <p className="text-sm text-ink font-medium truncate group-hover:text-jade-600 transition-colors">{r.name}</p>
                <p className="text-xs text-ink/50 font-nums truncate">{r.employee_code} · {r.location || "—"}</p>
              </div>
              <span className={`text-xs font-semibold font-nums whitespace-nowrap ${urgencyClass(r.days_remaining)}`}>
                {daysLabel(r.days_remaining)}
              </span>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

function AccessRevokePanel({ items }) {
  if (!items.length) return null;
  return (
    <div className="bg-paper rounded-sm shadow-card px-5 py-4 mb-6 border-l-2 border-rust-500">
      <p className="text-[11px] font-semibold text-rust-600 mb-1 flex items-center gap-1.5">
        <LogOut size={13} /> Revoke system access
      </p>
      <p className="text-sm text-ink/70 mb-3">
        These people are leaving or have left. Their logins to email, OMS, TDS, the PR dashboard and other systems must be removed.
        This stays here until the access items on their exit checklist are marked Completed.
      </p>
      <ul className="divide-y divide-ink/10">
        {items.map((i) => (
          <li key={i.id} className="py-2 flex items-center gap-4 text-sm">
            <span className="font-medium">{i.employee_name}</span>
            <span className="text-ink/50">{i.employee_code}</span>
            <span className={i.overdue ? "text-rust-600 font-semibold" : "text-ink/70"}>
              {i.overdue ? "Last day passed: " : "Last day: "}{formatDate(i.last_working_day)}
            </span>
            <Link to={`/admin/exit/${i.id}`} className="ml-auto text-jade-700 hover:underline">Open exit checklist</Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

// Every approval queue with something in it, oldest-waiting queue first, so
// the unfinished work stays visible until it is done (not only the items that
// arrived since the last visit). "New" badges come from the same seen-at
// marker the bell uses; "Mark all seen" clears them but keeps the counts.
function waitingDays(iso) {
  const t = Date.parse(iso);
  return Number.isFinite(t) ? Math.max(0, Math.floor((Date.now() - t) / 86400000)) : null;
}

function WaitingPanel({ pendingByType, seenAt, showFresh, onMarkSeen }) {
  const groups = NOTIFICATION_TYPES
    .map((t) => {
      const items = pendingByType[t.key] || [];
      const oldest = items.reduce((min, i) => { const v = itemTime(i); return v && (!min || v < min) ? v : min; }, "");
      return { ...t, items, oldest, fresh: showFresh ? items.filter((i) => itemTime(i) > seenAt) : [] };
    })
    .filter((g) => g.items.length > 0)
    .sort((a, b) => (a.oldest || "9").localeCompare(b.oldest || "9"));
  const total = groups.reduce((n, g) => n + g.items.length, 0);
  const totalFresh = groups.reduce((n, g) => n + g.fresh.length, 0);

  if (total === 0) {
    return (
      <p role="status" className="mb-6 flex items-center gap-2 rounded-sm border-l-2 border-jade-500 bg-paper shadow-card px-4 py-3 text-sm text-ink/80">
        <CheckCircle2 size={16} className="text-jade-600 flex-shrink-0" />
        Nothing waiting for you. Every approval queue is clear.
      </p>
    );
  }

  return (
    <section
      className={`rise-in mb-6 rounded-sm border shadow-card ${totalFresh ? "border-ochre-400/50 bg-ochre-50" : "border-ink/[0.07] bg-paper"}`}
      aria-labelledby="waiting-title"
    >
      <div className="flex items-center justify-between gap-4 px-4 pt-3 pb-2">
        <h3 id="waiting-title" className="flex items-center gap-2 text-sm font-semibold text-ink">
          {totalFresh > 0 ? (
            <span className="relative flex w-2.5 h-2.5">
              <span className="absolute inline-flex h-full w-full rounded-full bg-rust-500 opacity-60 animate-ping motion-reduce:hidden" />
              <span className="relative inline-flex w-2.5 h-2.5 rounded-full bg-rust-500" />
            </span>
          ) : <Inbox size={15} className="text-ink/60" />}
          Waiting for you
          <span className="font-normal text-ink/60 font-nums">
            · {total} item{total === 1 ? "" : "s"} in {groups.length} queue{groups.length === 1 ? "" : "s"}{totalFresh ? `, ${totalFresh} new` : ""}
          </span>
        </h3>
        {totalFresh > 0 && (
          <button onClick={onMarkSeen} className="flex items-center gap-1 text-xs font-semibold text-ink/60 hover:text-ink">
            <X size={14} /> Mark all seen
          </button>
        )}
      </div>
      <p className="px-4 -mt-1 mb-2 text-[11px] text-ink/55">Oldest first. A queue leaves this list once everything in it is decided.</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 px-4 pb-4">
        {groups.map((g, idx) => {
          const tone = TONES[g.tone];
          const Icon = g.icon;
          const days = waitingDays(g.oldest);
          return (
            <Link
              key={g.key}
              to={g.to}
              className={`group flex items-center gap-4 bg-paper rounded-sm px-3.5 py-3 border hover:border-jade-500 hover:shadow-stamp transition-all ${idx === 0 ? "border-ledger-800 border-l-4" : "border-ink/[0.07]"}`}
            >
              <span className={`w-9 h-9 rounded-full flex items-center justify-center flex-shrink-0 ${tone.chip}`}><Icon size={17} /></span>
              <span className="min-w-0">
                <span className="flex items-baseline gap-1.5">
                  <span className="font-display text-2xl text-ink font-nums leading-none">{g.items.length}</span>
                  <span className="text-sm text-ink truncate">{g.items.length === 1 ? g.singular : g.plural}</span>
                  {g.fresh.length > 0 && (
                    <span className="rounded-full bg-rust-500 text-white text-[10px] font-bold px-1.5 py-px font-nums whitespace-nowrap">{g.fresh.length} new</span>
                  )}
                </span>
                {days != null && (
                  <span className={`block text-[11px] font-nums mt-0.5 ${days > 3 ? "text-rust-600" : "text-ink/55"}`}>
                    {days === 0 ? "Oldest from today" : `Oldest waiting ${days} day${days === 1 ? "" : "s"}`}
                  </span>
                )}
                <span className={`block text-xs font-semibold mt-1 ${tone.text} group-hover:underline`}>{idx === 0 ? "Start here: " : ""}{g.cta} →</span>
              </span>
            </Link>
          );
        })}
      </div>
    </section>
  );
}

function CelebrationsPanel({ birthdays, anniversaries }) {
  if (!birthdays.length && !anniversaries.length) return null;
  const when = (days) => (days === 0 ? "today" : days === 1 ? "tomorrow" : `in ${days}d`);
  return (
    <div className="bg-paper rounded-sm shadow-card px-5 py-4 mb-6 grid grid-cols-1 md:grid-cols-2 gap-6">
      {birthdays.length > 0 && (
        <div>
          <p className="text-[11px] font-semibold text-ink/70 mb-3 flex items-center gap-1.5">
            <Cake size={13} /> Upcoming birthdays (HQ)
          </p>
          <ul className="space-y-1.5">
            {birthdays.map((b) => {
              const days = daysUntilAnnualDate(b.date_of_birth);
              return (
                <li key={b.employee_id} className="text-sm flex items-baseline justify-between gap-4">
                  <span className="text-ink font-medium truncate">{b.name}</span>
                  <span className={`font-nums text-xs whitespace-nowrap ${days === 0 ? "text-jade-700 font-semibold" : "text-ink/70"}`}>
                    {formatDate(b.date_of_birth)} · {when(days)}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {anniversaries.length > 0 && (
        <div>
          <p className="text-[11px] font-semibold text-ink/70 mb-3 flex items-center gap-1.5">
            <Award size={13} /> Upcoming work anniversaries (HQ)
          </p>
          <ul className="space-y-1.5">
            {anniversaries.map((a) => {
              const { days, years } = nextAnniversary(a.date_of_joining);
              return (
                <li key={a.employee_id} className="text-sm flex items-baseline justify-between gap-4">
                  <span className="text-ink font-medium truncate">{a.name}</span>
                  <span className={`font-nums text-xs whitespace-nowrap ${days === 0 ? "text-jade-700 font-semibold" : "text-ink/70"}`}>
                    {years} yr{years === 1 ? "" : "s"} · {when(days)}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}

function ClocksPanel({ clocks }) {
  const { aip, probation, notice } = clocks;
  if (aip.length === 0 && probation.length === 0 && notice.length === 0) return null;
  return (
    <div className="bg-paper rounded-sm shadow-card px-5 py-4 mb-6">
      <p className="text-[11px] font-semibold text-ink/70 mb-4 flex items-center gap-1.5">
        <Clock size={13} /> Upcoming clocks
      </p>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <ClockColumn
          icon={ShieldAlert}
          title="Active AIPs"
          rows={aip}
          empty="No active Attendance Improvement Plans"
          emptyAction={{ label: "Open AIPs", to: "/admin/aip" }}
          linkTo={() => "/admin/aip"}
        />
        <ClockColumn
          icon={UserCheck}
          title="Probation Ending"
          rows={probation}
          empty="No probation completions due soon"
          emptyAction={{ label: "Open probation list", to: "/admin/confirmations" }}
          linkTo={() => "/admin/confirmations"}
        />
        <ClockColumn
          icon={LogOut}
          title="On Notice"
          rows={notice}
          empty="No one currently serving notice"
          emptyAction={{ label: "Open exits", to: "/admin/exit" }}
        />
      </div>
    </div>
  );
}

function shiftPeriod(year, month, delta) {
  let m = month + delta;
  let y = year;
  while (m < 1) { m += 12; y -= 1; }
  while (m > 12) { m -= 12; y += 1; }
  return [y, m];
}

export default function Dashboard() {
  const { can } = useAuth();
  const canPayroll = can("payroll.view");
  const canBiometric = can("biometric.view");
  const canEmployees = can("employees.view");
  const canAttendance = can("attendance.view") && !canPayroll;
  // Right-rail Late arrivals panel — anyone who can see attendance, incl. Accounts.
  const showLateRail = can("attendance.view");
  // Anyone who reviews at least one approval queue sees the "Waiting for
  // you" panel, including its all-clear state.
  const canReview = can(
    "disputes.manage", "leave.manage", "payslip_approvals.manage", "onboarding.manage",
    "absence.manage", "wfh.approve", "market_visits.review", "careers.manage", "loans.manage",
  );

  const [year, setYear] = useState(today.getFullYear());
  const [month, setMonth] = useState(today.getMonth() + 1);
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(canPayroll);
  const [error, setError] = useState("");
  const [lastSync, setLastSync] = useState(null);
  const [dismissed, setDismissed] = useState(false);
  const [location, setLocation] = useState("all");
  const [employeeCount, setEmployeeCount] = useState(null);
  const [birthdays, setBirthdays] = useState([]);
  const [anniversaries, setAnniversaries] = useState([]);
  const [clocks, setClocks] = useState({ aip: [], probation: [], notice: [] });
  const [attendanceRows, setAttendanceRows] = useState([]);
  const [attendanceLoading, setAttendanceLoading] = useState(canAttendance);

  // AdminLayout only fetches each of these when the viewer holds the
  // matching permission — an empty array here means either "none pending"
  // or "not permitted to see this queue", so no extra gating is needed
  // before rendering counts from them.
  const {
    pendingDisputes = [], pendingLeave = [], pendingPayslipApprovals = [], pendingOnboarding = [],
    pendingWorkAbsence = [], pendingWfh = [], pendingMarketVisits = [], pendingCareers = [], pendingAccessRevoke = [], pendingLoans = [], pendingLoaded = false,
  } = useOutletContext() || {};

  useEffect(() => {
    if (!canPayroll) return;
    setLoading(true);
    api
      .get("/api/payroll", { params: { year, month } })
      .then(({ data }) => setRows(data))
      .catch(() => setError("Could not load payroll summary"))
      .finally(() => setLoading(false));
  }, [year, month, canPayroll]);

  useEffect(() => {
    if (!canAttendance) return;
    setAttendanceLoading(true);
    api
      .get("/api/reports/attendance", { params: { year, month } })
      .then(({ data }) => setAttendanceRows(data))
      .catch(() => {})
      .finally(() => setAttendanceLoading(false));
  }, [year, month, canAttendance]);

  useEffect(() => {
    if (!canBiometric) return;
    api
      .get("/api/biometric/sync-log")
      .then(({ data }) => setLastSync(data[0] || null))
      .catch(() => {});
  }, [canBiometric]);

  useEffect(() => {
    if (canPayroll || !canEmployees) return;
    api
      .get("/api/employees", { params: { lite: true } })
      .then(({ data }) => setEmployeeCount(data.filter((e) => e.is_active).length))
      .catch(() => {});
  }, [canPayroll, canEmployees]);

  useEffect(() => {
    if (!canEmployees) return;
    api.get("/api/employees/birthdays").then(({ data }) => setBirthdays(data)).catch(() => {});
  }, [canEmployees]);

  useEffect(() => {
    if (!canEmployees) return;
    api.get("/api/employees/anniversaries").then(({ data }) => setAnniversaries(data)).catch(() => {});
  }, [canEmployees]);

  useEffect(() => {
    if (!canEmployees) return;
    api.get("/api/clocks").then(({ data }) => setClocks(data)).catch(() => {});
  }, [canEmployees]);

  // Current month is already fetched by the payroll effect above (`rows`) —
  // only the 5 preceding months need a separate request, avoiding a duplicate
  // full-roster payroll compute for the same period.
  const [priorTrendRaw, setPriorTrendRaw] = useState([]);

  useEffect(() => {
    if (!canPayroll) return;
    const periods = Array.from({ length: 5 }, (_, i) => shiftPeriod(year, month, -(5 - i)));
    Promise.all(
      periods.map(([y, m]) =>
        api
          .get("/api/payroll", { params: { year: y, month: m } })
          .then(({ data }) => ({ label: `${SHORT_MONTHS[m - 1]} '${String(y).slice(2)}`, rows: data })),
      ),
    )
      .then(setPriorTrendRaw)
      .catch(() => setPriorTrendRaw([]));
  }, [year, month, canPayroll]);

  const trendRaw = useMemo(() => {
    if (!canPayroll) return [];
    const currentLabel = `${SHORT_MONTHS[month - 1]} '${String(year).slice(2)}`;
    return [...priorTrendRaw, { label: currentLabel, rows }];
  }, [priorTrendRaw, rows, year, month, canPayroll]);

  // Shared with the console-wide bell (components/NotificationCenter.jsx):
  // same types, same wording, same "seen" marker, so dismissing here also
  // clears the bell's "new" badge.
  const seenAt = readSeenAt();
  const pendingByType = {
    leave: pendingLeave, disputes: pendingDisputes, payslipApprovals: pendingPayslipApprovals,
    onboarding: pendingOnboarding, workAbsence: pendingWorkAbsence, wfh: pendingWfh,
    marketVisits: pendingMarketVisits, careers: pendingCareers, loans: pendingLoans,
  };  // accessRevoke is shown by its own persistent panel below, not this dismissible list
  const syncAgeMs = lastSync ? Date.now() - Date.parse(lastSync.run_at) : null;
  const syncStale = syncAgeMs != null && Number.isFinite(syncAgeMs) && syncAgeMs > 3 * 3600000;
  const anyPending = Object.values(pendingByType).some((l) => l.length > 0);

  const dismiss = () => {
    markAllSeen();
    setDismissed(true);
  };

  const activeBirthdays = birthdays.filter((b) => b.is_active && b.date_of_birth);
  const upcomingBirthdays = useMemo(
    () => [...activeBirthdays].sort((a, b) => daysUntilAnnualDate(a.date_of_birth) - daysUntilAnnualDate(b.date_of_birth)).slice(0, 5),
    [birthdays],
  );
  const activeAnniversaries = anniversaries.filter((a) => a.is_active && a.date_of_joining);
  const upcomingAnniversaries = useMemo(
    () => [...activeAnniversaries].sort((a, b) => nextAnniversary(a.date_of_joining).days - nextAnniversary(b.date_of_joining).days).slice(0, 5),
    [anniversaries],
  );

  const locations = useMemo(
    () => [...new Set(rows.map((r) => r.location).filter(Boolean))].sort(),
    [rows],
  );
  const filtered = useMemo(
    () => (location === "all" ? rows : rows.filter((r) => r.location === location)),
    [rows, location],
  );

  const trend = useMemo(
    () =>
      trendRaw.map((p) => ({
        label: p.label,
        ot_hours: Math.round((location === "all" ? p.rows : p.rows.filter((r) => r.location === location))
          .reduce((sum, r) => sum + r.total_ot_hours, 0) * 10) / 10,
      })),
    [trendRaw, location],
  );

  const totals = filtered.reduce(
    (acc, r) => ({
      otHours: acc.otHours + r.total_ot_hours,
      otAmount: acc.otAmount + r.ot_amount,
      payable: acc.payable + r.total_payable,
    }),
    { otHours: 0, otAmount: 0, payable: 0 },
  );

  return (
    <div>
      <OfferNotices />
      <LettersAwaitingSignature />
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-1">
        <h2 className="font-display text-2xl text-ink">Dashboard</h2>
        <div className="flex flex-wrap items-center gap-4">
          <Link
            to="/admin/my-leave"
            className="flex items-center gap-1.5 border border-jade-600 text-jade-700 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-50 transition-colors whitespace-nowrap"
          >
            <CalendarPlus size={13} /> Apply leave
          </Link>
          <Link
            to="/admin/my-absence"
            className="flex items-center gap-1.5 border border-jade-600 text-jade-700 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-50 transition-colors whitespace-nowrap"
          >
            <Briefcase size={13} /> Report work absence
          </Link>
          {canPayroll && (
            <>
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
              <MonthPicker year={year} month={month} onChange={(y, m) => { setYear(y); setMonth(m); }} />
            </>
          )}
        </div>
      </div>
      {canBiometric && (
        <p className={`text-xs font-nums mb-6 ${syncStale ? "text-ochre-700" : "text-ink/70"}`}>
          {lastSync
            ? `Last biometric sync ${new Date(lastSync.run_at).toLocaleString("en-IN")} — ${lastSync.inserted} new punches`
            : "No biometric sync has run yet."}
          {syncStale && " · Over 3 hours old, so today’s attendance and late arrivals may be behind."}
        </p>
      )}

      {/* Most urgent first: access to revoke, then the approval queues. */}
      <AccessRevokePanel items={pendingAccessRevoke} />
      {pendingLoaded && (canReview || anyPending) && (
        <WaitingPanel pendingByType={pendingByType} seenAt={seenAt} showFresh={!dismissed} onMarkSeen={dismiss} />
      )}

      <div className={showLateRail ? "grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_340px] gap-6 items-start" : ""}>
      {showLateRail && (
        <aside className="order-1 xl:order-2 xl:sticky xl:top-4">
          <LateTodayPanel />
        </aside>
      )}
      <div className="order-2 xl:order-1 min-w-0">
      {canEmployees && <ClocksPanel clocks={clocks} />}
      {showLateRail && <PresentTodayPanel />}
      <CelebrationsPanel birthdays={upcomingBirthdays} anniversaries={upcomingAnniversaries} />

      {error && <p className="text-sm text-rust-500 mb-4 border-l-2 border-rust-500 pl-2.5">{error}</p>}

      {canPayroll ? (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8 stagger-rise">
            <StatCard label="Active employees" value={filtered.length} />
            <StatCard label="Total OT Hours" value={formatHoursMins(totals.otHours)} />
            <StatCard label="Total OT Amount" value={formatINR(totals.otAmount)} accent="text-ochre-700" />
            <StatCard label="Total payable" value={formatINR(totals.payable)} accent="text-jade-600" />
          </div>

          {trend.length > 0 && (
            <Suspense fallback={<div className="rounded-sm mb-8 h-[284px] bg-ink/[0.03]" />}>
              <OtTrendChart data={trend} />
            </Suspense>
          )}

          <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
            <table className="w-full text-sm tabular-nums">
              <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
                <tr className="border-b-2 border-ink/10">
                  <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Employee</th>
                  <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Present</th>
                  <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Absent</th>
                  <th className="px-5 py-3 font-semibold text-[11px] text-ink/70"><abbr className="acr">OT</abbr> Hours</th>
                  <th className="px-5 py-3 font-semibold text-[11px] text-ink/70"><abbr className="acr">OT</abbr> Amount</th>
                  <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Total payable</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr><td className="px-5 py-12 text-ink/70 text-center text-sm" colSpan={6}>Loading ledger…</td></tr>
                ) : filtered.length === 0 ? (
                  <tr><td colSpan={6}><EmptyState title="No employees match" action={location !== "all" ? { label: "Show all locations", onClick: () => setLocation("all") } : { label: "Open employees", to: "/admin/employees" }}>{location !== "all" ? "No active employee is in the selected location." : "No active employees are on the ledger for this month."}</EmptyState></td></tr>
                ) : (
                  filtered.map((r) => (
                    <tr key={r.employee_id} className="border-b border-ink/[0.06] last:border-0 hover:bg-manila/50 transition-colors">
                      <td className="px-5 py-3.5">
                        <Link to={`/admin/payroll/${r.employee_id}?year=${year}&month=${month}`} className="text-ink hover:text-jade-600 font-medium transition-colors">
                          {r.name}
                        </Link>
                        <div className="text-xs text-ink/70 font-nums">{r.employee_code}</div>
                      </td>
                      <td className="px-5 py-3.5 font-nums">{r.present_days}/{r.days_in_month}</td>
                      <td className="px-5 py-3.5 font-nums">
                        {r.absent_days > 0 ? <StampBadge status="absent">{r.absent_days} absent</StampBadge> : <span className="text-ink/65">—</span>}
                      </td>
                      <td className="px-5 py-3.5 font-nums">{formatHoursMins(r.total_ot_hours)}</td>
                      <td className="px-5 py-3.5 font-nums text-ochre-700">{formatINR(r.ot_amount)}</td>
                      <td className="px-5 py-3.5 font-nums font-semibold text-ink">{formatINR(r.total_payable)}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <>
          {canEmployees && (
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8 stagger-rise">
              <StatCard label="Active employees" value={employeeCount ?? "—"} />
            </div>
          )}
          {canAttendance && (
            <div className="bg-paper rounded-sm shadow-card px-6 py-5 mb-6">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div>
                  <p className="text-sm font-semibold text-ink">Attendance</p>
                  <p className="text-xs text-ink/70 mt-0.5">
                    Export the full attendance sheet for every active employee.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-4">
                  <MonthPicker year={year} month={month} onChange={(y, m) => { setYear(y); setMonth(m); }} />
                  <button
                    onClick={() => exportAttendanceExcel(attendanceRows, year, month)}
                    disabled={!attendanceRows.length}
                    className="flex items-center gap-2 bg-paper border border-ink/15 text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:border-jade-500 disabled:opacity-40 transition-colors"
                  >
                    <FileSpreadsheet size={15} /> {attendanceLoading ? "Loading…" : "Export Excel"}
                  </button>
                  <button
                    onClick={() => exportAttendanceTimingsExcel(attendanceRows, year, month)}
                    disabled={!attendanceRows.length}
                    className="flex items-center gap-2 bg-paper border border-ink/15 text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:border-jade-500 disabled:opacity-40 transition-colors"
                  >
                    <FileSpreadsheet size={15} /> {attendanceLoading ? "Loading…" : "Export Timings (Datewise)"}
                  </button>
                  <Link to="/admin/reports/attendance" className="text-xs text-jade-700 hover:underline font-medium whitespace-nowrap">
                    View full sheet
                  </Link>
                </div>
              </div>
            </div>
          )}
          <div className="bg-paper rounded-sm shadow-card px-6 py-10 text-center">
            <p className="text-sm text-ink/70">Payroll &amp; <abbr className="acr">OT</abbr> figures are managed by Accounts.</p>
            <p className="text-xs text-ink/65 mt-1">Pending approvals are listed under “Waiting for you” at the top of this page.</p>
          </div>
        </>
      )}
      </div>
      </div>
    </div>
  );
}
