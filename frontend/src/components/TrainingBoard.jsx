import { useState } from "react";

import api from "../lib/api.js";
import { formatDate } from "../lib/format.js";

const inputCls = "w-full rounded-sm border border-ink/15 bg-manila/40 px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

// Slots the trainer can pick with one tap; "Custom" lets them type any times.
const SLOTS = [
  { key: "morning", label: "Morning 10:00 to 13:00", start: "10:00", end: "13:00" },
  { key: "afternoon", label: "Afternoon 14:00 to 17:00", start: "14:00", end: "17:00" },
  { key: "full", label: "Full day 10:00 to 17:00", start: "10:00", end: "17:00" },
  { key: "custom", label: "Custom times", start: "", end: "" },
];

export const slotText = (s) => (s.start_time ? `${s.start_time}${s.end_time ? ` to ${s.end_time}` : ""}` : "");

// One form for both cases: a single joiner, or several joiners booked into the same slot.
function SlotForm({ people, onSaved, onCancel }) {
  const [f, setF] = useState({ start_date: "", end_date: "", slot: "morning", start_time: "10:00", end_time: "13:00", topic: "OMS training", venue: "", notes: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (k) => (e) => setF((cur) => ({ ...cur, [k]: e.target.value }));
  const pick = (slot) => setF((cur) => ({ ...cur, slot: slot.key, start_time: slot.key === "custom" ? cur.start_time : slot.start, end_time: slot.key === "custom" ? cur.end_time : slot.end }));
  const save = async () => {
    setBusy(true);
    setError("");
    try {
      await api.post("/api/training/schedules", {
        employee_ids: people.map((p) => p.employee_id), start_date: f.start_date, end_date: f.end_date || null,
        start_time: f.start_time || null, end_time: f.end_time || null, topic: f.topic, venue: f.venue, notes: f.notes,
      });
      onSaved();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save the schedule");
    } finally {
      setBusy(false);
    }
  };
  const id = `tr-${people[0]?.employee_id}`;
  return (
    <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 gap-3 border-t border-ink/10 pt-3">
      <div><label htmlFor={`${id}-s`} className="block text-xs font-semibold text-ink/70 mb-1">Date</label>
        <input id={`${id}-s`} type="date" className={`${inputCls} font-nums`} value={f.start_date} onChange={set("start_date")} /></div>
      <div><label htmlFor={`${id}-e`} className="block text-xs font-semibold text-ink/70 mb-1">Last date (if more than one day)</label>
        <input id={`${id}-e`} type="date" className={`${inputCls} font-nums`} value={f.end_date} onChange={set("end_date")} /></div>
      <fieldset className="sm:col-span-2">
        <legend className="block text-xs font-semibold text-ink/70 mb-1">Pick the slot</legend>
        <div className="flex flex-wrap gap-2">
          {SLOTS.map((sl) => (
            <button key={sl.key} type="button" aria-pressed={f.slot === sl.key} onClick={() => pick(sl)}
              className={`px-3 py-1.5 rounded-sm text-xs font-semibold border ${f.slot === sl.key ? "bg-jade-600 text-white border-jade-600" : "border-ink/15 text-ink/80 hover:bg-manila/60"}`}>{sl.label}</button>
          ))}
        </div>
      </fieldset>
      {f.slot === "custom" && (<>
        <div><label htmlFor={`${id}-st`} className="block text-xs font-semibold text-ink/70 mb-1">From</label>
          <input id={`${id}-st`} type="time" className={`${inputCls} font-nums`} value={f.start_time} onChange={set("start_time")} /></div>
        <div><label htmlFor={`${id}-et`} className="block text-xs font-semibold text-ink/70 mb-1">To</label>
          <input id={`${id}-et`} type="time" className={`${inputCls} font-nums`} value={f.end_time} onChange={set("end_time")} /></div>
      </>)}
      <div><label htmlFor={`${id}-t`} className="block text-xs font-semibold text-ink/70 mb-1">What the training covers</label>
        <input id={`${id}-t`} className={inputCls} value={f.topic} onChange={set("topic")} /></div>
      <div><label htmlFor={`${id}-v`} className="block text-xs font-semibold text-ink/70 mb-1">Where</label>
        <input id={`${id}-v`} className={inputCls} value={f.venue} onChange={set("venue")} placeholder="e.g. Madhu Estate, OMS room" /></div>
      <div className="sm:col-span-2"><label htmlFor={`${id}-n`} className="block text-xs font-semibold text-ink/70 mb-1">Notes</label>
        <input id={`${id}-n`} className={inputCls} value={f.notes} onChange={set("notes")} /></div>
      <div className="sm:col-span-2 flex flex-wrap items-center gap-3">
        <button type="button" onClick={save} disabled={busy || !f.start_date || !f.topic.trim() || !f.start_time || !f.end_time || f.end_time <= f.start_time}
          className="bg-jade-600 text-white px-4 py-2 rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50">
          {busy ? "Saving…" : people.length > 1 ? `Book this slot for ${people.length} people` : "Save slot"}
        </button>
        <button type="button" onClick={onCancel} className="text-xs text-ink/70 hover:text-ink">Cancel</button>
        {error && <span role="alert" className="text-xs text-rust-500">{error}</span>}
      </div>
    </div>
  );
}

export default function TrainingBoard({ joiners, editable, onChanged }) {
  const [openId, setOpenId] = useState(null);
  const [chosen, setChosen] = useState([]);
  const [batchOpen, setBatchOpen] = useState(false);
  const remove = async (id) => {
    await api.delete(`/api/training/schedules/${id}`);
    onChanged?.();
  };
  const toggle = (id) => setChosen((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]));
  const people = joiners.filter((j) => chosen.includes(j.employee_id));
  if (!joiners.length) return <p className="text-sm text-ink/70">No new joiners in the last 30 days.</p>;
  return (
    <div className="space-y-4">
      {editable && (
        <div className="bg-paper rounded-sm shadow-card p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-ink"><strong>{chosen.length}</strong> selected. Tick people below to train them in the same slot.</p>
            <div className="flex gap-3 text-xs">
              <button type="button" className="font-semibold text-jade-600 hover:underline" onClick={() => setChosen(joiners.filter((j) => j.needs_schedule).map((j) => j.employee_id))}>Select everyone without a schedule</button>
              {chosen.length > 0 && <button type="button" className="text-ink/70 hover:underline" onClick={() => { setChosen([]); setBatchOpen(false); }}>Clear</button>}
            </div>
          </div>
          {chosen.length > 0 && !batchOpen && (
            <button type="button" onClick={() => setBatchOpen(true)} className="mt-3 bg-jade-600 text-white px-4 py-2 rounded-sm text-xs font-semibold hover:bg-jade-700">Pick a slot for {chosen.length} {chosen.length === 1 ? "person" : "people"}</button>
          )}
          {batchOpen && people.length > 0 && (
            <SlotForm people={people} onCancel={() => setBatchOpen(false)} onSaved={() => { setBatchOpen(false); setChosen([]); onChanged?.(); }} />
          )}
        </div>
      )}
      {joiners.map((j) => (
        <div key={j.employee_id} className="bg-paper rounded-sm shadow-card p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-3">
              {editable && <input type="checkbox" aria-label={`Select ${j.name}`} className="mt-1" checked={chosen.includes(j.employee_id)} onChange={() => toggle(j.employee_id)} />}
              <div>
                <p className="font-semibold text-ink">{j.name} <span className="font-nums text-xs text-ink/60">{j.employee_code}</span></p>
                <p className="text-xs text-ink/70">{[j.designation, j.department, j.location].filter(Boolean).join(" · ") || "—"} · Joined {formatDate(j.date_of_joining)} ({j.days_since_joining} days ago)</p>
              </div>
            </div>
            {j.needs_schedule
              ? <span className="text-[11px] font-semibold px-2 py-1 rounded-sm bg-ochre-50 text-ochre-700 border border-ochre-400/40">No schedule yet</span>
              : <span className="text-[11px] font-semibold px-2 py-1 rounded-sm bg-jade-50 text-jade-700">Scheduled</span>}
          </div>
          {j.schedules.map((s) => (
            <div key={s.id} className="mt-3 text-sm text-ink border-l-2 border-jade-500 pl-3 flex flex-wrap items-start justify-between gap-2">
              <div>
                <p className="font-semibold">{s.topic}</p>
                <p className="text-xs text-ink/70 font-nums">{formatDate(s.start_date)}{s.end_date && s.end_date !== s.start_date ? ` to ${formatDate(s.end_date)}` : ""}{slotText(s) ? ` · ${slotText(s)}` : ""}{s.venue ? ` · ${s.venue}` : ""}</p>
                {s.notes && <p className="text-xs text-ink/70">{s.notes}</p>}
                {s.trainer_name && <p className="text-[11px] text-ink/50">Trainer: {s.trainer_name}</p>}
              </div>
              {editable && <button type="button" onClick={() => remove(s.id)} className="text-xs text-rust-500 hover:underline">Remove</button>}
            </div>
          ))}
          {editable && (openId === j.employee_id
            ? <SlotForm people={[j]} onCancel={() => setOpenId(null)} onSaved={() => { setOpenId(null); onChanged?.(); }} />
            : <button type="button" onClick={() => setOpenId(j.employee_id)} className="mt-3 text-xs font-semibold text-jade-600 hover:text-jade-700 underline">{j.needs_schedule ? "Pick a slot" : "Add another session"}</button>)}
        </div>
      ))}
    </div>
  );
}
