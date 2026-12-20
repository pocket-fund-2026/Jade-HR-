import { LEAVE_LABELS } from "../lib/leaveTypes.js";
// What the records already say about a disputed day, shown on the dispute itself so the reviewer
// never has to open the attendance page. `day` comes from the API (punches, leave, correction).


function ampm(hhmm) {
  if (!hhmm) return "";
  const [h, m] = String(hhmm).split(":").map(Number);
  if (Number.isNaN(h)) return hhmm;
  return `${h % 12 || 12}:${String(m || 0).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
}

function hoursLabel(h) {
  if (h == null) return "";
  const mins = Math.round(h * 60);
  return `${Math.floor(mins / 60)}h ${String(mins % 60).padStart(2, "0")}m`;
}

export default function DisputeDayFacts({ d }) {
  const day = d.day;
  if (!day) {
    return d.status === "pending" ? <p className="text-[11px] text-ink/50 mt-1.5">Day records are not loaded for disputes older than 45 days.</p> : null;
  }
  const flags = d.rule_flags || [];
  const says = [d.claimed_in && `in ${ampm(d.claimed_in.slice(0, 5))}`, d.claimed_out && `out ${ampm(d.claimed_out.slice(0, 5))}`].filter(Boolean).join(" · ");
  return (
    <div className="mt-1.5 rounded-sm border border-ink/10 bg-ink/[0.025] px-2.5 py-2 text-xs space-y-0.5" aria-label="Records for the disputed day">
      <p className="font-semibold text-ink/70 text-[11px] uppercase tracking-wide">On record that day</p>
      <p className="font-nums text-ink">
        <span className="text-ink/60">Punches: </span>
        {day.punch_count ? day.punches.map(ampm).join(" · ") : <span className="text-rust-500 font-semibold">none recorded</span>}
        {day.punch_count > day.punches.length ? ` (+${day.punch_count - day.punches.length} more)` : ""}
        {day.worked_hours != null && <span className="text-ink/60"> · {hoursLabel(day.worked_hours)} between first and last</span>}
        {day.punch_count === 1 && <span className="text-ochre-700"> · only one punch</span>}
      </p>
      {says && <p className="font-nums text-ink"><span className="text-ink/60">They say: </span>{says}</p>}
      {d.shadow_decision && (
        <p className={d.shadow_decision.would === "approve" ? "text-jade-700 font-semibold" : "text-ink/70"}>
          Suggestion only (nothing is decided automatically): {d.shadow_decision.would === "approve" ? "this could be approved" : "needs a person"}. {d.shadow_decision.reason}.
        </p>
      )}
      {d.leave_outcome && (
        <p className="font-semibold text-ink">{{ worked: "They say: I worked that day (leave not charged, day present)", worked_half: "They say: I worked half the day (approving turns that day into a Half Day: 0.5 Paid Leave, the rest of the leave stays)", holiday: "They say: it was a holiday (leave not charged)", manager_approved: "They say: my manager approved this leave (approving records Paid Leave and charges the ledger)", comp_off: "They ask: use my comp-off (approving uses one comp-off credit)" }[d.leave_outcome]}</p>
      )}
      {flags.map((f, i) => <p key={i} className="text-rust-500 font-semibold">Does not meet the new rules: {f}</p>)}
      {day.late && <p className="text-ochre-700">First punch is after the 10:20 AM late mark</p>}
      {day.leave && (
        <p className="text-ochre-700">
          Approved leave covers this day: {LEAVE_LABELS[day.leave.leave_type] || day.leave.leave_type || "leave"} ({String(day.leave.start_date).slice(0, 10)} to {String(day.leave.end_date).slice(0, 10)})
        </p>
      )}
      {!day.leave && day.leave_pending && (
        <p className="text-ochre-700">
          A leave request for this day is still waiting for a decision: {LEAVE_LABELS[day.leave_pending.leave_type] || day.leave_pending.leave_type || "leave"} ({String(day.leave_pending.start_date).slice(0, 10)} to {String(day.leave_pending.end_date).slice(0, 10)})
        </p>
      )}
      {!day.leave && (day.leave_nearby || []).map((l, i) => (
        <p key={i} className="text-ochre-700">
          No approved leave on this exact day, but there is approved leave close by: {LEAVE_LABELS[l.leave_type] || l.leave_type || "leave"} ({l.start_date} to {l.end_date}). They may have picked the wrong date.
        </p>
      ))}
      {day.override && (
        <p className="text-ink/80">
          Already corrected: {String(day.override.status_override || "").replace(/_/g, " ")}
          {day.override.first_in ? ` · in ${ampm(String(day.override.first_in).slice(0, 5))}` : ""}{day.override.last_out ? ` · out ${ampm(String(day.override.last_out).slice(0, 5))}` : ""}
        </p>
      )}
    </div>
  );
}
