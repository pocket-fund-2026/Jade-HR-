import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { InterviewForm } from "./CareersApplicantActivity.jsx";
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

const SCHEDULABLE = ["New", "Shortlisted", "Assignment Submitted", "Interviewing", "Interviewed"];

// Book an interview right here (same form and endpoint as the candidate's page), optionally pre-filled with a suggested time.
function SchedulePanel({ app, slot, onDone, onCancel }) {
  const create = async (f) => {
    await api.post(`/api/careers/applications/${app.id}/interviews`, f);
    onDone(app);
  };
  return (
    <div className="border border-jade-500/40 bg-manila/40 rounded-sm p-3 mt-2 w-full">
      <p className="text-xs font-semibold text-ink mb-2">Schedule an interview for {app.full_name}</p>
      <InterviewForm
        initial={{ round: "Round 1", scheduled_at: slot || "", interviewer: "", mode: "In person", location: "", duration_min: 30, interviewer_email: "", send_emails: 1 }}
        submitLabel="Schedule interview" onSubmit={create} onCancel={onCancel}
      />
    </div>
  );
}

export default function InterviewPlan() {
  const [open, setOpen] = useState(null); // { app, slot }
  const [done, setDone] = useState("");
  const [everyone, setEveryone] = useState([]);
  const [pick, setPick] = useState("");
  const [q, setQ] = useState("");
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
        } catch (e) { if (live) setNote(typeof e?.response?.data?.detail === "string" ? e.response.data.detail : "Add interviewer availability below to get suggested times."); }
      } catch { if (live) { setRows([]); setNote("Could not load the shortlist."); } }
    })();
    api.get("/api/careers/applications").then(({ data }) => live && setEveryone((data || []).filter((a) => SCHEDULABLE.includes(a.status)))).catch(() => {});
    return () => { live = false; };
  }, []);

  const finished = (a) => {
    setOpen(null); setPick(""); setQ("");
    setRows((r) => (r || []).filter((x) => x.id !== a.id));
    setDone(`Interview scheduled for ${a.full_name}. It is on their page under Interviews${a.email ? "; the candidate is emailed the details" : ""}.`);
  };
  const matches = everyone.filter((a) => !q || `${a.full_name} ${a.job_title || ""} ${a.phone || ""}`.toLowerCase().includes(q.toLowerCase())).slice(0, 50);

  if (rows === null) return null;
  return (
    <section className="bg-paper rounded-sm shadow-card p-5 mb-5" aria-label="Interview plan">
      <h3 className="font-display text-lg text-ink">Plan the next interviews</h3>
      <p className="text-xs text-ink/70 mt-0.5 mb-3">
        Shortlisted candidates with no interview yet, best fit first (screening result, then experience, then longest waiting), matched to the next free times.
        {waiting > rows.length ? ` Showing ${rows.length} of ${waiting}.` : ""}
      </p>
      {done && <p role="status" className="mb-3 rounded-sm border-l-2 border-jade-500 bg-jade-500/10 px-3 py-2 text-sm text-jade-700">{done}</p>}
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
                <button type="button" onClick={() => { setDone(""); setOpen({ app: a, slot: slots[i] || "" }); }} className="px-2.5 py-1 rounded-sm font-semibold bg-jade-600 text-white hover:bg-jade-700">Schedule</button>
              </div>
              {open?.app.id === a.id && <SchedulePanel app={a} slot={open.slot} onDone={finished} onCancel={() => setOpen(null)} />}
            </li>
          ))}
        </ol>
      )}
      {rows.length > 0 && note && <p className="text-xs text-ink/60 mt-2">{note}</p>}
      <div className="mt-4 pt-4 border-t border-ink/10">
        <p className="text-sm font-semibold text-ink mb-1">Schedule an interview for any candidate</p>
        <div className="flex flex-wrap gap-2 items-center">
          <input value={q} onChange={(e) => { setQ(e.target.value); setPick(""); }} placeholder="Search name, job or phone" aria-label="Search candidates" className="rounded-sm border border-ink/15 bg-paper px-3 py-1.5 text-sm w-56 focus:outline-none focus:ring-2 focus:ring-jade-500" />
          <select value={pick} onChange={(e) => { setPick(e.target.value); setDone(""); }} aria-label="Candidate" className="rounded-sm border border-ink/15 bg-paper px-3 py-1.5 text-sm max-w-xs focus:outline-none focus:ring-2 focus:ring-jade-500">
            <option value="">Choose a candidate ({matches.length}{everyone.length > matches.length ? ` of ${everyone.length}` : ""})…</option>
            {matches.map((a) => <option key={a.id} value={a.id}>{a.full_name} · {a.job_title || "—"} · {a.status}</option>)}
          </select>
        </div>
        {pick && (() => { const a = everyone.find((x) => String(x.id) === String(pick)); return a ? <SchedulePanel key={a.id} app={a} slot="" onDone={finished} onCancel={() => setPick("")} /> : null; })()}
      </div>
    </section>
  );
}
