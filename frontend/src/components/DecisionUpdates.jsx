import { Bell, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import api from "../lib/api.js";
import { useAuth } from "../lib/auth.jsx";

const POLL_MS = 60000;

/** "Your request was decided": shows on any employee page while the app is open, until dismissed. The seen marker lives on the device. */
export default function DecisionUpdates() {
  const { user } = useAuth();
  const key = `jade_updates_seen_${user?.id}`;
  const [items, setItems] = useState([]);

  const load = () => {
    if (!user?.id) return;
    let since = localStorage.getItem(key);
    if (!since) { localStorage.setItem(key, new Date().toISOString()); return; }   // first visit: the dashboard banner covers older ones
    api.get("/api/me/updates", { params: { since } }).then(({ data }) => setItems(data)).catch(() => {});
  };
  useEffect(() => { load(); const t = setInterval(load, POLL_MS); return () => clearInterval(t); }, [user?.id]);

  if (!items.length) return null;
  const dismiss = () => { localStorage.setItem(key, new Date().toISOString()); setItems([]); };
  return (
    <div role="status" className="mb-5 rounded-sm border border-jade-500/30 bg-jade-500/[0.07] px-4 py-3 flex items-start gap-3">
      <Bell size={16} className="text-jade-700 mt-0.5 flex-shrink-0" />
      <ul className="flex-1 text-sm text-ink space-y-0.5">
        {items.slice(0, 4).map((i) => (
          <li key={`${i.kind}-${i.id}`}>
            {i.title}: <strong className={i.status === "approved" ? "text-jade-700" : "text-rust-500"}>{i.status === "approved" ? "approved" : "not approved"}</strong>
            {i.note ? <span className="text-ink/65">, {i.note}</span> : null}
          </li>
        ))}
        {items.length > 4 && <li className="text-ink/65">and {items.length - 4} more</li>}
      </ul>
      <Link to="/employee" onClick={dismiss} className="text-xs font-semibold text-jade-700 hover:underline whitespace-nowrap">See details</Link>
      <button type="button" onClick={dismiss} aria-label="Dismiss" className="p-1 text-ink/60 hover:text-ink"><X size={14} /></button>
    </div>
  );
}
