import { useEffect, useState } from "react";

import TrainingBoard from "../../components/TrainingBoard.jsx";
import api from "../../lib/api.js";
import { formatDate } from "../../lib/format.js";

export default function AdminTraining() {
  const [data, setData] = useState(null);
  useEffect(() => { api.get("/api/training/overview").then(({ data }) => setData(data)).catch(() => setData({ reminders: [], joiners: [], upcoming: [] })); }, []);
  if (!data) return <p className="text-ink/70">Loading…</p>;
  return (
    <div>
      <h2 className="font-display text-2xl text-ink mb-1">New joiner training</h2>
      <p className="text-sm text-ink/70 mb-5">Schedules set by the training team for everyone who joined in the last {data.window_days || 30} days.</p>
      {data.reminders.length > 0 && (
        <div role="status" className="mb-5 rounded-sm border border-ochre-400/40 bg-ochre-50 px-4 py-3 text-sm text-ink">
          <strong>{data.reminders.length}</strong> new joiner{data.reminders.length === 1 ? " has" : "s have"} no training schedule yet: {data.reminders.map((r) => r.name).join(", ")}.
        </div>
      )}
      {data.upcoming.length > 0 && (
        <section className="bg-paper rounded-sm shadow-card mb-6">
          <h3 className="px-5 pt-4 pb-2 text-sm font-semibold text-ink">Upcoming sessions</h3>
          <ul className="divide-y divide-ink/[0.06] border-t border-ink/[0.06]">
            {data.upcoming.map((s) => (
              <li key={s.id} className="px-5 py-3 text-sm text-ink"><strong>{s.name}</strong> · {s.topic} · <span className="font-nums">{formatDate(s.start_date)}{s.end_date && s.end_date !== s.start_date ? ` to ${formatDate(s.end_date)}` : ""}{s.start_time ? ` · ${s.start_time}${s.end_time ? ` to ${s.end_time}` : ""}` : ""}</span>{s.venue ? ` · ${s.venue}` : ""}</li>
            ))}
          </ul>
        </section>
      )}
      <TrainingBoard joiners={data.joiners} editable={false} />
    </div>
  );
}
