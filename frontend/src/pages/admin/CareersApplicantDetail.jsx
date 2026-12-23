import MidTruncate from "../../components/MidTruncate.jsx";
import { Check, FileText, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { Link } from "react-router-dom";
import { useAuth } from "../../lib/auth.jsx";
import { EmailsCard, HistoryCard, InterviewsCard, NotesCard, OffersCard } from "../../components/CareersApplicantActivity.jsx";
import CareersNav from "../../components/CareersNav.jsx";
import { DispatchCard, FlagsCard, Round2Card } from "../../components/CareersRecruitmentCards.jsx";
import RejectDialog from "../../components/RejectDialog.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import api from "../../lib/api.js";
import { APPLICANT_STATUSES, CAREERS_SITE_URL, INTERN_VERDICT_LABEL, VERDICT_LABEL, isValidPhone } from "../../lib/careers.js";
import { formatFullDate } from "../../lib/format.js";

const STATUS_OPTIONS = APPLICANT_STATUSES;

function Field({ label, value }) {
  if (!value) return null;
  return (
    <div>
      <p className="text-[11px] font-semibold text-ink/50">{label}</p>
      <p className="text-sm text-ink mt-0.5">{value}</p>
    </div>
  );
}

// Puts a misfiled person in the right place: into Internships, or out of it to a role.
function MoveApplicant({ id, isIntern, onMoved }) {
  const [jobs, setJobs] = useState(null);
  const [error, setError] = useState("");
  const move = async (body) => {
    setError("");
    try { await api.post(`/api/careers/applications/${id}/move`, body); setJobs(null); await onMoved(); }
    catch (e) { setError(e.response?.data?.detail || "Could not move this person."); }
  };
  const start = () => {
    if (!isIntern) { if (window.confirm("Move this person to Internships? They leave the job applicants list. No email is sent.")) move({ to: "internships" }); return; }
    api.get("/api/careers/jobs").then(({ data }) => setJobs(data.filter((j) => j.is_active && j.employment_type !== "Internship"))).catch(() => setError("Could not load the roles."));
  };
  return (
    <span className="ml-2 inline-flex items-center gap-2">
      {jobs ? (
        <select aria-label="Move to a role" defaultValue="" onChange={(e) => e.target.value && move({ job_id: Number(e.target.value) })} className="rounded-sm border border-ink/15 bg-paper px-2 py-1 text-xs">
          <option value="">Choose the role</option>
          {jobs.map((j) => <option key={j.id} value={j.id}>{j.title}</option>)}
        </select>
      ) : (
        <button type="button" onClick={start} className="text-xs text-jade-700 font-semibold hover:underline">{isIntern ? "Move to a job role" : "Move to Internships"}</button>
      )}
      {error && <span className="text-xs text-rust-500">{error}</span>}
    </span>
  );
}

export default function CareersApplicantDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [saving, setSaving] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [notice, setNotice] = useState("");
  const { can } = useAuth();

  const load = () => api.get(`/api/careers/applications/${id}`).then(({ data }) => setData(data));

  useEffect(() => { load(); }, [id]);

  const setStatus = async (status, extra = {}) => {
    if (status === "Rejected" && !extra.reason) { setRejecting(true); return; }
    if (status === "Shortlisted" && a.status !== "Shortlisted" && !window.confirm(`Move ${a.full_name} to Shortlisted? Review the candidate before confirming. No email will be sent by this move.`)) return;
    setSaving(true);
    try {
      const { data: res } = await api.patch(`/api/careers/applications/${id}`, { status, ...extra });
      setRejecting(false);
      if (res?.dispatch?.result) {
        const r = res.dispatch.result;
        setNotice(r === "sent" ? "Offer letter and onboarding link sent." : r === "partial" ? `Dispatch partly done: ${(res.dispatch.errors || []).join("; ")}` : r === "already_sent" ? "Offer letter and onboarding link were already sent." : r === "held" ? "Automatic sending is off or held; use Send in the dispatch card." : "");
      }
      await load();
    } finally {
      setSaving(false);
    }
  };

  if (!data) return <p className="text-ink/70 text-sm"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>;
  const { application: a, job, submission, answers, notes = [], interviews = [], events = [], emails = [], inbox = [], suggestion = null, round2 = null } = data;

  const isAccepted = ["Offered", "Offer Accepted", "Hired"].includes(a.status);
  const isIntern = job?.employment_type === "Internship";
  const isRejected = a.status === "Rejected";

  return (
    <div>
      <CareersNav />
      <div className="grid xl:grid-cols-[minmax(0,48rem)_minmax(0,24rem)] gap-6 items-start">
      <div>
      <button onClick={() => navigate(-1)} className="text-xs text-ink/60 hover:text-ink mb-4">&larr; Back</button>
      <div className="mb-6 flex items-start justify-between">
        <div>
          <div className="flex items-baseline gap-2.5">
            <h2 className="font-display text-2xl text-ink">{a.full_name}</h2>
            <StampBadge status={a.status?.toLowerCase()}>{a.status}</StampBadge>
          </div>
          <p className="text-sm text-ink/70 mt-0.5">{isIntern ? "Internship applicant, JADE Praxis Program" : `Applied for ${job?.title}`} <MoveApplicant id={id} isIntern={isIntern} onMoved={load} /></p>
        </div>
        <div>
          <label htmlFor="applicant_status" className="block text-[11px] font-semibold text-ink/60 mb-1">Status</label>
          <select
            id="applicant_status"
            value={a.status}
            disabled={saving}
            onChange={(e) => setStatus(e.target.value)}
            className="rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm font-semibold focus:outline-none focus:ring-2 focus:ring-jade-500"
          >
            {STATUS_OPTIONS.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </div>
      </div>

      {notice && <p className="mb-4 text-xs text-jade-700 bg-jade-500/10 border border-jade-500/30 rounded-sm px-3 py-2">{notice}</p>}
      {a.status === "Rejected" && (a.reject_reason || a.reject_note) && (
        <div className="mb-5 border border-rust-500/30 bg-rust-50 rounded-sm px-4 py-3 text-sm text-ink">
          <strong>Rejected:</strong> {a.reject_reason}{a.reject_note ? <span className="text-ink/75"> — {a.reject_note}</span> : null}
          <span className="block text-[11px] text-ink/50 mt-0.5">{a.rejected_by ? `by ${a.rejected_by}` : ""} · no further automated emails or interview offers go to this applicant.</span>
        </div>
      )}
      {a.status === "Offered" && (
        <div className="mb-5 bg-paper rounded-sm shadow-card px-4 py-3 text-sm text-ink flex items-center justify-between gap-3 flex-wrap">
          <span>Offer accepted by the candidate? Marking it sends the offer letter and onboarding form link automatically (once).</span>
          <button type="button" disabled={saving} onClick={() => setStatus("Offer Accepted")} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold bg-jade-600 text-white hover:bg-jade-700 disabled:opacity-40 whitespace-nowrap">Mark offer accepted</button>
        </div>
      )}
      {(a.status === "Offered" || a.status === "Offer Accepted" || a.status === "Hired") && can("letters.generate") && (
        <div className="mb-5 bg-paper rounded-sm shadow-card px-4 py-3 text-sm text-ink flex items-center justify-between gap-3 flex-wrap">
          <span><strong>Offer letter:</strong> create it in Letters with this candidate’s name, role, department and email already filled in. You add the pay and joining details, then send it for approval as usual.</span>
          <Link to={`/admin/letters?type=${job?.employment_type === "Internship" ? "offer_internship" : "offer_employment"}&candidate=${a.id}`} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold bg-jade-600 text-white hover:bg-jade-700 whitespace-nowrap">Create offer letter</Link>
        </div>
      )}

      {suggestion && (
        <div className="mb-5 border border-jade-500/40 bg-jade-500/10 rounded-sm px-4 py-3 text-sm text-ink flex items-center justify-between gap-4 flex-wrap">
          <span><strong>Suggested next step:</strong> move to {suggestion.to} <span className="text-ink/60">({suggestion.why})</span>. A draft email is prepared for you to review; nothing is sent automatically.</span>
          <button type="button" disabled={saving} onClick={() => setStatus(suggestion.to)} className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold bg-jade-600 text-white hover:bg-jade-700 disabled:opacity-40">Move to {suggestion.to}</button>
        </div>
      )}

      {a.screen_verdict && (
        <div className="bg-paper rounded-sm shadow-card p-6 mb-5">
          <div className="flex items-center gap-2.5 mb-1">
            <p className="text-[11px] font-semibold text-ink/50">{isIntern ? "Praxis criteria (guidance only)" : "Auto-Screening"}</p>
            <StampBadge status={a.screen_verdict}>{(isIntern ? INTERN_VERDICT_LABEL : VERDICT_LABEL)[a.screen_verdict] || a.screen_verdict}</StampBadge>
          </div>
          <p className="text-sm text-ink">{a.screen_reasons}</p>
          {a.status === "Auto-Rejected" && (
            <button
              type="button"
              disabled={saving}
              onClick={() => setStatus("New")}
              className="mt-3 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold border border-ink/20 text-ink hover:bg-manila/40 disabled:opacity-50"
            >
              Restore to New status
            </button>
          )}
        </div>
      )}

      <div className="bg-paper rounded-sm shadow-card p-6 mb-5">
        <p className="text-[11px] font-semibold text-ink/50 mb-1">Interview decision</p>
        <p className="text-xs text-ink/55 mb-4">Accept to move the candidate to Offered, or reject to close out the application.</p>
        <div className="flex gap-4">
          <button
            type="button"
            disabled={saving}
            onClick={() => setStatus("Offered")}
            className={`flex items-center gap-1.5 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold border transition-colors disabled:opacity-50 ${
              isAccepted
                ? "bg-jade-600 border-jade-600 text-white"
                : "bg-paper border-jade-500/40 text-jade-700 hover:bg-jade-500/10"
            }`}
          >
            <Check size={15} /> {isAccepted ? "Accepted" : "Accept"}
          </button>
          <button
            type="button"
            disabled={saving}
            onClick={() => setStatus("Rejected")}
            className={`ml-auto flex items-center gap-1.5 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold border transition-colors disabled:opacity-50 ${
              isRejected
                ? "bg-rust-500 border-rust-500 text-white"
                : "bg-paper border-rust-500/40 text-rust-500 hover:bg-rust-50"
            }`}
          >
            <X size={15} /> {isRejected ? "Rejected" : "Reject"}
          </button>
        </div>
      </div>

      <div className="bg-paper rounded-sm shadow-card p-6 grid grid-cols-2 gap-5 mb-5">
        <Field label="Email" value={a.email} />
        <div>
          <p className="text-[11px] font-semibold text-ink/50">Phone <span className="text-rust-500">*</span></p>
          <p className="text-sm text-ink mt-0.5">
            {isValidPhone(a.phone) ? a.phone : <span className="text-rust-500 font-semibold">Missing</span>}{" "}
            <button type="button" className="text-xs text-jade-700 font-semibold hover:underline" onClick={async () => {
              const v = window.prompt("Candidate phone number (required)", a.phone || "");
              if (v === null) return;
              if (!isValidPhone(v)) { window.alert("Enter a valid phone number (10 or more digits)."); return; }
              try { await api.patch(`/api/careers/applications/${id}/contact`, { phone: v.trim() }); await load(); } catch { window.alert("Could not save the phone number."); }
            }}>{isValidPhone(a.phone) ? "Edit" : "Add"}</button>
          </p>
        </div>
        <Field label="City" value={a.city} />
        <Field label="Work Preference" value={a.work_preference} />
        <Field label="Current CTC" value={a.current_ctc} />
        <Field label="Expected CTC" value={a.expected_ctc} />
        <Field label="Ready to Move to Bombay" value={a.willing_to_relocate} />
        <Field label="Reason to Leave Last Organisation" value={a.reason_to_leave} />
        <Field label="Education" value={a.education} />
        <Field label="Course" value={a.course} />
        <Field label="Track" value={a.intern_track} />
        <Field label="Looking For" value={a.intern_type} />
        <Field label="Available From" value={a.intern_from} />
        <Field label="Length" value={a.intern_duration} />
        <Field label="Study Stage" value={a.study_stage} />
        <Field label="Source" value={a.source} />
        <Field label="Applied On" value={formatFullDate(a.created_at)} />
        <Field label="Assignment Deadline" value={a.assignment_deadline_at ? formatFullDate(a.assignment_deadline_at) : null} />
        {a.linkedin_url && (
          <div>
            <p className="text-[11px] font-semibold text-ink/50">LinkedIn</p>
            <a href={a.linkedin_url} target="_blank" rel="noreferrer" className="text-sm text-jade-600 underline">{a.linkedin_url}</a>
          </div>
        )}
        {a.portfolio_url && (
          <div>
            <p className="text-[11px] font-semibold text-ink/50">Portfolio</p>
            <a href={a.portfolio_url} target="_blank" rel="noreferrer" className="text-sm text-jade-600 underline">{a.portfolio_url}</a>
          </div>
        )}
        {a.portfolio_path && (
          <div>
            <p className="text-[11px] font-semibold text-ink/50">Portfolio (<abbr className="acr">PDF</abbr>)</p>
            <a
              href={`${CAREERS_SITE_URL}/uploads/${a.portfolio_path}`}
              target="_blank" rel="noreferrer"
              className="flex items-center gap-1 text-sm text-jade-600 underline mt-0.5"
            >
              <FileText size={14} /> {a.portfolio_original_name || "Download portfolio"}
            </a>
          </div>
        )}
        {a.resume_path && (
          <div>
            <p className="text-[11px] font-semibold text-ink/50">Resume</p>
            <a
              href={`${CAREERS_SITE_URL}/uploads/${a.resume_path}`}
              target="_blank" rel="noreferrer"
              className="flex items-center gap-1 text-sm text-jade-600 underline mt-0.5"
            >
              <FileText size={14} /> {a.resume_original_name || "Download resume"}
            </a>
          </div>
        )}
      </div>

      {a.about && (
        <div className="bg-paper rounded-sm shadow-card p-6 mb-5">
          <p className="text-[11px] font-semibold text-ink/50 mb-2">About</p>
          <p className="text-sm text-ink whitespace-pre-wrap">{a.about}</p>
        </div>
      )}

      {answers && answers.length > 0 && (
        <div className="bg-paper rounded-sm shadow-card p-6 mb-5 space-y-4">
          <p className="text-[11px] font-semibold text-ink/50">Application questions</p>
          {answers.map((ans) => (
            <div key={ans.id}>
              <p className="text-xs font-medium text-ink/70">{ans.question_text}</p>
              {ans.type === "file_pdf" ? (
                ans.file_path ? (
                  <a
                    href={`${CAREERS_SITE_URL}/uploads/${ans.file_path}`}
                    target="_blank" rel="noreferrer"
                    className="flex items-center gap-1 text-sm text-jade-600 underline w-fit mt-0.5"
                  >
                    <FileText size={14} /> {ans.file_original_name || "Download file"}
                  </a>
                ) : (
                  <p className="text-sm text-ink/40 mt-0.5">Not uploaded</p>
                )
              ) : (
                <p className="text-sm text-ink whitespace-pre-wrap mt-0.5">{ans.answer_text}</p>
              )}
            </div>
          ))}
        </div>
      )}

      {job?.assignment_brief && (
        <div className="bg-paper rounded-sm shadow-card p-6 mb-5">
          <p className="text-[11px] font-semibold text-ink/50 mb-2">Assignment brief</p>
          <p className="text-sm text-ink whitespace-pre-wrap">{job.assignment_brief}</p>
        </div>
      )}

      {(!isIntern || submission) && <div className="bg-paper rounded-sm shadow-card p-6">
        <p className="text-[11px] font-semibold text-ink/50 mb-2">Assignment submission</p>
        {!submission ? (
          <p className="text-sm text-ink/70">No submission yet.</p>
        ) : (
          <>
            {submission.text_answer && <p className="text-sm text-ink whitespace-pre-wrap mb-3">{submission.text_answer}</p>}
            <div className="flex flex-col gap-1.5">
              {submission.file_paths.map((f, i) => (
                <a
                  key={i}
                  href={`${CAREERS_SITE_URL}/uploads/${f.path}`}
                  target="_blank" rel="noreferrer"
                  className="flex items-center gap-1 text-sm text-jade-600 underline w-fit"
                >
                  <FileText size={14} className="flex-shrink-0" /> <MidTruncate text={f.name} tail={12} />
                </a>
              ))}
            </div>
            <p className="text-xs text-ink/50 font-nums mt-3">Submitted {formatFullDate(submission.submitted_at)}</p>
          </>
        )}
      </div>}
      </div>

      <aside>
        <FlagsCard application={a} onChange={load} />
        <DispatchCard applicationId={a.id} status={a.status} />
        <InterviewsCard applicationId={a.id} interviews={interviews} onChange={load} candidate={{ full_name: a.full_name, phone: a.phone }} />
        <OffersCard applicationId={a.id} onChange={load} />
        <Round2Card applicationId={a.id} round2={round2} onChange={load} />
        <EmailsCard emails={emails} onChange={load} />
        {inbox.length > 0 && (
          <section className="mb-4 border border-ink/10 rounded-sm p-3">
            <p className="text-[11px] font-semibold text-ink/50 mb-2">Replies from candidate ({inbox.length})</p>
            {inbox.map((m) => (
              <div key={m.id} className="mb-2 text-xs"><p className="text-ink font-medium">{m.subject}</p><p className="text-ink/50">{new Date(m.date).toLocaleString()}</p><p className="text-ink/80 whitespace-pre-wrap line-clamp-4">{m.body_text}</p></div>
            ))}
          </section>
        )}
        <NotesCard applicationId={a.id} notes={notes} onChange={load} />
        <HistoryCard events={events} />
      </aside>
      </div>
      {rejecting && <RejectDialog names={[a.full_name]} busy={saving} onCancel={() => setRejecting(false)} onConfirm={(r) => setStatus("Rejected", r)} />}
    </div>
  );
}
