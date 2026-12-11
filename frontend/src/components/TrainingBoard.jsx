import { useState } from "react";

import api from "../lib/api.js";
import { formatDate } from "../lib/format.js";

const inputCls = "w-full rounded-sm border border-ink/15 bg-manila/40 px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

function ScheduleForm({ joiner, onSaved, onCancel }) {
  const [f, setF] = useState({ start_date: "", end_date: "", topic: "OMS training", venue: "", notes: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (k) => (e) => setF((cur) => ({ ...cur, [k]: e.target.value }));
  const save = async () => {
    setBusy(true);
    setError("");
    try {
      await api.post("/api/training/schedules", { employee_id: joiner.employee_id, ...f, end_date: f.end_date || null });
      onSaved();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save the schedule");
    } finally {
      setBusy(false);
    }
  };
  const id = `tr-${joiner.employee_id}`;
  return (
    <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 gap-3 border-t border-ink/10 pt-3">
      <div><label htmlFor={`${id}-s`} className="block text-xs font-semibold text-ink/70 mb-1">Start date</label>
        <input id={`${id}-s`} type="date" className={`${inputCls} font-nums`} value={f.start_date} onChange={set("start_date")} /></div>
      <div><label htmlFor={`${id}-e`} className="block text-xs font-semibold text-ink/70 mb-1">End date (optional)</label>
        <input id={`${id}-e`} type="date" className={`${inputCls} font-nums`} value={f.end_date} onChange={set("end_date")} /></div>
      <div><label htmlFor={`${id}-t`} className="block text-xs font-semibold text-ink/70 mb-1">What the training covers</label>
        <input id={`${id}-t`} className={inputCls} value={f.topic} onChange={set("topic")} /></div>
      <div><label htmlFor={`${id}-v`} className="block text-xs font-semibold text-ink/70 mb-1">Where / timing</label>
        <input id={`${id}-v`} className={inputCls} value={f.venue} onChange={set("venue")} placeholder="e.g. Madhu Estate, 10 AM to 1 PM" /></div>
      <div className="sm:col-span-2"><label htmlFor={`${id}-n`} className="block text-xs font-semibold text-ink/70 mb-1">Notes</label>
        <input id={`${id}-n`} className={inputCls} value={f.notes} onChange={set("notes")} /></div>
      <div className="sm:col-span-2 flex items-center gap-3">
        <button type="button" onClick={save} disabled={busy || !f.start_date || !f.topic.trim()} className="bg-jade-600 text-white px-4 py-2 rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50">{busy ? "Saving…" : "Save schedule"}</button>
        <button type="button" onClick={onCancel} className="text-xs text-ink/70 hover:text-ink">Cancel</button>
        {error && <span role="alert" className="text-xs text-rust-500">{error}</span>}
      </div>
    </div>
  );
}

export default function TrainingBoard({ joiners, editable, onChanged }) {
  const [openId, setOpenId] = useState(null);
  const remove = async (id) => {
    await api.delete(`/api/training/schedules/${id}`);
    onChanged?.();
  };
  if (!joiners.length) return <p className="text-sm text-ink/70">No new joiners in the last 30 days.</p>;
  return (
    <div className="space-y-4">
      {joiners.map((j) => (
        <div key={j.employee_id} className="bg-paper rounded-sm shadow-card p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="font-semibold text-ink">{j.name} <span className="font-nums text-xs text-ink/60">{j.employee_code}</span></p>
              <p className="text-xs text-ink/70">{[j.designation, j.department, j.location].filter(Boolean).join(" · ") || "—"} · Joined {formatDate(j.date_of_joining)} ({j.days_since_joining} days ago)</p>
            </div>
            {j.needs_schedule
              ? <span className="text-[11px] font-semibold px-2 py-1 rounded-sm bg-ochre-50 text-ochre-700 border border-ochre-400/40">No schedule yet</span>
              : <span className="text-[11px] font-semibold px-2 py-1 rounded-sm bg-jade-50 text-jade-700">Scheduled</span>}
          </div>
          {j.schedules.map((s) => (
            <div key={s.id} className="mt-3 text-sm text-ink border-l-2 border-jade-500 pl-3 flex flex-wrap items-start justify-between gap-2">
              <div>
                <p className="font-semibold">{s.topic}</p>
                <p className="text-xs text-ink/70 font-nums">{formatDate(s.start_date)}{s.end_date && s.end_date !== s.start_date ? ` to ${formatDate(s.end_date)}` : ""}{s.venue ? ` · ${s.venue}` : ""}</p>
                {s.notes && <p className="text-xs text-ink/70">{s.notes}</p>}
                {s.trainer_name && <p className="text-[11px] text-ink/50">Trainer: {s.trainer_name}</p>}
              </div>
              {editable && <button type="button" onClick={() => remove(s.id)} className="text-xs text-rust-500 hover:underline">Remove</button>}
            </div>
          ))}
          {editable && (openId === j.employee_id
            ? <ScheduleForm joiner={j} onCancel={() => setOpenId(null)} onSaved={() => { setOpenId(null); onChanged?.(); }} />
            : <button type="button" onClick={() => setOpenId(j.employee_id)} className="mt-3 text-xs font-semibold text-jade-600 hover:text-jade-700 underline">{j.needs_schedule ? "Set training schedule" : "Add another session"}</button>)}
        </div>
      ))}
    </div>
  );
}
