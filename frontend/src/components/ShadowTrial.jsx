import { useEffect, useState } from "react";

import api from "../lib/api.js";

/** The auto-approve trial for leave disputes: what the system would have suggested versus what people decided. Read-only. */
export default function ShadowTrial() {
  const [d, setD] = useState(null);
  const [open, setOpen] = useState(false);
  useEffect(() => { api.get("/api/disputes/shadow-report").then(({ data }) => setD(data)).catch(() => setD(null)); }, []);
  if (!d) return null;
  return (
    <div className="mb-4 rounded-sm border border-ink/10 bg-paper px-4 py-3 text-sm">
      <button className="w-full text-left flex flex-wrap items-center justify-between gap-2" onClick={() => setOpen(!open)}>
        <span className="font-semibold text-ink">Auto-approve trial for leave disputes <span className="font-normal text-ink/60">(suggest only, nothing is decided automatically)</span></span>
        <span className="text-xs text-ink/60">{d.suggested_approve} suggestions decided · {d.matched} matched · {d.wrong} not · {open ? "hide" : "details"}</span>
      </button>
      <p className={`text-xs mt-1 ${d.wrong ? "text-rust-500" : "text-ink/70"}`}>{d.verdict}</p>
      {open && (
        <div className="mt-3 space-y-2">
          <p className="text-xs text-ink/60">{d.decided} leave disputes decided with a suggestion on record; {d.approved_total} approved, {d.approved_not_suggested} of those it would have left for a person.</p>
          {!d.started || !d.recent.length ? <p className="text-xs text-ink/50">No decided disputes yet. The trial records a suggestion each time a person settles a leave dispute.</p> : (
            <table className="w-full text-xs">
              <thead><tr className="text-left text-ink/50"><th className="py-1 pr-3">Day</th><th className="pr-3">It suggested</th><th className="pr-3">A person decided</th><th>Why it suggested that</th></tr></thead>
              <tbody>
                {d.recent.map((r, i) => (
                  <tr key={i} className="border-t border-ink/10">
                    <td className="py-1 pr-3 whitespace-nowrap">{r.date}</td>
                    <td className="pr-3">{r.suggested === "approve" ? "could approve" : "needs a person"}</td>
                    <td className={`pr-3 ${r.suggested === "approve" && r.decided === "rejected" ? "text-rust-500 font-semibold" : ""}`}>{r.decided} ({r.by || "?"})</td>
                    <td className="text-ink/60">{r.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}
