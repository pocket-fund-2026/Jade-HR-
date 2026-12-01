import { CheckCircle2, Send } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import MonthPicker from "../../components/MonthPicker.jsx";
import PayslipDetail from "../../components/PayslipDetail.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";
import { currentPayPeriod } from "../../lib/format.js";

const currentPeriod = currentPayPeriod();

export default function MyPayslip() {
  const { user } = useAuth();
  const isHr = user?.role === "hr";
  const [year, setYear] = useState(currentPeriod.year);
  const [month, setMonth] = useState(currentPeriod.month);
  const [summary, setSummary] = useState(null);
  const [submissions, setSubmissions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [submitMsg, setSubmitMsg] = useState(null); // { ok, text } after a submit

  const load = () => {
    setLoading(true);
    Promise.all([
      api.get("/api/me/payroll", { params: { year, month } }),
      isHr ? api.get("/api/me/payslip-approvals") : Promise.resolve({ data: [] }),
    ])
      .then(([payroll, approvals]) => {
        setSummary(payroll.data);
        setSubmissions(approvals.data);
      })
      .finally(() => setLoading(false));
  };

  useEffect(load, [year, month]);

  const currentSubmission = useMemo(
    () => submissions.find((s) => s.period_year === year && s.period_month === month),
    [submissions, year, month],
  );

  const submit = async () => {
    setSubmitting(true);
    setSubmitMsg(null);
    try {
      await api.post("/api/me/payslip-approvals", { period_year: year, period_month: month });
      setSubmitMsg({ ok: true, text: "Sent to Accounts for sign-off. You’ll see Approved here once they sign it." });
      load();
    } catch (e) {
      setSubmitMsg({ ok: false, text: typeof e?.response?.data?.detail === "string" ? e.response.data.detail : "Could not submit. Try again." });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-6 no-print">
        <div>
          <h2 className="font-display text-2xl text-ink">My payslip</h2>
          {isHr && <p className="text-xs text-ink/70 mt-0.5">Your own payslip — submit each period to Accounts for sign-off.</p>}
        </div>
        <MonthPicker year={year} month={month} onChange={(y, m) => { setSubmitMsg(null); setYear(y); setMonth(m); }} />
      </div>

      {isHr && !loading && (
        <div className="bg-paper rounded-sm shadow-card px-5 py-4 mb-6 flex items-center justify-between gap-4 no-print">
          <div>
            {currentSubmission ? (
              <div className="flex items-center gap-2">
                <StampBadge status={currentSubmission.status}>{currentSubmission.status}</StampBadge>
                {currentSubmission.status === "approved" && (
                  <span className="text-xs text-ink/70 flex items-center gap-1"><CheckCircle2 size={13} className="text-jade-600" /> Approved by accounts</span>
                )}
                {currentSubmission.admin_note && <span className="text-xs text-ink/70">— {currentSubmission.admin_note}</span>}
              </div>
            ) : (
              <p className="text-sm text-ink/70">Not yet submitted for this period.</p>
            )}
            {submitMsg && (
              <p role={submitMsg.ok ? "status" : "alert"} className={`text-xs mt-1.5 flex items-center gap-1 ${submitMsg.ok ? "text-jade-700" : "text-rust-500"}`}>
                {submitMsg.ok && <CheckCircle2 size={13} />} {submitMsg.text}
              </p>
            )}
          </div>
          {(!currentSubmission || currentSubmission.status === "rejected") && (
            <button
              onClick={submit}
              disabled={submitting}
              className="flex items-center gap-1.5 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors flex-shrink-0"
            >
              <Send size={13} /> {submitting ? "Submitting…" : currentSubmission ? "Resubmit for Approval" : "Submit for Approval"}
            </button>
          )}
        </div>
      )}

      {loading || !summary ? <p className="text-ink/70">Loading ledger…</p> : <PayslipDetail summary={summary} selfService />}
    </div>
  );
}
