import { useEffect, useState } from "react";
import api from "../lib/api.js";
import { useAuth } from "../lib/auth.jsx";

const day = (iso) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "long", timeZone: "Asia/Kolkata" });

// Monthly lock on staff requests (25th, 12 noon IST). Everyone signed in sees it, all month.
export default function RequestsWindowBanner() {
  const { user } = useAuth();
  const [w, setW] = useState(null);

  useEffect(() => {
    if (!user) return undefined;
    const load = () => api.get("/api/applications-window").then((r) => setW(r.data)).catch(() => {});
    load();
    const timer = setInterval(load, 5 * 60 * 1000);
    return () => clearInterval(timer);
  }, [user]);

  if (!user || !w) return null;
  let text = `Every month on the 25th at 12 noon, requests close (leave, absence, disputes, WFH, loans) until the night of the 26th. Next: ${day(w.closes_at)}. Approvals continue.`;
  if (w.locked) text = `Requests are closed until ${day(w.reopens_at)}. Approvers, HR, Accounts and admins can still approve and edit.`;
  return (
    <div role="status" className={`print:hidden text-center text-sm px-4 py-2 ${w.locked ? "bg-ledger-900 text-manila font-semibold" : "bg-jade-500/10 text-ledger-900"}`}>
      {text}
    </div>
  );
}
