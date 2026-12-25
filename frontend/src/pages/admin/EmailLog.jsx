import MidTruncate from "../../components/MidTruncate.jsx";
import EmptyState from "../../components/EmptyState.jsx";
import { AlertTriangle, CheckCircle2, Mail, RefreshCw, Send } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";
import { formatOrdinalDate } from "../../lib/format.js";

// Every "Tina at JADE HR" email attempt (backend/routers/email_log.py) —
// built so "the mails aren't reaching anyone" can be answered from the
// console: was it sent, skipped (nobody to send to), or rejected, and
// what Resend says happened to it after that.

const KIND_LABELS = {
  leave_submitted: "Leave request", leave_resolved: "Leave decision", new_joiner: "New joiner",
  late_digest: "Late digest", clocks_digest: "HR clocks digest", absence_submitted: "Work absence",
  absence_resolved: "Work absence decision", onboarding_submitted: "Onboarding form", loan_submitted: "Loan request",
  loan_resolved: "Loan decision", salary_hold: "Salary hold", exit_initiated: "Exit started", letter: "Letter",
  school_outreach: "School outreach", school_outreach_test: "School outreach test",
  test: "Test email", general: "Other",
  leave_resolved_no_email: "Leave decision (no email on file)",
  leave_approval_notice: "Leave approval notice",
  leave_reminder: "Leave approval reminder",
  leave_reminder_hr: "Leave reminder to HR",
  leave_escalation: "Leave escalation",
  leave_weekly_summary: "Weekly leave summary",
  dispute_for_approval: "Dispute for approval",
  hr_actions: "HR actions",
  hr_summary: "Daily HR summary",
  aip: "AIP",
  aip_notice: "AIP notice to employee",
  aip_notice_hr: "AIP notice to HR",
  aip_notice_manager: "AIP notice to manager",
  dept_head_change: "Department head change",
  new_joiner_login: "New joiner login",
  onboarding_link: "Joining form link",
  careers_onboarding_link: "Careers joining form link",
  careers_offer_letter: "Careers offer letter",
  careers_round2_notes: "Interview round 2 notes",
  offer_approval: "Offer approval request",
  offer_approval_failed: "Offer approval failed",
  offer_candidate: "Offer to candidate",
  offer_approved: "Offer approved",
  offer_signed: "Offer signed copy",
  offer_sync: "Offer signed, HR note",
  offer_cancel: "Offer withdrawn",
  offer_recall: "Offer recalled",
  offer_people_changed: "Offer people changed",
  exit_signoff_request: "Exit sign-off request",
  access_revocation_notice: "Access removal notice",
  access_revocation_left: "Access removal (left)",
  access_revocation_roster: "Access removal (roster leavers)",
  invoice: "Bills",
  magic_link: "Sign-in link",
  magic_link_no_email: "Sign-in link (no email on file)",
  password_reset: "Password reset",
  password_reset_no_email: "Password reset (no email on file)",
  celebration_birthday: "Birthday greeting",
  celebration_anniversary: "Work anniversary greeting",
};
const KIND_OPTIONS = Object.entries(KIND_LABELS).sort((a, b) => a[1].localeCompare(b[1]));
// GET /api/email-log caps `limit` at 1000.
const LIMIT_STEPS = [200, 500, 1000];

const STATUS_STYLES = {
  sent: "bg-jade-50 text-jade-700",
  failed: "bg-rust-50 text-rust-600",
  skipped: "bg-ochre-50 text-ochre-700",
};

const EVENT_STYLES = {
  delivered: "text-jade-700",
  opened: "text-jade-700",
  clicked: "text-jade-700",
  bounced: "text-rust-600",
  complained: "text-rust-600",
  delivery_delayed: "text-ochre-700",
};

const REASON_LABELS = {
  no_recipient: "No recipient",
  employee_has_no_email: "No email on the employee’s record",
  not_configured: "Email sending not configured",
  empty_list: "Nothing to report",
};

