import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import CareersNav from "../../components/CareersNav.jsx";
import { useConfirm } from "../../components/ConfirmDialog.jsx";
import EmptyState from "../../components/EmptyState.jsx";
import api from "../../lib/api.js";

const INPUT = "rounded-sm border border-ink/15 bg-paper px-2.5 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-jade-500";
const BTN = "px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold disabled:opacity-40";
const PRIMARY = `${BTN} bg-jade-600 text-white hover:bg-jade-700`;
const QUIET = `${BTN} border border-jade-500/40 text-jade-700 hover:bg-jade-500/10`;
const LINK = "text-xs text-jade-700 font-semibold hover:underline disabled:opacity-40";
const errText = (e, fallback) => (typeof e.response?.data?.detail === "string" ? e.response.data.detail : fallback);
// SQLite UTC stamps ("YYYY-MM-DD HH:MM:SS") or ISO strings.
const when = (v) => {
  const d = new Date(/T/.test(v || "") ? v : `${String(v || "").replace(" ", "T")}Z`);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
};

function statusOf(s) {
  if (s.reply) return { key: "replied", label: `Replied ${when(s.reply.date)}`, cls: "bg-jade-50 text-jade-700" };
  if (s.spoke_at) return { key: "spoke", label: `Spoke ${when(s.spoke_at)}`, cls: "bg-jade-50 text-jade-700" };
  if (s.skip) return { key: "skip", label: "Do not write", cls: "bg-ink/5 text-ink/60" };
  if (s.intro?.status === "sending" || s.followup?.status === "sending") return { key: "sent", label: "Check Tina's Sent folder", cls: "bg-ochre-50 text-ochre-700" };
  if (s.followup?.status === "sent") return { key: "sent", label: `Followed up ${when(s.followup.created_at)}`, cls: "bg-ink/5 text-ink/80" };
  if (s.followup_due) return { key: "due", label: "Follow-up due", cls: "bg-ochre-50 text-ochre-700" };
  if (s.intro?.status === "sent") return { key: "sent", label: `Emailed ${when(s.intro.created_at)}`, cls: "bg-ink/5 text-ink/80" };
  if (s.intro?.status === "failed") return { key: "ready", label: "Failed, try again", cls: "bg-rust-50 text-rust-600" };
  if (!s.email) return { key: "missing", label: "Email needed", cls: "bg-ochre-50 text-ochre-700" };
  return { key: "ready", label: "Not emailed", cls: "bg-ink/5 text-ink/80" };
}
const FILTERS = { all: "All schools", ready: "Not emailed", missing: "Email needed", sent: "Emailed, no reply", due: "Follow-up due", replied: "Replied", spoke: "Spoke by phone", skip: "Do not write" };

