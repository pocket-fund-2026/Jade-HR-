import { useEffect, useState } from "react";

import EmptyState from "../../components/EmptyState.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import { ApprovalCard, CardList, PageHeader, TeamTabs } from "../../components/TeamUI.jsx";
import api from "../../lib/api.js";
import { formatHolidayDate } from "../../lib/format.js";

function ExitCard({ exit, onChanged }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const done = exit.handover?.status === "completed";

  const save = async (status) => {
    setBusy(true);
    setError("");
    try {
      await api.put(`/api/exit-records/me/team/${exit.id}/handover`, { status, notes: note });
      onChanged();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save, try again");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ApprovalCard
      person={exit.employee}
      meta={[exit.employee?.department, exit.employee?.location].filter(Boolean).join(" · ")}
      title={`Last working day ${exit.last_working_day ? formatHolidayDate(exit.last_working_day) : "to be set"}`}
      aside={done && <StampBadge status="approved">Handover signed</StampBadge>}
      footer={!exit.handover ? null : done ? (
        <button type="button" disabled={busy} onClick={() => save("pending")} className="text-xs text-ink/60 hover:underline">Reopen handover</button>
      ) : (
        <>
          <input aria-label="Note" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional)" className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 mb-3" />
          <button type="button" disabled={busy} onClick={() => save("completed")} className="bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors">Handover complete</button>
          {error && <p className="text-xs text-rust-500 mt-2">{error}</p>}
        </>
      )}
    >
      <p className="text-sm text-ink/70">Confirm that this person's work, files and responsibilities have been handed over. Other departments sign their own rows.</p>
      {done && exit.handover?.signed_by && <p className="text-xs text-ink/60">Signed by {exit.handover.signed_by}</p>}
    </ApprovalCard>
  );
}

export default function TeamExit() {
  const [exits, setExits] = useState([]);
  const [loading, setLoading] = useState(true);
  const load = (silent) => {
    if (!silent) setLoading(true);
    api.get("/api/exit-records/me/team").then(({ data }) => setExits(data)).finally(() => setLoading(false));
  };
  useEffect(() => { load(); }, []);

  return (
    <div>
      <TeamTabs />
      <PageHeader title="Team exits" subtitle="People who report to you and are serving their notice. Sign off their handover." />
      <CardList loading={loading} empty={<EmptyState title="No exits in progress" action={{ label: "Open team leave", to: "/employee/team-leave" }}>When someone on your team resigns, they appear here for your handover sign-off.</EmptyState>}>
        {exits.map((e) => <ExitCard key={e.id} exit={e} onChanged={() => load(true)} />)}
      </CardList>
    </div>
  );
}
