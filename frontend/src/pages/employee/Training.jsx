import { useEffect, useState } from "react";

import TrainingBoard from "../../components/TrainingBoard.jsx";
import api from "../../lib/api.js";

export default function Training() {
  const [data, setData] = useState(null);
  const load = () => api.get("/api/training/me").then(({ data }) => setData(data)).catch(() => setData({ joiners: [], is_trainer: false, my_schedule: [] }));
  useEffect(() => { load(); }, []);
  if (!data) return <p className="text-ink/70">Loading…</p>;
  return (
    <div>
      <h2 className="font-display text-2xl text-ink mb-1">New joiner training</h2>
      <p className="text-sm text-ink/70 mb-5">Everyone who joined in the last 30 days. Set a schedule for each; it shows on their dashboard and to Accounts and HR.</p>
      {data.is_trainer ? <TrainingBoard joiners={data.joiners} editable onChanged={load} /> : (
        data.my_schedule.length === 0 ? <p className="text-sm text-ink/70">No training scheduled for you right now.</p> :
        <ul className="space-y-2">{data.my_schedule.map((s) => <li key={s.id} className="bg-paper rounded-sm shadow-card p-4 text-sm"><strong>{s.topic}</strong> · {s.start_date}{s.end_date && s.end_date !== s.start_date ? ` to ${s.end_date}` : ""}{s.start_time ? ` · ${s.start_time}${s.end_time ? ` to ${s.end_time}` : ""}` : ""} {s.venue && `· ${s.venue}`}</li>)}</ul>
      )}
    </div>
  );
}
