import { CheckCircle2, Download, Flag, Paperclip } from "lucide-react";
import { useEffect, useState } from "react";

import AppealModal from "./AppealModal.jsx";
import DisputeModal from "./DisputeModal.jsx";
import DateRangePicker from "./DateRangePicker.jsx";
import StampBadge from "./StampBadge.jsx";
import api from "../lib/api.js";
import { AddEvidence, AttachmentLinks } from "./EvidenceFiles.jsx";
import { PendingControls, Timeline } from "./RequestActions.jsx";
import { dayPaidFraction, dayDeductionReason, exportDailyAttendanceExcel } from "../lib/attendanceExport.js";
import { formatDate, formatHoursMins, formatTime, lateAllowanceInfo } from "../lib/format.js";

// Daily attendance table on My Payslip / an admin's payroll detail view.
// Defaults to the pay period's own `daily` rows (passed down from the
// payroll summary already loaded by the parent); switching to a custom
// date range fetches independently from /me/attendance (or /attendance/:id
// for an admin viewing someone else) rather than re-running the whole
// payroll calculation, since a range export/lookup has nothing to do with
// pay-period boundaries.
export default function DailyAttendanceSection({ monthDaily, employeeId, employeeCode, name, rangeLabel, selfService = false }) {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [rangeDaily, setRangeDaily] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  // Self-service (My Payslip): dispute a day, track disputes, appeal a rejection.
  const [disputes, setDisputes] = useState([]);
  const [notes, setNotes] = useState({});
  const [hrRemarks, setHrRemarks] = useState({});
  const [editNote, setEditNote] = useState(null); // { date, text }
  const [noteErr, setNoteErr] = useState("");
  const [disputeDate, setDisputeDate] = useState(null);
  const [appealing, setAppealing] = useState(null);
  const [flash, setFlash] = useState("");
  useEffect(() => {
    if (!flash) return undefined;
    const t = setTimeout(() => setFlash(""), 8000);
    return () => clearTimeout(t);
  }, [flash]);
  const loadDisputes = () => {
    if (selfService) api.get("/api/me/disputes").then(({ data }) => setDisputes(data)).catch(() => {});
  };
  useEffect(loadDisputes, [selfService]);
  const todayIso = new Date().toISOString().slice(0, 10);
  useEffect(() => {
    if (!selfService || !(monthDaily || []).length) return;
    const ds = monthDaily.map((x) => x.date).sort();
    api.get("/api/me/attendance-notes", { params: { from: ds[0], to: ds[ds.length - 1] } }).then(({ data }) => setNotes(data)).catch(() => {});
    api.get("/api/me/attendance-remarks", { params: { from: ds[0], to: ds[ds.length - 1] } }).then(({ data }) => setHrRemarks(data)).catch(() => {});
  }, [selfService, monthDaily]);
  const saveNote = async () => {
    setNoteErr("");
    try {
      await api.put("/api/me/attendance-note", { date: editNote.date, note: editNote.text });
      setNotes((n) => { const c = { ...n }; if (editNote.text.trim()) c[editNote.date] = editNote.text.trim(); else delete c[editNote.date]; return c; });
      setEditNote(null);
    } catch (err) {
      setNoteErr(err.response?.data?.detail || "Could not save the note");
    }
  };
  const pendingDates = new Set(disputes.filter((x) => x.status === "pending").map((x) => x.date));

  const inRangeMode = rangeDaily !== null;
  const rawDaily = inRangeMode ? rangeDaily : monthDaily;
  // Attach HR's typed day-earned remark so the Day earned column matches the payroll sheet.
  const daily = rawDaily && Object.keys(hrRemarks).length ? rawDaily.map((d) => (hrRemarks[d.date] && !d.remark_manual ? { ...d, remark_manual: hrRemarks[d.date] } : d)) : rawDaily;
  const activeLabel = inRangeMode ? `${from} to ${to}` : rangeLabel;
  // One-line tally of the rows on screen, so the month reads at a glance.
  const tally = (daily || []).reduce((t, d) => {
    if (d.status === "present") t.present += 1;
    else if (d.status === "absent" || d.weekoff_forfeited) t.absent += 1;
    else if (d.status === "leave") t.leave += 1;
    if (d.late) t.late += 1;
    return t;
  }, { present: 0, absent: 0, leave: 0, late: 0 });

  const applyRange = async () => {
    if (!from || !to) return;
    setLoading(true);
    setError("");
    try {
      const endpoint = employeeId ? `/api/attendance/${employeeId}` : "/api/me/attendance";
      const { data } = await api.get(endpoint, { params: { from, to } });
      setRangeDaily(data.daily);
    } catch (e) {
      setError(e?.response?.data?.detail || "Could not load that range");
    } finally {
      setLoading(false);
    }
  };

  const clearRange = () => {
    setFrom("");
    setTo("");
    setRangeDaily(null);
    setError("");
  };

  const handleExport = () => {
    exportDailyAttendanceExcel(daily || [], { employeeCode, name, rangeLabel: activeLabel });
  };

  const earnedCell = (d) => {
    const v = dayPaidFraction(d);
    if (v === null) return <span className="text-ink/40">—</span>;
    const reason = dayDeductionReason(d);
    return (
      <span className="font-nums">
        <span className={v < 1 ? "font-semibold text-rust-600" : "text-ink/70"}>{String(Number(v.toFixed(2)))}</span>
        {v < 1 && <span className="block text-[11px] font-sans text-rust-600">−{Number((1 - v).toFixed(2))} day{reason ? ` · ${reason}` : ""}</span>}
      </span>
    );
  };

  const dayActions = (d) => (
    <>
                  {d.status !== "future" && d.date <= todayIso && (
                    pendingDates.has(d.date) ? (
                      <span className="text-xs text-ochre-700 flex items-center gap-1"><Flag size={12} /> Reported</span>
                    ) : (
                      <button onClick={() => setDisputeDate(d.date)} className="text-xs text-ink/70 hover:text-ochre-700 flex items-center gap-1 transition-colors whitespace-nowrap">
                        <Flag size={12} /> {d.status === "leave" ? "Dispute leave" : d.weekoff_forfeited ? "Dispute Sunday" : d.late ? "Dispute late" : "Report issue"}
                      </button>
                    )
                  )}
                  {d.status !== "future" && d.date <= todayIso && (
                    editNote?.date === d.date ? (
                      <div className="mt-1.5 space-y-1">
                        <input aria-label="My note for this day" value={editNote.text} maxLength={300} onChange={(e) => setEditNote({ ...editNote, text: e.target.value })}
                          placeholder="Your note for this day" className="w-full max-w-[16rem] rounded-sm border border-ink/15 bg-manila/40 px-2 py-1 text-xs focus:outline-none focus:ring-2 focus:ring-jade-500" />
                        {noteErr && <p className="text-[11px] text-rust-500">{noteErr}</p>}
                        <div className="flex gap-3 text-xs">
                          <button onClick={saveNote} className="font-semibold text-jade-700 hover:underline">Save</button>
                          <button onClick={() => { setEditNote(null); setNoteErr(""); }} className="text-ink/70 hover:text-ink">Cancel</button>
                        </div>
                      </div>
                    ) : (
                      <button onClick={() => { setEditNote({ date: d.date, text: notes[d.date] || "" }); setNoteErr(""); }} className="block text-xs text-ink/60 hover:text-jade-700 mt-1 text-left">
                        {notes[d.date] ? <>Note: {notes[d.date]} <span className="underline">edit</span></> : "Add note"}
                      </button>
                    )
                  )}
                </>
  );

  return (
    <div className="bg-paper rounded-sm shadow-card overflow-hidden print-hide">
      <div className="flex flex-wrap items-center justify-between gap-4 px-5 pt-4 pb-1 no-print">
        <p className="text-xs font-semibold text-ink/70">Daily attendance</p>
        <div className="flex flex-wrap items-center gap-2 min-w-0 max-w-full">
          <DateRangePicker from={from} to={to} onChange={(f, t) => { setFrom(f); setTo(t); }} onClear={inRangeMode ? clearRange : undefined} disabled={loading} />
          <button
            onClick={applyRange}
            disabled={loading || !from || !to}
            className="text-xs font-semibold text-ink bg-paper border border-ink/15 rounded-sm px-[1.5em] py-[0.625em] leading-tight hover:border-jade-500 transition-colors disabled:opacity-50"
          >
            {loading ? "Loading…" : "Apply date range"}
          </button>
          <button
            onClick={handleExport}
            disabled={!daily?.length}
            className="flex items-center gap-1.5 text-xs font-semibold text-ink bg-paper border border-ink/15 rounded-sm px-[1.5em] py-[0.625em] leading-tight hover:border-jade-500 transition-colors disabled:opacity-50"
          >
            <Download size={13} /> Export to Excel
          </button>
        </div>
      </div>
      {daily?.length > 0 && (
        <p className="px-5 pb-1 text-[11px] text-ink/60 font-nums no-print">
          {activeLabel ? `${activeLabel}: ` : ""}
          {tally.present} present
          {tally.absent > 0 && <span className="text-rust-600"> · {tally.absent} absent</span>}
          {tally.leave > 0 && <> · {tally.leave} on leave</>}
          {tally.late > 0 && <span className="text-rust-500"> · {tally.late} late</span>}
        </p>
      )}
      {error && <p className="px-5 pb-2 text-xs text-rust-500 no-print">{error}</p>}
      {flash && (
        <p role="status" className="mx-5 mt-2 flex items-center gap-2 rounded-sm border-l-2 border-jade-500 bg-jade-500/10 px-4 py-2 text-sm text-jade-700 no-print">
          <CheckCircle2 size={15} className="flex-shrink-0" /> {flash}
        </p>
      )}
      {daily && daily.length === 0 && (
        <p className="px-5 py-6 text-sm text-ink/60">No attendance days in this {inRangeMode ? "date range" : "pay period"} yet.</p>
      )}
      <ul className="md:hidden divide-y divide-ink/[0.06] mt-2 no-print">
        {daily?.map((d) => (
          <li key={d.date} className="px-4 py-2.5">
            <div className="flex items-center justify-between gap-3">
              <span className="font-nums text-sm text-ink">{formatDate(d.date)}</span>
              <StampBadge status={d.status}>{d.weekoff_forfeited ? "absent · Sunday" : d.approved_no_balance ? "leave · no balance" : d.status}</StampBadge>
            </div>
            {(d.first_in || d.last_out) && (
              <p className="text-xs text-ink/65 font-nums mt-0.5">
                {formatTime(d.first_in)} – {formatTime(d.last_out)}{d.last_out_next_day ? " (+1 day)" : ""}
                {d.hours_worked ? ` · ${formatHoursMins(d.hours_worked)}` : ""}
                {d.ot_hours ? ` · OT ${formatHoursMins(d.ot_hours)}` : ""}
                {d.late && <span className="ml-1.5 font-sans font-semibold text-rust-500">Late</span>}
              </p>
            )}
            <p className="text-xs mt-0.5 text-ink/65">Day earned (0–1): {earnedCell(d)}</p>
            {selfService && <div className="mt-1 flex flex-wrap items-start gap-x-4">{dayActions(d)}</div>}
          </li>
        ))}
      </ul>
      <div className="hidden md:block overflow-x-auto print:block">
      <table className="w-full text-sm mt-2">
        <thead className="text-left sticky top-0 z-10 bg-paper">
          <tr className="border-b-2 border-ink/10">
            <th className="px-5 py-2.5 font-semibold text-[11px] text-ink/70">Date</th>
            <th className="px-5 py-2.5 font-semibold text-[11px] text-ink/70">In</th>
            <th className="px-5 py-2.5 font-semibold text-[11px] text-ink/70">Out</th>
            <th className="px-5 py-2.5 font-semibold text-[11px] text-ink/70">Hours</th>
            <th className="px-5 py-2.5 font-semibold text-[11px] text-ink/70"><abbr className="acr">OT</abbr> Hours</th>
            <th className="px-5 py-2.5 font-semibold text-[11px] text-ink/70">Status</th>
            <th className="px-5 py-2.5 font-semibold text-[11px] text-ink/70" title="Share of the day's pay earned, 0 to 1. Anything below 1 is a deduction.">Day earned (0–1)</th>
            {selfService && <th className="px-5 py-2.5 no-print"></th>}
          </tr>
        </thead>
        <tbody>
          {daily?.map((d) => (
            <tr key={d.date} className="border-b border-ink/[0.05] last:border-0">
              <td className="px-5 py-2 font-nums text-ink/70">{formatDate(d.date)}</td>
              <td className="px-5 py-2 font-nums text-ink/70">
                {formatTime(d.first_in)}
                {d.late && <span className="ml-1.5 text-[10px] font-sans font-semibold text-rust-500">Late</span>}
                {lateAllowanceInfo(d) && (
                <span title={lateAllowanceInfo(d).text} className={`ml-1.5 text-[10px] font-sans font-semibold ${lateAllowanceInfo(d).used ? "text-jade-600" : "text-ochre-700"}`}>
                  {lateAllowanceInfo(d).short}
                </span>
              )}
              </td>
              <td className="px-5 py-2 font-nums text-ink/70">{formatTime(d.last_out)}{d.last_out_next_day && <span className="ml-1 text-[10px] font-sans font-semibold text-ochre-700">+1 day</span>}</td>
              <td className="px-5 py-2 font-nums">{d.hours_worked ? formatHoursMins(d.hours_worked) : "—"}</td>
              <td className="px-5 py-2 font-nums text-ochre-700">{d.ot_hours ? formatHoursMins(d.ot_hours) : "—"}</td>
              <td className="px-5 py-2">
                <StampBadge status={d.status}>{d.weekoff_forfeited ? "absent · Sunday" : d.approved_no_balance ? "leave · no balance" : d.status}</StampBadge>
              </td>
              <td className="px-5 py-2">{earnedCell(d)}</td>
              {selfService && <td className="px-5 py-2 no-print">{dayActions(d)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      </div>

      {selfService && disputes.length > 0 && (
        <div className="border-t border-ink/10 mt-2 no-print">
          <p className="px-5 pt-4 pb-2 text-xs font-semibold text-ink/70">My attendance disputes</p>
          <ul className="divide-y divide-ink/[0.06]">
            {disputes.map((x) => (
              <li key={x.id} className="px-4 sm:px-5 py-3 flex flex-wrap items-start justify-between gap-x-4 gap-y-1.5">
                <div className="min-w-0 flex-1 basis-60">
                  <p className="text-sm text-ink font-nums">
                    {formatDate(x.date)}
                    {x.appeal_of && <span className="ml-2 text-[10px] font-semibold text-ochre-700">Appeal</span>}
                  </p>
                  <p className="text-sm text-ink/70 break-words">{x.reason}</p>
                  {x.photo_url && (
                    <a href={x.photo_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-jade-700 hover:underline mt-1">
                      <Paperclip size={11} /> {x.photo_filename || "Photo"}
                    </a>
                  )}
                  <AttachmentLinks attachments={x.attachments} />
                  <Timeline steps={x.timeline} />
                  {x.status === "pending" && <AddEvidence disputeId={x.id} canCctv onDone={loadDisputes} />}
                  {x.status === "pending" && <PendingControls kind="dispute" id={x.id} reason={x.reason} onChanged={loadDisputes} />}
                </div>
                <div className="min-w-0 sm:text-right sm:max-w-[45%]">
                  <StampBadge status={x.status}>{x.status}</StampBadge>
                    {x.admin_note && <div className="text-xs text-ink/70 mt-1">{x.admin_note}</div>}
                    {x.hr_response && <div className="text-xs text-ink/80 mt-1 border-l-2 border-jade-500 pl-2"><strong>HR response:</strong> {x.hr_response}</div>}
                    {x.status === "rejected" && !x.appeal_of && !disputes.some((y) => y.appeal_of === x.id) && (
                      <button onClick={() => setAppealing(x)} className="block text-xs font-semibold text-jade-700 hover:underline mt-1">Appeal</button>
                    )}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {disputeDate && (
        <DisputeModal
          date={disputeDate}
          defaultIssue={(() => { const r = (daily || []).find((z) => z.date === disputeDate); return r?.status === "leave" ? "leave" : r?.weekoff_forfeited ? "weekly_off" : r?.late ? "late_coming" : undefined; })()}
          onClose={() => setDisputeDate(null)}
          onSubmitted={() => { setFlash(`Dispute for ${formatDate(disputeDate)} sent. Track it under “My attendance disputes” below.`); setDisputeDate(null); loadDisputes(); }}
        />
      )}
      {appealing && <AppealModal dispute={appealing} onClose={() => setAppealing(null)} onSubmitted={() => { setFlash(`Appeal for ${formatDate(appealing.date)} sent for a fresh decision.`); setAppealing(null); loadDisputes(); }} />}
    </div>
  );
}
