import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import api from "../lib/api.js";
import { formatDateTime } from "../lib/careers.js";

// Who to interview next, in priority order, paired with the next free slots from the interviewers' availability.
// Candidates: shortlisted, no interview booked and no times already offered. Strong screening first, then more
// experience, then whoever has waited longest.
const rank = (a) => (a.screen_verdict === "shortlist" ? 0 : a.screen_verdict === "review" ? 1 : 2);
const byPriority = (x, y) =>
  rank(x) - rank(y) ||
  (Number(y.experience_years) || 0) - (Number(x.experience_years) || 0) ||
  String(x.created_at).localeCompare(String(y.created_at));

export default function InterviewPlan() {
  const [rows, setRows] = useState(null);
  const [slots, setSlots] = useState([]);
  const [waiting, setWaiting] = useState(0);
  const [note, setNote] = useState("");

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const { data } = await api.get("/api/careers/applications", { params: { status: "Shortlisted" } });
        const todo = data.filter((a) => !(a.interview_count > 0) && !(a.open_offers > 0)).sort(byPriority);
        if (!live) return;
        setWaiting(todo.length);
        setRows(todo.slice(0, 6));
        if (!todo.length) return;
        try {
          const r = await api.post("/api/careers/availability/suggest", { interviewer_email: null, duration_min: 30, count: Math.min(6, todo.length) });
          if (live) setSlots(r.data.slots || []);
        } catch { if (live) setNote("Add interviewer availability below to get suggested times."); }
      } catch { if (live) { setRows([]); setNote("Could not load the shortlist."); } }
    })();
    return () => { live = false; };
  }, []);

  if (rows === null) return null;
  return (
    <section className="bg-paper rounded-sm shadow-card p-5 mb-5" aria-label="Interview plan">
      <h3 className="font-display text-lg text-ink">Plan the next interviews</h3>
      <p className="text-xs text-ink/70 mt-0.5 mb-3">
        Shortlisted candidates with no interview yet, best fit first (screening result, then experience, then longest waiting), matched to the next free times.
        {waiting > rows.length ? ` Showing ${rows.length} of ${waiting}.` : ""}
      </p>
      {!rows.length && <p className="text-sm text-ink/60">{note || "Nobody is waiting for an interview."}</p>}
      {rows.length > 0 && (
        <ol className="divide-y divide-ink/10">
          {rows.map((a, i) => (
            <li key={a.id} className="py-2 flex items-center justify-between gap-3 flex-wrap text-sm">
              <div className="min-w-0">
                <Link to={`/admin/careers/applicants/${a.id}`} className="font-semibold text-ink hover:underline">{a.full_name}</Link>
                <span className="text-ink/60"> · {a.job_title}{a.experience_years != null ? ` · ${a.experience_years} yrs` : ""}{a.phone ? ` · ${a.phone}` : ""}</span>
              </div>
              <div className="flex items-center gap-3 font-nums text-xs">
                <span className="text-ink/80">{slots[i] ? formatDateTime(slots[i]) : "No free slot"}</span>
                <Link to={`/admin/careers/applicants/${a.id}`} className="px-2.5 py-1 rounded-sm font-semibold bg-jade-600 text-white hover:bg-jade-700">Schedule</Link>
              </div>
            </li>
          ))}
        </ol>
      )}
      {rows.length > 0 && note && <p className="text-xs text-ink/60 mt-2">{note}</p>}
    </section>
  );
}
