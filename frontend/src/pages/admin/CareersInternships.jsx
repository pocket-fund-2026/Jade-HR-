import MidTruncate from "../../components/MidTruncate.jsx";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import EmptyState from "../../components/EmptyState.jsx";
import CareersNav from "../../components/CareersNav.jsx";
import RejectDialog from "../../components/RejectDialog.jsx";
import { useAuth } from "../../lib/auth.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import api from "../../lib/api.js";
import { CAREERS_SITE_URL, INTERN_VERDICT_LABEL, OLD_TRACK_NAMES, PRAXIS_TRACKS, downloadCsv } from "../../lib/careers.js";

const INPUT = "border border-ink/15 rounded-sm px-2 py-1.5 text-sm bg-paper";
// careers rows carry SQLite UTC stamps ("YYYY-MM-DD HH:MM:SS") or ISO strings.
const when = (v) => {
  if (!v) return "";
  const d = new Date(/T/.test(v) ? v : `${String(v).replace(" ", "T")}Z`);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
};

// Everyone who applied for an internship (JADE Praxis Program), from the page form or by email to careers@, plus
// intern emails nobody has filed yet. Kept out of Applicants, Pipeline and the hiring numbers. "Search whole mailbox" backfills mail older than the rolling sync.
const isForm = (a) => a.source !== "Email";
const month = (v) => (/^\d{4}-\d{2}$/.test(v || "") ? new Date(`${v}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "numeric" }) : when(v));
const file = (p) => `${CAREERS_SITE_URL}/uploads/${p}`;
const BLANK = { from: "all", track: "", fit: "" };

// The internship screening procedure. Each stage is a set of the ordinary applicant statuses, so interviews,
// email drafts and history work exactly as they do for job applicants.
const STAGES = [
  { key: "screen", label: "To screen", statuses: ["New", "Assignment Submitted"], help: "Read the CV and work. Shortlist, ask for what is missing, or reject. Nobody is rejected automatically." },
  { key: "shortlisted", label: "Shortlisted", statuses: ["Shortlisted"], help: "Open the student and send interview times. They pick one and it is booked, the same way as for job applicants." },
  { key: "interview", label: "Interview", statuses: ["Interviewing"], help: "After the interview, add the rating and feedback, then offer or reject." },
  { key: "offer", label: "Offer", statuses: ["Offered", "Offer Accepted", "Hired"], help: "Create the internship letter and send it for approval." },
  { key: "closed", label: "Rejected", statuses: ["Rejected", "Auto-Rejected"], help: "Kept on record with the reason. Restore moves a student back to screening." },
];
const BTN = "px-3 py-1.5 leading-tight rounded-sm text-xs font-semibold whitespace-nowrap disabled:opacity-40";
const PRIMARY = `${BTN} bg-jade-600 text-white hover:bg-jade-700`;
const QUIET = `${BTN} border border-ink/15 text-ink hover:bg-manila/40`;
const TAB = "px-[1.5em] py-[0.625em] leading-tight text-sm -mb-px border-b-2 whitespace-nowrap";

const hasWork = (a) => !!(a.portfolio_path || a.portfolio_url) || Number(a.attachments) >= 2;
const missing = (a) => [!a.resume_path && "your CV (PDF)", !hasWork(a) && "your portfolio or samples of your work", !a.education && "your college and course"].filter(Boolean);
const slotTime = (v) => new Date(v).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const askText = (a) => `Dear ${String(a.full_name || "").trim().split(" ")[0] || "there"},

Thank you for applying to the JADE Praxis Program. To take your application forward, please reply to this email with ${missing(a).join(" and ") || "any further work you would like us to see"}.

Warm regards,
Team JADE Careers`;

// A plain email HR reads and edits before it goes.
function AskDialog({ student, onClose, onSent }) {
  const [text, setText] = useState(() => askText(student));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const send = async (e) => {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      await api.post("/api/careers/mail/send", { application_id: student.id, to: student.email, subject: "Your JADE Praxis Program application", text });
      onSent(`Email to ${student.full_name} queued.`);
    } catch (err) { setError(err.response?.data?.error || err.response?.data?.detail || "Could not send"); setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-ink/50 flex items-center justify-center p-3" onClick={() => !busy && onClose()}>
      <form className="bg-paper rounded-sm shadow-card w-full max-w-lg p-5 space-y-3" onClick={(e) => e.stopPropagation()} onSubmit={send}>
        <p className="font-display text-lg text-ink">Ask {student.full_name}</p>
        <p className="text-xs text-ink/65">Goes to {student.email} from careers@jadecouture.com when you press Send.</p>
        <textarea aria-label="Email text" rows={10} value={text} onChange={(e) => setText(e.target.value)} className={`${INPUT} w-full`} />
        {error && <p className="text-xs text-rust-500">{error}</p>}
        <div className="flex gap-2">
          <button type="submit" disabled={busy || !text.trim()} className={PRIMARY}>{busy ? "Sending…" : "Send"}</button>
          <button type="button" disabled={busy} onClick={onClose} className="px-3 py-1.5 text-xs text-ink/70 hover:text-ink">Cancel</button>
        </div>
      </form>
    </div>
  );
}

export default function CareersInternships() {
  const [data, setData] = useState(null);
  const [q, setQ] = useState("");
  const [f, setF] = useState(BLANK);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [stage, setStage] = useState("screen");
  const [picked, setPicked] = useState([]);
  const [rejecting, setRejecting] = useState([]);
  const [asking, setAsking] = useState(null);
  const { can } = useAuth();

  const load = () => api.get("/api/careers/internships").then(({ data }) => { setData(data); setError(""); })
    .catch((e) => setError(e.response?.data?.detail || "Could not load internship applications"));
  useEffect(() => { load(); }, []);

  const backfill = async () => {
    setBusy(true); setNote("Searching the whole careers@ mailbox for internship emails…");
    try {
      let { data: r } = await api.post("/api/careers/internships/backfill", {});
      while (r.running) {
        setNote(`Reading mailbox… ${r.scanned} internship email(s) checked, ${r.added} new.`);
        await new Promise((ok) => setTimeout(ok, 3000));
        ({ data: r } = await api.get("/api/careers/internships/backfill"));
      }
      if (r.error) throw new Error(r.error);
      setNote(`Mailbox searched: ${r.scanned} found, ${r.added} new. Filing students…`);
      await api.post("/api/careers/agent/run", {});
      setNote(`Done: ${r.scanned} internship email(s) found, ${r.added} new. New students are filed below.`);
    } catch (e) { setNote(e.response?.data?.detail || e.message || "Mailbox search failed"); }
    finally { setBusy(false); await load(); }
  };
  const addApplicant = async (m) => {
    try { await api.post(`/api/careers/inbox/${m.id}/create-applicant`, { job_id: data.pool_job_id }); await load(); }
    catch (e) { setNote(e.response?.data?.detail || "Could not file this email"); }
  };

  const all = data?.applicants || [];
  const counts = { all: all.length, form: all.filter(isForm).length, email: all.filter((a) => !isForm(a)).length };
  const matched = useMemo(() => {
    const term = q.trim().toLowerCase();
    return (data?.applicants || []).filter((a) =>
      (f.from === "all" || (f.from === "form") === isForm(a))
      && (!f.track || (f.track === "none" ? !a.intern_track : (OLD_TRACK_NAMES[a.intern_track] || a.intern_track) === f.track))
      && (!f.fit || a.screen_verdict === f.fit)
      && (!term || `${a.full_name} ${a.email} ${a.phone} ${a.city} ${a.education} ${a.course} ${a.mail_subject}`.toLowerCase().includes(term)));
  }, [data, q, f]);
  const current = STAGES.find((x) => x.key === stage);
  const inStage = (st) => (a) => st.statuses.includes(a.status);
  const shown = matched.filter(inStage(current));
  const chosen = shown.filter((a) => picked.includes(a.id));

  const goTo = (key) => { setStage(key); setPicked([]); setNote(""); };
  const setStatus = async (ids, status, extra = {}) => {
    setBusy(true); setNote("");
    try {
      await api.post("/api/careers/applications/bulk-status", { ids, status, ...extra });
      setPicked([]); setRejecting([]);
      await load();
      setNote(`${ids.length === 1 ? "1 student" : `${ids.length} students`} moved to ${STAGES.find((x) => x.statuses.includes(status)).label}.${status === "Shortlisted" ? " Open each one to send interview times." : ""}`);
    } catch (e) { setNote(e.response?.data?.detail || "Could not update"); }
    finally { setBusy(false); }
  };
  const shortlist = (list) => {
    if (window.confirm(`Shortlist ${list.length === 1 ? list[0].full_name : `${list.length} students`}? No email is sent by this.`)) setStatus(list.map((a) => a.id), "Shortlisted");
  };
  const filtered = !!q || Object.keys(BLANK).some((k) => f[k] !== BLANK[k]);
  const clear = () => { setQ(""); setF(BLANK); };
  const exportCsv = (list, file) => downloadCsv(file, [
    ["Name", "Email", "Phone", "City", "Came from", "Applied", "Track", "Looking for", "College", "Course", "Year", "Available from", "Length", "Criteria", "Criteria notes", "Status"],
    ...list.map((a) => [a.full_name, a.email, a.phone, a.city, isForm(a) ? "Page form" : "Email", when(a.mail_date || a.created_at), a.intern_track, a.intern_type, a.education, a.course, a.study_stage, a.intern_from, a.intern_duration, INTERN_VERDICT_LABEL[a.screen_verdict] || "", a.screen_reasons, a.status]),
  ]);

  return (
    <div>
      <div className="mb-4">
        <h2 className="font-display text-2xl text-ink">Careers — Internships</h2>
        <p className="text-xs text-ink/70 mt-0.5">JADE Praxis Program students, from the page form and from emails to careers@jadecouture.com. Screening looks for the college, a CV and a portfolio (samples of work for marketing and communication).</p>
      </div>
      <CareersNav />
      {error && <p className="text-xs text-rust-500 mb-3">{error}</p>}
      <div className="flex gap-1 mb-2 border-b border-ink/10 overflow-x-auto" role="group" aria-label="Screening stage">
        {STAGES.map((st, i) => (
          <button key={st.key} type="button" aria-pressed={stage === st.key} onClick={() => goTo(st.key)} className={`${TAB} ${stage === st.key ? "border-jade-600 text-ink font-semibold" : "border-transparent text-ink/60 hover:text-ink"}`}>{i < 4 ? `${i + 1}. ` : ""}{st.label} <span className="font-nums text-ink/50">({matched.filter(inStage(st)).length})</span></button>
        ))}
      </div>
      <p className="text-xs text-ink/60 mb-3">{current.help}</p>
      <div className="flex gap-2 mb-3 flex-wrap items-center">
        <input aria-label="Search intern applicants" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name, email, college, course" className={`${INPUT} w-72`} />
        <select aria-label="Filter by track" value={f.track} onChange={set("track")} className={INPUT}>
          <option value="">All tracks</option>
          {PRAXIS_TRACKS.map((t) => <option key={t}>{t}</option>)}
          <option value="none">Track not known</option>
        </select>
        <select aria-label="Filter by criteria" value={f.fit} onChange={set("fit")} className={INPUT}>
          <option value="">Any criteria result</option>
          {Object.entries(INTERN_VERDICT_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <select aria-label="Filter by where they applied" value={f.from} onChange={set("from")} className={INPUT}>
          <option value="all">Form and email ({counts.all})</option>
          <option value="form">Page form ({counts.form})</option>
          <option value="email">Email ({counts.email})</option>
        </select>
        <button type="button" disabled={!shown.length} onClick={() => exportCsv(chosen.length ? chosen : shown, `jade-internships-${stage}.csv`)} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold border border-ink/15 text-ink hover:bg-manila/40 disabled:opacity-40">{chosen.length ? `Export selected (${chosen.length})` : "Export CSV"}</button>
        <button type="button" disabled={!matched.length} onClick={() => exportCsv(matched, "jade-internships.csv")} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold border border-ink/15 text-ink hover:bg-manila/40 disabled:opacity-40">Export all stages</button>
        <button type="button" disabled={busy} onClick={backfill} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold border border-jade-500/40 text-jade-700 hover:bg-jade-500/10 disabled:opacity-40">Search whole mailbox</button>
        {note && <span className="text-xs text-ink/70">{note}</span>}
      </div>

      {data?.unfiled?.length > 0 && (
        <div className="mb-5 border border-ochre-500/40 rounded-sm bg-manila/40">
          <p className="px-3 py-2 text-xs font-semibold text-ochre-700">{data.unfiled.length} internship email(s) not filed yet</p>
          <ul className="divide-y divide-ink/10">
            {data.unfiled.map((m) => (
              <li key={m.id} className="px-3 py-2 flex flex-wrap items-center gap-4">
                <div className="min-w-0 flex-1">
                  <p className="text-sm text-ink truncate">{m.from_name || m.from_email} <span className="text-ink/50 text-xs">&lt;<MidTruncate text={m.from_email} tail={14} />&gt;</span></p>
                  <p className="text-xs text-ink/70 truncate">{m.subject} · {when(m.date)}</p>
                </div>
                <Link to="/admin/careers/inbox" className="text-xs text-ink/60 hover:text-ink">Open in inbox</Link>
                <button type="button" onClick={() => addApplicant(m)} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold bg-jade-600 text-white hover:bg-jade-700">File as intern applicant</button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {stage === "screen" && chosen.length > 0 && (
        <div className="flex gap-2 mb-2 items-center">
          <span className="text-xs text-ink/70">{chosen.length} selected</span>
          <button type="button" disabled={busy} onClick={() => shortlist(chosen)} className={PRIMARY}>Shortlist</button>
          <button type="button" disabled={busy} onClick={() => setRejecting(chosen)} className={QUIET}>Reject</button>
        </div>
      )}
      <p className="text-xs text-ink/60 mb-2">{data ? `${shown.length} student(s)` : "Loading…"}</p>
      <div className="border border-ink/10 rounded-sm overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-manila/50 text-left text-xs text-ink/70">
            <tr>
              {stage === "screen" && <th className="px-3 py-2 w-8"><input type="checkbox" aria-label="Select all" className="accent-jade-600" checked={shown.length > 0 && chosen.length === shown.length} onChange={(e) => setPicked(e.target.checked ? shown.map((a) => a.id) : [])} /></th>}
              {["Student", "Track and college", "Screening", "Files", "Next step"].map((h) => <th key={h} className="px-3 py-2">{h}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-ink/10">
            {shown.map((a) => (
              <tr key={a.id} className="hover:bg-manila/30 align-top">
                {stage === "screen" && <td className="px-3 py-2"><input type="checkbox" aria-label={`Select ${a.full_name}`} className="accent-jade-600" checked={picked.includes(a.id)} onChange={(e) => setPicked((x) => (e.target.checked ? [...x, a.id] : x.filter((i) => i !== a.id)))} /></td>}
                <td className="px-3 py-2 text-xs">
                  <Link className="text-sm text-jade-700 font-semibold hover:underline" to={`/admin/careers/applicants/${a.id}`}>{a.full_name}</Link>{a.dup_of ? <span className="ml-1.5 text-[11px] text-ochre-700">applied twice</span> : null}
                  <p><MidTruncate text={a.email} tail={14} /></p>
                  <p className="text-ink/60">{a.phone}{a.city ? ` · ${a.city}` : ""}</p>
                  <p className="text-ink/50">{isForm(a) ? "Page form" : "Email"} · {when(a.mail_date || a.created_at)}</p>
                </td>
                <td className="px-3 py-2 text-xs max-w-[15rem]">
                  <p className="font-semibold text-ink">{OLD_TRACK_NAMES[a.intern_track] || a.intern_track || "Track not known"}{a.intern_type === "Graduation project" ? " · Graduation project" : ""}</p>
                  <p>{[a.education, a.course, a.study_stage].filter(Boolean).join(" · ") || <span className="text-ink/40">College not given</span>}</p>
                  {(a.intern_from || a.intern_duration) && <p className="text-ink/50">Available {[month(a.intern_from), a.intern_duration].filter(Boolean).join(", ")}</p>}
                </td>
                <td className="px-3 py-2 text-xs max-w-[16rem]">{a.screen_verdict && <StampBadge status={a.screen_verdict}>{INTERN_VERDICT_LABEL[a.screen_verdict] || "Needs a look"}</StampBadge>}<p className="text-ink/60 mt-1">{a.screen_reasons}</p></td>
                <td className="px-3 py-2 text-xs whitespace-nowrap">
                  {a.resume_path && <a className="block text-jade-700 hover:underline" href={file(a.resume_path)} target="_blank" rel="noreferrer">CV</a>}
                  {(a.portfolio_path || a.portfolio_url) && <a className="block text-jade-700 hover:underline" href={a.portfolio_path ? file(a.portfolio_path) : a.portfolio_url} target="_blank" rel="noreferrer">Portfolio</a>}
                  {!a.resume_path && !a.portfolio_path && !a.portfolio_url && <span className="text-ink/40">None</span>}
                </td>
                <td className="px-3 py-2 text-xs">
                  <div className="flex flex-wrap gap-1.5 items-center">
                    {stage === "screen" && <>
                      <button type="button" disabled={busy} onClick={() => shortlist([a])} className={PRIMARY}>Shortlist</button>
                      {missing(a).length > 0 && <button type="button" onClick={() => setAsking(a)} className={QUIET}>Ask for details</button>}
                      <button type="button" disabled={busy} onClick={() => setRejecting([a])} className={QUIET}>Reject</button>
                    </>}
                    {stage === "shortlisted" && <>
                      <Link to={`/admin/careers/applicants/${a.id}`} className={a.open_offers ? QUIET : PRIMARY}>{a.open_offers ? "Times sent, view" : "Send interview times"}</Link>
                      <button type="button" disabled={busy} onClick={() => setRejecting([a])} className={QUIET}>Reject</button>
                    </>}
                    {stage === "interview" && <>
                      {a.next_interview_at && <p className="w-full font-nums text-ink">{slotTime(a.next_interview_at)}</p>}
                      {a.avg_rating != null && <p className="w-full text-jade-700">Rated {a.avg_rating} of 5</p>}
                      <Link to={`/admin/careers/applicants/${a.id}`} className={QUIET}>Add feedback</Link>
                      <button type="button" disabled={busy} onClick={() => window.confirm(`Offer ${a.full_name} the internship? An email draft is prepared, nothing is sent.`) && setStatus([a.id], "Offered")} className={PRIMARY}>Offer</button>
                      <button type="button" disabled={busy} onClick={() => setRejecting([a])} className={QUIET}>Reject</button>
                    </>}
                    {stage === "offer" && <>
                      <p className="w-full text-ink">{a.status}</p>
                      {can("letters.generate") && <Link to={`/admin/letters?type=offer_internship&candidate=${a.id}`} className={PRIMARY}>Internship letter</Link>}
                    </>}
                    {stage === "closed" && <button type="button" disabled={busy} onClick={() => setStatus([a.id], "New")} className={QUIET}>Restore</button>}
                  </div>
                </td>
              </tr>
            ))}
            {data && !shown.length && <tr><td colSpan={stage === "screen" ? 6 : 5}><EmptyState title="No students at this stage" action={filtered ? { label: "Clear filters", onClick: clear } : stage === "screen" ? { label: "Search whole mailbox", onClick: backfill } : { label: "Go to screening", onClick: () => goTo("screen") }}>{filtered ? "Nothing here fits the current search or filters." : "Students appear here as you move them along."}</EmptyState></td></tr>}
          </tbody>
        </table>
      </div>
      {rejecting.length > 0 && <RejectDialog names={rejecting.map((a) => a.full_name)} busy={busy} onCancel={() => setRejecting([])} onConfirm={(r) => setStatus(rejecting.map((a) => a.id), "Rejected", r)} />}
      {asking && <AskDialog student={asking} onClose={() => setAsking(null)} onSent={(m) => { setAsking(null); setNote(m); }} />}
    </div>
  );
}