const inputCls = "rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

function Stat({ label, value, tone }) {
  return (
    <div className="bg-paper rounded-sm shadow-card p-4">
      <p className="text-[11px] font-semibold text-ink/60">{label}</p>
      <p className={`font-display text-2xl mt-1 ${tone || "text-ink"}`}>{value}</p>
    </div>
  );
}

function stamp(iso) {
  const d = new Date(iso);
  return `${formatOrdinalDate(iso)} ${d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`;
}

export default function EmailLog() {
  const { user } = useAuth();
  const [health, setHealth] = useState(null);
  const [rows, setRows] = useState(null);
  const [limit, setLimit] = useState(LIMIT_STEPS[0]);
  const [loadedLimit, setLoadedLimit] = useState(LIMIT_STEPS[0]); // the limit the rows on screen came from
  const [filters, setFilters] = useState({ kind: "", status: "", q: "" });
  const [testTo, setTestTo] = useState(user?.email || "");
  const [testState, setTestState] = useState({ sending: false, msg: "", ok: false });
  const [checking, setChecking] = useState({});

  const latest = useRef(0); // a slow answer to an older filter is ignored
  const loadRows = () => {
    const seq = ++latest.current;
    const params = { ...Object.fromEntries(Object.entries(filters).filter(([, v]) => v)), limit };
    api.get("/api/email-log", { params })
      .then(({ data }) => { if (seq === latest.current) { setRows(data); setLoadedLimit(params.limit); } })
      .catch(() => { if (seq === latest.current) setRows([]); });
  };

  useEffect(() => {
    api.get("/api/email-log/health").then(({ data }) => setHealth(data)).catch(() => setHealth(null));
  }, []);

  useEffect(() => {
    const t = setTimeout(loadRows, filters.q ? 300 : 0);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters, limit]);

  const sendTest = async () => {
    setTestState({ sending: true, msg: "", ok: false });
    try {
      await api.post("/api/email-log/test", { to: testTo });
      setTestState({ sending: false, msg: `Test email sent to ${testTo}. Check the inbox and the Spam folder.`, ok: true });
      loadRows();
    } catch (err) {
      setTestState({ sending: false, msg: err.response?.data?.detail || "Test email failed", ok: false });
    }
  };

  const checkDelivery = async (id) => {
    setChecking((c) => ({ ...c, [id]: true }));
    try {
      const { data } = await api.post(`/api/email-log/${id}/refresh`);
      setRows((rs) => rs.map((r) => (r.id === id ? { ...r, ...data } : r)));
    } catch (err) {
      setRows((rs) => rs.map((r) => (r.id === id ? { ...r, last_event: err.response?.data?.detail || "lookup failed" } : r)));
    } finally {
      setChecking((c) => ({ ...c, [id]: false }));
    }
  };

  const week = health?.last_7_days || {};

  return (
    <div>
      <h2 className="font-display text-2xl text-ink">Email log</h2>
      <p className="text-sm text-ink/70 mt-1 mb-6">
        Every email sent as {health?.from || "Tina at JADE HR"}: who it went to, and whether it was delivered.
      </p>

      {health && !health.configured && (
        <div className="flex gap-2 items-start bg-rust-50 border-l-2 border-rust-500 p-3 mb-5 text-sm text-rust-600">
          <AlertTriangle size={16} className="mt-0.5 flex-shrink-0" />
          Email sending is not configured on the server (RESEND_API_KEY is missing), so no email can go out.
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
        <Stat label="Sent, last 7 days" value={week.sent ?? "—"} tone="text-jade-700" />
        <Stat label="Failed, last 7 days" value={week.failed ?? "—"} tone={week.failed ? "text-rust-600" : "text-ink"} />
        <Stat label="Skipped, last 7 days" value={week.skipped ?? "—"} tone={week.skipped ? "text-ochre-700" : "text-ink"} />
        <Stat label="Active staff with no email" value={health ? `${health.active_without_email} / ${health.active_employees}` : "—"} tone={health?.active_without_email ? "text-ochre-700" : "text-ink"} />
      </div>

      {health && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-8">
          <div className="bg-paper rounded-sm shadow-card p-5 text-sm space-y-1.5">
            <p className="font-display text-lg text-ink mb-1">Where emails go</p>
            <p><span className="text-ink/60"><abbr className="acr">HR</abbr> notifications:</span> {health.hr_notify_email}</p>
            <p><span className="text-ink/60">Salary-hold alerts:</span> {health.salary_hold_notify_email} + HR</p>
            <p>
              <span className="text-ink/60">New-joiner emails:</span>{" "}
              {health.new_joiner_recipients.length
                ? health.new_joiner_recipients.join(", ")
                : <>{health.hr_notify_email} <span className="text-ochre-700">(no list set; pick recipients under Leave Policy → New Joiner Email)</span></>}
            </p>
            <p>
              <span className="text-ink/60">Leave requests:</span> the employee’s leave approver and reporting manager, plus HR.{" "}
              {health.active_without_leave_approver > 0 && (
                <span className="text-ochre-700">{health.active_without_leave_approver} active staff have no leave approver, so only HR hears about their requests.</span>
              )}
            </p>
          </div>
          <div className="bg-paper rounded-sm shadow-card p-5">
            <p className="font-display text-lg text-ink mb-1">Send a test email</p>
            <p className="text-xs text-ink/60 mb-3">Confirms an inbox is receiving <abbr className="acr">HR</abbr> emails end to end.</p>
            <label htmlFor="email_test_to" className="block text-xs font-semibold text-ink/70 mb-1.5">Send the test to</label>
            <div className="flex gap-2">
              <input id="email_test_to" value={testTo} onChange={(e) => setTestTo(e.target.value)} placeholder="name@jadecouture.com" className={`${inputCls} flex-1`} type="email" />
              <button
                onClick={sendTest}
                disabled={testState.sending || !testTo.includes("@")}
                className="flex items-center gap-2 bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50 transition-colors"
              >
                <Send size={14} /> {testState.sending ? "Sending…" : "Send test email"}
              </button>
            </div>
            {testState.msg && (
              <p className={`text-sm mt-2 ${testState.ok ? "text-jade-700" : "text-rust-500"}`}>{testState.msg}</p>
            )}
          </div>
        </div>
      )}

      <div className="flex flex-wrap gap-2 mb-3">
        <select aria-label="Filter by email type" value={filters.kind} onChange={(e) => setFilters((f) => ({ ...f, kind: e.target.value }))} className={inputCls}>
          <option value="">All email types</option>
          {KIND_OPTIONS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select aria-label="Filter by status" value={filters.status} onChange={(e) => setFilters((f) => ({ ...f, status: e.target.value }))} className={inputCls}>
          <option value="">Any status</option>
          <option value="sent">Sent</option>
          <option value="failed">Failed</option>
          <option value="skipped">Skipped</option>
        </select>
        <button type="button" aria-pressed={filters.status === "failed"} onClick={() => setFilters((f) => ({ ...f, status: f.status === "failed" ? "" : "failed" }))}
          className={`rounded-sm border px-4 py-2 text-sm font-semibold ${filters.status === "failed" ? "bg-ledger-800 text-manila border-ledger-800" : "bg-paper border-ink/15 text-ink hover:border-jade-500"}`}>
          Failed only
        </button>
        <input aria-label="Search recipient or subject" value={filters.q} onChange={(e) => setFilters((f) => ({ ...f, q: e.target.value }))} placeholder="Search recipient or subject…" className={`${inputCls} flex-1 min-w-[200px]`} />
      </div>

      <div className="bg-paper rounded-sm shadow-card overflow-x-auto">
        {rows === null ? (
          <p className="p-5 text-sm text-ink/70"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>
        ) : rows.length === 0 ? (
          filters.kind || filters.status || filters.q ? (
            <EmptyState icon={Mail} title="No emails match these filters" action={{ label: "Clear filters", onClick: () => setFilters({ kind: "", status: "", q: "" }) }}>
              Try widening the search or removing a filter.
            </EmptyState>
          ) : (
            <EmptyState icon={Mail} title="No emails logged yet" action={{ label: "Send a test email", onClick: () => document.getElementById("email_test_to")?.focus() }}>
              Logging started on 1st October 2026.
            </EmptyState>
          )
        ) : (
          <table className="w-full text-sm tabular-nums">
            <thead>
              <tr className="text-left text-[11px] text-ink/60 border-b border-ink/10">
                <th className="px-4 py-2.5 font-semibold">When</th>
                <th className="px-4 py-2.5 font-semibold">Type</th>
                <th className="px-4 py-2.5 font-semibold">To</th>
                <th className="px-4 py-2.5 font-semibold">Subject</th>
                <th className="px-4 py-2.5 font-semibold">Status</th>
                <th className="px-4 py-2.5 font-semibold">Delivery</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className="border-b border-ink/5 last:border-0 align-top">
                  <td className="px-4 py-2.5 whitespace-nowrap text-ink/70 text-xs">{stamp(r.created_at)}</td>
                  <td className="px-4 py-2.5 whitespace-nowrap text-ink/80">{KIND_LABELS[r.kind] || r.kind}</td>
                  <td className="px-4 py-2.5 text-ink max-w-[260px]">
                    {r.to_email ? <MidTruncate text={r.to_email} tail={14} /> : <span className="text-ink/40">nobody</span>}
                    {r.cc?.length > 0 && <span className="block text-[11px] text-ink/50">cc {r.cc.join(", ")}</span>}
                  </td>
                  <td className="px-4 py-2.5 text-ink/80 max-w-[320px]"><span className="clamp-2" title={r.subject}>{r.subject}</span></td>
                  <td className="px-4 py-2.5">
                    <span className={`text-xs font-semibold px-2 py-0.5 rounded-sm capitalize ${STATUS_STYLES[r.status] || ""}`}>{r.status}</span>
                    {r.error && <span className="block text-[11px] text-ink/60 mt-1 max-w-[220px] break-words">{REASON_LABELS[r.error] || r.error}</span>}
                  </td>
                  <td className="px-4 py-2.5 whitespace-nowrap">
                    {r.provider_id ? (
                      <div className="flex items-center gap-2">
                        {r.last_event && (
                          <span className={`text-xs font-semibold capitalize ${EVENT_STYLES[r.last_event] || "text-ink/70"}`}>
                            {r.last_event === "delivered" && <CheckCircle2 size={12} className="inline mr-1" />}
                            {r.last_event.replace(/_/g, " ")}
                          </span>
                        )}
                        <button
                          onClick={() => checkDelivery(r.id)}
                          disabled={checking[r.id]}
                          className="inline-flex items-center gap-1 text-xs text-jade-700 hover:underline disabled:opacity-50"
                        >
                          <RefreshCw size={11} className={checking[r.id] ? "animate-spin" : ""} /> {r.last_event ? "Recheck" : "Check"}
                        </button>
                      </div>
                    ) : (
                      <span className="text-xs text-ink/40">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {rows?.length >= loadedLimit && (
        <div className="flex flex-wrap items-center gap-3 mt-3 text-xs text-ink/70">
          <span>Showing the latest {rows.length}</span>
          {loadedLimit < LIMIT_STEPS[LIMIT_STEPS.length - 1] ? (
            <button type="button" onClick={() => setLimit(LIMIT_STEPS.find((n) => n > loadedLimit))}
              className="border border-ink/15 bg-paper px-3 py-1.5 rounded-sm font-semibold text-ink hover:border-jade-500">Load more</button>
          ) : <span>Narrow the filters to find older emails.</span>}
        </div>
      )}
    </div>
  );
}
