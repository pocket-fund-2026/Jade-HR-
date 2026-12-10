import { AlertTriangle, FileText, Undo2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { useConfirm } from "../../components/ConfirmDialog.jsx";
import EmptyState from "../../components/EmptyState.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import api from "../../lib/api.js";
import { formatDate } from "../../lib/format.js";

const inputCls = "w-full rounded-sm border border-ink/15 bg-manila/40 px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";
const NOTICE_LABELS = { absence_show_cause: "Show-cause notice", abandonment_notice: "Abandonment notice" };
const empName = (e) => `${e?.first_name || ""} ${e?.last_name || ""}`.trim();

function MarkForm({ employees, onDone, prefill }) {
  const confirm = useConfirm();
  const [q, setQ] = useState("");
  const [empId, setEmpId] = useState("");
  const [lastDay, setLastDay] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const matches = useMemo(() => {
    const t = q.trim().toLowerCase();
    if (!t) return [];
    return employees.filter((e) => e.role === "employee" && `${e.employee_code} ${empName(e)}`.toLowerCase().includes(t)).slice(0, 6);
  }, [q, employees]);
  const picked = employees.find((e) => e.id === empId);

  useEffect(() => {
    if (!prefill) return;
    setEmpId(prefill.id);
    setLastDay(prefill.lastDay || "");
    setReason(prefill.reason || "");
  }, [prefill]);

  const submit = async (ev) => {
    ev.preventDefault();
    if (!picked) { setError("Pick an employee first."); return; }
    const ok = await confirm(
      `Mark ${empName(picked)} as absconded? Their login stops working at once, their pending salary goes on hold, and they leave the daily lists. They stay in headcount and reports as Absconded, and you can reverse this later.`,
      { confirmLabel: "Mark absconded", danger: true },
    );
    if (!ok) return;
    setBusy(true); setError("");
    try {
      await api.post("/api/absconding", { employee_id: picked.id, reason, last_working_date: lastDay || null });
      setEmpId(""); setQ(""); setReason(""); setLastDay("");
      onDone(`${empName(picked)} marked absconded. Salary is on hold and login is blocked.`);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not mark this case");
    } finally { setBusy(false); }
  };

  return (
    <form onSubmit={submit} className="bg-paper rounded-sm shadow-card p-5 mb-6">
      <p className="font-display text-lg text-ink mb-3">Mark someone as absconded</p>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="sm:col-span-2 relative">
          <label htmlFor="abs-emp" className="block text-xs font-semibold text-ink/70 mb-1.5">Employee (name or code)</label>
          <input id="abs-emp" className={inputCls} value={picked ? `${picked.employee_code} · ${empName(picked)}` : q}
            onChange={(e) => { setEmpId(""); setQ(e.target.value); }} autoComplete="off" />
          {!picked && matches.length > 0 && (
            <ul className="absolute z-10 left-0 right-0 bg-paper border border-ink/15 rounded-sm shadow-card mt-1">
              {matches.map((e) => (
                <li key={e.id}><button type="button" onClick={() => setEmpId(e.id)} className="w-full text-left px-3 py-2 text-sm hover:bg-manila/60">{e.employee_code} · {empName(e)} <span className="text-ink/60">{e.location}</span></button></li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <label htmlFor="abs-last" className="block text-xs font-semibold text-ink/70 mb-1.5">Last day at work (optional)</label>
          <input id="abs-last" type="date" className={inputCls} value={lastDay} onChange={(e) => setLastDay(e.target.value)} />
        </div>
        <div className="sm:col-span-3">
          <label htmlFor="abs-reason" className="block text-xs font-semibold text-ink/70 mb-1.5">Reason: what was tried and when (kept on the case)</label>
          <textarea id="abs-reason" rows={3} required minLength={10} className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)}
            placeholder="e.g. No contact since 1 Dec. Called 6 times, WhatsApp and email sent, manager and family tried." />
        </div>
      </div>
      {error && <p role="alert" className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mt-3">{error}</p>}
      <div className="flex justify-end mt-4">
        <button disabled={busy} className="bg-rust-500 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold disabled:opacity-50">
          {busy ? "Saving…" : "Mark absconded"}
        </button>
      </div>
    </form>
  );
}

function CaseRow({ c, onChanged }) {
  const confirm = useConfirm();
  const [reason, setReason] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const e = c.hr_employees || {};

  const reverse = async () => {
    const ok = await confirm(`Reverse the case for ${empName(e)}? Login is restored and their status and salary hold go back to what they were before the case.`, { confirmLabel: "Reverse case" });
    if (!ok) return;
    setBusy(true); setError("");
    try {
      await api.post(`/api/absconding/${c.id}/reverse`, { reason });
      onChanged(`Case for ${empName(e)} reversed.`);
    } catch (err) { setError(err.response?.data?.detail || "Could not reverse"); } finally { setBusy(false); }
  };
  const noticeSent = async (kind) => {
    try { await api.post(`/api/absconding/${c.id}/notices`, { kind }); onChanged(`${NOTICE_LABELS[kind]} recorded on the case.`); }
    catch (err) { setError(err.response?.data?.detail || "Could not record"); }
  };

  return (
    <li className="px-5 py-4 border-b border-ink/[0.06] last:border-0">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 basis-72">
          <p className="text-sm font-semibold text-ink">{empName(e)} <span className="font-nums text-ink/60 font-normal">{e.employee_code} · {e.location || "—"}</span></p>
          <p className="text-sm text-ink/75 mt-0.5">{c.reason}</p>
          <p className="text-xs text-ink/60 mt-1">Marked {formatDate(c.marked_at)}{c.last_working_date ? ` · last day ${formatDate(c.last_working_date)}` : ""}</p>
          {(c.notices || []).length > 0 && (
            <ul className="mt-1.5 text-xs text-ink/70">{c.notices.map((n, i) => <li key={i}>{NOTICE_LABELS[n.kind] || n.kind} sent {formatDate(n.at)}</li>)}</ul>
          )}
          {c.status === "reversed" && <p className="text-xs text-ochre-700 mt-1">Reversed {formatDate(c.reversed_at)}: {c.reverse_reason}</p>}
        </div>
        <div className="flex flex-col items-end gap-2">
          <StampBadge status={c.status === "open" ? "absent" : "approved"}>{c.status === "open" ? "Absconded" : "Reversed"}</StampBadge>
          {c.status === "open" && (
            <div className="flex flex-wrap justify-end gap-x-3 gap-y-1 text-xs">
              <Link to="/admin/letters" className="inline-flex items-center gap-1 text-jade-700 hover:underline"><FileText size={11} /> Write notice in Letters</Link>
              {Object.keys(NOTICE_LABELS).map((k) => <button key={k} type="button" onClick={() => noticeSent(k)} className="text-ink/70 hover:text-ink underline">{NOTICE_LABELS[k]} sent</button>)}
              <button type="button" onClick={() => setOpen(!open)} className="inline-flex items-center gap-1 font-semibold text-ink hover:text-jade-700"><Undo2 size={11} /> Reverse</button>
            </div>
          )}
        </div>
      </div>
      {open && c.status === "open" && (
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <input className={`${inputCls} max-w-md`} placeholder="Why is this being reversed? (e.g. returned to work)" value={reason} onChange={(ev) => setReason(ev.target.value)} />
          <button disabled={busy || reason.trim().length < 5} onClick={reverse} className="bg-ledger-800 text-manila px-4 py-2 rounded-sm text-sm font-semibold disabled:opacity-50">{busy ? "Saving…" : "Reverse case"}</button>
        </div>
      )}
      {error && <p role="alert" className="text-xs text-rust-500 mt-2">{error}</p>}
    </li>
  );
}

function Suggestions({ employees, onStart }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const load = () => { setData(null); setError(""); api.get("/api/absconding/suggestions").then(({ data: d }) => setData(d)).catch((err) => setError(err.response?.data?.detail || "Could not check")); };
  if (data === null && !error) return <button onClick={load} className="mb-6 text-sm font-semibold text-jade-700 hover:underline">Check who may have absconded</button>;
  if (error) return <p role="alert" className="text-sm text-rust-500 mb-6">{error}</p>;
  return (
    <div className="bg-paper rounded-sm shadow-card p-5 mb-6">
      <div className="flex items-center justify-between mb-2">
        <p className="font-display text-lg text-ink">Possibly absconded</p>
        <button onClick={load} className="text-xs text-ink/70 hover:text-ink">Refresh</button>
      </div>
      <p className="text-xs text-ink/65 mb-3">Absent more than {data.threshold_days} working days in a row, still ongoing, with no approved leave, and seen at work before that. This is only a prompt; nothing happens until you start a case.</p>
      {data.people.length === 0 ? <p className="text-sm text-ink/70">Nobody matches right now.</p> : (
        <ul className="divide-y divide-ink/[0.06]">
          {data.people.map((p) => {
            const emp = employees.find((e) => e.employee_code === p.employee_code);
            return (
              <li key={p.employee_code} className="py-2 flex flex-wrap items-center justify-between gap-2 text-sm">
                <span>{p.name} <span className="font-nums text-ink/60">{p.employee_code}</span> <span className="text-ink/70">absent {p.days} days since {formatDate(p.start)}</span>{p.salary_on_hold && <span className="ml-2 text-xs text-ochre-700">salary already on hold</span>}</span>
                {emp && <button type="button" onClick={() => onStart({ id: emp.id, lastDay: "", reason: `Absent ${p.days} working days since ${p.start} with no approved leave. ` })} className="text-xs font-semibold text-ink hover:text-jade-700">Start a case</button>}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export default function Absconding() {
  const [cases, setCases] = useState(null);
  const [employees, setEmployees] = useState([]);
  const [tab, setTab] = useState("open");
  const [flash, setFlash] = useState("");
  const [error, setError] = useState("");
  const [prefill, setPrefill] = useState(null);

  const load = () => api.get("/api/absconding", { params: { status: tab } }).then(({ data }) => setCases(data)).catch((err) => setError(err.response?.data?.detail || "Could not load cases"));
  useEffect(() => { load(); }, [tab]);
  useEffect(() => { api.get("/api/employees", { params: { lite: true } }).then(({ data }) => setEmployees(data)).catch(() => {}); }, []);

  const changed = (msg) => { setFlash(msg); load(); };

  return (
    <div>
      <h2 className="font-display text-2xl text-ink mb-1 flex items-center gap-2"><AlertTriangle size={20} className="text-rust-500" /> Absconding</h2>
      <p className="text-sm text-ink/70 mb-5 max-w-2xl">A separate process from deactivating someone. The person stays in headcount and reports as Absconded; their login is blocked, pending salary is held, and they drop out of the daily lists. Every step is kept on the case and can be reversed.</p>
      <Suggestions employees={employees} onStart={(p) => { setPrefill(p); window.scrollTo({ top: 0, behavior: "smooth" }); }} />
      <MarkForm employees={employees} onDone={changed} prefill={prefill} />
      {flash && <p role="status" className="text-sm text-jade-700 border-l-2 border-jade-500 pl-2.5 py-0.5 mb-4">{flash}</p>}
      {error && <p role="alert" className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mb-4">{error}</p>}
      <div className="flex gap-4 mb-3 text-sm">
        {["open", "reversed"].map((t) => <button key={t} onClick={() => setTab(t)} className={`pb-1 border-b-2 ${tab === t ? "border-jade-500 text-ink font-semibold" : "border-transparent text-ink/60"}`}>{t === "open" ? "Open cases" : "Reversed"}</button>)}
      </div>
      <div className="bg-paper rounded-sm shadow-card">
        {cases === null ? <p className="p-5 text-ink/70">Loading…</p> : cases.length === 0 ? <EmptyState title={tab === "open" ? "No open absconding cases" : "Nothing reversed yet"} /> : <ul>{cases.map((c) => <CaseRow key={c.id} c={c} onChanged={changed} />)}</ul>}
      </div>
    </div>
  );
}
