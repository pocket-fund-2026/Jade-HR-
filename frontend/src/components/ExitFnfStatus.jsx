import { CheckCircle2, Circle } from "lucide-react";
import { useEffect, useState } from "react";

import api from "../lib/api.js";
import { formatDate } from "../lib/format.js";

/** A leaver's own Full & Final status: each clearance row, signed or not, and the names of the heads still to sign. */
export default function ExitFnfStatus() {
  const [st, setSt] = useState(null);
  useEffect(() => {
    let live = true;
    const load = () => api.get("/api/me/exit-status", { skipAuthRedirect: true }).then(({ data }) => { if (live) setSt(data); }).catch(() => {});
    load();
    const t = setInterval(load, 120000);
    return () => { live = false; clearInterval(t); };
  }, []);

  if (!st?.has_exit || !Array.isArray(st.rows)) return null;
  const waiting = Array.isArray(st.waiting_on) ? st.waiting_on : [];
  return (
    <div className="bg-paper border border-ink/15 rounded-sm px-4 py-4 mb-6 no-print">
      <div className="flex flex-wrap items-baseline justify-between gap-2 mb-1">
        <p className="text-sm font-semibold text-ink">Full &amp; Final status</p>
        <p className="text-xs text-ink/65 font-nums">{st.signed} of {st.total} sign-offs done · last working day {formatDate(st.last_working_day)}</p>
      </div>
      <p className="text-sm text-ink/80 mb-3">
        {st.cleared
          ? "Everyone has signed. HR will complete your Full & Final settlement."
          : <>Still to sign: <strong className="text-ink">{waiting.join(", ") || "HR"}</strong></>}
      </p>
      <ul className="grid sm:grid-cols-2 gap-x-6 gap-y-1.5 text-sm">
        {st.rows.map((r) => (
          <li key={r.department} className="flex items-start gap-2">
            {r.done ? <CheckCircle2 size={15} className="text-jade-700 mt-0.5 flex-shrink-0" /> : <Circle size={15} className="text-ochre-700 mt-0.5 flex-shrink-0" />}
            <span className={r.done ? "text-ink/75" : "text-ink"}>
              {r.department}
              <span className="block text-[11px] text-ink/60">
                {r.done ? `Signed${r.signed_by ? ` by ${r.signed_by}` : ""}${r.signed_at ? ` · ${formatDate(r.signed_at)}` : ""}` : `Waiting for ${(r.waiting_on || []).join(", ")}`}
              </span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
