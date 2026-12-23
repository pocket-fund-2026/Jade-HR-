import MidTruncate from "../../components/MidTruncate.jsx";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import EmptyState from "../../components/EmptyState.jsx";
import CareersNav from "../../components/CareersNav.jsx";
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
const BLANK = { from: "all", track: "", fit: "", status: "all" };

export default function CareersInternships() {
  const [data, setData] = useState(null);
  const [q, setQ] = useState("");
  const [f, setF] = useState(BLANK);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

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

  const statuses = useMemo(() => ["all", ...Array.from(new Set((data?.applicants || []).map((a) => a.status)))], [data]);
  const all = data?.applicants || [];
  const counts = { all: all.length, form: all.filter(isForm).length, email: all.filter((a) => !isForm(a)).length };
  const shown = useMemo(() => {
    const term = q.trim().toLowerCase();
    return (data?.applicants || []).filter((a) =>
      (f.from === "all" || (f.from === "form") === isForm(a))
      && (!f.track || (f.track === "none" ? !a.intern_track : (OLD_TRACK_NAMES[a.intern_track] || a.intern_track) === f.track))
      && (!f.fit || a.screen_verdict === f.fit)
      && (f.status === "all" || a.status === f.status)
      && (!term || `${a.full_name} ${a.email} ${a.phone} ${a.city} ${a.education} ${a.course} ${a.mail_subject}`.toLowerCase().includes(term)));
  }, [data, q, f]);
  const filtered = !!q || Object.keys(BLANK).some((k) => f[k] !== BLANK[k]);
  const clear = () => { setQ(""); setF(BLANK); };
  const exportCsv = () => downloadCsv("jade-internships.csv", [
    ["Name", "Email", "Phone", "City", "Came from", "Applied", "Track", "Looking for", "College", "Course", "Year", "Available from", "Length", "Criteria", "Criteria notes", "Status"],
    ...shown.map((a) => [a.full_name, a.email, a.phone, a.city, isForm(a) ? "Page form" : "Email", when(a.mail_date || a.created_at), a.intern_track, a.intern_type, a.education, a.course, a.study_stage, a.intern_from, a.intern_duration, INTERN_VERDICT_LABEL[a.screen_verdict] || "", a.screen_reasons, a.status]),
  ]);

  return (
    <div>
      <div className="mb-4">
        <h2 className="font-display text-2xl text-ink">Careers — Internships</h2>
        <p className="text-xs text-ink/70 mt-0.5">JADE Praxis Program students, from the form on jadecareers.com/praxis-program and from emails to careers@jadecouture.com. The criteria are guidance: nobody is rejected automatically.</p>
      </div>
      <CareersNav />
      {error && <p className="text-xs text-rust-500 mb-3">{error}</p>}
      <div className="flex gap-1 mb-4 border-b border-ink/10" role="group" aria-label="Where they applied">
        {[["all", "All"], ["form", "Page form"], ["email", "Email"]].map(([k, l]) => (
          <button key={k} type="button" aria-pressed={f.from === k} onClick={() => setF((x) => ({ ...x, from: k }))} className={`px-[1.5em] py-[0.625em] leading-tight text-sm -mb-px border-b-2 ${f.from === k ? "border-jade-600 text-ink font-semibold" : "border-transparent text-ink/60 hover:text-ink"}`}>{l} <span className="font-nums text-ink/50">({counts[k]})</span></button>
        ))}
      </div>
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
        <select aria-label="Filter by status" value={f.status} onChange={set("status")} className={INPUT}>
          {statuses.map((s) => <option key={s} value={s}>{s === "all" ? "All statuses" : s}</option>)}
        </select>
        <button type="button" disabled={!shown.length} onClick={exportCsv} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold border border-ink/15 text-ink hover:bg-manila/40 disabled:opacity-40">Export CSV</button>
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

      <p className="text-xs text-ink/60 mb-2">{data ? `${shown.length} of ${data.applicants.length} intern applicant(s)` : "Loading…"}</p>
      <div className="border border-ink/10 rounded-sm overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-manila/50 text-left text-xs text-ink/70">
<tr>{["Student", "Came from", "Track", "College / course", "Available", "Criteria", "Status", "Files"].map((h) => <th key={h} className="px-3 py-2">{h}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-ink/10">
            {shown.map((a) => (
              <tr key={a.id} className="hover:bg-manila/30">
                <td className="px-3 py-2 text-xs"><Link className="text-sm text-jade-700 font-semibold hover:underline" to={`/admin/careers/applicants/${a.id}`}>{a.full_name}</Link>{a.dup_of ? <span className="ml-1.5 text-[11px] text-ochre-700">applied twice</span> : null}<p><MidTruncate text={a.email} tail={14} /></p><p className="text-ink/60">{a.phone}{a.city ? ` · ${a.city}` : ""}</p></td>
                <td className="px-3 py-2 text-xs whitespace-nowrap"><p className="font-semibold text-ink">{isForm(a) ? "Page form" : "Email"}</p><p className="text-ink/50">{when(a.mail_date || a.created_at)}</p>{!isForm(a) && a.mail_subject && <p className="text-ink/60 truncate max-w-[11rem]" title={a.mail_subject}>{a.mail_subject}</p>}</td>
                <td className="px-3 py-2 text-xs"><p>{OLD_TRACK_NAMES[a.intern_track] || a.intern_track || <span className="text-ink/40">Not known</span>}</p>{a.intern_type === "Graduation project" && <p className="text-ink/50">Graduation project</p>}</td>
                <td className="px-3 py-2 text-xs">{[a.education, a.course, a.study_stage].filter(Boolean).join(" · ") || <span className="text-ink/40">Not given</span>}</td>
                <td className="px-3 py-2 text-xs">{a.intern_from || a.intern_duration ? <>{month(a.intern_from)}<p className="text-ink/50">{a.intern_duration}</p></> : <span className="text-ink/40">Not given</span>}</td>
                <td className="px-3 py-2 text-xs max-w-[15rem]">{a.screen_verdict && <StampBadge status={a.screen_verdict}>{INTERN_VERDICT_LABEL[a.screen_verdict] || "Needs a look"}</StampBadge>}<p className="text-ink/60 mt-1">{a.screen_reasons}</p></td>
                <td className="px-3 py-2 text-xs whitespace-nowrap">{a.status}</td>
                <td className="px-3 py-2 text-xs whitespace-nowrap">
                  {a.resume_path && <a className="block text-jade-700 hover:underline" href={file(a.resume_path)} target="_blank" rel="noreferrer">CV</a>}
                  {(a.portfolio_path || a.portfolio_url) && <a className="block text-jade-700 hover:underline" href={a.portfolio_path ? file(a.portfolio_path) : a.portfolio_url} target="_blank" rel="noreferrer">Portfolio</a>}
                  {!a.resume_path && !a.portfolio_path && !a.portfolio_url && <span className="text-ink/40">None</span>}
                </td>
              </tr>
            ))}
            {data && !shown.length && <tr><td colSpan={8}><EmptyState title="No intern applications match" action={filtered ? { label: "Clear filters", onClick: clear } : { label: "Search whole mailbox", onClick: backfill }}>{filtered ? "Nothing fits the current search or filters." : "Nobody has applied yet, by form or by email."}</EmptyState></td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
