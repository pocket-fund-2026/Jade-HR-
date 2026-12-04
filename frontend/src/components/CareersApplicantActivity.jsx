import { Star, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import api from "../lib/api.js";
import { INTERVIEW_MODES, INTERVIEW_STATUSES, RECOMMENDATIONS, formatDateTime, interviewMissedWindow, utcToDate } from "../lib/careers.js";
import CareersNoShow from "./CareersNoShow.jsx";
import StampBadge from "./StampBadge.jsx";

const INPUT = "w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-jade-500";
const LABEL = "text-[11px] font-semibold text-ink/50";
const INTERVIEW_TONE = { Scheduled: "pending", Completed: "approved", Cancelled: "inactive", "No-show": "rejected" };

function Card({ title, children }) {
  return (
    <div className="bg-paper rounded-sm shadow-card p-5 mb-5">
      <p className={`${LABEL} mb-3`}>{title}</p>
      {children}
    </div>
  );
}

export function NotesCard({ applicationId, notes, onChange }) {
  const [body, setBody] = useState("");
  const [saving, setSaving] = useState(false);

  const add = async (e) => {
    e.preventDefault();
    if (!body.trim()) return;
    setSaving(true);
    try {
      await api.post(`/api/careers/applications/${applicationId}/notes`, { body });
      setBody("");
      await onChange();
    } finally {
      setSaving(false);
    }
  };

  const remove = async (id) => {
    if (!confirm("Delete this note?")) return;
    await api.delete(`/api/careers/notes/${id}`);
    await onChange();
  };

  return (
    <Card title={`Notes (${notes.length})`}>
      <form onSubmit={add}>
        <label htmlFor="applicant_note_body" className={LABEL}>New note</label>
        <textarea id="applicant_note_body" rows={3} value={body} onChange={(e) => setBody(e.target.value)} placeholder="e.g. Call notes, portfolio impressions, references" className={`${INPUT} mt-1`} />
        <button type="submit" disabled={saving || !body.trim()} className="mt-2 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold bg-jade-600 text-white hover:bg-jade-700 disabled:opacity-40">
          {saving ? "Saving…" : "Add note"}
        </button>
      </form>
      <ul className="mt-4 space-y-4">
        {notes.map((n) => (
          <li key={n.id} className="border-l-2 border-ink/10 pl-3 group">
            <p className="text-sm text-ink whitespace-pre-wrap">{n.body}</p>
            <p className="text-[11px] text-ink/50 font-nums mt-0.5 flex items-center gap-2">
              {n.author} · {formatDateTime(utcToDate(n.created_at))}
              <button type="button" onClick={() => remove(n.id)} className="opacity-0 group-hover:opacity-100 text-rust-500" aria-label="Delete note">
                <Trash2 size={12} />
              </button>
            </p>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Stars({ value, onChange }) {
  return (
    <div className="flex gap-0.5" role="radiogroup" aria-label="Rating">
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          key={n}
          type="button"
          role="radio"
          aria-checked={value === n}
          aria-label={`${n} out of 5`}
          onClick={() => onChange(value === n ? null : n)}
          className={n <= (value || 0) ? "text-ochre-500" : "text-ink/20 hover:text-ochre-400"}
        >
          <Star size={18} fill="currentColor" />
        </button>
      ))}
    </div>
  );
}

const EMPTY = { round: "", scheduled_at: "", interviewer: "", mode: "In person", location: "", duration_min: 30, interviewer_email: "", send_emails: 1 };

const STEP = "pt-3 border-t border-ink/10 text-[11px] font-semibold uppercase tracking-wider text-ink/45";
export function InterviewForm({ initial = EMPTY, submitLabel, onSubmit, onCancel, full = false }) {
  const [f, setF] = useState(initial);
  const [saving, setSaving] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const [avail, setAvail] = useState(null);
  const [checking, setChecking] = useState(false);
  const interviewers = useInterviewers();
  const [manual, setManual] = useState(!!initial.id); // editing an existing interview starts on the exact date/time
  const [manualWho, setManualWho] = useState(!!initial.id && !!initial.interviewer && !initial.interviewer_email);
  const [hasSlots, setHasSlots] = useState(false);
  const nextFree = async () => { try { const [first] = await suggestTimes(f.interviewer_email, f.duration_min, 1); setF({ ...f, scheduled_at: first }); setAvail(null); } catch (e) { setAvail({ bad: true, text: e?.response?.data?.detail || "Could not find a free time" }); } };
  const checkAvail = async () => {
    setChecking(true);
    try {
      const { data } = await api.post("/api/careers/calendar/check", { emails: f.interviewer_email ? [f.interviewer_email] : [], start: f.scheduled_at, duration_min: f.duration_min, exclude_id: initial.id });
      const clash = [...(data.internal || []).map((x) => `${x.email} already has "${x.round}" at ${formatDateTime(x.scheduled_at)}`), ...(data.calendar || []).filter((c) => c.busy).map((c) => `${c.email} is busy on their calendar then`)];
      setAvail(clash.length ? { bad: true, text: clash.join(" · ") } : { text: !f.interviewer_email ? "No interviewer email entered, nothing to check." : data.unknown?.length ? "No clash with other interviews. Their Google Calendar is not shared with careers@, so it could not be checked." : data.configured ? "Interviewer is free at that time." : "No clash with other interviews (calendar not connected yet)." });
    } catch (e) { setAvail({ bad: true, text: e?.response?.data?.detail || "Could not check" }); } finally { setChecking(false); }
  };

  const needsTime = !full && !f.scheduled_at; // a new interview must have a time; editing can save feedback without one
  const submit = async (e) => {
    e.preventDefault();
    if (!f.round.trim() || needsTime) return;
    setSaving(true);
    try {
      await onSubmit(f);
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-4">
      <div className="space-y-3">
        <label className="block">
          <span className={LABEL}>Round</span>
          <input value={f.round} onChange={set("round")} required placeholder="e.g. Round 1 – HR" className={`${INPUT} mt-1`} list="careers-rounds" />
          <datalist id="careers-rounds">
            <option value="Phone screen" />
            <option value="Round 1 – HR" />
            <option value="Round 2 – Hiring manager" />
            <option value="Portfolio review" />
            <option value="Trial day" />
            <option value="Final – Founders" />
          </datalist>
        </label>

        <p className={STEP}>1 · Interviewer</p>
        <InterviewerSelect list={interviewers} email={f.interviewer_email} onPick={(r) => { setF({ ...f, interviewer: r.name, interviewer_email: r.email || "", duration_min: r.slot_min, scheduled_at: "" }); setManual(false); setAvail(null); }} />
        {(!interviewers.length || !f.interviewer_email || manualWho) ? (
          <>
            <label className="block"><span className={LABEL}>Interviewer name(s)</span><input value={f.interviewer || ""} onChange={set("interviewer")} className={`${INPUT} mt-1`} /></label>
            <label className="block"><span className={LABEL}>Interviewer email (gets the invite)</span><input type="email" value={f.interviewer_email || ""} onChange={set("interviewer_email")} className={`${INPUT} mt-1`} /></label>
          </>
        ) : (
          <p className="text-xs text-ink/60 -mt-1">Invite goes to {f.interviewer_email}. <button type="button" onClick={() => setManualWho(true)} className="text-jade-700 font-semibold hover:underline">Edit</button></p>
        )}

        <p className={STEP}>2 · When</p>
        <div hidden={manual}><SlotPicker email={f.interviewer_email} name={f.interviewer} value={f.scheduled_at} onLoaded={setHasSlots} onPick={(slot, dur) => { setF({ ...f, scheduled_at: slot, duration_min: dur || f.duration_min }); setAvail(null); }} /></div>
        {!manual && hasSlots && (
          <div className={`rounded-sm px-3 py-2 text-sm ${f.scheduled_at ? "bg-jade-600/10 text-ink" : "bg-ink/5 text-ink/60"}`}>
            {f.scheduled_at ? <>Selected: <strong className="font-nums">{formatDateTime(f.scheduled_at)}</strong> · {f.duration_min} min</> : "Pick a day, then a time."}
          </div>
        )}
        {(manual || !hasSlots) ? (
          <>
            <label className="block">
              <span className={LABEL}>Date</span>
              <input type="date" aria-label="Interview date" value={(f.scheduled_at || "").slice(0, 10)} onChange={(e) => setF({ ...f, scheduled_at: e.target.value ? `${e.target.value}T${(f.scheduled_at || "").slice(11, 16) || "11:00"}` : "" })} className={`${INPUT} mt-1`} />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block">
                <span className={LABEL}>Time (IST)</span>
                <input type="time" aria-label="Interview time" step="300" value={(f.scheduled_at || "").slice(11, 16)} onChange={(e) => setF({ ...f, scheduled_at: e.target.value ? `${(f.scheduled_at || "").slice(0, 10) || new Date(Date.now() + 330 * 60000).toISOString().slice(0, 10)}T${e.target.value}` : f.scheduled_at })} className={`${INPUT} mt-1`} />
              </label>
              <label className="block">
                <span className={LABEL}>Duration (min)</span>
                <input type="number" min="10" max="480" step="5" value={f.duration_min || 30} onChange={set("duration_min")} className={`${INPUT} mt-1`} />
              </label>
            </div>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
              {f.interviewer_email && <button type="button" onClick={nextFree} className="font-semibold text-jade-700 hover:underline">Fill next free time</button>}
              <button type="button" disabled={!f.scheduled_at || checking} onClick={checkAvail} className="font-semibold text-jade-700 hover:underline disabled:opacity-40">{checking ? "Checking…" : "Check interviewer is free"}</button>
              {hasSlots && <button type="button" onClick={() => { setManual(false); setF({ ...f, scheduled_at: "" }); }} className="text-ink/60 hover:text-ink hover:underline">Back to open slots</button>}
            </div>
            {avail && <p className={`text-xs ${avail.bad ? "text-rust-500" : "text-jade-700"}`}>{avail.text}</p>}
          </>
        ) : (
          <button type="button" onClick={() => { setManual(true); setF({ ...f, scheduled_at: "" }); }} className="text-xs text-ink/60 hover:text-ink hover:underline">None of these work? Enter a different date & time</button>
        )}

        <p className={STEP}>3 · Where</p>
        <label className="block">
          <span className={LABEL}>Mode</span>
          <select value={f.mode || ""} onChange={set("mode")} className={`${INPUT} mt-1`}>
            {INTERVIEW_MODES.map((m) => <option key={m}>{m}</option>)}
          </select>
        </label>
        <label className="block">
          <span className={LABEL}>{f.mode === "Video call" ? "Meeting link (optional)" : f.mode === "Phone" ? "Phone number / note" : "Venue"}</span>
          <input value={f.location || ""} onChange={set("location")} placeholder={f.mode === "Video call" ? "Leave blank: a Google Meet link is created" : f.mode === "Phone" ? "Who calls whom" : "e.g. Madhu Estate studio"} className={`${INPUT} mt-1`} />
        </label>

        <label className="flex items-start gap-2 text-xs text-ink/80 pt-1">
          <input type="checkbox" className="mt-0.5" checked={f.send_emails !== 0} onChange={(e) => setF({ ...f, send_emails: e.target.checked ? 1 : 0 })} />
          <span>Email the invite from careers@ to the candidate and interviewer (plus reminders 24h and 2h before)</span>
        </label>
      </div>
      {full && (
        <>
          <div className="grid grid-cols-2 gap-4">
            <label className="block">
              <span className={LABEL}>Status</span>
              <select value={f.status} onChange={set("status")} className={`${INPUT} mt-1`}>
                {INTERVIEW_STATUSES.map((s) => <option key={s}>{s}</option>)}
              </select>
            </label>
            <label className="block">
              <span className={LABEL}>Recommendation</span>
              <select value={f.recommendation || ""} onChange={set("recommendation")} className={`${INPUT} mt-1`}>
                <option value="">—</option>
                {RECOMMENDATIONS.map((s) => <option key={s}>{s}</option>)}
              </select>
            </label>
          </div>
          <div>
            <span className={LABEL}>Rating</span>
            <div className="mt-1"><Stars value={f.rating} onChange={(rating) => setF({ ...f, rating })} /></div>
          </div>
          <label className="block">
            <span className={LABEL}>Feedback</span>
            <textarea rows={4} value={f.feedback || ""} onChange={set("feedback")} className={`${INPUT} mt-1`} />
          </label>
        </>
      )}
      <div className="flex gap-2">
        <button type="submit" disabled={saving || !f.round.trim() || needsTime} title={needsTime ? "Pick a time first" : undefined} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold bg-jade-600 text-white hover:bg-jade-700 disabled:opacity-40">
          {saving ? "Saving…" : submitLabel}
        </button>
        {onCancel && <button type="button" onClick={onCancel} className="px-3 py-1.5 rounded-sm text-xs text-ink/70 hover:text-ink">Cancel</button>}
      </div>
    </form>
  );
}

const MAIL_TONE = { sent: "text-jade-700", pending: "text-ochre-700", draft: "text-ochre-700", failed: "text-rust-500", skipped: "text-ink/50", discarded: "text-ink/50" };
const KIND = { shortlisted: "Shortlisted: interview times (second mail)", offer: "Interview times offered", offer_nudge: "Reminder to pick a time", prep: "Interviewer brief", assign_reminder: "Assignment reminder", assign_closed: "Assignment window closed", digest: "Weekly digest", ack: "Thank-you for applying", received: "Assignment received", offered: "Offer", hired: "Welcome to JADE", rejected: "Application update (decline)", reply: "Reply", invite: "Invitation", reschedule: "Reschedule notice", cancel: "Cancellation", reminder24: "24h reminder", reminder2: "2h reminder" };

export function EmailsCard({ emails = [], onChange }) {
  const [status, setStatus] = useState(null);
  useEffect(() => { api.get("/api/careers/mail/status").then(({ data }) => setStatus(data)).catch(() => {}); }, [emails.length]);
  const retry = async (id) => { await api.post(`/api/careers/mail/${id}/retry`, {}); await onChange(); };
  const [draft, setDraft] = useState(null); // { id, subject, note, html, to }
  const [busy, setBusy] = useState(false);
  const [sl, setSl] = useState(null); // shortlist form: { id, f }
  const [slErr, setSlErr] = useState("");
  const [slBusy, setSlBusy] = useState(false);
  const [slAvail, setSlAvail] = useState(null);
  const openShortlist = (id) => { setSlErr(""); setSlAvail(null); setSl({ id, f: { round: "Round 1 – HR", mode: "Video call", duration_min: 30, interviewer: "", interviewer_email: "", note: "", slots: ["", ""], auto_slots: false } }); };
  const slSet = (k) => (e) => setSl({ ...sl, f: { ...sl.f, [k]: e.target.value } });
  const interviewers = useInterviewers();
  const slSuggest = async () => { setSlErr(""); try { setSl({ ...sl, f: { ...sl.f, slots: await suggestTimes(sl.f.interviewer_email, sl.f.duration_min, 3) } }); setSlAvail(null); } catch (e) { setSlErr(e?.response?.data?.detail || "Could not suggest times"); } };
  const slFilled = sl ? sl.f.slots.filter(Boolean) : [];
  const slCheck = async () => {
    setSlAvail({ text: "Checking…" });
    try {
      const res = await Promise.all(slFilled.map((start) => api.post("/api/careers/calendar/check", { emails: sl.f.interviewer_email ? [sl.f.interviewer_email] : [], start, duration_min: sl.f.duration_min }).then((r) => ({ start, ...r.data }))));
      const bad = res.flatMap((r) => [...(r.internal || []).map((x) => `${formatDateTime(r.start)}: ${x.email} already has "${x.round}"`), ...(r.calendar || []).filter((c) => c.busy).map((c) => `${formatDateTime(r.start)}: ${c.email} is busy on their calendar`)]);
      setSlAvail(bad.length ? { bad: true, text: bad.join(" · ") } : { text: !sl.f.interviewer_email ? "No interviewer email entered, nothing to check." : "Interviewer looks free at all of these times." });
    } catch (e) { setSlAvail({ bad: true, text: e?.response?.data?.detail || "Could not check" }); }
  };
  const slSend = async () => {
    if (!confirm("Send the interview-times email to the candidate from careers@jadecouture.com now?")) return;
    setSlBusy(true); setSlErr("");
    try { await api.post(`/api/careers/mail/${sl.id}/send-shortlist`, { ...sl.f, slots: sl.f.auto_slots ? [] : slFilled }); setSl(null); await onChange(); }
    catch (e) { setSlErr(e?.response?.data?.detail || "Could not send"); } finally { setSlBusy(false); }
  };
  const openDraft = async (id) => { const { data } = await api.get(`/api/careers/mail/${id}`); setDraft({ id, subject: data.subject, note: data.payload?.note || "", html: data.body_html, to: data.to_email }); };
  const refreshPreview = async () => { setBusy(true); try { await api.put(`/api/careers/mail/${draft.id}/draft`, { subject: draft.subject, note: draft.note }); await openDraft(draft.id); } finally { setBusy(false); } };
  const sendDraft = async () => {
    if (!confirm(`Send this email to ${draft.to} from careers@jadecouture.com now?`)) return;
    setBusy(true);
    try { await api.put(`/api/careers/mail/${draft.id}/draft`, { subject: draft.subject, note: draft.note }); await api.post(`/api/careers/mail/${draft.id}/send`, {}); setDraft(null); await onChange(); }
    catch (e) { alert(e?.response?.data?.detail || "Could not send"); } finally { setBusy(false); }
  };
  const discard = async (id) => { if (!confirm("Discard this draft? Nothing will be sent.")) return; await api.delete(`/api/careers/mail/${id}/draft`); setDraft(null); await onChange(); };
  if (!emails.length && status?.configured !== false) return null;
  return (
    <Card title={`Emails (${emails.length})`}>
      {status && !status.configured && (
        <p className="text-xs text-ochre-700 mb-2">Sending from {status.sender} is not connected yet. Emails are queued and go out automatically once the mailbox credentials are added.</p>
      )}
      <ul className="space-y-2">
        {emails.map((m) => (
          <li key={m.id} className="text-xs">
            <p className="text-ink">{KIND[m.kind] || m.kind} <span className={`font-semibold ${MAIL_TONE[m.status] || ""}`}>· {m.status}</span></p>
            <p className="text-ink/50 font-nums">{m.sent_at || m.created_at}{m.error ? ` · ${m.error}` : ""}</p>
            {(m.status === "failed" || m.status === "skipped") && <button type="button" onClick={() => retry(m.id)} className="text-jade-700 font-semibold hover:underline">Retry</button>}
            {m.status === "draft" && (
              <p className="mt-0.5">
                <span className="text-ink/60">Not sent yet. </span>
                <button type="button" onClick={() => (m.kind === "shortlisted" ? openShortlist(m.id) : openDraft(m.id))} className="text-jade-700 font-semibold hover:underline">{m.kind === "shortlisted" ? "Add interview times & send" : "Review & send"}</button>
                <button type="button" onClick={() => discard(m.id)} className="ml-3 text-rust-500 hover:underline">Discard</button>
              </p>
            )}
          </li>
        ))}
      </ul>
      {sl && (
        <div className="fixed inset-0 z-50 bg-ink/50 flex items-center justify-center p-3" onClick={() => !slBusy && setSl(null)}>
          <div className="bg-paper rounded-sm shadow-card w-full max-w-xl max-h-[92vh] overflow-y-auto p-4" onClick={(e) => e.stopPropagation()}>
            <p className="text-[11px] font-semibold text-ink/50 mb-1">Second mail: interview times</p>
            <p className="text-xs text-ink/70 mb-3">The candidate gets one email with a button for each time. They tap one, confirm, and the interview is booked (Meet link for video calls). The interviewer receives the invite and a brief.</p>
            <div className="grid grid-cols-2 gap-4">
              <label className="block col-span-2"><span className={LABEL}>Round</span><input value={sl.f.round} onChange={slSet("round")} className={`${INPUT} mt-1`} list="careers-rounds" /></label>
              <label className="block"><span className={LABEL}>Mode</span><select value={sl.f.mode} onChange={slSet("mode")} className={`${INPUT} mt-1`}>{INTERVIEW_MODES.map((m) => <option key={m}>{m}</option>)}</select></label>
              <label className="block"><span className={LABEL}>Duration (min)</span><input type="number" min="10" max="480" step="5" value={sl.f.duration_min} onChange={slSet("duration_min")} className={`${INPUT} mt-1`} /></label>
              <InterviewerSelect list={interviewers} email={sl.f.interviewer_email} onPick={(r) => setSl({ ...sl, f: { ...sl.f, interviewer: r.name, interviewer_email: r.email || "", duration_min: r.slot_min } })} />
              <label className="block"><span className={LABEL}>Interviewer</span><input value={sl.f.interviewer} onChange={slSet("interviewer")} className={`${INPUT} mt-1`} /></label>
              <label className="block"><span className={LABEL}>Interviewer email (gets invite + brief)</span><input type="email" value={sl.f.interviewer_email} onChange={slSet("interviewer_email")} className={`${INPUT} mt-1`} /></label>
            </div>
            <label className="flex items-start gap-2 text-xs text-ink/80 mt-3">
              <input type="checkbox" className="mt-0.5" checked={sl.f.auto_slots} disabled={!sl.f.interviewer_email} onChange={(e) => setSl({ ...sl, f: { ...sl.f, auto_slots: e.target.checked } })} />
              <span>Let the candidate pick from this interviewer's own open slots (up to 6, spread over different days). {!sl.f.interviewer_email && "Choose an interviewer first."}</span>
            </label>
            <div className={`mt-3 ${sl.f.auto_slots ? "hidden" : ""}`}>
              <span className={LABEL}>Times to offer (1–6, <abbr className="acr">IST</abbr>)</span>
              {sl.f.slots.map((v, i) => (
                <div key={i} className="flex gap-2 mt-1.5">
                  <input type="datetime-local" aria-label={`Interview time ${i + 1}`} value={v} onChange={(e) => setSl({ ...sl, f: { ...sl.f, slots: sl.f.slots.map((x, j) => (j === i ? e.target.value : x)) } })} className={INPUT} />
                  {sl.f.slots.length > 1 && <button type="button" onClick={() => setSl({ ...sl, f: { ...sl.f, slots: sl.f.slots.filter((_, j) => j !== i) } })} className="text-xs text-rust-500 px-1">✕</button>}
                </div>
              ))}
              <div className="flex gap-4 mt-2 text-xs">
                <button type="button" onClick={slSuggest} className="text-jade-700 font-semibold hover:underline">Suggest times</button>
                {sl.f.slots.length < 6 && <button type="button" onClick={() => setSl({ ...sl, f: { ...sl.f, slots: [...sl.f.slots, ""] } })} className="text-jade-700 font-semibold hover:underline">+ Add another time</button>}
                <button type="button" disabled={!slFilled.length} onClick={slCheck} className="text-jade-700 font-semibold hover:underline disabled:opacity-40">Check interviewer availability</button>
              </div>
              {slAvail && <p className={`text-[11px] mt-1 ${slAvail.bad ? "text-rust-500" : "text-jade-700"}`}>{slAvail.text}</p>}
            </div>
            <label className="block mt-3"><span className={LABEL}>Personal note (optional)</span><textarea rows={2} value={sl.f.note} onChange={slSet("note")} className={`${INPUT} mt-1`} /></label>
            {slErr && <p className="text-xs text-rust-500 mt-2">{slErr}</p>}
            <div className="flex gap-2 mt-3">
              <button type="button" disabled={slBusy} onClick={() => discard(sl.id).then(() => setSl(null))} className="mr-auto px-3 py-1.5 rounded-sm text-xs text-rust-500 hover:underline">Discard draft</button>
              <button type="button" disabled={slBusy || (!sl.f.auto_slots && !slFilled.length) || !sl.f.round.trim()} onClick={slSend} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold bg-jade-600 text-white hover:bg-jade-700 disabled:opacity-40">{slBusy ? "Sending…" : "Send interview times"}</button>
              <button type="button" disabled={slBusy} onClick={() => setSl(null)} className="px-3 py-1.5 rounded-sm text-xs text-ink/70 hover:text-ink">Close</button>
            </div>
          </div>
        </div>
      )}
      {draft && (
        <div className="fixed inset-0 z-50 bg-ink/50 flex items-center justify-center p-3" onClick={() => !busy && setDraft(null)}>
          <div className="bg-paper rounded-sm shadow-card w-full max-w-3xl max-h-[92vh] overflow-y-auto p-4" onClick={(e) => e.stopPropagation()}>
            <p className="text-[11px] font-semibold text-ink/50 mb-2">Review email to {draft.to}</p>
            <label className="block mb-2"><span className={LABEL}>Subject</span><input value={draft.subject} onChange={(e) => setDraft({ ...draft, subject: e.target.value })} className={`${INPUT} mt-1`} /></label>
            <label className="block mb-2"><span className={LABEL}>Personal note (optional, shown inside the email)</span><textarea rows={3} value={draft.note} onChange={(e) => setDraft({ ...draft, note: e.target.value })} className={`${INPUT} mt-1`} placeholder="e.g. We loved your portfolio." /></label>
            <button type="button" disabled={busy} onClick={refreshPreview} className="mb-2 text-xs font-semibold text-jade-700 hover:underline">Update preview</button>
            <iframe title="Email preview" sandbox="" srcDoc={draft.html} className="w-full h-[52vh] border border-ink/10 rounded-sm bg-white" />
            <div className="flex gap-2 mt-3">
              <button type="button" disabled={busy} onClick={() => discard(draft.id)} className="mr-auto px-3 py-1.5 rounded-sm text-xs text-rust-500 hover:underline">Discard draft</button>
              <button type="button" disabled={busy} onClick={sendDraft} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold bg-jade-600 text-white hover:bg-jade-700 disabled:opacity-40">{busy ? "Working…" : "Send from careers@"}</button>
              <button type="button" disabled={busy} onClick={() => setDraft(null)} className="px-3 py-1.5 rounded-sm text-xs text-ink/70 hover:text-ink">Close</button>
            </div>
          </div>
        </div>
      )}
    </Card>
  );
}

export function InterviewsCard({ applicationId, interviews, onChange, candidate = {} }) {
  const [adding, setAdding] = useState(false);
  const [editingId, setEditingId] = useState(null);

  const create = async (f) => {
    await api.post(`/api/careers/applications/${applicationId}/interviews`, f);
    setAdding(false);
    await onChange();
  };
  const update = async (id, f) => {
    await api.put(`/api/careers/interviews/${id}`, f);
    setEditingId(null);
    await onChange();
  };
  const remove = async (id) => {
    if (!confirm("Remove this interview?")) return;
    await api.delete(`/api/careers/interviews/${id}`);
    await onChange();
  };

  return (
    <Card title={`Interviews (${interviews.length})`}>
      <div className="space-y-4">
        {interviews.map((i) =>
          editingId === i.id ? (
            <div key={i.id} className="border border-ink/10 rounded-sm p-3">
              <InterviewForm initial={i} full submitLabel="Save interview" onSubmit={(f) => update(i.id, f)} onCancel={() => setEditingId(null)} />
            </div>
          ) : (
            <div key={i.id} className="border border-ink/10 rounded-sm p-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <p className="text-sm font-medium text-ink">{i.round}</p>
                  <p className="text-xs text-ink/60 font-nums">
                    {i.scheduled_at ? formatDateTime(i.scheduled_at) : "Time not set"}
                    {i.duration_min ? ` · ${i.duration_min} min` : ""}
                    {i.mode ? ` · ${i.mode}` : ""}
                    {i.interviewer ? ` · ${i.interviewer}` : ""}
                  </p>
                  {i.location && <p className="text-xs text-ink/50 break-all">{i.location}</p>}
                </div>
                <StampBadge status={INTERVIEW_TONE[i.status]}>{i.status}</StampBadge>
              </div>
              {(i.rating || i.recommendation) && (
                <p className="text-xs mt-2 text-ink/80">
                  {i.rating ? <span className="text-ochre-700 font-nums">{"★".repeat(i.rating)}{"☆".repeat(5 - i.rating)}</span> : null}
                  {i.recommendation ? <span className="ml-2 font-semibold">{i.recommendation}</span> : null}
                </p>
              )}
              {i.feedback && <p className="text-xs text-ink/75 mt-1.5 whitespace-pre-wrap">{i.feedback}</p>}
              {(i.status === "No-show" || (i.status === "Scheduled" && interviewMissedWindow(i.scheduled_at))) && (
                <CareersNoShow interview={i} name={candidate.full_name} phone={candidate.phone} noShow={i.status === "No-show"} onDone={onChange} />
              )}
              <div className="flex gap-4 mt-2 text-xs">
                <button type="button" onClick={() => setEditingId(i.id)} className="text-jade-700 font-semibold hover:underline">
                  {i.status === "Scheduled" ? "Add feedback / edit" : "Edit"}
                </button>
                <button type="button" onClick={() => remove(i.id)} className="text-rust-500 hover:underline">Remove</button>
              </div>
            </div>
          )
        )}
      </div>
      {adding ? (
        <div className="mt-3 border border-ink/10 rounded-sm p-3">
          <InterviewForm submitLabel="Schedule interview" onSubmit={create} onCancel={() => setAdding(false)} />
          <p className="text-[11px] text-ink/50 mt-2">Scheduling moves a New / Shortlisted / Auto-Rejected applicant to Interviewing. The candidate is emailed the invite automatically unless unticked.</p>
        </div>
      ) : (
        <button type="button" onClick={() => setAdding(true)} className="mt-3 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold border border-jade-500/40 text-jade-700 hover:bg-jade-500/10">
          + Schedule interview
        </button>
      )}
    </Card>
  );
}

// Interviewer dropdown: active reporting managers and store managers (from the employee records), merged with the
// availability each of them has set up (Careers -> Interview Slots / "My interview availability"). Anyone with availability
// but not in the employee list (e.g. a shared default) is kept too.
function useInterviewers() {
  const [list, setList] = useState([]);
  useEffect(() => {
    Promise.all([
      api.get("/api/careers/interviewers").then(({ data }) => data).catch(() => []),
      api.get("/api/careers/availability").then(({ data }) => data).catch(() => []),
    ]).then(([people, all]) => {
      const avail = all.filter((x) => x.active);
      const byEmail = new Map(avail.filter((x) => x.email).map((x) => [x.email.toLowerCase(), x]));
      const paused = new Set(all.filter((x) => !x.active && x.email).map((x) => x.email.toLowerCase()));
      const merged = people.map((p) => {
        const v = byEmail.get(p.email);
        return { id: `e:${p.id}`, name: p.name, email: p.email, slot_min: v?.slot_min || 30, has_availability: !!v, paused: !v && paused.has(p.email), note: [p.designation, p.reason].filter(Boolean).join(", ") };
      });
      const seen = new Set(merged.map((m) => m.email));
      const names = new Set(merged.map((m) => m.name.trim().toLowerCase()));
      // A shared default (no email) is listed once; an unlinked row named after a listed interviewer is not a second person.
      for (const v of avail) if (v.email ? !seen.has(v.email.toLowerCase()) : !names.has(v.name.trim().toLowerCase())) merged.push({ id: `a:${v.id}`, name: v.name, email: v.email || "", slot_min: v.slot_min, has_availability: true, note: v.email ? "" : "shared default" });
      setList(merged);
    });
  }, []);
  return list;
}
// The chosen interviewer's own open slots (Careers -> Interview Slots), as day + time buttons: pick one and press
// Schedule. Booked interviews, the gap between them and blocked dates are already left out by the server.
function SlotPicker({ email, name, value, onPick, onLoaded }) {
  const [state, setState] = useState(() => ({ loading: !!email }));
  const [day, setDay] = useState("");
  const [horizon, setHorizon] = useState(14); // HR can look 2 weeks ahead by default, and further on request
  useEffect(() => { setHorizon(14); }, [email]);
  useEffect(() => {
    onLoaded(false);
    if (!email) { setState({ loading: false }); return undefined; }
    let live = true;
    setState({ loading: true });
    api.get("/api/careers/availability/open", { params: { email, days: horizon } })
      .then(({ data }) => {
        if (!live) return;
        const days = Object.keys(data.by_day || {}).sort();
        setState({ data }); onLoaded(days.length > 0);
        setDay(days.includes((value || "").slice(0, 10)) ? value.slice(0, 10) : days[0] || "");
      })
      .catch((e) => live && setState({ error: e?.response?.data?.detail || "No interview slots are set up for this interviewer." }));
    return () => { live = false; };
  }, [email, horizon]);
  if (!email) return <p className="text-xs text-ink/60">Pick the interviewer to see their open slots.</p>;
  if (state.loading) return <p className="text-xs text-ink/60">Loading {name || email}'s open slots…</p>;
  if (state.error) return <p className="text-xs text-ochre-700">{state.error} Enter the date and time below.</p>;
  const byDay = state.data?.by_day || {};
  const days = Object.keys(byDay).sort();
  if (!days.length) return (
    <p className="text-xs text-ochre-700">{name || email} has no open slots in the next {horizon} days. {horizon < 60 ? <button type="button" onClick={() => setHorizon(60)} className="underline">Look further ahead</button> : null} Or enter the date and time below, or add dates under Careers → Interview Slots.</p>
  );
  const dayLabel = (d) => { const t = new Date(`${d}T00:00:00Z`); return { dow: t.toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" }), dm: t.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }) }; };
  const t12 = (hm) => { const [h, m] = hm.split(":").map(Number); return `${((h + 11) % 12) + 1}:${String(m).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}`; };
  return (
    <div>
      <span className={LABEL}>{state.data.interviewer}'s open slots (IST)</span>
      <div className="grid grid-cols-4 gap-1.5 mt-1.5">
        {days.map((d) => { const l = dayLabel(d); const on = d === day; return (
          <button key={d} type="button" onClick={() => setDay(d)} aria-pressed={on} className={`py-1.5 rounded-sm border text-center leading-tight ${on ? "border-jade-600 bg-jade-600 text-white" : "border-ink/15 bg-paper hover:border-jade-600"}`}>
            <span className="block text-[10px] uppercase tracking-wider opacity-80">{l.dow}</span><span className="block text-sm font-semibold font-nums whitespace-nowrap">{l.dm}</span>
          </button>
        ); })}
      </div>
      {horizon < 60 ? (
        <button type="button" onClick={() => setHorizon(horizon < 30 ? 30 : 60)} className="mt-1.5 text-xs text-ink/60 hover:text-ink hover:underline">Showing the next {horizon} days. Show later dates</button>
      ) : <p className="mt-1.5 text-xs text-ink/50">Showing the next 60 days.</p>}
      <div className="grid grid-cols-3 gap-1.5 mt-2">
        {(byDay[day] || []).map((slot) => { const on = slot === value; return (
          <button key={slot} type="button" onClick={() => onPick(slot, state.data?.slot_min)} aria-pressed={on} className={`py-1.5 rounded-sm border text-sm font-nums whitespace-nowrap ${on ? "border-jade-600 bg-jade-600 text-white font-semibold" : "border-ink/15 bg-paper hover:border-jade-600"}`}>{t12(slot.slice(11, 16))}</button>
        ); })}
      </div>
    </div>
  );
}

function InterviewerSelect({ list, email, onPick }) {
  if (!list.length) return null;
  const cur = list.find((x) => x.email && x.email.toLowerCase() === (email || "").toLowerCase());
  return (
    <label className="block col-span-2">
      <span className={LABEL}>Interviewer (reporting managers & store managers)</span>
      <select value={cur ? cur.id : ""} onChange={(e) => { const r = list.find((x) => x.id === e.target.value); if (r) onPick(r); }} className={`${INPUT} mt-1`}>
        <option value="">Choose, or type below…</option>
        {list.map((x) => <option key={x.id} value={x.id}>{x.name}{x.note ? ` - ${x.note}` : ""}{x.has_availability ? "" : x.paused ? " (slots paused)" : " (no slots set up yet)"}</option>)}
      </select>
    </label>
  );
}
async function suggestTimes(email, duration, count) {
  const { data } = await api.post("/api/careers/availability/suggest", { interviewer_email: email || null, duration_min: duration, count });
  return data.slots;
}
const OFFER_TONE = { open: "text-ochre-700", booked: "text-jade-700", expired: "text-ink/50", cancelled: "text-ink/50" };
const fmtSlot = (s) => (s ? formatDateTime(s) : "");

// HR proposes up to 6 times; the candidate gets a private link and picks one (see the Scheduler Agent).
export function OffersCard({ applicationId, onChange }) {
  const [offers, setOffers] = useState([]);
  const [adding, setAdding] = useState(false);
  const [f, setF] = useState({ round: "", mode: "Video call", duration_min: 30, interviewer: "", interviewer_email: "", note: "", slots: ["", ""], auto_slots: false });
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const [avail, setAvail] = useState(null);
  const interviewers = useInterviewers();
  const suggest = async () => { setErr(""); try { setF({ ...f, slots: await suggestTimes(f.interviewer_email, f.duration_min, 3) }); setAvail(null); } catch (e) { setErr(e?.response?.data?.detail || "Could not suggest times"); } };
  const load = () => api.get(`/api/careers/applications/${applicationId}/offers`).then(({ data }) => setOffers(data)).catch(() => {});
  useEffect(() => { load(); }, [applicationId]);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const setSlot = (i, v) => setF({ ...f, slots: f.slots.map((x, j) => (j === i ? v : x)) });
  const filled = f.slots.filter(Boolean);

  const check = async () => {
    setAvail({ text: "Checking…" });
    try {
      const res = await Promise.all(filled.map((start) => api.post("/api/careers/calendar/check", { emails: f.interviewer_email ? [f.interviewer_email] : [], start, duration_min: f.duration_min }).then((r) => ({ start, ...r.data }))));
      const bad = res.flatMap((r) => [...(r.internal || []).map((x) => `${fmtSlot(r.start)}: ${x.email} already has "${x.round}"`), ...(r.calendar || []).filter((c) => c.busy).map((c) => `${fmtSlot(r.start)}: ${c.email} is busy on their calendar`)]);
      setAvail(bad.length ? { bad: true, text: bad.join(" · ") } : { text: !f.interviewer_email ? "No interviewer email entered, nothing to check." : "Interviewer looks free at all of these times." });
    } catch (e) { setAvail({ bad: true, text: e?.response?.data?.detail || "Could not check" }); }
  };
  const submit = async (e) => {
    e.preventDefault(); setErr(""); setSaving(true);
    try { await api.post(`/api/careers/applications/${applicationId}/offers`, { ...f, slots: f.auto_slots ? [] : filled }); setAdding(false); setAvail(null); setF({ ...f, slots: ["", ""], note: "" }); await load(); await onChange?.(); }
    catch (e2) { setErr(e2?.response?.data?.detail || "Could not create the offer"); } finally { setSaving(false); }
  };
  const act = async (path, confirmText) => { if (confirmText && !confirm(confirmText)) return; try { await api.post(path, {}); } catch (e) { alert(e?.response?.data?.detail || "Failed"); } await load(); await onChange?.(); };
  const copy = (t) => navigator.clipboard?.writeText(t);

  return (
    <Card title="Offer times to the candidate">
      <ul className="space-y-2">
        {offers.map((o) => (
          <li key={o.id} className="border border-ink/10 rounded-sm p-3 text-xs">
            <p className="text-ink font-medium">{o.round} <span className={`font-semibold ${OFFER_TONE[o.status] || ""}`}>· {o.status}</span></p>
            <p className="text-ink/60 font-nums mt-0.5">{o.status === "booked" ? `Chose ${fmtSlot(o.chosen_slot)}` : o.slots.map(fmtSlot).join("  ·  ")}</p>
            {o.status === "open" && (
              <p className="mt-1.5 flex gap-4 flex-wrap">
                <button type="button" onClick={() => copy(o.link)} className="text-jade-700 font-semibold hover:underline">Copy link</button>
                <button type="button" onClick={() => act(`/api/careers/offers/${o.id}/resend`)} className="text-jade-700 hover:underline">Resend email</button>
                <button type="button" onClick={() => act(`/api/careers/offers/${o.id}/cancel`, "Withdraw this offer?")} className="text-rust-500 hover:underline">Withdraw</button>
              </p>
            )}
          </li>
        ))}
      </ul>
      {adding ? (
        <form onSubmit={submit} className="mt-3 border border-ink/10 rounded-sm p-3 space-y-4">
          <div className="grid grid-cols-2 gap-4">
            <label className="block col-span-2"><span className={LABEL}>Round</span><input required value={f.round} onChange={set("round")} className={`${INPUT} mt-1`} list="careers-rounds" placeholder="e.g. Round 1 – HR" /></label>
            <label className="block"><span className={LABEL}>Mode</span><select value={f.mode} onChange={set("mode")} className={`${INPUT} mt-1`}>{INTERVIEW_MODES.map((m) => <option key={m}>{m}</option>)}</select></label>
            <label className="block"><span className={LABEL}>Duration (min)</span><input type="number" min="10" max="480" step="5" value={f.duration_min} onChange={set("duration_min")} className={`${INPUT} mt-1`} /></label>
            <InterviewerSelect list={interviewers} email={f.interviewer_email} onPick={(r) => setF({ ...f, interviewer: r.name, interviewer_email: r.email || "", duration_min: r.slot_min })} />
            <label className="block"><span className={LABEL}>Interviewer</span><input value={f.interviewer} onChange={set("interviewer")} className={`${INPUT} mt-1`} /></label>
            <label className="block"><span className={LABEL}>Interviewer email (gets the invite + brief)</span><input type="email" value={f.interviewer_email} onChange={set("interviewer_email")} className={`${INPUT} mt-1`} /></label>
          </div>
          <label className="flex items-start gap-2 text-xs text-ink/80">
            <input type="checkbox" className="mt-0.5" checked={f.auto_slots} disabled={!f.interviewer_email} onChange={(e) => setF({ ...f, auto_slots: e.target.checked })} />
            <span>Let the candidate pick from this interviewer's own open slots (up to 6, spread over different days, from the availability they manage themselves). {!f.interviewer_email && "Choose an interviewer first."}</span>
          </label>
          <div className={f.auto_slots ? "hidden" : ""}>
            <span className={LABEL}>Times to offer (1–6, <abbr className="acr">IST</abbr>)</span>
            {f.slots.map((v, i) => (
              <div key={i} className="flex gap-2 mt-1.5">
                <input type="datetime-local" aria-label={`Offered time ${i + 1}`} value={v} onChange={(e) => setSlot(i, e.target.value)} className={INPUT} />
                {f.slots.length > 1 && <button type="button" onClick={() => setF({ ...f, slots: f.slots.filter((_, j) => j !== i) })} className="text-xs text-rust-500 px-1">✕</button>}
              </div>
            ))}
            <div className="flex gap-4 mt-2 text-xs">
              <button type="button" onClick={suggest} className="text-jade-700 font-semibold hover:underline">Suggest times</button>
              {f.slots.length < 6 && <button type="button" onClick={() => setF({ ...f, slots: [...f.slots, ""] })} className="text-jade-700 font-semibold hover:underline">+ Add another time</button>}
              <button type="button" disabled={!filled.length} onClick={check} className="text-jade-700 font-semibold hover:underline disabled:opacity-40">Check interviewer availability</button>
            </div>
            {avail && <p className={`text-[11px] mt-1 ${avail.bad ? "text-rust-500" : "text-jade-700"}`}>{avail.text}</p>}
          </div>
          <label className="block"><span className={LABEL}>Personal note (optional)</span><textarea rows={2} value={f.note} onChange={set("note")} className={`${INPUT} mt-1`} /></label>
          {err && <p className="text-xs text-rust-500">{err}</p>}
          <div className="flex gap-2">
            <button type="submit" disabled={saving || (!f.auto_slots && !filled.length) || !f.round.trim()} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold bg-jade-600 text-white hover:bg-jade-700 disabled:opacity-40">{saving ? "Saving…" : "Send times to candidate"}</button>
            <button type="button" onClick={() => setAdding(false)} className="px-3 py-1.5 rounded-sm text-xs text-ink/70 hover:text-ink">Cancel</button>
          </div>
          <p className="text-[11px] text-ink/50">The candidate gets an email with a button for each time; tapping one and confirming books the interview automatically (Meet link for video calls), and the interviewer gets a brief. If interview emails are switched off, copy the link and share it yourself.</p>
        </form>
      ) : (
        <button type="button" onClick={() => setAdding(true)} className="mt-3 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold border border-jade-500/40 text-jade-700 hover:bg-jade-500/10">+ Offer times</button>
      )}
    </Card>
  );
}

function eventLine(e) {
  if (e.type === "applied") return "Applied";
  if (e.type === "status") return `${e.from_status || "—"} → ${e.to_status}`;
  return e.detail || e.type;
}

export function HistoryCard({ events }) {
  return (
    <Card title="History">
      {events.length === 0 ? (
        <p className="text-sm text-ink/60">No changes logged yet (history starts from 21 Oct 2026).</p>
      ) : (
        <ol className="space-y-2.5">
          {events.map((e) => (
            <li key={e.id} className="text-xs">
              <p className="text-ink">{eventLine(e)}</p>
              {e.type !== "interview" && e.detail && <p className="text-ink/55">{e.detail}</p>}
              <p className="text-ink/45 font-nums">{e.actor} · {formatDateTime(utcToDate(e.created_at))}</p>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}
