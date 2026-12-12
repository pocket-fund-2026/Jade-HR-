import { useCallback, useEffect, useState } from "react";

import api from "./api.js";

const POLL_MS = 25000;
const EMPTY = { leave: 0, disputes: 0, visits: 0, absence: 0, exits: 0 };

// One poll for everything a reporting manager has waiting, shared by the
// employee and admin layouts so the team sub-menu badges look the same in both.
export default function useTeamPending(enabled) {
  const [pendingTeam, setPendingTeam] = useState(EMPTY);
  const [overdueLeave, setOverdueLeave] = useState(0);

  const refetchPendingCount = useCallback(() => {
    if (!enabled) return;
    Promise.all([
      api.get("/api/me/team-leave-requests", { params: { status: "pending" } }).then(({ data }) => {
        const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
        const waited = (r) => (r.created_at ? (Date.parse(today) - Date.parse(r.created_at.slice(0, 10))) / 86400000 : 0);
        setOverdueLeave(data.filter((r) => waited(r) > 2).length);
        return data.length;
      }).catch(() => null),
      api.get("/api/me/team-disputes", { params: { status: "pending" } }).then(({ data }) => data.length).catch(() => null),
      api.get("/api/market-visits/my-team", { params: { status: "pending" } }).then(({ data }) => data.length).catch(() => null),
      api.get("/api/absence-requests/my-team", { params: { status: "pending" } }).then(({ data }) => data.length).catch(() => null),
      api.get("/api/exit-records/me/team").then(({ data }) => data.filter((e) => e.handover && e.handover.status !== "completed").length).catch(() => null),
    ]).then(([leave, disputes, visits, absence, exits]) => setPendingTeam((p) => ({
      leave: leave ?? p.leave, disputes: disputes ?? p.disputes, visits: visits ?? p.visits, absence: absence ?? p.absence, exits: exits ?? p.exits,
    })));
  }, [enabled]);

  useEffect(() => {
    if (!enabled) return undefined;
    refetchPendingCount();
    const interval = setInterval(refetchPendingCount, POLL_MS);
    return () => clearInterval(interval);
  }, [enabled, refetchPendingCount]);

  return { pendingTeam, overdueLeave, refetchPendingCount };
}