function Modal({ title, onClose, children, wide }) {
  useEffect(() => {
    const esc = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="fixed inset-0 bg-ledger-900/60 flex items-center justify-center p-4 z-40" role="dialog" aria-modal="true" aria-label={title}>
      <div className={`bg-paper rounded-sm shadow-stamp w-full ${wide ? "max-w-3xl" : "max-w-lg"} max-h-[92vh] overflow-y-auto p-6 border-t-4 border-jade-500`}>
        <div className="flex items-start justify-between gap-4 mb-4">
          <h3 className="font-display text-xl text-ink">{title}</h3>
          <button type="button" onClick={onClose} className="text-sm text-ink/60 hover:text-ink">Close</button>
        </div>
        {children}
      </div>
    </div>
  );
}

const FIELDS = [["name", "School"], ["city", "City"], ["email", "Email"], ["contact_name", "Contact person"], ["contact_role", "Their role"], ["phone", "Phone"], ["programmes", "Programmes"], ["note", "Note"]];

function SchoolForm({ school, onClose, onSaved }) {
  const [f, setF] = useState({ grp: "Other", ...school });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async (e) => {
    e.preventDefault(); setBusy(true); setError("");
    try {
      const body = Object.fromEntries([...FIELDS.map(([k]) => k), "grp", "skip"].map((k) => [k, f[k] ?? ""]));
      await api.post("/api/careers/schools", { ...body, ...(f.id ? { id: f.id } : {}) });
      await onSaved(`${f.name} saved.`);
    } catch (err) { setError(errText(err, "Could not save this school")); setBusy(false); }
  };
  return (
    <Modal title={f.id ? "Edit school" : "Add a school"} onClose={onClose}>
      <form onSubmit={save} className="space-y-3">
        {FIELDS.map(([k, label]) => (
          <label key={k} className="block text-xs text-ink/70">{label}
            {k === "note" ? <textarea rows={2} value={f[k] || ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} className={`${INPUT} w-full mt-1`} />
              : <input type={k === "email" ? "email" : "text"} required={k === "name"} value={f[k] || ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} className={`${INPUT} w-full mt-1`} />}
          </label>
        ))}
        <label className="flex items-center gap-2 text-sm text-ink/80"><input type="checkbox" checked={f.grp === "NIFT"} onChange={(e) => setF({ ...f, grp: e.target.checked ? "NIFT" : "Other" })} /> This is a NIFT campus</label>
        <label className="flex items-center gap-2 text-sm text-ink/80"><input type="checkbox" checked={!!f.skip} onChange={(e) => setF({ ...f, skip: e.target.checked })} /> Do not write to this school</label>
        {error && <p className="text-xs text-rust-500">{error}</p>}
        <button type="submit" disabled={busy} className={PRIMARY}>Save school</button>
      </form>
    </Modal>
  );
}

function TemplateForm({ templates, onClose, onSaved }) {
  const [kind, setKind] = useState("intro");
  const [f, setF] = useState(templates);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (patch) => setF({ ...f, [kind]: { ...f[kind], ...patch } });
  const save = async () => {
    setBusy(true); setError("");
    try { await api.put(`/api/careers/schools/templates/${kind}`, { subject: f[kind].subject, body: f[kind].body }); await onSaved("Email text saved."); }
    catch (err) { setError(errText(err, "Could not save the email text")); setBusy(false); }
  };
  return (
    <Modal title="Email text" onClose={onClose} wide>
      <div className="flex gap-4 mb-3 text-sm">
        {[["intro", "First email"], ["followup", "Follow-up"]].map(([k, l]) => (
          <label key={k} className="flex items-center gap-2"><input type="radio" name="kind" checked={kind === k} onChange={() => setKind(k)} /> {l}</label>
        ))}
      </div>
      <label className="block text-xs text-ink/70">Subject<input value={f[kind].subject} onChange={(e) => set({ subject: e.target.value })} className={`${INPUT} w-full mt-1`} /></label>
      <label className="block text-xs text-ink/70 mt-3">Email<textarea rows={18} value={f[kind].body} onChange={(e) => set({ body: e.target.value })} className={`${INPUT} w-full mt-1 leading-relaxed`} /></label>
      <p className="text-xs text-ink/60 mt-2">{"{school}, {contact} and {city} are filled in for each school. Start a line with • for a bullet."}</p>
      {error && <p className="text-xs text-rust-500 mt-2">{error}</p>}
      <button type="button" disabled={busy} onClick={save} className={`${PRIMARY} mt-4`}>Save email text</button>
    </Modal>
  );
}

function Preview({ school, kind, onClose, onSend, canSend }) {
  const [m, setM] = useState(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.get(`/api/careers/schools/${school.id}/preview`, { params: { kind } }).then(({ data }) => setM(data)).catch((e) => setNote(errText(e, "Could not load the email")));
  }, [school.id, kind]);
  const test = async () => {
    setBusy(true); setNote("Sending a test…");
    try { const { data } = await api.post(`/api/careers/schools/${school.id}/test`, { kind }); setNote(`Test sent to ${data.to}.`); }
    catch (e) { setNote(errText(e, "The test could not be sent")); }
    finally { setBusy(false); }
  };
  return (
    <Modal title={`${kind === "intro" ? "First email" : "Follow-up"}: ${school.name}`} onClose={onClose} wide>
      {m && (
        <>
          <dl className="text-xs text-ink/80 grid grid-cols-[4.5rem_1fr] gap-y-1 mb-3">
            <dt className="text-ink/50">From</dt><dd>Tina at JADE HR</dd>
            <dt className="text-ink/50">To</dt><dd>{m.to || "No address yet"}</dd>
            <dt className="text-ink/50">Cc</dt><dd>{m.cc.join(", ")}</dd>
            <dt className="text-ink/50">Replies to</dt><dd>{m.reply_to}</dd>
            <dt className="text-ink/50">Subject</dt><dd className="font-semibold">{m.subject}</dd>
          </dl>
          <iframe title="Email preview" sandbox="" srcDoc={m.html} className="w-full h-[50vh] border border-ink/10 rounded-sm bg-white" />
        </>
      )}
      <div className="flex flex-wrap items-center gap-3 mt-4">
        {canSend && <button type="button" disabled={busy || !m} onClick={onSend} className={PRIMARY}>Send to {school.name}</button>}
        <button type="button" disabled={busy || !m} onClick={test} className={QUIET}>Send a test to me</button>
        {note && <span className="text-xs text-ink/70">{note}</span>}
      </div>
    </Modal>
  );
}

