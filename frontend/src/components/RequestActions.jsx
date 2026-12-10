import { Check, Circle } from "lucide-react";
import { useState } from "react";

import api from "../lib/api.js";
import { formatDate } from "./../lib/format.js";
import { useConfirm } from "./ConfirmDialog.jsx";

/** Sent -> Waiting for X / Approved by Y, from the server's own `timeline`. */
export function Timeline({ steps }) {
  if (!steps?.length) return null;
  return (
    <ol className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-ink/65">
      {steps.map((s, i) => (
        <li key={i} className={`inline-flex items-center gap-1 ${s.done ? "" : "text-ochre-700"}`}>
          {s.done ? <Check size={11} className="text-jade-700" /> : <Circle size={9} />}
          <span>{s.step}{s.at ? ` · ${formatDate(s.at)}` : ""}</span>
        </li>
      ))}
    </ol>
  );
}

/**
 * Edit the wording of, or take back, your own PENDING request.
 * kind: "leave" | "dispute". Dates/type are fixed once sent (the server says so too): withdraw and send a new one.
 */
export function PendingControls({ kind, id, reason, onChanged }) {
  const confirm = useConfirm();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(reason || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const base = kind === "leave" ? `/api/me/leave-requests/${id}` : `/api/me/disputes/${id}`;

  const save = async () => {
    setBusy(true); setError("");
    try { await api.put(base, { reason: text }); setEditing(false); onChanged?.("Updated."); }
    catch (err) { setError(err.response?.data?.detail || "Could not save"); } finally { setBusy(false); }
  };
  const withdraw = async () => {
    if (!(await confirm(`Withdraw this ${kind === "leave" ? "leave request" : "dispute"}? It will be taken off your approver's list. You can send a new one any time.`, { confirmLabel: "Withdraw", danger: true }))) return;
    setBusy(true); setError("");
    try { await api.delete(base); onChanged?.("Withdrawn."); }
    catch (err) { setError(err.response?.data?.detail || "Could not withdraw"); setBusy(false); }
  };

  return (
    <div className="mt-1.5">
      {!editing ? (
        <div className="flex gap-3 text-xs">
          <button type="button" onClick={() => setEditing(true)} className="font-semibold text-jade-700 hover:underline">Edit reason</button>
          <button type="button" disabled={busy} onClick={withdraw} className="font-semibold text-rust-500 hover:underline">Withdraw</button>
        </div>
      ) : (
        <div className="space-y-1.5 max-w-sm">
          <textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} aria-label="Reason"
            className="w-full rounded-sm border border-ink/15 bg-manila/40 px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500" />
          <div className="flex gap-3 text-xs">
            <button type="button" disabled={busy || text.trim().length < 3} onClick={save} className="font-semibold text-jade-700 hover:underline disabled:opacity-50">{busy ? "Saving…" : "Save"}</button>
            <button type="button" onClick={() => { setEditing(false); setText(reason || ""); }} className="text-ink/70">Cancel</button>
          </div>
        </div>
      )}
      {error && <p role="alert" className="text-xs text-rust-500 mt-1">{error}</p>}
    </div>
  );
}
