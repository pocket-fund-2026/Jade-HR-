import { Check } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { useConfirm } from "../../components/ConfirmDialog.jsx";
import api from "../../lib/api.js";

function Section({ title, count, children }) {
  return (
    <section className="bg-paper rounded-sm shadow-card mb-5">
      <h3 className="px-5 pt-4 pb-2 text-sm font-semibold text-ink">{title} <span className="text-ink/55 font-nums">({count})</span></h3>
      <ul className="divide-y divide-ink/[0.06] border-t border-ink/[0.06]">{children}</ul>
    </section>
  );
}

export default function NeedsYou() {
  const confirm = useConfirm();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [flash, setFlash] = useState("");

  const load = () => api.get("/api/hr-actions").then(({ data: d }) => setData(d)).catch((e) => setError(e.response?.data?.detail || "Could not load"));
  useEffect(() => { load(); }, []);

  const failAip = async (a) => {
    if (!(await confirm(`Close ${a.who}'s improvement plan as FAILED? Reason on record: ${a.why}.`, { danger: true, confirmLabel: "Close as failed" }))) return;
    setBusy(a.id); setError("");
    try {
      await api.post(`/api/late-policy/v3/aip/${a.id}/close`, { status: "failed", notes: `Confirmed by HR: ${a.why}` });
      setFlash(`Closed ${a.who}'s plan as failed.`);
      await load();
    } catch (e) { setError(e.response?.data?.detail || "Could not close it"); } finally { setBusy(""); }
  };

  if (!data) return <p className="text-sm text-ink/70">{error || "Loading…"}</p>;
  const it = data.items;
  return (
    <div>
      <h2 className="font-display text-2xl text-ink mb-1">Needs you</h2>
      <p className="text-sm text-ink/65 mb-5">Everything else is running by itself. {data.total === 0 ? "Nothing is waiting for you today." : "Nothing here has been approved, closed or deducted automatically."}</p>
      {flash && <p role="status" className="mb-4 flex items-center gap-2 rounded-sm border-l-2 border-jade-500 bg-jade-500/10 px-4 py-2.5 text-sm text-jade-700"><Check size={15} /> {flash}</p>}
      {error && <p role="alert" className="mb-4 text-sm text-rust-500">{error}</p>}

      {it.aip.length > 0 && (
        <Section title="Improvement plans to close as failed" count={it.aip.length}>
          {it.aip.map((a) => (
            <li key={a.id} className="px-5 py-3 flex flex-wrap items-center justify-between gap-3">
              <div><p className="text-sm text-ink font-medium">{a.who}</p><p className="text-xs text-ink/65">{a.why}. Plan ends {a.ends}.</p></div>
              <button type="button" disabled={busy === a.id} onClick={() => failAip(a)} className="rounded-sm bg-rust-500 px-4 py-2 text-xs font-semibold text-white hover:opacity-90 disabled:opacity-50">Close as failed</button>
            </li>
          ))}
        </Section>
      )}
      {it.leave.length > 0 && (
        <Section title="Leave stuck with an approver" count={it.leave.length}>
          {it.leave.map((l) => <li key={l.id} className="px-5 py-3 text-sm"><span className="font-medium text-ink">{l.who}</span> <span className="text-ink/65">{l.dates}, {l.why}</span></li>)}
          <li className="px-5 py-3"><Link to="/admin/leave" className="text-xs font-semibold text-jade-700 hover:underline">Open leave requests</Link></li>
        </Section>
      )}
      {it.disputes.length > 0 && (
        <Section title="Disputes waiting too long" count={it.disputes.length}>
          {it.disputes.map((d) => <li key={d.id} className="px-5 py-3 text-sm"><span className="font-medium text-ink">{d.who}</span> <span className="text-ink/65">{d.date}, {d.why}</span></li>)}
          <li className="px-5 py-3"><Link to="/admin/disputes" className="text-xs font-semibold text-jade-700 hover:underline">Open disputes</Link></li>
        </Section>
      )}
      {it.wfh.length > 0 && <Section title="Work-from-home completions to confirm" count={it.wfh.length}><li className="px-5 py-3 text-sm text-ink/65">Managers confirm these from My team.</li></Section>}
    </div>
  );
}
