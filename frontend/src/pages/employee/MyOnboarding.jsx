import { useEffect, useState } from "react";

import EmptyState from "../../components/EmptyState.jsx";
import api from "../../lib/api.js";

function DetailField({ label, value }) {
  return (
    <div>
      <p className="text-[10px] text-ink/70">{label}</p>
      <p className="text-sm text-ink">{value || "—"}</p>
    </div>
  );
}

function DetailGroup({ title, children }) {
  return (
    <div>
      <h4 className="text-xs font-semibold text-ink/70 mb-2">{title}</h4>
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-4">{children}</div>
    </div>
  );
}

function DocLink({ label, url }) {
  if (!url) return null;
  return (
    <a href={url} target="_blank" rel="noreferrer" className="text-xs text-jade-600 underline inline-flex items-center min-h-[44px] sm:min-h-0 sm:py-1">
      {label}
    </a>
  );
}

// Read-only view of the details a new joinee submitted through the public
// /onboarding/new form — self-view of GET /api/onboarding/my-submission,
// which is only ever populated once HR (or the automatic biometric-code
// match in employee_roster_sync.py) resolves that submission onto this
// employee's own record.
export default function MyOnboarding() {
  const [submission, setSubmission] = useState(null);
  const [notFound, setNotFound] = useState(false);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.get("/api/onboarding/my-submission")
      .then(({ data }) => setSubmission(data))
      .catch((err) => {
        if (err.response?.status === 404) setNotFound(true);
        // Any other error used to fall through and crash on submission.address_line1.
        else setFailed(true);
      })
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <p className="text-ink/70 text-sm"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>;

  if (failed || (!notFound && !submission)) {
    return (
      <div className="bg-paper rounded-sm shadow-card p-6" role="alert">
        <h2 className="font-display text-2xl text-ink mb-2">My onboarding details</h2>
        <p className="text-sm text-ink/80 mb-4">Your onboarding details could not be loaded. Check your connection and try again.</p>
        <button onClick={() => window.location.reload()} className="min-h-[44px] bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 transition-colors">
          Try again
        </button>
      </div>
    );
  }

  if (notFound) {
    return (
      <div className="bg-paper rounded-sm shadow-card p-6">
        <h2 className="font-display text-2xl text-ink mb-2">My onboarding details</h2>
        <EmptyState title="No onboarding details on file yet" action={{ label: "See how to reach HR", to: "/employee/help" }}>
          Either you joined before the online form existed, or your submission isn’t linked to your employee record yet. If this is still empty a few days after your biometric attendance started, check with HR.
        </EmptyState>
      </div>
    );
  }

  const fromRecord = submission.source === "employee_record";
  const address = [submission.address_line1, submission.address_line2, submission.address_line3, submission.address_line4]
    .filter(Boolean).join("\n");

  return (
    <div>
      <h2 className="font-display text-2xl text-ink mb-1">My onboarding details</h2>
      <p className="text-xs text-ink/70 font-nums mb-6">
        {fromRecord
          ? "These are the details HR holds on your employee record. Aadhaar, PAN and account numbers show only the last 4 digits, and your documents are kept by HR."
          : `What you submitted on the joining-formalities form, submitted ${new Date(submission.submitted_at).toLocaleDateString()}.`}
        {" "}If anything here is wrong, let HR know so it can be corrected on your employee record.
      </p>

      <div className="bg-paper rounded-sm shadow-card p-6 space-y-6">
        <DetailGroup title="Personal">
          {fromRecord && <DetailField label="Employee code" value={submission.employee_code} />}
          <DetailField label="Full name" value={submission.full_name} />
          <DetailField label="Date of Birth" value={submission.date_of_birth} />
          <DetailField label="Mobile" value={submission.mobile} />
          <DetailField label="Emergency Contact" value={submission.emergency_contact_no} />
          <DetailField label="Email" value={submission.email} />
        </DetailGroup>

        <div>
          <h4 className="text-xs font-semibold text-ink/70 mb-2">Permanent address</h4>
          <p className="text-sm text-ink whitespace-pre-line">{address || "—"}</p>
        </div>

        {(() => {
          const current = fromRecord ? submission.current_address
            : (submission.current_same_as_permanent ? address : [1, 2, 3, 4].map((n) => submission[`current_address_line${n}`]).filter(Boolean).join("\n"));
          return current ? (
            <div>
              <h4 className="text-xs font-semibold text-ink/70 mb-2">Current address</h4>
              <p className="text-sm text-ink whitespace-pre-line">{current}</p>
            </div>
          ) : null;
        })()}

        <DetailGroup title="Employment">
          <DetailField label="Designation" value={submission.designation} />
          <DetailField label="Department" value={submission.department} />
          <DetailField label="Place of work" value={submission.place_of_work} />
          <DetailField label="Date of joining" value={submission.date_of_joining} />
          <DetailField label="Timings + Days" value={submission.timings_and_days} />
          {fromRecord && <DetailField label="Company" value={submission.company} />}
          {fromRecord && <DetailField label="Reporting manager" value={submission.reporting_manager} />}
          {fromRecord && <DetailField label="Shift hours" value={submission.shift_hours} />}
          {fromRecord && <DetailField label="Confirmation date" value={submission.confirmation_date} />}
        </DetailGroup>

        <DetailGroup title="Bank">
          <DetailField label="Bank Name and Branch" value={submission.bank_name} />
          <DetailField label="Account no" value={submission.bank_account_no} />
          <DetailField label="IFSC" value={submission.bank_ifsc} />
        </DetailGroup>

        {!fromRecord && <div>
          <h4 className="text-xs font-semibold text-ink/70 mb-2">Documents</h4>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-4 mb-2">
            <DetailField label="Aadhar No" value={submission.aadhar_no} />
            <DetailField label="PAN No" value={submission.pan_no} />
          </div>
          <div className="flex flex-col items-start">
            <DocLink label="Aadhar Card — Front" url={submission.aadhar_front_url} />
            <DocLink label="Aadhar Card — Back" url={submission.aadhar_back_url} />
            <DocLink label="PAN Card" url={submission.pan_card_url} />
            <DocLink label="Photo" url={submission.photo_url} />
            <DocLink label="Resume" url={submission.resume_url} />
          </div>
        </div>}
        {fromRecord && (
          <div>
            <h4 className="text-xs font-semibold text-ink/70 mb-2">Documents</h4>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-4">
              <DetailField label="Aadhar No" value={submission.aadhar_no} />
              <DetailField label="PAN No" value={submission.pan_no} />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