function SpokeForm({ school, onClose, onSaved }) {
  const [note, setNote] = useState(school.spoke_note || "");
  const [error, setError] = useState("");
  const save = async (clear) => {
    try { await api.post(`/api/careers/schools/${school.id}/spoke`, clear ? { clear: true } : { note }); await onSaved(clear ? "Call removed." : `Call with ${school.name} saved.`); }
    catch (e) { setError(errText(e, "Could not save the call")); }
  };
  return (
    <Modal title={`Phone call: ${school.name}`} onClose={onClose}>
      {(school.contact_name || school.phone) && <p className="text-sm text-ink/80 mb-3">{[school.contact_name, school.contact_role, school.phone].filter(Boolean).join(", ")}</p>}
      <label className="block text-xs text-ink/70">Who did you speak to, and what was agreed?<textarea autoFocus rows={4} value={note} onChange={(e) => setNote(e.target.value)} className={`${INPUT} w-full mt-1`} /></label>
      {error && <p className="text-xs text-rust-500 mt-2">{error}</p>}
      <div className="flex gap-4 mt-4 items-center">
        <button type="button" onClick={() => save(false)} className={PRIMARY}>Save call</button>
        {school.spoke_at && <button type="button" onClick={() => save(true)} className="text-xs text-rust-600 hover:underline">Remove this call</button>}
      </div>
    </Modal>
  );
}

