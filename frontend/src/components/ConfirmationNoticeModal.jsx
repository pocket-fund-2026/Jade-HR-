import { CheckCircle2 } from "lucide-react";
import { useEffect, useState } from "react";

import api from "../lib/api.js";
import { formatDate } from "../lib/format.js";

// Persistent pop-up for a confirmation-notice recipient: every recently confirmed employee stays
// here, blocking, until the recipient presses Acknowledge. No close button on purpose (like FNF).
const POLL_MS = 60000;

export default function ConfirmationNoticeModal() {
  const [items, setItems] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = () => api.get("/api/confirmations/notices", { skipAuthRedirect: true }).then(({ data }) => setItems(Array.isArray(data) ? data : [])).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, POLL_MS);
    return () => clearInterval(t);
  }, []);

  const current = items[0];
  if (!current) return null;

  const ack = async () => {
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/confirmations/notices/${current.employee_id}/ack`);
      setItems((prev) => prev.filter((i) => i.employee_id !== current.employee_id));
    } catch (e) {
      setError(e.response?.data?.detail || "Could not acknowledge. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" role="alertdialog" aria-modal="true" aria-label="Employee confirmed">
      <div className="absolute inset-0 bg-ledger-900/60" />
      <div className="relative bg-paper rounded-sm shadow-stamp w-full max-w-[460px] p-6">
        <div className="flex items-center gap-2 mb-3">
          <CheckCircle2 size={18} className="text-jade-600" />
          <p className="font-display text-lg text-ink">Employee confirmed{items.length > 1 ? ` (${items.length} to acknowledge)` : ""}</p>
        </div>
        <p className="text-sm text-ink/85">
          <strong className="text-ink">{current.name}</strong> ({current.employee_code}) was confirmed on {formatDate(current.confirmed_on)}.
        </p>
        <p className="text-xs text-ink/65 mt-1">{[current.designation, current.department, current.location].filter(Boolean).join(" · ")}</p>
        {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mt-3">{error}</p>}
        <button onClick={ack} disabled={busy} className="mt-5 w-full bg-jade-600 text-white rounded-sm px-4 py-2 text-sm font-semibold hover:bg-jade-700 disabled:opacity-50">
          {busy ? "Saving…" : "Acknowledge"}
        </button>
      </div>
    </div>
  );
}
