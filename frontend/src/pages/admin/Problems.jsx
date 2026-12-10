import { Bot, Bug, CheckCircle2, ImagePlus, MessageSquareReply, RotateCcw, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import api from "../../lib/api.js";
import { prepareUpload } from "../../lib/upload.js";

const MAX_SHOTS = 4;
const inputCls = "block w-full rounded-sm border border-ink/15 bg-paper px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";
const when = (v) => (v ? new Date(v).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "numeric", minute: "2-digit", hour12: true }) : "");

const AGENT_LABEL = {
  queued: { text: "Agent will look at this in a few minutes", cls: "text-ink/60" },
  working: { text: "Agent is working on it", cls: "text-ochre-700" },
  failed: { text: "Agent will try again", cls: "text-ochre-700" },
  needs_person: { text: "Needs a person", cls: "text-rust-500" },
  awaiting_approval: { text: "A fix is ready and waiting for approval", cls: "text-ochre-700" },
  approved: { text: "Approved, going live in a few minutes", cls: "text-jade-700" },
  fixed: { text: "Fixed by the agent", cls: "text-jade-700" },
  answered: { text: "Answered by the agent", cls: "text-jade-700" },
};

function FollowUp({ id, onChanged }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!open) return <button type="button" onClick={() => setOpen(true)} className="mt-3 inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink"><MessageSquareReply size={13} /> Still not fixed / add detail</button>;
  const send = async () => {
    if (note.trim().length < 3) { setError("Write what is still wrong."); return; }
    setBusy(true); setError("");
    try {
      await api.post(`/api/problems/${id}/follow-up`, { note });
      setOpen(false); setNote("");
      await onChanged();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not send. Try again.");
    } finally { setBusy(false); }
  };
  return (
    <div className="mt-3 space-y-2">
      <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={2000} placeholder="What is still wrong? The agent will look again." aria-label="Follow-up note" className={inputCls} />
      <div className="flex gap-2">
        <button type="button" disabled={busy} onClick={send} className="rounded-sm bg-jade-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-jade-700 disabled:opacity-60">{busy ? "Sending…" : "Send back to the agent"}</button>
        <button type="button" onClick={() => setOpen(false)} className="text-xs text-ink/60 hover:text-ink">Cancel</button>
      </div>
      {error && <p role="alert" className="text-xs text-rust-500">{error}</p>}
    </div>
  );
}

