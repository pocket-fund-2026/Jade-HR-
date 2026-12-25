import { Check } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { useConfirm } from "../../components/ConfirmDialog.jsx";
import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";
import { formatDate } from "../../lib/format.js";

const STAFF_BRIEFING_DATE = "2026-12-23";
const BULK_LIMIT = 50;

const PRIMARY = "rounded-sm bg-jade-600 px-4 py-2 text-xs font-semibold text-white hover:bg-jade-700 disabled:opacity-50";
const DANGER = "rounded-sm bg-rust-500 px-4 py-2 text-xs font-semibold text-white hover:opacity-90 disabled:opacity-50";
const OUTLINE = "rounded-sm border border-ink/20 bg-paper px-4 py-2 text-xs font-semibold text-ink/80 hover:bg-manila/50 disabled:opacity-50";
const LINK = "text-xs font-semibold text-jade-700 hover:underline";

const nameOf = (x) => x.who;
const code = (x) => encodeURIComponent(x.employee_code || "");

function Section({ title, count, actions, children }) {
  return (
    <section className="bg-paper rounded-sm shadow-card mb-5">
      <div className="px-5 pt-4 pb-2 flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-ink">{title} <span className="text-ink/55 font-nums">({count})</span></h3>
        {actions}
      </div>
      <ul className="divide-y divide-ink/[0.06] border-t border-ink/[0.06]">{children}</ul>
    </section>
  );
}

function Row({ check, title, detail, children }) {
  return (
    <li className="px-5 py-3 flex flex-wrap items-center gap-3">
      {check}
      <div className="min-w-0 flex-1">
        <p className="text-sm text-ink font-medium">{title}</p>
        <p className="text-xs text-ink/65">{detail}</p>
      </div>
      <div className="flex flex-wrap items-center gap-3">{children}</div>
    </li>
  );
}

function Tick({ label, checked, onChange, disabled }) {
  return <input type="checkbox" aria-label={label} checked={checked} onChange={onChange} disabled={disabled} className="h-4 w-4 accent-jade-600" />;
}

function SelectAll({ ids, selected, setSelected, disabled }) {
  const all = ids.length > 0 && ids.every((id) => selected.includes(id));
  return (
    <label className="flex items-center gap-2 text-xs font-semibold text-ink/70">
      <input type="checkbox" checked={all} disabled={disabled} onChange={() => setSelected(all ? [] : ids)} className="h-4 w-4 accent-jade-600" />
      Select all
    </label>
  );
}

const toggle = (setSelected, id) => () => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));

