import { useEffect, useState } from "react";

import EmptyState from "../../components/EmptyState.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import { AllCaughtUp, ApprovalCard, CardList, DecisionBar, MoreText, PageHeader, ReviewProgress, TeamTabs, oldestFirst, useReviewSession } from "../../components/TeamUI.jsx";
import api from "../../lib/api.js";
import { formatHolidayDate } from "../../lib/format.js";

const range = (r) => (r.start_date === r.end_date ? formatHolidayDate(r.start_date) : `${formatHolidayDate(r.start_date)} – ${formatHolidayDate(r.end_date)}`);

function ConfirmCard({ request, onResolved }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const confirm = async (confirmed) => {
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/wfh-requests/${request.id}/confirm-completion`, { confirmed, note });
      onResolved(request.id);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save — try again");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ApprovalCard
      person={request.hr_employees}
      title={range(request)}
      footer={
        <>
          <DecisionBar
            note={note} onNote={setNote} busy={busy} noteRequired={false}
            onReject={() => confirm(false)} onApprove={() => confirm(true)}
            rejectLabel="Not completed" approveLabel="Work completed"
          />
          {error && <p className="text-xs text-rust-500 mt-2">{error}</p>}
        </>
      }
    >
      <MoreText text={request.reason} />
    </ApprovalCard>
  );
}

export default function TeamWFH() {
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [reviewed, markReviewed] = useReviewSession();

  const load = (silent) => {
    if (!silent) setLoading(true);
    api.get("/api/wfh-requests/my-team", { params: { status: "approved" } }).then(({ data }) => setRequests(data)).finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, []);

  // Confirm the first day first (oldest WFH day at the top); the server sends newest first.
  const awaiting = requests.filter((r) => r.work_completed === null || r.work_completed === undefined).sort(oldestFirst("start_date"));
  const confirmed = requests.filter((r) => r.work_completed !== null && r.work_completed !== undefined);

  return (
    <div>
      <TeamTabs />
      <PageHeader title="Team WFH" subtitle="Approved work-from-home days from your team, oldest first. Confirm whether the assigned work was done." />
      {!loading && <ReviewProgress reviewed={reviewed} remaining={awaiting.length} noun="WFH day" />}
      {!loading && reviewed > 0 && awaiting.length === 0 ? (
        <AllCaughtUp reviewed={reviewed} noun="WFH day" />
      ) : (
      <CardList
        loading={loading}
        empty={<EmptyState title="Nothing to confirm" action={{ label: "Open team leave", to: "/employee/team-leave" }}>Approved work-from-home days from your team appear here so you can confirm the work was done.</EmptyState>}
      >
        {awaiting.map((r) => (
          <ConfirmCard
            key={r.id} request={r}
            onResolved={() => { markReviewed(); setRequests((rs) => rs.filter((x) => x.id !== r.id)); load(true); }}
          />
        ))}
      </CardList>
      )}

      {confirmed.length > 0 && (
        <div className="mt-8">
          <p className="text-xs font-semibold text-ink/70 mb-2">Already confirmed</p>
          <ul className="bg-paper rounded-sm shadow-card divide-y divide-ink/[0.07]">
            {confirmed.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
                <span className="min-w-0">
                  <span className="block text-sm text-ink">{r.hr_employees?.first_name} {r.hr_employees?.last_name}</span>
                  <span className="block text-xs text-ink/60 font-nums">{range(r)}</span>
                </span>
                <StampBadge status={r.work_completed ? "approved" : "rejected"}>
                  {r.work_completed ? "Completed — 50% pay" : "Not completed"}
                </StampBadge>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
