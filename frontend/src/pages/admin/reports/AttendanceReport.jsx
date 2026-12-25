import { ArrowLeft, Pencil, Upload } from "lucide-react";
import { Fragment, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import AttendanceImportModal from "../../../components/AttendanceImportModal.jsx";
import DateRangePicker from "../../../components/DateRangePicker.jsx";
import MonthPicker, { usePayMonth } from "../../../components/MonthPicker.jsx";
import ExportButton from "../../../components/ExportButton.jsx";
import api from "../../../lib/api.js";
import { useAuth } from "../../../lib/auth.jsx";
import { LEAVE_LABELS } from "../../../lib/leaveTypes.js";
import { dayCode, dayNumber, dayRemark, parseRemarkNumber, exportAttendanceExcel, isWop, missedPunch, exportAttendanceTimingsExcel, statusColorKey, analyzeDaily, disputeLabel } from "../../../lib/attendanceExport.js";
import { formatHoursMins, formatTime, lateAllowanceInfo } from "../../../lib/format.js";

import EmptyState from "../../../components/EmptyState.jsx";
import TimeAmPm from "../../../components/TimeAmPm.jsx";

const MONTH_NAMES = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

const STATUS_CLASS = {
  present: "bg-jade-50 text-jade-700", absent: "bg-rust-50 text-rust-600", weekoff: "bg-ink/5 text-ink/70",
  // Present, but worked their declared weekly off — same jade background as
  // an ordinary Present, bolded so WOP doesn't blend into a plain P.
  weekoff_present: "bg-[#FFB74D] text-[#4A2800] font-bold",
  holiday: "bg-ochre-50 text-ochre-700", leave: "bg-manila text-ink/70", half_day: "bg-ochre-50 text-ochre-700",
  wfh: "bg-ink/5 text-jade-700",
  future: "text-ink/20",
};

function cellTitle(d) {
  if (d.status === "present") {
    const la = lateAllowanceInfo(d);
    const late = d.late ? " (late)" : la ? ` (${la.text})` : "";
    const wop = d.worked_on_weekly_off
      ? ` — worked their weekly off${d.comp_off_eligible ? " (Comp-Off eligible)" : ""}`
      : "";
    return `${formatTime(d.first_in)} – ${formatTime(d.last_out)}${late}, ${formatHoursMins(d.hours_worked)} worked, ${formatHoursMins(d.ot_hours)} OT${wop}`;
  }
  if (d.status === "holiday") return d.holiday_description || "Holiday";
  if (d.status === "leave" && d.approved_no_balance) return "Approved leave, no Paid Leave balance (unpaid)";
  if (d.status === "leave") return `${LEAVE_LABELS[d.leave_type] || "Leave"}${d.leave_type === "comp_off" ? " (from a day already worked)" : ""}`;
  if (d.weekoff_forfeited) return `Sunday — weekly off not earned (only ${d.weekoff_days_attended ?? 0} day(s) in office the 6 days before; 3 needed)`;
  return d.status;
}

function EditCellModal({ employee, day, onClose, onSaved, onReload, canCorrect }) {
  const { can } = useAuth();
  const canGrantCompOff = canCorrect || can("employees.manage", "policy.manage", "comp_off.manage");
  const [grantHours, setGrantHours] = useState(day.hours_worked > 0 ? String(Math.round(day.hours_worked * 100) / 100) : "");
  const [grantBusy, setGrantBusy] = useState(false);
  const [grantMsg, setGrantMsg] = useState("");
  const [grantErr, setGrantErr] = useState("");
  const grantUnits = Number(grantHours) > 4 ? 1 : 0.5;
  const grantCompOff = async () => {
    setGrantErr("");
    setGrantMsg("");
    setGrantBusy(true);
    try {
      await api.post("/api/comp-off/grant", {
        employee_id: employee.employee_id, earned_date: day.date, units: grantUnits, hours_worked: Number(grantHours),
      });
      setGrantMsg(`${grantUnits === 0.5 ? "½" : "1"} day Comp-Off granted for ${day.date}.`);
      onReload?.();
    } catch (err) {
      setGrantErr(err.response?.data?.detail || "Could not grant Comp-Off. Please try again.");
    } finally {
      setGrantBusy(false);
    }
  };
  const [remark, setRemark] = useState(day.remark_manual || "");
  const [remarkBusy, setRemarkBusy] = useState(false);
  const [statusOverride, setStatusOverride] = useState(day.status === "absent" || day.status === "half_day" ? day.status : "present");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // formatTime renders e.g. "9:05 AM" — <input type=time> needs 24h HH:MM,
  // so re-derive from the raw ISO instead of parsing the display string.
  const to24h = (iso) => {
    if (!iso) return "";
    const d = new Date(iso);
    return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  };
  const [inVal, setInVal] = useState(to24h(day.first_in));
  const [outVal, setOutVal] = useState(to24h(day.last_out));
  // A finish after midnight lands on the next calendar day; a plain time box can't say that.
  const [outNextDay, setOutNextDay] = useState(!!day.last_out_next_day || (!!day.last_out && !!day.first_in && day.last_out.slice(0, 10) > day.first_in.slice(0, 10)));

  const save = async () => {
    setError("");
    setBusy(true);
    try {
      if (statusOverride === "comp_off" || statusOverride === "pl") {
        const isPl = statusOverride === "pl";
        // Clear any manual correction first (it would outrank the leave), then
        // file the Comp-Off for this person and approve it in one step, so it
        // draws down their comp-off balance and shows as CO on the sheet.
        await api.delete(`/api/attendance-overrides/${employee.employee_id}/${day.date}`);
        const { data: created } = await api.post("/api/me/leave-requests", {
          employee_id: employee.employee_id, leave_type: isPl ? "paid" : "comp_off",
          start_date: day.date, end_date: day.date,
          reason: note || (isPl ? "Adjusted with PL from the Attendance Sheet" : "Comp-Off applied from the Attendance Sheet"),
        });
        try {
          await api.put(`/api/leave-requests/${created.id}`, { action: "approve", admin_note: note });
        } catch (err) {
          setError(`${isPl ? "PL" : "Comp-Off"} filed but not approved yet — approve it on the Leave page. ${err.response?.data?.detail || ""}`);
          setBusy(false);
          onSaved();
          return;
        }
        onSaved();
        return;
      }
      await api.put(`/api/attendance-overrides/${employee.employee_id}`, {
        date: day.date,
        status_override: statusOverride,
        first_in: statusOverride === "present" && inVal ? `${inVal}:00` : null,
        last_out: statusOverride === "present" && outVal ? `${outVal}:00` : null,
        last_out_next_day: statusOverride === "present" && !!outVal && outNextDay,
        note,
      });
      onSaved();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save — try again");
    } finally {
      setBusy(false);
    }
  };

  const saveRemark = async () => {
    setError("");
    const n = parseRemarkNumber(remark);
    if (remark.trim() && (n === null || n > 1)) {
      setError("Remark must be the day earned as a number from 0 to 1 — e.g. 1, 0.75, 0.5, 0.25 or 0");
      return;
    }
    setRemarkBusy(true);
    try {
      await api.put(`/api/reports/attendance-remark/${employee.employee_id}`, { date: day.date, remark });
      onSaved();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save the remark — try again");
    } finally {
      setRemarkBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-ledger-900/60 flex items-center justify-center px-4 z-50">
      <div className="bg-paper rounded-sm shadow-stamp w-full max-w-sm p-6 border-t-4 border-jade-500">
        <p className="text-xs font-semibold text-jade-600 mb-1">{canCorrect ? "Edit attendance" : "Remark"}</p>
        <p className="font-display text-lg text-ink mb-4">{employee.name} — {day.date}</p>

        <div className="space-y-4">
          {canCorrect && (<>
          <div>
            <label htmlFor="fld-128" className="block text-xs font-semibold text-ink/70 mb-1.5">Status</label>
            <select id="fld-128"
              className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
              value={statusOverride}
              onChange={(e) => setStatusOverride(e.target.value)}
            >
              <option value="present">Present</option>
              <option value="half_day">Half day</option>
              <option value="absent">Absent</option>
              {(canCorrect || can("leave.manage")) && <option value="comp_off">Comp-Off (uses their comp-off balance)</option>}
              {(canCorrect || can("leave.manage")) && <option value="pl">Adjust with PL (uses their paid-leave balance)</option>}
            </select>
          </div>
          {statusOverride === "present" && (
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label htmlFor="fld-143" className="block text-xs font-semibold text-ink/70 mb-1.5">In time</label>
                <TimeAmPm id="fld-143" label="In time" compact value={inVal} onChange={setInVal} />
              </div>
              <div>
                <label htmlFor="fld-148" className="block text-xs font-semibold text-ink/70 mb-1.5">Out time</label>
                <TimeAmPm id="fld-148" label="Out time" compact value={outVal} onChange={setOutVal} />
              </div>
              <label htmlFor="fld-out-next" className="col-span-2 flex items-center gap-2 text-xs text-ink/80">
                <input id="fld-out-next" type="checkbox" checked={outNextDay} onChange={(e) => setOutNextDay(e.target.checked)} />
                Out time is after midnight (the next day)
              </label>
            </div>
          )}
          <div>
            <label htmlFor="fld-155" className="block text-xs font-semibold text-ink/70 mb-1.5">Note</label>
            <input id="fld-155" value={note} onChange={(e) => setNote(e.target.value)}
              className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500" />
          </div>
          </>)}
          {canGrantCompOff && day.status !== "future" && (
            <div className="border-t border-ink/10 pt-3">
              <p className="block text-xs font-semibold text-ink/70 mb-1.5">Grant Comp-Off for this day</p>
              <p className="text-xs text-ink/70 mb-2">Credits {employee.name} for working {day.date}. Allowed only on a declared holiday or their weekly off. Up to 4 hours earns ½ day, above 4 hours earns 1 day.</p>
              <div className="flex items-end gap-3">
                <div className="flex-1">
                  <label htmlFor="grant-hours" className="block text-xs font-semibold text-ink/70 mb-1.5">Hours worked</label>
                  <input id="grant-hours" type="number" min="0.01" max="24" step="0.01" value={grantHours}
                    onChange={(e) => { setGrantHours(e.target.value); setGrantMsg(""); }}
                    className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm font-nums focus:outline-none focus:ring-2 focus:ring-jade-500" />
                </div>
                <button type="button" onClick={grantCompOff} disabled={grantBusy || !(Number(grantHours) > 0)}
                  className="bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors whitespace-nowrap">
                  {grantBusy ? "Granting…" : `Grant ${Number(grantHours) > 0 ? (grantUnits === 0.5 ? "½ day" : "1 day") : "comp-off"}`}
                </button>
              </div>
              {grantMsg && <p role="status" className="text-xs text-jade-700 mt-2">{grantMsg}</p>}
              {grantErr && <p role="alert" className="text-xs text-rust-500 mt-2">{grantErr}</p>}
            </div>
          )}
          {day.employee_note && (
            <p className="text-xs text-ink/80 border-l-2 border-ledger-800 pl-2 mb-3"><strong>Employee's note:</strong> {day.employee_note}</p>
          )}
          <div className={canCorrect ? "border-t border-ink/10 pt-3" : ""}>
            <label htmlFor="fld-163" className="block text-xs font-semibold text-ink/70 mb-1.5">
              Remark — day earned <span className="normal-case font-normal">(a number, 0 to 1; exported as a number so it can be totalled; sheet value: {dayRemark(day) || "blank"})</span>
            </label>
            <input id="fld-163" value={remark} onChange={(e) => setRemark(e.target.value)} maxLength={10} inputMode="decimal" placeholder="e.g. 1, 0.75, 0.5 — leave empty to clear"
              className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500" />
            <button type="button" onClick={saveRemark} disabled={remarkBusy || busy}
              className="mt-2 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors">
              {remarkBusy ? "Saving…" : "Save remark"}
            </button>
          </div>
        </div>

        {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mt-3">{error}</p>}

        <div className="flex justify-end gap-4 pt-4">
          <button type="button" onClick={onClose} className="text-sm text-ink/70 hover:text-ink px-2">Cancel</button>
          {canCorrect && <button
            onClick={save}
            disabled={busy}
            className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50 transition-colors"
          >
            {busy ? "Saving…" : "Save changes"}
          </button>}
        </div>
      </div>
    </div>
  );
}

// Per-employee analysis beside the grid (HR, 28 Nov 2026). Same numbers as the
// Excel "Analysis" tab: analyzeDaily reads the very rows the grid prints.
const hm = (h) => { const t = Math.round((h || 0) * 60); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`; };
const SUMMARY_COLS = [
  ["P", (a) => a.present + (a.wop ? ` +${a.wop}` : ""), "Present (+ worked on weekly off)"],
  ["A", (a) => a.absent + (a.sundayAbsent ? ` +${a.sundayAbsent}S` : ""), "Absent (+ unearned Sundays)", "text-rust-600"],
  ["PL", (a) => a.pl, "Paid Leave taken"],
  ["CO", (a) => a.compOff, "Comp-Off taken"],
  ["Lv", (a) => a.otherLeave + a.lwp + a.halfDay, "Other leave, LWP and half days"],
  ["WO", (a) => a.weekoff, "Weekly offs"],
  ["H", (a) => a.holiday, "Holidays"],
  ["Late", (a) => a.late + (a.lateExcused ? ` (${a.lateExcused}✓)` : ""), "Yellow Cards (✓ = excused by previous day's extra hours)", "text-rust-600"],
  ["LOP", (a) => a.lateLop || "", "Late-coming deduction, days"],
  ["Disp", (a) => (a.disputes ? `${a.disputesApproved}/${a.disputesRejected}/${a.disputesPending}` : ""), "Disputes approved / rejected / pending"],
  ["OT", (a) => (a.otHours ? hm(a.otHours) : ""), "Overtime hours"],
  ["CO+", (a) => a.compOffEarned || "", "Comp-Off earned (worked weekly off / holiday)"],
  ["Total", (a) => a.paid, "Paid days", "font-semibold text-ink"],
];

export default function AttendanceReport() {
  const { can, user: authUser } = useAuth();
  // Only Rushikesh, Nimit, Laki, Jagdish, the jadehr account and Nehal may edit attendance (server enforces the same list).
  const canEdit = ["14570", "14456", "jadehr", "nehal", "14591", "14271"].includes(String(authUser?.employee_code));
  const [year, month, setPeriod] = usePayMonth();
  const [mode, setMode] = useState("month"); // "month" | "range"
  const [rangeFrom, setRangeFrom] = useState("");
  const [rangeTo, setRangeTo] = useState("");
  const [appliedRange, setAppliedRange] = useState(null); // { from, to } once Apply is clicked
  const [rows, setRows] = useState([]);
  const [store, setStore] = useState("");
  const [loading, setLoading] = useState(true);
  const [rangeError, setRangeError] = useState("");
  const [editing, setEditing] = useState(null); // { employee, day }
  const [showImport, setShowImport] = useState(false);
  const loadMonth = () => {
    setLoading(true);
    api.get("/api/reports/attendance", { params: { year, month } })
      .then(({ data }) => setRows(data))
      .finally(() => setLoading(false));
  };

  const loadRange = (from, to) => {
    setLoading(true);
    setRangeError("");
    api.get("/api/reports/attendance-range", { params: { from, to } })
      .then(({ data }) => setRows(data))
      .catch((err) => setRangeError(err?.response?.data?.detail || "Could not load that range"))
      .finally(() => setLoading(false));
  };

  const applyRange = () => {
    if (!rangeFrom || !rangeTo) return;
    setAppliedRange({ from: rangeFrom, to: rangeTo });
    loadRange(rangeFrom, rangeTo);
  };

  const load = () => {
    if (mode === "range") {
      if (appliedRange) loadRange(appliedRange.from, appliedRange.to);
      return;
    }
    loadMonth();
  };

  useEffect(() => { if (mode === "month") loadMonth(); }, [year, month, mode]);

  const days = rows[0]?.daily ?? [];
  const storeOf = (r) => (r.location || "").trim() || "Unassigned";
  const stores = useMemo(() => [...new Set(rows.map(storeOf))].sort((a, b) => a.localeCompare(b)), [rows]);
  // Grouped by store (A–Z), employees A–Z inside each store; optional single-store filter.
  const visibleRows = useMemo(
    () => rows
      .filter((r) => !store || storeOf(r) === store)
      .sort((a, b) => storeOf(a).localeCompare(storeOf(b)) || (a.name || "").localeCompare(b.name || "")),
    [rows, store],
  );
  const periodLabel = mode === "range" && appliedRange ? `${appliedRange.from}_to_${appliedRange.to}` : undefined;
  // With a store picked the files hold that store only, and say so in the name.
  const exportLabel = store
    ? `${periodLabel || `${MONTH_NAMES[month - 1]}-${year}`}-${store.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "")}`
    : periodLabel;

  return (
    <div>
      <Link to="/admin/reports" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink transition-colors">
        <ArrowLeft size={13} /> Back to reports
      </Link>
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 mt-2 mb-6">
        <div>
          <h2 className="font-display text-2xl text-ink">Attendance sheet</h2>
          <p className="text-xs text-ink/70 font-nums mt-0.5 flex items-center gap-1.5 flex-wrap">
            <span>P = Present · A = Absent · WO = Weekoff · H = Holiday · HD = Half Day · PL = Paid Leave · CO = Comp-Off · LWP = Leave Without Pay · ML/PTL/CL = Maternity/Paternity/Compassionate — hover a cell for hours &amp; <abbr className="acr">OT</abbr>. <abbr className="acr">OT</abbr> 1:30 under a cell = overtime that day. Green dot = Comp-Off eligible. Orange dot = has a remark. Top-left dot = late allowance from extra hours (dark green = used). D✓ / D✗ / D? = dispute approved / rejected / pending (an approved dispute counts as a full day). Orange cell = WOP (worked their weekly off). Yellow cell = missed check-in/out. Right-hand columns: P, A, PL, CO, other leave, WO, H, Late, late <abbr className="acr">LOP</abbr>, disputes (approved/rejected/pending), <abbr className="acr">OT</abbr>, Comp-Off earned, paid days.</span>
            <span className="inline-flex items-center gap-1 text-jade-700">
              <Pencil size={11} /> {canEdit ? "Click any cell to correct it or add a remark." : "Click any cell to add a remark."}
            </span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          {canEdit && (
            <button
              onClick={() => setShowImport(true)}
              className="flex items-center gap-2 bg-paper border border-ink/15 text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:border-jade-500 transition-colors"
            >
              <Upload size={15} /> Import attendance
            </button>
          )}
          <ExportButton onExport={() => exportAttendanceExcel(visibleRows, year, month, exportLabel)} disabled={!visibleRows.length} />
          <ExportButton onExport={() => exportAttendanceTimingsExcel(visibleRows, year, month, exportLabel)} disabled={!visibleRows.length} label="Export Timings (Datewise)" variant="secondary" />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-4 mb-4">
        <select
          value={store}
          onChange={(e) => setStore(e.target.value)}
          className="bg-paper border border-ink/15 text-ink px-3 py-2 rounded-sm text-xs font-semibold"
          aria-label="Filter by store"
        >
          <option value="">All stores</option>
          {stores.map((st) => <option key={st} value={st}>{st}</option>)}
        </select>
        <div className="flex items-center gap-1 bg-paper rounded-sm shadow-card p-1">
          <button
            onClick={() => setMode("month")}
            className={`px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold transition-colors ${mode === "month" ? "bg-ledger-800 text-manila" : "text-ink/70 hover:text-ink"}`}
          >
            Month
          </button>
          <button
            onClick={() => { setMode("range"); if (!appliedRange) setRows([]); }}
            className={`px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold transition-colors ${mode === "range" ? "bg-ledger-800 text-manila" : "text-ink/70 hover:text-ink"}`}
          >
            Custom range
          </button>
        </div>
        {mode === "month" ? (
          <MonthPicker year={year} month={month} onChange={setPeriod} />
        ) : (
          <>
            <DateRangePicker from={rangeFrom} to={rangeTo} onChange={(f, t) => { setRangeFrom(f); setRangeTo(t); }} disabled={loading} />
            <button
              onClick={applyRange}
              disabled={loading || !rangeFrom || !rangeTo}
              className="text-xs font-semibold text-ink bg-paper border border-ink/15 rounded-sm px-[1.5em] py-[0.625em] leading-tight hover:border-jade-500 transition-colors disabled:opacity-50"
            >
              {loading ? "Loading…" : "Apply date range"}
            </button>
            {rangeError && <p className="text-xs text-rust-500">{rangeError}</p>}
          </>
        )}
      </div>

      <div className="bg-paper rounded-sm shadow-card overflow-auto max-h-[calc(100vh-15rem)] min-h-[320px]">
        <table className="w-full min-w-max text-xs">
          <thead className="text-left [&_th]:sticky [&_th]:top-0 [&_th]:z-10 [&_th]:bg-paper [&_th]:shadow-[0_1px_0_rgba(0,0,0,0.12)]">
            <tr className="border-b-2 border-ink/10">
              <th className="px-3 py-2 font-semibold text-[11px] text-ink/70 !left-0 !z-20">Employee</th>
              {days.map((d) => (
                <th key={d.date} className="px-1 py-2 font-semibold text-ink/70 text-center w-14">{dayNumber(d.date)}</th>
              ))}
              {SUMMARY_COLS.map(([label, , hint]) => (
                <th key={label} title={hint} className="px-2 py-2 font-semibold text-[11px] text-ink/70 text-center whitespace-nowrap">{label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-4 py-8 text-ink/70 text-center" colSpan={days.length + 1 + SUMMARY_COLS.length}><span className="t-shimmer" data-text="Loading…">Loading…</span></td></tr>
            ) : rows.length === 0 ? (
              <tr><td colSpan={days.length + 1 + SUMMARY_COLS.length}><EmptyState title="No employees found" action={{ label: "Open employees", to: "/admin/employees" }}>Employees show here once they are added and active.</EmptyState></td></tr>
            ) : (
              visibleRows.map((r, i) => {
                const a = analyzeDaily(r.daily);
                const showStoreHeader = i === 0 || storeOf(visibleRows[i - 1]) !== storeOf(r);
                return (
                  <Fragment key={r.employee_id}>
                  {showStoreHeader && (
                    <tr className="bg-manila">
                      <td colSpan={days.length + 1 + SUMMARY_COLS.length} className="px-3 py-1.5 text-[11px] font-semibold text-ink/70 sticky left-0">
                        {storeOf(r)} <span className="font-nums normal-case text-ink/60">· {visibleRows.filter((x) => storeOf(x) === storeOf(r)).length}</span>
                      </td>
                    </tr>
                  )}
                  <tr className="border-b border-ink/[0.06] last:border-0 hover:bg-manila/50 transition-colors">
                    <td className="px-3 py-2 sticky left-0 z-[5] bg-paper">
                      <span className="text-ink font-medium">{r.name}</span>
                      <div className="text-ink/70 font-nums">{r.employee_code} · {storeOf(r)}</div>
                    </td>
                    {r.daily.map((d) => {
                      const editable = d.status !== "future";
                      return (
                        <td
                          key={d.date}
                          title={`${cellTitle(d)}${d.dispute ? ` — Dispute: ${disputeLabel(d)}` : ""}${d.last_out_read_as_pm ? " — clock-out read as PM" : ""}${d.last_out_next_day ? " — clocked out after midnight" : ""}${d.last_out_from_reason ? " — clock-out taken from the dispute reason" : ""}${dayRemark(d) ? ` — Remark: ${dayRemark(d)}` : ""}${editable ? (canEdit ? " — click to edit" : " — click to add a remark") : ""}`}
                          onClick={editable ? () => setEditing({ employee: r, day: d }) : undefined}
                          className={`p-0.5 text-center align-top ${missedPunch(d) ? "bg-[#FFE066]" : isWop(d) ? "bg-[#FFE0B2]" : ""} ${editable ? "cursor-pointer hover:ring-1 hover:ring-jade-500 hover:ring-inset" : ""}`}
                        >
                          <div className="flex flex-col items-center gap-0.5">
                            <span
                              className={`relative inline-flex items-center justify-center min-w-[1.75rem] px-1 whitespace-nowrap h-5 rounded-sm font-semibold ${STATUS_CLASS[statusColorKey(d)] || ""}`}
                            >
                              {dayCode(d)}
                              {(d.comp_off_eligible || d.midnight_comp_off) && (
                                <span title={d.midnight_comp_off ? `Worked past 12:30 AM (out ${String(d.midnight_comp_off_clock_out || "").slice(0, 5)}) — Comp-Off` : "Comp-Off eligible"} className="absolute -top-1 -right-1 w-2 h-2 rounded-full bg-jade-500 ring-1 ring-paper" />
                              )}
                              {lateAllowanceInfo(d) && (
                                <span title={lateAllowanceInfo(d).text} className={`absolute -top-1 -left-1 w-2 h-2 rounded-full ring-1 ring-paper ${lateAllowanceInfo(d).used ? "bg-jade-600" : "bg-ochre-500"}`} />
                              )}
                              {d.employee_note && (
                                <span title={`Employee's note: ${d.employee_note}`} className="absolute -bottom-1 -left-1 w-2 h-2 rounded-full bg-ledger-800 ring-1 ring-paper" />
                              )}
                              {d.remark_manual && (
                                <span className="absolute -bottom-1 -right-1 w-2 h-2 rounded-full bg-ochre-500 ring-1 ring-paper" />
                              )}
                            </span>
                            {d.first_in && (
                              <span className="text-[9px] leading-none text-ink/70 font-nums whitespace-nowrap">
                                {formatTime(d.first_in)}
                              </span>
                            )}
                            {d.first_in && (
                              <span className="text-[9px] leading-none text-ink/70 font-nums whitespace-nowrap">
                                {formatTime(d.last_out)}{d.last_out_next_day ? " +1" : ""}
                              </span>
                            )}
                            {d.last_out_next_day && Number(d.hours_worked) > 0 && (
                              <span className="text-[9px] leading-none font-semibold text-ochre-700 font-nums whitespace-nowrap" title={`Clocked out after midnight: ${hm(d.hours_worked)} worked in all`}>
                                {hm(d.hours_worked)}h
                              </span>
                            )}
                            {Number(d.ot_hours) > 0 && (
                              <span className="text-[9px] leading-none font-semibold text-jade-700 font-nums whitespace-nowrap" title={`Overtime ${hm(d.ot_hours)}`}>
                                OT {hm(d.ot_hours)}
                              </span>
                            )}
                            {d.dispute && (
                              <span
                                className={`text-[9px] leading-none font-semibold whitespace-nowrap ${d.dispute.status === "approved" ? "text-jade-700" : d.dispute.status === "rejected" ? "text-rust-600" : "text-ochre-700"}`}
                                title={`Dispute: ${disputeLabel(d)}`}
                              >
                                D{d.dispute.status === "approved" ? "✓" : d.dispute.status === "rejected" ? "✗" : "?"}
                              </span>
                            )}
                            {dayRemark(d) && (
                              <span className="block max-w-[3.25rem] truncate text-[9px] leading-none font-semibold text-ochre-700 font-nums" title={dayRemark(d)}>
                                {dayRemark(d)}
                              </span>
                            )}
                          </div>
                        </td>
                      );
                    })}
                    {SUMMARY_COLS.map(([label, render, , cls]) => (
                      <td key={label} className={`px-2 py-2 font-nums text-center whitespace-nowrap ${cls || ""}`}>{render(a)}</td>
                    ))}
                  </tr>
                  </Fragment>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {editing && (
        <EditCellModal
          employee={editing.employee}
          day={editing.day}
          canCorrect={canEdit}
          onReload={load}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); load(); }}
        />
      )}

      {showImport && (
        <AttendanceImportModal
          onClose={() => setShowImport(false)}
          onImported={() => { setShowImport(false); load(); }}
        />
      )}
    </div>
  );
}
