import ReserveBold from "../../components/ReserveBold.jsx";
import { Download, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import EmptyState from "../../components/EmptyState.jsx";
import CareersNav from "../../components/CareersNav.jsx";
import RejectDialog from "../../components/RejectDialog.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import api from "../../lib/api.js";
import { APPLICANT_STATUSES, VERDICT_LABEL, downloadCsv, formatDateTime } from "../../lib/careers.js";
import { formatFullDate } from "../../lib/format.js";

// Extra filters work on the rows already loaded (department, source, city, applied dates, interview stage, ...).
// All live in the URL, so a filtered list can be bookmarked or shared.
const EXTRA_KEYS = ["dept", "source", "city", "from", "to", "iv", "asg", "rating", "reloc", "work", "stage", "exp", "sort"];
const WEBSITE = "Careers site";
const sourceOf = (a) => (a.source || "").trim() || WEBSITE;
const cityOf = (a) => { const c = (a.city || "").trim(); return c ? c.charAt(0).toUpperCase() + c.slice(1).toLowerCase() : ""; };
// created_at is UTC "YYYY-MM-DD HH:MM:SS"; filter on the IST calendar date.
const appliedIst = (a) => { const t = Date.parse(`${String(a.created_at || "").replace(" ", "T")}Z`); return Number.isNaN(t) ? "" : new Date(t + 330 * 60000).toISOString().slice(0, 10); };
const IV_STAGES = [
  ["upcoming", "Interview coming up"],
  ["offered", "Times offered, not picked yet"],
  ["any", "Interviewed or scheduled"],
  ["completed", "Interview completed"],
  ["noshow", "Missed an interview (no-show)"],
  ["none", "No interview yet"],
];
function matchesExtra(a, f) {
  if (f.dept && (a.job_department || "") !== f.dept) return false;
  if (f.source && sourceOf(a) !== f.source) return false;
  if (f.city && cityOf(a) !== f.city) return false;
  if (f.from || f.to) { const d = appliedIst(a); if (!d || (f.from && d < f.from) || (f.to && d > f.to)) return false; }
  if (f.iv === "upcoming" && !a.next_interview_at) return false;
  if (f.iv === "offered" && !(a.open_offers > 0)) return false;
  if (f.iv === "any" && !(a.interview_count > 0)) return false;
  if (f.iv === "completed" && !(a.completed_interviews > 0)) return false;
  if (f.iv === "noshow" && !(a.noshow_interviews > 0)) return false;
  if (f.iv === "none" && (a.interview_count > 0 || a.open_offers > 0)) return false;
  if (f.asg === "yes" && !(a.has_submission > 0)) return false;
  if (f.asg === "no" && a.has_submission > 0) return false;
  if (f.rating && !(Number(a.avg_rating) >= Number(f.rating))) return false;
  if (f.reloc === "yes" && (a.willing_to_relocate || "") !== "Yes") return false;
  if (f.reloc === "no" && (a.willing_to_relocate || "") === "Yes") return false;
  if (f.work && (a.work_preference || "") !== f.work) return false;
  if (f.stage && (a.study_stage || "") !== f.stage) return false;
  if (f.exp) {
    const y = a.experience_years;
    if (f.exp === "unknown") { if (y != null) return false; }
    else { const [lo, hi] = f.exp.split("-").map(Number); if (y == null || y < lo || y >= hi) return false; }
  }
  return true;
}
const SORTS = {
  newest: (x, y) => String(y.created_at).localeCompare(String(x.created_at)),
  oldest: (x, y) => String(x.created_at).localeCompare(String(y.created_at)),
  rating: (x, y) => (Number(y.avg_rating) || 0) - (Number(x.avg_rating) || 0),
  interview: (x, y) => String(x.next_interview_at || "9999").localeCompare(String(y.next_interview_at || "9999")),
  name: (x, y) => String(x.full_name || "").localeCompare(String(y.full_name || "")),
};
const uniq = (list) => [...new Set(list.filter(Boolean))].sort((x, y) => x.localeCompare(y));


// One-click views for the questions HR asks every day. Each one just sets the normal filters, so it can be refined afterwards.
const daysAgoIst = (n) => new Date(Date.now() + 330 * 60000 - n * 86400000).toISOString().slice(0, 10);
const QUICK_VIEWS = [
  { label: "New this week", params: () => ({ from: daysAgoIst(7), sort: "newest" }) },
  { label: "Strong fits to shortlist", params: () => ({ status: "New", verdict: "shortlist" }) },
  { label: "Assignments to review", params: () => ({ status: "Assignment Submitted" }) },
  { label: "Shortlisted, no interview yet", params: () => ({ status: "Shortlisted", iv: "none" }) },
  { label: "Waiting to pick a time", params: () => ({ iv: "offered" }) },
  { label: "Interviews coming up", params: () => ({ iv: "upcoming", sort: "interview" }) },
  { label: "Interviewed, decision pending", params: () => ({ status: "Interviewing", iv: "completed" }) },
  { label: "Missed interview (rebook)", params: () => ({ iv: "noshow" }) },
  { label: "3+ years experience", params: () => ({ exp: "3-99" }) },
  { label: "Will relocate", params: () => ({ reloc: "yes" }) },
  { label: "Duplicates / flagged", params: () => ({ flag: "any" }) },
];

const BULK_ACTIONS = [
  { status: "Shortlisted", label: "Shortlist" },
  { status: "Rejected", label: "Reject" },
  { status: "New", label: "Restore to New" },
];

const FLABEL = "block text-[11px] font-semibold text-ink/50 mb-1";
const FIELD = "w-full rounded-sm border border-ink/15 bg-paper px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-jade-500";
const FLAGS = [["any", "Flagged (duplicate or recruiter)"], ["duplicate", "Duplicate CVs"], ["refer", "Referred to recruiter"], ["suggested", "Possible duplicates"], ["none", "No flags"]];
function Pick({ label, value, onChange, all, options }) {
  return (
    <label className="block">
      <span className={FLABEL}>{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} className={`${FIELD} ${value ? "border-jade-600 bg-jade-600/5" : ""}`}>
        <option value="">{all}</option>
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </label>
  );
}

export default function CareersApplicants() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const jobId = searchParams.get("job_id") || "";
  const status = searchParams.get("status") || "";
  const verdict = searchParams.get("verdict") || "";
  const search = searchParams.get("q") || "";
  // "active" hides applicants the screening rules auto-rejected; they're kept, just parked in their own tab.
  const view = searchParams.get("view") || "active";
  const flag = searchParams.get("flag") || "";
  const [rejectIds, setRejectIds] = useState(null);
  const [searchDraft, setSearchDraft] = useState(search);
  const [jobs, setJobs] = useState([]);
  const [applications, setApplications] = useState([]);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState(new Set());
  const [bulkStatus, setBulkStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    api.get("/api/careers/jobs").then(({ data }) => setJobs(data));
  }, []);

  const load = () => {
    setLoading(true);
    const params = {};
    if (jobId) params.job_id = jobId;
    if (status) params.status = status;
    else { params.include_auto_rejected = "1"; params.include_rejected = "1"; }
    if (flag) params.flag = flag;
    if (verdict) params.verdict = verdict;
    if (search) params.search = search;
    return api
      .get("/api/careers/applications", { params })
      .then(({ data }) => setApplications(data))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    setSelected(new Set());
    load();
  }, [jobId, status, verdict, search, flag]);

  // Debounce the search box into the URL.
  useEffect(() => {
    if (searchDraft === search) return undefined;
    const t = setTimeout(() => updateFilter("q", searchDraft.trim()), 350);
    return () => clearTimeout(t);
  }, [searchDraft]);

  const extra = Object.fromEntries(EXTRA_KEYS.map((k) => [k, searchParams.get(k) || ""]));
  const extraKey = EXTRA_KEYS.map((k) => extra[k]).join("|");
  useEffect(() => { setSelected(new Set()); }, [extraKey]);
  const extraCount = EXTRA_KEYS.filter((k) => k !== "sort" && extra[k]).length;
  // Dropdown choices come from the applicants actually loaded, so every option has at least one match.
  const choices = useMemo(() => ({
    dept: uniq(applications.map((a) => a.job_department)),
    source: uniq(applications.map(sourceOf)),
    city: uniq(applications.map(cityOf)),
    work: uniq(applications.map((a) => a.work_preference)),
    stage: uniq(applications.map((a) => a.study_stage)),
  }), [applications]);
  const filtered = useMemo(() => {
    const rows = applications.filter((a) => matchesExtra(a, extra));
    return SORTS[extra.sort] ? [...rows].sort(SORTS[extra.sort]) : rows;
  }, [applications, extraKey]);
  const autoRejected = filtered.filter((a) => a.status === "Auto-Rejected");
  const rejected = filtered.filter((a) => a.status === "Rejected");
  const active = filtered.filter((a) => a.status !== "Auto-Rejected" && a.status !== "Rejected");
  // Rejections can carry several reasons joined as "A; B"; count and filter per reason.
  const [reasonFilter, setReasonFilter] = useState("");
  const reasonsOf = (a) => (a.reject_reason || "").split(";").map((r) => r.trim()).filter(Boolean);
  const reasonCounts = useMemo(() => {
    const m = new Map();
    rejected.forEach((a) => reasonsOf(a).forEach((r) => m.set(r, (m.get(r) || 0) + 1)));
    return [...m.entries()].sort((x, y) => y[1] - x[1]);
  }, [rejected]);
  const visible = useMemo(
    () => (status ? filtered : view === "auto" ? autoRejected : view === "rejected" ? (reasonFilter ? rejected.filter((a) => reasonsOf(a).includes(reasonFilter)) : rejected) : active),
    [filtered, status, view, reasonFilter]
  );
  // Bulk actions and export only ever touch ticked rows that are on screen.
  const ticked = visible.filter((a) => selected.has(a.id)).map((a) => a.id);
  useEffect(() => { setSelected(new Set()); setBulkStatus(""); }, [view, reasonFilter]);
  const clearAll = () => { setSearchDraft(""); const next = new URLSearchParams(); if (searchParams.get("view")) next.set("view", searchParams.get("view")); setSearchParams(next); };
  const QUICK_KEYS = ["status", "verdict", "flag", "from", "to", "iv", "exp", "reloc", "sort", "dept", "source", "city", "asg", "rating", "work", "stage", "job_id", "q"];
  const isQuick = (qv) => {
    const want = qv.params();
    const have = Object.fromEntries(QUICK_KEYS.map((k) => [k, searchParams.get(k) || ""]).filter(([, v]) => v));
    const a = Object.keys(want), b = Object.keys(have);
    return a.length === b.length && a.every((k) => have[k] === want[k]);
  };
  const applyQuick = (qv) => {
    const next = new URLSearchParams();
    if (searchParams.get("view")) next.set("view", searchParams.get("view"));
    if (!isQuick(qv)) Object.entries(qv.params()).forEach(([k, v]) => next.set(k, v));
    setSearchDraft("");
    setSearchParams(next);
  };
  const MORE_KEYS = ["source", "city", "asg", "rating", "reloc", "work", "stage", "from", "to"];
  const moreCount = MORE_KEYS.filter((k) => extra[k]).length + (verdict ? 1 : 0) + (flag ? 1 : 0);
  const [showMore, setShowMore] = useState(moreCount > 0);
  const nameOf = (list, v) => (list.find(([k]) => k === v) || [v, v])[1];
  const fmtD = (d) => (d ? formatFullDate(d) : "");
  const chips = [
    ["q", "Search", search], ["job_id", "Job", jobId && (jobs.find((j) => String(j.id) === jobId)?.title || jobId)], ["status", "Status", status],
    ["dept", "Department", extra.dept], ["iv", "Interview", extra.iv && nameOf(IV_STAGES, extra.iv)], ["source", "Source", extra.source], ["city", "City", extra.city],
    ["verdict", "Screening", verdict && (VERDICT_LABEL[verdict] || verdict)], ["flag", "Flags", flag && nameOf(FLAGS, flag)],
    ["asg", "Assignment", extra.asg && (extra.asg === "yes" ? "Submitted" : "Not submitted")], ["rating", "Rating", extra.rating && `${extra.rating} ★+`],
    ["reloc", "Relocate", extra.reloc && (extra.reloc === "yes" ? "Yes" : "No / not stated")], ["work", "Work mode", extra.work], ["stage", "Study stage", extra.stage],
    ["from", "From", fmtD(extra.from)], ["to", "To", fmtD(extra.to)],
  ].filter(([, , v]) => v).map(([key, label, value]) => ({ key, label, value }));

  function updateFilter(key, value) {
    const next = new URLSearchParams(searchParams);
    if (value) next.set(key, value);
    else next.delete(key);
    setSearchParams(next, { replace: key === "q" });
  }

  const toggle = (id) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelected(next);
  };
  const allChecked = visible.length > 0 && visible.every((a) => selected.has(a.id));
  const toggleAll = () => setSelected(allChecked ? new Set() : new Set(visible.map((a) => a.id)));

  const applyBulk = async (target, extra = {}) => {
    if (!target || !ticked.length) return;
    if (target === "Rejected" && !extra.reason) { setRejectIds(ticked); return; }
    if (target !== "Rejected" && !confirm(`Move ${ticked.length} applicant${ticked.length === 1 ? "" : "s"} to "${target}"? Candidates are not emailed.`)) return;
    setBusy(true);
    setMessage("");
    try {
      const { data } = await api.post("/api/careers/applications/bulk-status", { ids: ticked, status: target, ...extra });
      setMessage(`${data.changed} applicant${data.changed === 1 ? "" : "s"} moved to ${target}.`);
      setSelected(new Set());
      setBulkStatus("");
      setRejectIds(null);
      await load();
    } catch {
      setMessage("Bulk update failed. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const exportCsv = () => {
    const rows = (ticked.length ? visible.filter((a) => selected.has(a.id)) : visible).map((a) => [
      a.full_name, a.email, a.phone, a.city, a.job_title, a.status, VERDICT_LABEL[a.screen_verdict] || "", a.screen_reasons,
      a.education, a.course, a.experience_years ?? "", a.current_ctc, a.expected_ctc, a.willing_to_relocate, a.source, a.linkedin_url, a.portfolio_url,
      a.avg_rating ?? "", a.interview_count, a.created_at,
    ]);
    downloadCsv(`jade-applicants-${new Date().toISOString().slice(0, 10)}.csv`, [
      ["Name", "Email", "Phone", "City", "Job", "Status", "Screening", "Screening reason", "Education", "Course", "Experience (yrs, est.)", "Current CTC",
        "Expected CTC", "Relocate to Bombay", "Source", "LinkedIn", "Portfolio", "Avg interview rating", "Interviews", "Applied (UTC)"],
      ...rows,
    ]);
  };

  return (
    <div>
      <div className="mb-4 flex items-end justify-between gap-4 flex-wrap">
        <div>
          <h2 className="font-display text-2xl text-ink">Careers — Applicants</h2>
          <p className="text-xs text-ink/70 font-nums mt-0.5">All applications submitted on the JADE Careers site</p>
          <p className="text-xs text-ink/70 mt-0.5">Interns are kept separately under <Link to="/admin/careers/internships" className="text-jade-700 font-semibold hover:underline">Internships</Link>. They appear here only when you search for a name.</p>
        </div>
        <button
          type="button"
          onClick={exportCsv}
          disabled={!visible.length}
          className="flex items-center gap-1.5 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold border border-ink/15 bg-paper text-ink hover:bg-manila/40 disabled:opacity-40"
        >
          <Download size={14} /> Export CSV{ticked.length ? ` (${ticked.length})` : ""}
        </button>
      </div>
      <CareersNav />

      {!status && (
        <div className="flex gap-1 mb-4 border-b border-ink/10">
          {[
            ["active", "Active", active.length],
            ["rejected", "Rejected", rejected.length],
            ["auto", "Auto-Rejected", autoRejected.length],
          ].map(([key, label, count]) => (
            <button
              key={key}
              type="button"
              onClick={() => updateFilter("view", key === "active" ? "" : key)}
              className={`px-[1.5em] py-[0.625em] leading-tight text-sm -mb-px border-b-2 transition-colors ${
                view === key ? "border-jade-600 text-ink font-semibold" : "border-transparent text-ink/60 hover:text-ink"
              }`}
            >
              <ReserveBold>{label}</ReserveBold> <span className="font-nums text-ink/50">({count})</span>
            </button>
          ))}
        </div>
      )}
      {!status && view === "rejected" && (
        <p className="text-xs text-ink/60 mb-4">Rejected by a reviewer. They are out of the active lists and get no automated emails or interview offers. The reason given is shown under each name; select and restore to reopen.</p>
      )}
      {!status && view === "rejected" && reasonCounts.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mb-4" aria-label="Filter rejected applicants by reason">
          <button type="button" onClick={() => setReasonFilter("")} className={`px-2.5 py-1 rounded-sm text-xs border ${!reasonFilter ? "bg-ink text-manila border-ink" : "border-ink/15 text-ink/70"}`}>All reasons</button>
          {reasonCounts.map(([r, n]) => (
            <button key={r} type="button" onClick={() => setReasonFilter(reasonFilter === r ? "" : r)} className={`px-2.5 py-1 rounded-sm text-xs border ${reasonFilter === r ? "bg-ink text-manila border-ink" : "border-ink/15 text-ink/70"}`}>{r} <span className="font-nums opacity-70">({n})</span></button>
          ))}
        </div>
      )}
      {!status && view === "auto" && (
        <p className="text-xs text-ink/60 mb-4">
          Screened out automatically (designers: institute/portfolio rule; retail and fashion consultants: no atelier or haute couture experience).
          Candidates are not notified. Select and restore anyone who deserves a look.
        </p>
      )}

      <div className="bg-paper rounded-sm shadow-card p-4 mb-4">
        <div className="flex flex-wrap items-center gap-1.5 mb-3 pb-3 border-b border-ink/10" role="group" aria-label="Quick views">
          <span className="text-[11px] font-semibold text-ink/50 mr-1">Quick views</span>
          {QUICK_VIEWS.map((qv) => (
            <button key={qv.label} type="button" onClick={() => applyQuick(qv)} aria-pressed={isQuick(qv)}
              className={`px-2.5 py-1 rounded-full text-xs border transition-colors ${isQuick(qv) ? "bg-jade-600 text-white border-jade-600 font-semibold" : "border-ink/15 text-ink/70 hover:border-jade-600 hover:text-ink"}`}>
              {qv.label}
            </button>
          ))}
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3 items-end">
          <label className="relative lg:col-span-2">
            <span className={FLABEL}>Search</span>
            <Search size={14} className="absolute left-3 bottom-[11px] text-ink/40" />
            <input type="search" aria-label="Search applicants" value={searchDraft} onChange={(e) => setSearchDraft(e.target.value)} placeholder="Name, email, phone, city, college" className={`${FIELD} pl-8`} />
          </label>
          <Pick label="Job" value={jobId} onChange={(v) => updateFilter("job_id", v)} all="All jobs" options={jobs.map((j) => [String(j.id), `${j.title}${j.is_active ? "" : " (closed)"}`])} />
          <Pick label="Status" value={status} onChange={(v) => updateFilter("status", v)} all="All statuses" options={APPLICANT_STATUSES.map((x) => [x, x])} />
          <Pick label="Department" value={extra.dept} onChange={(v) => updateFilter("dept", v)} all="All departments" options={choices.dept.map((x) => [x, x])} />
          <Pick label="Interview stage" value={extra.iv} onChange={(v) => updateFilter("iv", v)} all="Any stage" options={IV_STAGES} />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 mt-3">
          <button type="button" onClick={() => setShowMore(!showMore)} aria-expanded={showMore} className="text-xs font-semibold text-jade-700 hover:underline">
            {showMore ? "Hide more filters" : "More filters"}{moreCount ? ` (${moreCount} on)` : ""}
          </button>
          <label className="flex items-center gap-2 text-xs text-ink/60">Sort
            <select value={extra.sort} onChange={(e) => updateFilter("sort", e.target.value)} className={`${FIELD} !w-auto !mt-0`}>
              <option value="">Best fit first</option>
              <option value="newest">Newest first</option>
              <option value="oldest">Oldest first</option>
              <option value="rating">Highest interview rating</option>
              <option value="interview">Next interview soonest</option>
              <option value="name">Name A–Z</option>
            </select>
          </label>
        </div>
        {showMore && (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 mt-3 pt-3 border-t border-ink/10">
            <Pick label="Source" value={extra.source} onChange={(v) => updateFilter("source", v)} all="All sources" options={choices.source.map((x) => [x, x])} />
            <Pick label="City" value={extra.city} onChange={(v) => updateFilter("city", v)} all="All cities" options={choices.city.map((x) => [x, x])} />
            <Pick label="Screening result" value={verdict} onChange={(v) => updateFilter("verdict", v)} all="Any result" options={Object.entries(VERDICT_LABEL)} />
            <Pick label="Work experience" value={extra.exp} onChange={(v) => updateFilter("exp", v)} all="Any" options={[["0-1", "Under 1 year"], ["1-3", "1 to 3 years"], ["3-5", "3 to 5 years"], ["3-99", "3+ years"], ["5-10", "5 to 10 years"], ["10-99", "10+ years"], ["unknown", "Not stated"]]} />
            <Pick label="Flags" value={flag} onChange={(v) => updateFilter("flag", v)} all="Any" options={FLAGS} />
            <Pick label="Assignment" value={extra.asg} onChange={(v) => updateFilter("asg", v)} all="Any" options={[["yes", "Submitted"], ["no", "Not submitted"]]} />
            <Pick label="Interview rating" value={extra.rating} onChange={(v) => updateFilter("rating", v)} all="Any" options={[["4", "4 ★ and above"], ["3", "3 ★ and above"]]} />
            <Pick label="Relocate to Mumbai" value={extra.reloc} onChange={(v) => updateFilter("reloc", v)} all="Any" options={[["yes", "Yes"], ["no", "No / not stated"]]} />
            <Pick label="Work mode" value={extra.work} onChange={(v) => updateFilter("work", v)} all="Any" options={choices.work.map((x) => [x, x])} />
            <Pick label="Study stage" value={extra.stage} onChange={(v) => updateFilter("stage", v)} all="Any" options={choices.stage.map((x) => [x, x])} />
            <label className="block"><span className={FLABEL}>Applied from</span><input type="date" value={extra.from} max={extra.to || undefined} onChange={(e) => updateFilter("from", e.target.value)} className={FIELD} /></label>
            <label className="block"><span className={FLABEL}>Applied to</span><input type="date" value={extra.to} min={extra.from || undefined} onChange={(e) => updateFilter("to", e.target.value)} className={FIELD} /></label>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 mb-4 text-xs">
        <span className="text-ink/70 font-nums mr-1">Showing <strong className="text-ink">{visible.length}</strong> applicant{visible.length === 1 ? "" : "s"}</span>
        {chips.map((c) => (
          <span key={c.key} className="inline-flex items-center gap-1.5 pl-2.5 pr-1.5 py-1 rounded-full bg-jade-600/10 text-ink">
            <span className="text-ink/55">{c.label}:</span> {c.value}
            <button type="button" onClick={() => (c.key === "q" ? (setSearchDraft(""), updateFilter("q", "")) : updateFilter(c.key, ""))} aria-label={`Remove ${c.label} filter`} className="w-4 h-4 leading-none rounded-full text-ink/50 hover:text-ink hover:bg-ink/10">×</button>
          </span>
        ))}
        {chips.length > 1 && <button type="button" onClick={clearAll} className="text-jade-700 font-semibold hover:underline ml-1">Clear all</button>}
      </div>

      {ticked.length > 0 && (
        <div className="flex items-center gap-2 flex-wrap mb-4 px-4 py-2.5 bg-ink text-manila rounded-sm text-sm">
          <span className="font-semibold mr-2">{ticked.length} selected</span>
          {BULK_ACTIONS.map((b) => (
            <button
              key={b.status}
              type="button"
              disabled={busy}
              onClick={() => applyBulk(b.status)}
              className="px-3 py-1 rounded-sm border border-manila/30 hover:bg-manila/10 disabled:opacity-50"
            >
              {b.label}
            </button>
          ))}
          <select
            aria-label="Move selected applicants to a status"
            value={bulkStatus}
            disabled={busy}
            onChange={(e) => { setBulkStatus(e.target.value); applyBulk(e.target.value); }}
            className="rounded-sm bg-ink border border-manila/30 px-2 py-1 text-sm"
          >
            <option value="">Move to…</option>
            {APPLICANT_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <button type="button" onClick={() => setSelected(new Set())} className="ml-auto text-manila/70 hover:text-manila text-xs">Clear selection</button>
        </div>
      )}
      {message && <p className="text-xs text-jade-700 mb-3">{message}</p>}

      <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              <th className="pl-5 pr-2 py-3 w-8">
                <input type="checkbox" checked={allChecked} onChange={toggleAll} aria-label="Select all" className="accent-jade-600" />
              </th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Applicant</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Job</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Contact</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Applied</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Screening</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Interviews</th>
              <th className="px-4 py-3 font-semibold text-[11px] text-ink/70">Status</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-5 py-12 text-ink/70 text-center text-sm" colSpan={8}><span className="t-shimmer" data-text="Loading…">Loading…</span></td></tr>
            ) : visible.length === 0 ? (
              <tr><td colSpan={8}><EmptyState title="No applicants match these filters" action={jobId || status || verdict || search || extraCount ? { label: "Clear filters", onClick: clearAll } : { label: "View job postings", to: "/admin/careers" }}>{jobId || status || verdict || search || extraCount ? "Try widening the search or removing a filter." : "Applications appear here once someone applies on the Careers site."}</EmptyState></td></tr>
            ) : (
              visible.map((a) => (
                <tr
                  key={a.id}
                  onClick={() => navigate(`/admin/careers/applicants/${a.id}`)}
                  className={`border-b border-ink/[0.06] last:border-0 cursor-pointer hover:bg-manila/30 transition-colors ${selected.has(a.id) ? "bg-jade-50/60" : ""}`}
                >
                  <td className="pl-5 pr-2 py-3.5" onClick={(e) => e.stopPropagation()}>
                    <input type="checkbox" checked={selected.has(a.id)} onChange={() => toggle(a.id)} aria-label={`Select ${a.full_name}`} className="accent-jade-600" />
                  </td>
                  <td className="px-4 py-3.5">
                    <Link
                      to={`/admin/careers/applicants/${a.id}`}
                      onClick={(e) => e.stopPropagation()}
                      className="text-ink font-medium underline decoration-ink/20 hover:decoration-ink"
                    >
                      {a.full_name}
                    </Link>
                    {a.education && <div className="text-[11px] text-ink/55 max-w-[14rem] truncate">{a.education}</div>}
                    {a.dup_of && <div className="text-[11px] mt-0.5"><span className="px-1.5 py-0.5 rounded-sm bg-ochre-500/15 text-ochre-700 font-semibold">Duplicate of #{a.dup_of}{a.dup_of_name ? ` (${a.dup_of_name})` : ""}</span></div>}
                    {!a.dup_of && a.dup_suggest_of && <div className="text-[11px] mt-0.5 text-ochre-700">Possible duplicate of #{a.dup_suggest_of}</div>}
                    {a.refer_recruiter ? <div className="text-[11px] mt-0.5"><span className="px-1.5 py-0.5 rounded-sm bg-ink/10 text-ink/80 font-semibold">Recruiter: {a.recruiter_name}</span></div> : null}
                    {a.status === "Rejected" && (a.reject_reason || a.reject_note) && (
                      <div className="text-[11px] mt-0.5 text-rust-500 max-w-[16rem]">{a.reject_reason}{a.reject_note ? `: ${a.reject_note}` : ""}</div>
                    )}
                  </td>
                  <td className="px-4 py-3.5 text-ink/70">{a.job_title}</td>
                  <td className="px-4 py-3.5 text-ink/70 text-xs">
                    <div>{a.email}</div>
                    <div className="font-nums">{a.phone}</div>
                  </td>
                  <td className="px-4 py-3.5 font-nums text-ink/70 whitespace-nowrap">{formatFullDate(a.created_at)}</td>
                  <td className="px-4 py-3.5 max-w-xs">
                    {a.screen_verdict && <StampBadge status={a.screen_verdict}>{VERDICT_LABEL[a.screen_verdict] || a.screen_verdict}</StampBadge>}
                    {a.screen_reasons && <div className="text-[11px] text-ink/55 mt-1 leading-snug">{a.screen_reasons}</div>}
                  </td>
                  <td className="px-4 py-3.5 text-xs text-ink/70 whitespace-nowrap">
                    {a.next_interview_at ? <div className="font-nums">Next: {formatDateTime(a.next_interview_at)}</div> : a.interview_count ? <div>{a.interview_count} held</div> : <span className="text-ink/35">—</span>}
                    {a.avg_rating != null && <div className="font-nums text-jade-700">★ {a.avg_rating}/5</div>}
                    {a.note_count > 0 && <div className="text-ink/50">{a.note_count} note{a.note_count === 1 ? "" : "s"}</div>}
                  </td>
                  <td className="px-4 py-3.5"><StampBadge status={a.status?.toLowerCase()}>{a.status}</StampBadge></td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {rejectIds && (
        <RejectDialog names={applications.filter((a) => rejectIds.includes(a.id)).map((a) => a.full_name)} busy={busy} onCancel={() => setRejectIds(null)} onConfirm={(r) => applyBulk("Rejected", r)} />
      )}
    </div>
  );
}