function ProblemCard({ p, canResolve, onChanged }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const done = p.status === "done";
  const agentState = p.agent?.state || "queued";
  const agentLabel = AGENT_LABEL[agentState] || AGENT_LABEL.queued;
  const decide = async (what) => {
    setBusy(true);
    setError("");
    try { await api.post(`/api/problems/${p.id}/${what}`, what === "decline" ? { note } : undefined); await onChanged(); }
    catch (err) { setError(err.response?.data?.detail || "Could not save your decision."); } finally { setBusy(false); }
  };
  const setStatus = async (status) => {
    setBusy(true);
    setError("");
    try {
      await api.put(`/api/problems/${p.id}`, { status, note });
      await onChanged();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not update. Try again.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className="rounded-sm border border-ink/10 bg-paper p-4">
      <div className="flex items-start justify-between gap-3">
        <p className="text-xs text-ink/60">{p.reported_by || "Someone"} · {when(p.created_at)}{p.where ? ` · ${p.where}` : ""}</p>
        <span className={`text-[11px] font-semibold uppercase tracking-wide ${done ? "text-jade-700" : "text-ochre-700"}`}>{done ? "Fixed" : "Open"}</span>
      </div>
      <p className="mt-2 text-sm text-ink whitespace-pre-wrap">{p.what_happened}</p>
      {p.follow_ups?.map((f, i) => (
        <p key={i} className="mt-2 text-sm text-ink/80 whitespace-pre-wrap border-l-2 border-ink/20 pl-2"><span className="text-xs text-ink/50">{f.by || "Follow-up"} · {when(f.at)}</span><br />{f.note}</p>
      ))}
      {p.screenshots.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-2">
          {p.screenshots.map((s, i) => s.url ? (
            <a key={i} href={s.url} target="_blank" rel="noreferrer"><img src={s.url} alt={s.filename} className="h-24 w-auto rounded-sm border border-ink/10" /></a>
          ) : <span key={i} className="text-xs text-ink/50">{s.filename} (not available)</span>)}
        </div>
      )}
      {!(done && p.resolution_note) && (
        <p className={`mt-3 flex items-center gap-1.5 text-xs ${agentLabel.cls}`}><Bot size={13} /> {agentLabel.text}</p>
      )}
      {!done && agentState === "needs_person" && p.agent?.reply && <p className="mt-1 text-sm text-ink/80 whitespace-pre-wrap border-l-2 border-rust-500 pl-2">{p.agent.reply}</p>}
      {done && p.resolution_note && <p className="mt-3 text-sm text-jade-700 border-l-2 border-jade-500 pl-2 whitespace-pre-wrap">Fixed{p.resolved_by ? ` by ${p.resolved_by}` : ""}: {p.resolution_note}</p>}
      {!done && agentState === "awaiting_approval" && p.agent?.reply && <p className="mt-1 text-sm text-ink/80 whitespace-pre-wrap border-l-2 border-ochre-500 pl-2">{p.agent.reply}</p>}
      {!done && agentState === "awaiting_approval" && canResolve && (
        <div className="mt-2 flex flex-wrap gap-2">
          <button type="button" disabled={busy} onClick={() => decide("approve")} className="rounded-sm bg-jade-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-jade-700 disabled:opacity-60">Approve and deploy</button>
          <button type="button" disabled={busy} onClick={() => decide("decline")} className="rounded-sm border border-rust-500 px-3 py-1.5 text-xs font-semibold text-rust-500 disabled:opacity-60">Decline</button>
        </div>
      )}
      {(done || agentState === "needs_person") && <FollowUp id={p.id} onChanged={onChanged} />}
      {canResolve && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {!done && <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="What was fixed (shown to them)" aria-label="Fix note" className={`${inputCls} max-w-sm`} />}
          {done
            ? <button type="button" disabled={busy} onClick={() => setStatus("open")} className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink"><RotateCcw size={13} /> Reopen</button>
            : <button type="button" disabled={busy} onClick={() => setStatus("done")} className="inline-flex items-center gap-1.5 rounded-sm bg-jade-600 px-3 py-2 text-xs font-semibold text-white hover:bg-jade-700 disabled:opacity-60"><CheckCircle2 size={13} /> Mark fixed</button>}
        </div>
      )}
      {error && <p role="alert" className="mt-2 text-xs text-rust-500">{error}</p>}
    </li>
  );
}

