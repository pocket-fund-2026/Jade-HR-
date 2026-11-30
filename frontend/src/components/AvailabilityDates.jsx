import { useState } from "react";

import { formatFullDate } from "../lib/format.js";

// Date-specific changes on top of an interviewer's weekly pattern (jade-careers agents/scheduler/capacity.js windowsOn):
//  - extra_dates: one-off windows on a given date, e.g. Sunday 7 Dec 11:00–13:00
//  - blocked_dates: days with no interviews at all (leave, holidays, store events); also hides those days from
//    invitations already sent, so a candidate can no longer book them.
const INPUT = "rounded-sm border border-ink/15 bg-paper px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-jade-500";
const LABEL = "text-[11px] font-semibold text-ink/50";
const todayIst = () => new Date(Date.now() + 330 * 60000).toISOString().slice(0, 10);
const addDays = (d, n) => new Date(Date.parse(`${d}T00:00:00Z`) + n * 864e5).toISOString().slice(0, 10);

export default function AvailabilityDates({ extra = [], blocked = [], onChange }) {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const today = todayIst();
  const setExtra = (list) => onChange({ extra_dates: list, blocked_dates: blocked });
  const setBlocked = (list) => onChange({ extra_dates: extra, blocked_dates: [...new Set(list)].sort() });
  const block = () => {
    if (!from) return;
    const end = to && to >= from ? to : from;
    const days = [];
    for (let d = from; d <= end && days.length < 90; d = addDays(d, 1)) days.push(d);
    setBlocked([...blocked, ...days]);
    setFrom(""); setTo("");
  };
  const clash = extra.filter((x) => blocked.includes(x.date)).map((x) => x.date);

  return (
    <div className="grid lg:grid-cols-2 gap-5">
      <div>
        <span className={LABEL}>Extra dates (outside the weekly pattern)</span>
        <div className="mt-2 space-y-1.5">
          {extra.map((x, i) => (
            <div key={i} className="flex flex-wrap items-center gap-1.5 text-sm">
              <input type="date" aria-label={`Extra date ${i + 1}`} min={today} value={x.date} onChange={(e) => setExtra(extra.map((y, j) => (j === i ? { ...y, date: e.target.value } : y)))} className={INPUT} />
              <input type="time" aria-label={`Extra date ${i + 1} start`} value={x.start} onChange={(e) => setExtra(extra.map((y, j) => (j === i ? { ...y, start: e.target.value } : y)))} className={`${INPUT} w-28`} />–
              <input type="time" aria-label={`Extra date ${i + 1} end`} value={x.end} onChange={(e) => setExtra(extra.map((y, j) => (j === i ? { ...y, end: e.target.value } : y)))} className={`${INPUT} w-28`} />
              <button type="button" onClick={() => setExtra(extra.filter((_, j) => j !== i))} className="text-rust-500 text-xs px-1" aria-label="Remove extra date">✕</button>
            </div>
          ))}
          <button type="button" onClick={() => setExtra([...extra, { date: "", start: "11:00", end: "13:00" }])} className="text-xs text-jade-700 font-semibold hover:underline">+ Add a date</button>
          <p className="text-[11px] text-ink/50">Adds interview time on that date only. Dates further out than "Look ahead" are still offered.</p>
        </div>
      </div>
      <div>
        <span className={LABEL}>Blocked dates (no interviews: leave, holidays, events)</span>
        <div className="mt-2 flex flex-wrap items-end gap-1.5">
          <label className="flex flex-col text-[11px] text-ink/50">From<input type="date" min={today} value={from} onChange={(e) => setFrom(e.target.value)} className={`${INPUT} mt-0.5`} /></label>
          <label className="flex flex-col text-[11px] text-ink/50">To (optional)<input type="date" min={from || today} value={to} onChange={(e) => setTo(e.target.value)} className={`${INPUT} mt-0.5`} /></label>
          <button type="button" disabled={!from} onClick={block} className="px-3 py-1.5 rounded-sm text-xs font-semibold border border-ink/15 hover:bg-manila/40 disabled:opacity-40">Block</button>
        </div>
        {blocked.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {blocked.map((d) => (
              <span key={d} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm bg-rust-500/10 text-xs text-ink font-nums">
                {formatFullDate(d)}
                <button type="button" onClick={() => setBlocked(blocked.filter((x) => x !== d))} className="text-rust-500" aria-label={`Unblock ${d}`}>✕</button>
              </span>
            ))}
          </div>
        )}
        <p className="text-[11px] text-ink/50 mt-1.5">Candidates can't be offered or book these days, including from invitations already sent.</p>
        {clash.length > 0 && <p className="text-xs text-rust-500 mt-1">Blocked wins over an extra date on {clash.map(formatFullDate).join(", ")}.</p>}
      </div>
    </div>
  );
}

// One-line summary for cards: "Extra: 7 Dec · Blocked: 24–25 Dec"
export function datesSummary(r) {
  const extra = (r.extra_dates || []).map((x) => `${formatFullDate(x.date)} ${x.start}–${x.end}`);
  const blocked = (r.blocked_dates || []).map(formatFullDate);
  return [extra.length ? `Extra: ${extra.join(", ")}` : null, blocked.length ? `Blocked: ${blocked.join(", ")}` : null].filter(Boolean).join(" · ");
}