// Fashion schools JADE writes to about the Praxis Program (internships) and jobs. Emails go out as Tina with HR in cc;
// jade-careers refuses a second copy to the same school or address.
export default function CareersSchools() {
  const confirm = useConfirm();
  const [data, setData] = useState(null);
  const [filter, setFilter] = useState("all");
  const [q, setQ] = useState("");
  const [modal, setModal] = useState(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => api.get("/api/careers/schools").then(({ data }) => { setData(data); setError(""); }).catch((e) => setError(errText(e, "Could not load the schools")));
  useEffect(() => { load(); }, []);
  const saved = async (msg) => { setModal(null); setNote(msg); await load(); };

  const rows = useMemo(() => (data?.schools || []).map((s) => ({ ...s, st: statusOf(s) })), [data]);
  const counts = useMemo(() => rows.reduce((c, r) => ({ ...c, [r.st.key]: (c[r.st.key] || 0) + 1 }), {}), [rows]);
  const shown = rows.filter((r) => (filter === "all" || r.st.key === filter) && (!q.trim() || `${r.name} ${r.city} ${r.email} ${r.contact_name}`.toLowerCase().includes(q.trim().toLowerCase())));
  const ready = rows.filter((r) => r.st.key === "ready");
  const due = rows.filter((r) => r.followup_due);

  const sendMany = async (list, kind) => {
    const what = kind === "intro" ? "the first email" : "a follow-up";
    const who = list.length === 1 ? `${list[0].name} (${list[0].email})` : `${list.length} schools`;
    if (!(await confirm(`Send ${what} to ${who}? It goes from Tina with ${data.cc} in cc.`, { confirmLabel: list.length === 1 ? "Send email" : `Send ${list.length} emails` }))) return;
    setModal(null); setBusy(true);
    const failed = [];
    for (let i = 0; i < list.length; i += 1) {
      setNote(`Sending ${i + 1} of ${list.length}: ${list[i].name}…`);
      try { await api.post(`/api/careers/schools/${list[i].id}/send`, { kind }); }
      catch (e) { failed.push(errText(e, `${list[i].name}: could not be sent`)); }
    }
    setNote(`${list.length - failed.length} sent.${failed.length ? ` ${failed.length} not sent: ${failed.join(" ")}` : ""}`);
    setBusy(false); await load();
  };
  const remove = async (s) => {
    if (!(await confirm(`Remove ${s.name} from the list?`, { danger: true, confirmLabel: "Remove school" }))) return;
    try { await api.delete(`/api/careers/schools/${s.id}`); await saved(`${s.name} removed.`); } catch (e) { setNote(errText(e, "Could not remove this school")); }
  };

  return (
    <div>
      <div className="mb-4">
        <h2 className="font-display text-2xl text-ink">Careers — Schools</h2>
        <p className="text-xs text-ink/70 mt-0.5">Fashion schools we write to about the JADE Praxis Program and open jobs. Emails go from Tina with HR in cc. Replies arrive in the <Link to="/admin/careers/inbox" className="text-jade-700 hover:underline">careers inbox</Link>.</p>
      </div>
      <CareersNav />
      {error && <p className="text-xs text-rust-500 mb-3">{error}</p>}

      <div className="flex gap-2 mb-3 flex-wrap items-center">
        <input aria-label="Search schools" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search school, city, contact" className={`${INPUT} w-64`} />
        <select aria-label="Filter by status" value={filter} onChange={(e) => setFilter(e.target.value)} className={INPUT}>
          {Object.entries(FILTERS).map(([k, l]) => <option key={k} value={k}>{l} ({k === "all" ? rows.length : counts[k] || 0})</option>)}
        </select>
        <button type="button" disabled={!data} onClick={() => setModal({ type: "template" })} className={QUIET}>Edit email text</button>
        <button type="button" onClick={() => setModal({ type: "form", school: {} })} className={QUIET}>Add a school</button>
        {data?.sending_enabled && ready.length > 0 && <button type="button" disabled={busy} onClick={() => sendMany(ready, "intro")} className={PRIMARY}>Email {ready.length} not yet emailed</button>}
        {data?.sending_enabled && due.length > 0 && <button type="button" disabled={busy} onClick={() => sendMany(due, "followup")} className={PRIMARY}>Follow up with {due.length}</button>}
      </div>
      {data && !data.sending_enabled && <p className="text-xs text-ochre-700 font-semibold mb-3">Emails to schools are switched off for now. You can still edit the text, preview it and complete the contact list.</p>}
      {note && <p role="status" className="text-xs text-ink/80 mb-3">{note}</p>}

      <div className="border border-ink/10 rounded-sm overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-manila/50 text-left text-xs text-ink/70">
            <tr><th className="px-3 py-2">School</th><th className="px-3 py-2">Contact</th><th className="px-3 py-2">Status</th><th className="px-3 py-2">Actions</th></tr>
          </thead>
          <tbody className="divide-y divide-ink/10">
            {shown.map((s) => {
              const kind = s.followup_due ? "followup" : "intro";
              const canSend = !!data.sending_enabled && !busy && (s.st.key === "ready" || s.followup_due);
              return (
                <tr key={s.id} className="hover:bg-manila/30 align-top">
                  <td className="px-3 py-2"><p className="font-semibold text-ink">{s.name}</p><p className="text-xs text-ink/60">{s.city}</p></td>
                  <td className="px-3 py-2 text-xs max-w-[22rem]">
                    <p className="break-words">{s.email || <span className="text-ink/50">No address found</span>}{s.source_url && <> <a href={s.source_url} target="_blank" rel="noreferrer" className="text-jade-700 hover:underline">source</a></>}</p>
                    <p className="text-ink/60">{[s.contact_name, s.contact_role, s.phone].filter(Boolean).join(", ")}</p>
                    {s.note && <p className="text-ink/50">{s.note}</p>}
                    {s.spoke_note && <p className="text-ink/80">Call: {s.spoke_note}</p>}
                  </td>
                  <td className="px-3 py-2 text-xs"><span className={`inline-block px-2 py-0.5 rounded-sm font-semibold ${s.st.cls}`}>{s.st.label}</span>{s.intro?.status === "failed" && <p className="text-ink/60 mt-1 max-w-[14rem] break-words">{s.intro.error}</p>}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-x-4 gap-y-1">
                      <button type="button" className={LINK} onClick={() => setModal({ type: "preview", school: s, kind, canSend })}>{canSend ? "Preview and send" : "Preview"}</button>
                      <button type="button" className={LINK} onClick={() => setModal({ type: "spoke", school: s })}>Log a call</button>
                      <button type="button" className={LINK} onClick={() => setModal({ type: "form", school: s })}>Edit</button>
                      {!s.intro && <button type="button" className="text-xs text-ink/50 hover:text-rust-600" onClick={() => remove(s)}>Remove</button>}
                    </div>
                  </td>
                </tr>
              );
            })}
            {data && !shown.length && <tr><td colSpan={4}><EmptyState title="No schools match" action={{ label: "Clear filters", onClick: () => { setQ(""); setFilter("all"); } }}>Nothing fits the current search or status.</EmptyState></td></tr>}
            {!data && !error && <tr><td colSpan={4} className="px-3 py-4 text-xs text-ink/60">Loading…</td></tr>}
          </tbody>
        </table>
      </div>

      {modal?.type === "form" && <SchoolForm school={modal.school} onClose={() => setModal(null)} onSaved={saved} />}
      {modal?.type === "template" && <TemplateForm templates={data.templates} onClose={() => setModal(null)} onSaved={saved} />}
      {modal?.type === "spoke" && <SpokeForm school={modal.school} onClose={() => setModal(null)} onSaved={saved} />}
      {modal?.type === "preview" && <Preview school={modal.school} kind={modal.kind} canSend={modal.canSend} onClose={() => setModal(null)} onSend={() => sendMany([modal.school], modal.kind)} />}
    </div>
  );
}