export default function Problems() {
  const [text, setText] = useState("");
  const [where, setWhere] = useState("");
  const [shots, setShots] = useState([]); // { file, preview }
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState("");
  const [data, setData] = useState(null);
  const [loadError, setLoadError] = useState("");
  const fileRef = useRef(null);

  const load = async () => {
    try {
      const { data: d } = await api.get("/api/problems");
      setData(d);
      setLoadError("");
    } catch (err) {
      setLoadError(err.response?.data?.detail || "Could not load the list. Refresh to try again.");
    }
  };
  useEffect(() => { load(); }, []);
  // Refresh quietly while the agent still has something open, so its answer appears without a reload.
  const agentBusy = (data?.problems || []).some((p) => p.status !== "done" && ["queued", "working", "failed", "approved"].includes(p.agent?.state || "queued"));
  useEffect(() => {
    if (!agentBusy) return undefined;
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, [agentBusy]);

  const addFiles = (files) => {
    const imgs = [...files].filter((f) => f.type.startsWith("image/"));
    if (!imgs.length) return;
    setShots((prev) => [...prev, ...imgs.map((file) => ({ file, preview: URL.createObjectURL(file) }))].slice(0, MAX_SHOTS));
  };
  // Ctrl+V of a screenshot anywhere on the page
  useEffect(() => {
    const onPaste = (e) => { const f = [...(e.clipboardData?.files || [])]; if (f.length) addFiles(f); };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    setSent("");
    if (text.trim().length < 10) { setError("Describe what went wrong in a sentence or two."); return; }
    setBusy(true);
    try {
      const uploaded = [];
      for (const s of shots) {
        const prepared = await prepareUpload(s.file);
        uploaded.push((await api.post("/api/problems/upload", prepared)).data);
      }
      await api.post("/api/problems", { what_happened: text, where, screenshots: uploaded });
      setText(""); setWhere(""); setShots([]);
      setSent("Sent. The agent picks it up within a few minutes and its answer appears below.");
      await load();
    } catch (err) {
      setError(err.response?.data?.detail || err.message || "Could not send. Nothing was saved, try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="max-w-3xl">
      <h2 className="font-display text-2xl text-ink flex items-center gap-2"><Bug size={20} /> Problems</h2>
      <p className="text-xs text-ink/70 mt-1">Something not working, or showing wrong? Write what happened and add a screenshot of the error (paste with Ctrl+V). The Problems Agent investigates each one, fixes it when it can, and writes back here.</p>

      <form onSubmit={submit} className="mt-5 space-y-3 rounded-sm border border-ink/10 bg-paper p-4">
        <label className="block text-xs text-ink/70">Which page or screen?
          <input value={where} onChange={(e) => setWhere(e.target.value)} placeholder="e.g. Attendance sheet, Leave, Letters" className={`${inputCls} mt-1`} maxLength={300} />
        </label>
        <label className="block text-xs text-ink/70">What is the problem?
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={4} placeholder="What you did, what you expected, what happened instead. Name the employee and date if it is about one." className={`${inputCls} mt-1`} maxLength={4000} />
        </label>
        <div>
          <div className="flex flex-wrap gap-2">
            {shots.map((s, i) => (
              <div key={i} className="relative">
                <img src={s.preview} alt={`Screenshot ${i + 1}`} className="h-20 w-auto rounded-sm border border-ink/10" />
                <button type="button" aria-label={`Remove screenshot ${i + 1}`} onClick={() => setShots(shots.filter((_, j) => j !== i))} className="absolute -top-1.5 -right-1.5 rounded-full bg-ink text-paper p-0.5"><X size={12} /></button>
              </div>
            ))}
            {shots.length < MAX_SHOTS && (
              <button type="button" onClick={() => fileRef.current?.click()} className="inline-flex items-center gap-1.5 rounded-sm border border-dashed border-ink/30 px-3 py-2 text-xs text-ink/70 hover:text-ink"><ImagePlus size={14} /> Add screenshot</button>
            )}
          </div>
          <input ref={fileRef} type="file" accept="image/*" multiple className="hidden" onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
        </div>
        {error && <p role="alert" className="text-xs text-rust-500">{error}</p>}
        {sent && <p role="status" className="text-xs text-jade-700">{sent}</p>}
        <button type="submit" disabled={busy} className="rounded-sm bg-jade-600 px-4 py-2 text-sm font-semibold text-white hover:bg-jade-700 disabled:opacity-60">{busy ? "Sending…" : "Send problem"}</button>
      </form>

      <h3 className="font-display text-lg text-ink mt-8 mb-3">Reported problems</h3>
      {loadError && <p role="alert" className="text-xs text-rust-500">{loadError}</p>}
      {data && data.problems.length === 0 && <p className="text-sm text-ink/60">Nothing reported yet.</p>}
      <ul className="space-y-3">
        {(data?.problems || []).map((p) => <ProblemCard key={p.id} p={p} canResolve={data.can_resolve} onChanged={load} />)}
      </ul>
    </div>
  );
}
