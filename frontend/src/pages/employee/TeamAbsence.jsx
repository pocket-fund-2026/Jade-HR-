import { useEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";

import EmptyState from "../../components/EmptyState.jsx";
import SlidingTabs from "../../components/SlidingTabs.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import { AllCaughtUp, ApprovalCard, CardList, DecisionBar, MoreText, PageHeader, ReviewProgress, TeamTabs, Waiting, oldestFirst, useReviewSession } from "../../components/TeamUI.jsx";
import api from "../../lib/api.js";
import { formatHolidayDate } from "../../lib/format.js";

const TABS = [
  { key: "pending", label: "Pending" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
];
const range = (r) => (r.start_date === r.end_date ? formatHolidayDate(r.start_date) : `${formatHolidayDate(r.start_date)} – ${formatHolidayDate(r.end_date)}`);

function AbsenceCard({ request, onResolved }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = request.status === "pending";

  const resolve = async (action, adminNote) => {
    setBusy(true);
    setError("");
    try {
      await api.put(`/api/absence-requests/my-team/${request.id}`, { action, admin_note: adminNote });
      onResolved(request.id);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save, try again");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ApprovalCard
      person={request.hr_employees}
      meta={<>{[request.department, request.hr_employees?.location].filter(Boolean).join(" · ")}{pending && request.created_at && <> · <Waiting since={request.created_at} /></>}</>}
      title={`${range(request)}${request.number_of_days ? ` · ${request.number_of_days} day${Number(request.number_of_days) === 1 ? "" : "s"}` : ""}`}
      aside={!pending && <StampBadge status={request.status}>{request.status}</StampBadge>}
      footer={pending && (
        <>
          <DecisionBar note={note} onNote={setNote} busy={busy} noteRequired={false} onReject={(n) => resolve("reject", n)} onApprove={(n) => resolve("approve", n)} rejectLabel="Reject" approveLabel="Approve absence" />
          {error && <p className="text-xs text-rust-500 mt-2">{error}</p>}
        </>
      )}
    >
      <MoreText text={request.details} />
      {request.attachment_url && <a href={request.attachment_url} target="_blank" rel="noreferrer" className="text-jade-600 hover:underline text-xs">View attachment</a>}
      {!pending && request.admin_note && <p className="text-xs text-ink/60">Remark: {request.admin_note}</p>}
    </ApprovalCard>
  );
}

export default function TeamAbsence() {
  const { refetchPendingCount } = useOutletContext() || {};
  const [tab, setTab] = useState("pending");
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [reviewed, markReviewed] = useReviewSession(tab);

  const load = (silent) => {
    if (!silent) setLoading(true);
    api.get("/api/absence-requests/my-team", { params: { status: tab } })
      .then(({ data }) => setRequests(tab === "pending" ? [...data].sort(oldestFirst("created_at")) : data))
      .finally(() => setLoading(false));
  };
  const onResolved = (id) => { setRequests((rs) => rs.filter((r) => r.id !== id)); markReviewed(); load(true); refetchPendingCount?.(); };
  useEffect(() => { load(); }, [tab]);

  return (
    <div>
      <TeamTabs />
      <PageHeader title="Team work absence" subtitle="Work absence requests from people who report to you, longest-waiting first." />
      <SlidingTabs tabs={TABS} value={tab} onChange={setTab} className="flex gap-1 mb-4" />
      {tab === "pending" && !loading && <ReviewProgress reviewed={reviewed} remaining={requests.length} noun="absence request" />}
      {tab === "pending" && !loading && reviewed > 0 && requests.length === 0 ? (
        <AllCaughtUp reviewed={reviewed} noun="absence request" />
      ) : (
        <CardList
          loading={loading}
          empty={<EmptyState title={`No ${tab} absence requests`} action={tab === "pending" ? { label: "Open team leave", to: "/employee/team-leave" } : { label: "View pending requests", onClick: () => setTab("pending") }}>{tab === "pending" ? "You're all caught up. New requests from your team will appear here." : `Requests you have ${tab} will be listed here.`}</EmptyState>}
        >
          {requests.map((r) => <AbsenceCard key={r.id} request={r} onResolved={onResolved} />)}
        </CardList>
      )}
    </div>
  );
}