export default function NeedsYou() {
  const confirm = useConfirm();
  const { can, user } = useAuth();
  const [data, setData] = useState(null);
  const [insights, setInsights] = useState({});
  const [insightError, setInsightError] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [flash, setFlash] = useState("");
  const [aipPicked, setAipPicked] = useState([]);
  const [leavePicked, setLeavePicked] = useState([]);

  const load = useCallback(async () => {
    try {
      const [actions, leave] = await Promise.all([
        api.get("/api/hr-actions"),
        api.get("/api/leave-requests", { params: { status: "pending" } }).catch(() => null),
      ]);
      setData(actions.data);
      setInsights(Object.fromEntries((leave?.data || []).map((r) => [r.id, r.insight])));
      setInsightError(!leave);
      setLoadError("");
    } catch (e) {
      setLoadError(e.response?.data?.detail || "Could not load the list");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  // One write action at a time: run it, reload, and tell the sidebar badges to refresh.
  const act = async (work) => {
    setBusy(true); setError(""); setFlash("");
    try {
      await work();
    } finally {
      await load();
      window.dispatchEvent(new Event("jadehr:queue-changed"));
      setBusy(false);
    }
  };

  const closeAips = async (rows, status) => {
    if (!rows.length) return;
    const names = rows.map(nameOf).join(", ");
    const question = status === "failed"
      ? `Close ${rows.length === 1 ? "this improvement plan" : `these ${rows.length} improvement plans`} as FAILED: ${names}?`
      : `Close the improvement plan as PASSED: ${names}?`;
    if (!(await confirm(question, { danger: status === "failed", confirmLabel: status === "failed" ? "Close as failed" : "Close as passed" }))) return;
    await act(async () => {
      const done = [], problems = [];
      for (const a of rows) {
        try {
          await api.post(`/api/late-policy/v3/aip/${a.id}/close`, {
            status, notes: status === "failed" ? `Confirmed by HR: ${a.why}` : "Closed as passed by HR",
          });
          done.push(a.who);
        } catch (e) {
          problems.push(`${a.who}: ${e.response?.data?.detail || "could not close it"}`);
          if (!e.response || e.response.status >= 500) { problems.push("Stopped there. The rest were not touched."); break; }
        }
      }
      setAipPicked([]);
      if (done.length) setFlash(`Closed as ${status}: ${done.join(", ")}.`);
      setError(problems.join(" "));
    });
  };

  const approveLeave = async (rows) => {
    if (!rows.length) return;
    if (!(await confirm(`Approve leave for: ${rows.map((l) => `${l.who} (${l.dates})`).join(", ")}?`, { confirmLabel: "Approve" }))) return;
    await act(async () => {
      const who = Object.fromEntries(rows.map((l) => [l.id, l.who]));
      let approved = 0;
      const skipped = [];
      try {
        for (let i = 0; i < rows.length; i += BULK_LIMIT) {
          const { data: res } = await api.post("/api/leave-requests/bulk-approve", { ids: rows.slice(i, i + BULK_LIMIT).map((l) => l.id) });
          approved += res.approved.length;
          skipped.push(...res.skipped.map((s) => `${who[s.id] || "A request"}: ${s.why}`));
        }
      } catch (e) {
        skipped.push(e.response?.data?.detail || "Could not approve. Check the list below before trying again.");
      }
      setLeavePicked([]);
      if (approved) setFlash(`Approved ${approved} leave request${approved === 1 ? "" : "s"}.`);
      if (skipped.length) setError(`Not approved. ${skipped.join(" | ")}`);
    });
  };

  const confirmWfh = async (w, confirmed) => {
    const question = confirmed
      ? `Mark ${w.who}'s work from home as completed? It is then paid as work from home.`
      : `Mark ${w.who}'s work from home as NOT completed? Those days then follow the normal attendance rules.`;
    if (!(await confirm(question, { danger: !confirmed, confirmLabel: confirmed ? "Completed" : "Not completed" }))) return;
    await act(async () => {
      try {
        await api.post(`/api/wfh-requests/${w.id}/confirm-completion`, { confirmed, note: "" });
        setFlash(`Saved ${w.who}'s work from home as ${confirmed ? "completed" : "not completed"}.`);
      } catch (e) {
        setError(e.response?.data?.detail || "Could not save it");
      }
    });
  };

  const retry = <button type="button" onClick={load} className={OUTLINE}>Retry</button>;
  if (!data) {
    return loadError
      ? <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-rust-500">{loadError} {retry}</div>
      : <p className="text-sm text-ink/70">Loading…</p>;
  }

  const it = data.items || {};
  const aip = it.aip || [], leave = it.leave || [], disputes = it.disputes || [], wfh = it.wfh || [];
  const absence = it.absence || [], onboarding = it.onboarding || [], payslips = it.payslips || [], loans = it.loans || [], exits = it.exits || [];
  const cleanIds = leave.filter((l) => insights[l.id]?.clean).map((l) => l.id);
  const aipSelected = aip.filter((a) => aipPicked.includes(a.id));
  const leaveSelected = leave.filter((l) => leavePicked.includes(l.id) && insights[l.id]?.clean);
  const incomplete = loadError || data.failed?.length > 0;

  return (
    <div>
      <h2 className="font-display text-2xl text-ink mb-1">Needs you</h2>
      <p className="text-sm text-ink/65 mb-5">
        {data.total === 0 && !incomplete ? "Nothing is waiting for you today." : "Nothing here has been approved, closed or deducted automatically."}
      </p>
      {loadError && <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 text-sm text-rust-500">{loadError}. This list may be out of date. {retry}</div>}
      {data.failed?.length > 0 && <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 text-sm text-rust-500">Could not load: {data.failed.join(", ")}. {retry}</div>}
      {flash && <p role="status" className="mb-4 flex items-center gap-2 rounded-sm border-l-2 border-jade-500 bg-jade-500/10 px-4 py-2.5 text-sm text-jade-700"><Check size={15} /> {flash}</p>}
      {error && <p role="alert" className="mb-4 text-sm text-rust-500">{error}</p>}

      {aip.length > 0 && (
        <Section title="Improvement plans to close as failed" count={aip.length} actions={(
          <div className="flex flex-wrap items-center gap-4">
            <SelectAll ids={aip.map((a) => a.id)} selected={aipPicked} setSelected={setAipPicked} disabled={busy} />
            <button type="button" disabled={busy || !aipSelected.length} onClick={() => closeAips(aipSelected, "failed")} className={DANGER}>Close selected as failed</button>
          </div>
        )}>
          {aip.map((a) => (
            <Row key={a.id} title={a.who}
              check={<Tick label={`Select ${a.who}`} checked={aipPicked.includes(a.id)} onChange={toggle(setAipPicked, a.id)} disabled={busy} />}
              detail={(
                <>
                  {a.why}. {a.started ? `Started ${formatDate(a.started)}, ends` : "Ends"} {formatDate(a.ends)}.
                  {a.started && a.started < STAFF_BRIEFING_DATE && <span className="block text-ochre-700">Started before the 23 Dec staff briefing date.</span>}
                </>
              )}>
              <button type="button" disabled={busy} onClick={() => closeAips([a], "failed")} className={DANGER}>Failed</button>
              <button type="button" disabled={busy} onClick={() => closeAips([a], "passed")} className={OUTLINE}>Passed</button>
            </Row>
          ))}
        </Section>
      )}

      {leave.length > 0 && (
        <Section title="Leave stuck with an approver" count={leave.length} actions={cleanIds.length > 0 && (
          <div className="flex flex-wrap items-center gap-4">
            <SelectAll ids={cleanIds} selected={leavePicked} setSelected={setLeavePicked} disabled={busy} />
            <button type="button" disabled={busy || !leaveSelected.length} onClick={() => approveLeave(leaveSelected)} className={PRIMARY}>Approve selected</button>
          </div>
        )}>
          {insightError && <li className="px-5 py-3 text-xs text-rust-500">Balance and team checks could not be loaded, so bulk approval is off.</li>}
          {leave.map((l) => (
            <Row key={l.id} title={l.who}
              check={insights[l.id]?.clean
                ? <Tick label={`Select ${l.who}`} checked={leavePicked.includes(l.id)} onChange={toggle(setLeavePicked, l.id)} disabled={busy} />
                : <span className="w-4" />}
              detail={(
                <>
                  {l.leave_type ? `${l.leave_type.replace("_", " ")}, ` : ""}{l.dates}, {l.why}
                  {insights[l.id]?.flags?.length > 0 && <span className="block text-ochre-700">{insights[l.id].flags.join("; ")}</span>}
                </>
              )}>
              <Link to={`/admin/leave?q=${code(l)}`} className={LINK}>Open</Link>
            </Row>
          ))}
        </Section>
      )}

      {disputes.length > 0 && (
        <Section title="Disputes waiting too long" count={disputes.length}>
          {disputes.map((d) => (
            <Row key={d.id} title={d.who} detail={`${d.issue_type ? `${d.issue_type.replace(/_/g, " ")}, ` : ""}${formatDate(d.date)}, ${d.why}`}>
              {can("disputes.manage") && <Link to={`/admin/disputes?q=${code(d)}`} className={LINK}>Open</Link>}
            </Row>
          ))}
        </Section>
      )}

      {wfh.length > 0 && (
        <Section title="Work-from-home completions to confirm" count={wfh.length}>
          {wfh.map((w) => (
            <Row key={w.id} title={w.who || "Employee"} detail={w.start_date ? `${formatDate(w.start_date)} to ${formatDate(w.end_date)}` : w.why}>
              {w.employee_id === user?.id ? <span className="text-xs text-ink/65">Your own: someone else confirms it</span> : (
                <>
                  <button type="button" disabled={busy} onClick={() => confirmWfh(w, true)} className={PRIMARY}>Completed</button>
                  <button type="button" disabled={busy} onClick={() => confirmWfh(w, false)} className={OUTLINE}>Not completed</button>
                </>
              )}
            </Row>
          ))}
        </Section>
      )}

      {absence.length > 0 && (
        <Section title="Work absence requests" count={absence.length}>
          {absence.map((r) => (
            <Row key={r.id} title={r.who} detail={`${formatDate(r.start_date)} to ${formatDate(r.end_date)}, ${r.why}`}>
              <Link to={`/admin/work-absence?q=${code(r)}`} className={LINK}>Open</Link>
            </Row>
          ))}
        </Section>
      )}

      {onboarding.length > 0 && (
        <Section title="Joining forms to review" count={onboarding.length}>
          {onboarding.map((r) => (
            <Row key={r.id} title={r.who} detail={r.why}><Link to="/admin/onboarding" className={LINK}>Open</Link></Row>
          ))}
        </Section>
      )}

      {payslips.length > 0 && (
        <Section title="Payslips to approve" count={payslips.length}>
          {payslips.map((r) => (
            <Row key={r.id} title={r.who} detail={`${r.period}, ${r.why}`}><Link to="/admin/payslip-approvals" className={LINK}>Open</Link></Row>
          ))}
        </Section>
      )}

      {loans.length > 0 && (
        <Section title="Loan requests" count={loans.length}>
          {loans.map((r) => (
            <Row key={r.id} title={r.who} detail={r.why}><Link to={`/admin/loans?q=${code(r)}`} className={LINK}>Open</Link></Row>
          ))}
        </Section>
      )}

      {exits.length > 0 && (
        <Section title="Exits past the last working day" count={exits.length}>
          {exits.map((r) => (
            <Row key={r.id} title={r.who} detail={`Last day ${formatDate(r.last_working_day)}. ${r.why}`}>
              <Link to={`/admin/exit/${r.id}`} className={LINK}>Open</Link>
            </Row>
          ))}
        </Section>
      )}
    </div>
  );
}
