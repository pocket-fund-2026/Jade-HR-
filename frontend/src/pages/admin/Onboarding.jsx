import { ArrowLeft, Check, CheckCircle2, Plus, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";

import StampBadge from "../../components/StampBadge.jsx";
import SortableList from "../../components/SortableList.jsx";
import { CORE_FIELDS, CORE_SECTIONS, effectiveField, orderedCoreFields } from "../../lib/onboardingFields.js";
import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";
import SlidingTabs from "../../components/SlidingTabs.jsx";

import EmptyState from "../../components/EmptyState.jsx";
const TABS = [
  { key: "pending", label: "Pending" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
  { key: "form", label: "Form builder" },
];

const FIELD_TYPES = [
  ["text", "Short text"], ["textarea", "Long text"], ["number", "Number"], ["date", "Date"],
  ["select", "Dropdown"], ["checkbox", "Tick box"], ["file", "File upload"],
];
const inputCls = "w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-jade-500";

// HR-managed "Place of Work" options (name + full address, HQ flag).
function SendLinkBox() {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [intern, setIntern] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);
  const send = async () => {
    setBusy(true); setMsg(null);
    try {
      const { data } = await api.post("/api/onboarding/send-link", { name, email, intern });
      setMsg({ ok: data.ok, text: data.message + (data.ok ? "" : ` ${data.link}`) });
      if (data.ok) { setName(""); setEmail(""); }
    } catch (err) {
      setMsg({ ok: false, text: err.response?.data?.detail || "Could not send the link" });
    } finally { setBusy(false); }
  };
  if (!open) return <button type="button" onClick={() => setOpen(true)} className="text-xs font-semibold text-jade-700 underline mb-4">Email the joining form link to a candidate</button>;
  return (
    <div className="bg-paper rounded-sm shadow-card p-4 mb-4 flex flex-wrap items-end gap-3">
      <label className="text-xs text-ink/70">Name<input value={name} onChange={(e) => setName(e.target.value)} className="block mt-1 border border-ink/20 rounded-sm px-2 py-1.5 text-sm w-48" /></label>
      <label className="text-xs text-ink/70">Email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} className="block mt-1 border border-ink/20 rounded-sm px-2 py-1.5 text-sm w-64" /></label>
      <label className="text-xs text-ink/70 flex items-center gap-1.5 pb-2"><input type="checkbox" checked={intern} onChange={(e) => setIntern(e.target.checked)} /> Intern form</label>
      <button type="button" onClick={send} disabled={busy || !email.trim()} className="rounded-sm bg-jade-600 text-white px-3 py-2 text-sm font-semibold disabled:opacity-50">{busy ? "Sending…" : "Send link"}</button>
      <button type="button" onClick={() => setOpen(false)} className="text-xs text-ink/60 pb-2">Close</button>
      {msg && <p role="status" className={`w-full text-xs ${msg.ok ? "text-jade-700" : "text-rust-500"}`}>{msg.text}</p>}
    </div>
  );
}

function Locations() {
  const [rows, setRows] = useState(null);
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState("");
  const load = () => api.get("/api/onboarding/admin/locations").then(({ data }) => setRows(data)).catch(() => setRows([]));
  useEffect(() => { load(); }, []);
  const save = async () => {
    setError("");
    const payload = { value: draft.value, address: draft.address, is_hq: !!draft.is_hq, sort_order: Number(draft.sort_order) || 0, is_active: true };
    try {
      if (draft.id) await api.put(`/api/onboarding/admin/locations/${draft.id}`, payload);
      else await api.post("/api/onboarding/admin/locations", payload);
      setDraft(null); load();
    } catch (err) { setError(err.response?.data?.detail || "Could not save"); }
  };
  const visible = (rows || []).filter((r) => r.is_active !== false);
  const reorderPlaces = async (next) => {
    if (!next.every((r) => r.id)) return; // the built-in fallback list (no rows saved yet) cannot be reordered
    setRows((cur) => [...next, ...(cur || []).filter((r) => r.is_active === false)]);
    try { await api.put("/api/onboarding/admin/locations-order", { ids: next.map((r) => r.id) }); } catch { load(); }
  };
  return (
    <div className="bg-paper rounded-sm shadow-card mb-6">
      <div className="flex items-center justify-between px-5 py-3 border-b border-ink/10">
        <p className="text-xs text-ink/70">Place of Work choices on the public form. The name is what gets stored on the employee; the full address is shown to the joiner.</p>
        <button onClick={() => setDraft({ value: "", address: "", is_hq: false, sort_order: visible.length + 1 })}
          className="flex items-center gap-1.5 bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-ledger-700 flex-shrink-0 ml-3"><Plus size={13} /> Add place</button>
      </div>
      {draft && (
        <div className="p-5 grid grid-cols-1 sm:grid-cols-2 gap-4 border-b border-ink/10 bg-manila/30">
          <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Place name</span><input value={draft.value} onChange={(e) => setDraft({ ...draft, value: e.target.value })} placeholder="Name, e.g. Pedder Road, Mumbai" className={inputCls} /></label>
          <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Full address</span><input value={draft.address} onChange={(e) => setDraft({ ...draft, address: e.target.value })} placeholder="Full address" className={inputCls} /></label>
          <label className="flex items-center gap-2 text-xs text-ink/70"><input type="checkbox" checked={!!draft.is_hq} onChange={(e) => setDraft({ ...draft, is_hq: e.target.checked })} /> This is HQ</label>
          {error && <p className="text-sm text-rust-500 sm:col-span-2">{error}</p>}
          <div className="sm:col-span-2 flex justify-end gap-2">
            <button onClick={() => setDraft(null)} className="text-xs text-ink/70 px-3 py-1.5">Cancel</button>
            <button onClick={save} className="bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700">Save place</button>
          </div>
        </div>
      )}
      <SortableList
        as="ul" className="divide-y divide-ink/[0.07]" items={visible} getKey={(r) => r.id || r.value}
        onReorder={reorderPlaces} arrows
        renderItem={(r, _i, handle) => (
          <div className="flex items-center gap-4 px-5 py-3">
            {r.id ? handle : <span className="w-4" />}
            <div className="flex-1 min-w-0">
              <p className="text-sm text-ink font-medium">{r.is_hq && <span className="text-jade-600">HQ · </span>}{r.value}</p>
              <p className="text-xs text-ink/60">{r.address || <span className="text-rust-500">No address yet — click Edit to add it</span>}</p>
            </div>
            {r.id && <button onClick={() => setDraft({ ...r })} className="text-xs text-jade-600 font-semibold">Edit</button>}
            {r.id && <button onClick={async () => { await api.delete(`/api/onboarding/admin/locations/${r.id}`); load(); }} className="text-xs text-rust-500">Remove</button>}
          </div>
        )}
      />
    </div>
  );
}

// Every built-in question of the public form, with HR's control over each one.
function BuiltInFields() {
  const [overrides, setOverrides] = useState({});
  const [error, setError] = useState("");
  const [renaming, setRenaming] = useState(null);
  const load = () => api.get("/api/onboarding/admin/core-fields").then(({ data }) => setOverrides(data || {})).catch(() => {});
  useEffect(() => { load(); }, []);

  const save = async (field, patch) => {
    setError("");
    const cur = overrides[field.key] || {};
    const next = {
      is_hidden: "is_hidden" in patch ? patch.is_hidden : !!cur.hidden,
      hr_only: "hr_only" in patch ? patch.hr_only : !!cur.hr_only,
      label: "label" in patch ? patch.label : (cur.label || null),
      required: "required" in patch ? patch.required : (typeof cur.required === "boolean" ? cur.required : null),
    };
    try {
      await api.put(`/api/onboarding/admin/core-fields/${field.key}`, next);
      load();
    } catch (err) { setError(err.response?.data?.detail || "Could not save"); }
  };
  const reorderSection = async (keys) => {
    // optimistic: show the new order at once, then save it
    setOverrides((cur) => { const next = { ...cur }; keys.forEach((k, i) => { next[k] = { ...(next[k] || {}), order: i }; }); return next; });
    try { await api.put("/api/onboarding/admin/core-fields-order", { keys }); } catch (err) { setError(err.response?.data?.detail || "Could not save the order"); load(); }
  };
  // "candidate" on an HR-by-default field must be stored explicitly (via required), or it would fall back to HR-filled.
  const setAsked = (field, who) => save(field, { is_hidden: who === "hidden", hr_only: who === "hr", ...(who === "candidate" && field.hrDefault && typeof (overrides[field.key] || {}).required !== "boolean" ? { required: !!field.required } : {}) });
  const resetAll = async () => {
    for (const key of Object.keys(overrides)) {
      await api.put(`/api/onboarding/admin/core-fields/${key}`, { is_hidden: false, hr_only: false, label: null, required: null });
    }
    load();
  };

  return (
    <div className="bg-paper rounded-sm shadow-card mb-6">
      <div className="flex items-center justify-between px-5 py-3 border-b border-ink/10 gap-4">
        <p className="text-xs text-ink/70">
          Every question on the joining form. Choose who fills each one: the <strong>candidate</strong>, <strong><abbr className="acr">HR</abbr></strong> (hidden from the candidate; you fill it in on their submission,
          e.g. KRA), or <strong>hidden</strong> altogether. You can also rename a question or make it optional. Name and email are fixed.
        </p>
        {Object.keys(overrides).length > 0 && (
          <button onClick={resetAll} className="text-xs text-rust-500 whitespace-nowrap">Reset all to default</button>
        )}
      </div>
      {error && <p className="px-5 py-2 text-sm text-rust-500">{error}</p>}
      {CORE_SECTIONS.map((section) => (
        <div key={section} className="border-b border-ink/[0.07] last:border-0">
          <p className="px-5 pt-3 pb-1 text-[11px] font-semibold text-ink/60">{section}</p>
          <SortableList
            items={orderedCoreFields(section, overrides)} getKey={(f) => f.key}
            onReorder={(next) => reorderSection(next.map((f) => f.key))}
            renderItem={(f, _i, handle) => {
              const e = f;
              const who = f.locked ? "candidate" : e.hrOnly ? "hr" : e.hidden ? "hidden" : "candidate";
              return (
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-2">
                  {handle}
                  <div className="flex-1 min-w-[180px]">
                    {renaming === f.key ? (
                      <input aria-label="Field label"
                        autoFocus defaultValue={e.label} className={inputCls}
                        onBlur={(ev) => { const v = ev.target.value.trim(); setRenaming(null); if (v !== e.label) save(f, { label: v === f.label ? null : v }); }}
                        onKeyDown={(ev) => { if (ev.key === "Enter") ev.target.blur(); if (ev.key === "Escape") setRenaming(null); }}
                      />
                    ) : (
                      <p className={`text-sm ${who === "hidden" ? "text-ink/40 line-through" : "text-ink"}`}>
                        {e.label}{who === "candidate" && e.required && <span className="text-rust-500"> *</span>}
                        {e.label !== f.label && <span className="text-[10px] text-ink/40 ml-1.5">(was “{f.label}”)</span>}
                        {f.locked && <span className="text-[10px] text-ink/40 ml-1.5">fixed</span>}
                      </p>
                    )}
                  </div>
                  <select
                    value={who} disabled={f.locked} onChange={(ev) => setAsked(f, ev.target.value)}
                    className={`${inputCls} w-40 ${who === "hr" ? "border-jade-500/60" : ""} disabled:opacity-60`}
                    aria-label={`Who fills ${f.label}`}
                  >
                    <option value="candidate">Candidate fills</option>
                    <option value="hr">HR fills</option>
                    <option value="hidden">Hidden</option>
                  </select>
                  <label className={`flex items-center gap-1.5 text-xs w-24 ${who === "candidate" && !f.locked ? "text-ink/70" : "text-ink/30"}`}>
                    <input
                      type="checkbox" disabled={who !== "candidate" || f.locked} checked={who === "candidate" && !!e.required}
                      onChange={(ev) => save(f, { required: ev.target.checked })}
                    /> Required
                  </label>
                  {!f.locked && <button onClick={() => setRenaming(f.key)} className="text-xs text-jade-600 font-semibold">Rename</button>}
                  {e.overridden && !f.locked && (
                    <button onClick={() => save(f, { is_hidden: false, hr_only: false, label: null, required: null })} className="text-xs text-ink/50">Reset</button>
                  )}
                </div>
              );
            }}
          />
        </div>
      ))}
    </div>
  );
}

// HR-managed extra fields for the public form (no tech request needed).
function FormFields() {
  const [fields, setFields] = useState(null);
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState("");
  const load = () => api.get("/api/onboarding/admin/fields").then(({ data }) => setFields(data)).catch(() => setFields([]));
  useEffect(() => { load(); }, []);

  const save = async () => {
    setError("");
    const payload = {
      label: draft.label, field_type: draft.field_type, required: !!draft.required, section: draft.section,
      help_text: draft.help_text, sort_order: Number(draft.sort_order) || 0, is_active: true, hr_only: !!draft.hr_only,
      options: draft.field_type === "select" ? String(draft.optionsText || "").split("\n") : [],
    };
    try {
      if (draft.id) await api.put(`/api/onboarding/admin/fields/${draft.id}`, payload);
      else await api.post("/api/onboarding/admin/fields", payload);
      setDraft(null);
      load();
    } catch (err) { setError(err.response?.data?.detail || "Could not save field"); }
  };
  const remove = async (id) => { await api.delete(`/api/onboarding/admin/fields/${id}`); load(); };
  const visible = (fields || []).filter((f) => f.is_active);
  const reorderCustom = async (next) => {
    setFields((cur) => [...next, ...(cur || []).filter((f) => !f.is_active)]);
    try { await api.put("/api/onboarding/admin/fields-order", { ids: next.map((f) => f.id) }); } catch { load(); }
  };

  return (
    <div className="bg-paper rounded-sm shadow-card">
      <div className="flex items-center justify-between px-5 py-3 border-b border-ink/10">
        <p className="text-xs text-ink/70">Your own extra questions, shown after the built-in sections. Existing answers stay on each submission if you remove a field.</p>
        <button onClick={() => setDraft({ label: "", field_type: "text", section: "Additional Details", help_text: "", required: false, sort_order: visible.length + 1, optionsText: "" })}
          className="flex items-center gap-1.5 bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-ledger-700 flex-shrink-0 ml-3"><Plus size={13} /> Add field</button>
      </div>
      {draft && (
        <div className="p-5 grid grid-cols-1 sm:grid-cols-2 gap-4 border-b border-ink/10 bg-manila/30">
          <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Question or label</span><input value={draft.label} onChange={(e) => setDraft({ ...draft, label: e.target.value })} placeholder="Question / label" className={inputCls} /></label>
          <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Answer type</span><select value={draft.field_type} onChange={(e) => setDraft({ ...draft, field_type: e.target.value })} className={inputCls}>
            {FIELD_TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select></label>
          <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Section heading</span><input value={draft.section} onChange={(e) => setDraft({ ...draft, section: e.target.value })} placeholder="Section heading" className={inputCls} /></label>
          <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Help text</span><input value={draft.help_text} onChange={(e) => setDraft({ ...draft, help_text: e.target.value })} placeholder="Help text (optional)" className={inputCls} /></label>
          {draft.field_type === "select" && (
            <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Choices</span><textarea value={draft.optionsText} onChange={(e) => setDraft({ ...draft, optionsText: e.target.value })} rows={3} placeholder="One choice per line" className={`${inputCls} sm:col-span-2`} /></label>
          )}
          <label className="flex items-center gap-2 text-xs text-ink/70"><input type="checkbox" checked={!!draft.required} onChange={(e) => setDraft({ ...draft, required: e.target.checked })} /> Required</label>
          <label className="flex items-center gap-2 text-xs text-ink/70"><input type="checkbox" checked={!!draft.hr_only} onChange={(e) => setDraft({ ...draft, hr_only: e.target.checked })} /> <abbr className="acr">HR</abbr> fills this in (not shown to the candidate)</label>
          {error && <p className="text-sm text-rust-500 sm:col-span-2">{error}</p>}
          <div className="sm:col-span-2 flex justify-end gap-2">
            <button onClick={() => setDraft(null)} className="text-xs text-ink/70 px-3 py-1.5">Cancel</button>
            <button onClick={save} className="bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700">Save field</button>
          </div>
        </div>
      )}
      {fields && visible.length === 0 && <EmptyState title="No extra fields yet" action={{ label: "Add a field", onClick: () => setDraft({ label: "", field_type: "text", section: "Additional Details", help_text: "", required: false, sort_order: visible.length + 1, optionsText: "" }) }}>Extra questions you add appear on the joining form.</EmptyState>}
      <SortableList
        as="ul" className="divide-y divide-ink/[0.07]" items={visible} getKey={(f) => f.id}
        onReorder={reorderCustom}
        renderItem={(f, _i, handle) => (
          <div className="flex items-center gap-4 px-5 py-3">
            {handle}
            <div className="flex-1 min-w-0">
              <p className="text-sm text-ink font-medium">{f.label}{f.required && <span className="text-rust-500"> *</span>}{f.hr_only && <span className="ml-2 text-[10px] font-semibold text-jade-700 bg-jade-50 px-1.5 py-0.5 rounded-sm"><abbr className="acr">HR</abbr> fills</span>}</p>
              <p className="text-xs text-ink/60">{f.section} · {FIELD_TYPES.find(([k]) => k === f.field_type)?.[1]}{f.field_type === "select" ? ` (${f.options.length} choices)` : ""}</p>
            </div>
            <button onClick={() => setDraft({ ...f, optionsText: (f.options || []).join("\n") })} className="text-xs text-jade-600 font-semibold">Edit</button>
            <button onClick={() => remove(f.id)} className="text-xs text-rust-500">Remove</button>
          </div>
        )}
      />
    </div>
  );
}

function DocLink({ label, url, downloadUrl }) {
  if (!url) return null;
  return (
    <div className="flex items-center justify-between gap-3 rounded-sm border border-ink/10 bg-manila/30 px-3 py-2">
      <span className="text-sm text-ink">{label}</span>
      <span className="flex items-center gap-2 shrink-0">
        <a href={url} target="_blank" rel="noreferrer" className="rounded-sm border border-ink/20 px-3 py-1 text-xs font-semibold text-ink hover:bg-manila">
          View
        </a>
        <a href={downloadUrl || url} download className="rounded-sm bg-jade-600 px-3 py-1 text-xs font-semibold text-white hover:bg-jade-700">
          Download
        </a>
      </span>
    </div>
  );
}

function DetailField({ label, value }) {
  return (
    <div>
      <p className="text-[10px] text-ink/70">{label}</p>
      <p className="text-sm text-ink">{value || "—"}</p>
    </div>
  );
}

function DetailGroup({ title, children }) {
  return (
    <div>
      <h4 className="text-xs font-semibold text-ink/70 mb-2">{title}</h4>
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-4">{children}</div>
    </div>
  );
}

const PAY_FIELDS = [["basic", "Basic (monthly)"], ["hra", "HRA"], ["conveyance", "Conveyance"], ["other_allowance", "Other allowance"], ["monthly_ctc", "Monthly CTC"]];

// HR's own part of the form: questions marked "HR fills" in the builder (KRA, timings, ...),
// pay, and an "edit any detail" switch for typo fixes. The offer letter pulls from these.
function HrDetailsCard({ submission, canViewSalary, onSaved }) {
  const [overrides, setOverrides] = useState({});
  const [custom, setCustom] = useState([]);
  const [showAll, setShowAll] = useState(false);
  const [edits, setEdits] = useState({});
  const [customEdits, setCustomEdits] = useState({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  useEffect(() => {
    api.get("/api/onboarding/admin/core-fields").then(({ data }) => setOverrides(data || {})).catch(() => {});
    api.get("/api/onboarding/admin/fields").then(({ data }) => setCustom((data || []).filter((f) => f.is_active))).catch(() => {});
  }, []);

  const editable = CORE_FIELDS.filter((f) => ["text", "date", "email", "textarea", "checkbox", "place"].includes(f.type));
  const coreShown = editable.map((f) => effectiveField(f, overrides)).filter((f) => showAll || f.hrOnly);
  const customShown = custom.filter((f) => f.field_type !== "file" && (showAll || f.hr_only));
  const val = (key) => (key in edits ? edits[key] : submission[key]);
  const cval = (key) => (key in customEdits ? customEdits[key] : (submission.custom_values || {})[key]);
  const dirty = Object.keys(edits).length + Object.keys(customEdits).length > 0;

  const save = async () => {
    setBusy(true); setMsg("");
    try {
      await api.put(`/api/onboarding/submissions/${submission.id}/details`, { values: edits, custom_values: customEdits });
      const { data } = await api.get(`/api/onboarding/submissions/${submission.id}`);
      onSaved(data); setEdits({}); setCustomEdits({}); setMsg("Saved");
    } catch (err) { setMsg(err.response?.data?.detail || "Could not save"); }
    finally { setBusy(false); }
  };

  const input = (key, type, label, v, set) => {
    if (type === "checkbox") {
      return <label key={key} className="flex items-center gap-2 text-sm text-ink"><input type="checkbox" checked={!!v} onChange={(e) => set(e.target.checked)} /> {label}</label>;
    }
    return (
      <div key={key} className={type === "textarea" ? "sm:col-span-2" : ""}>
        <label className="block text-[10px] text-ink/70 mb-1">{label}</label>
        {type === "textarea"
          ? <textarea rows={4} className={inputCls} value={v ?? ""} onChange={(e) => set(e.target.value)} />
          : <input type={type === "date" ? "date" : type === "number" ? "number" : "text"} className={inputCls} value={v ?? ""} onChange={(e) => set(e.target.value)} />}
      </div>
    );
  };

  return (
    <div className="border border-jade-500/30 bg-jade-50/40 rounded-sm p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <h4 className="text-xs font-semibold text-jade-700">Filled by <abbr className="acr">HR</abbr></h4>
        <label className="flex items-center gap-1.5 text-xs text-ink/70"><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> Edit any detail</label>
      </div>
      {coreShown.length + customShown.length === 0 && !canViewSalary && (
        <p className="text-xs text-ink/60">Nothing is set to “<abbr className="acr">HR</abbr> fills”. Mark questions as <abbr className="acr">HR</abbr>-filled in the Form builder, or tick “Edit any detail”.</p>
      )}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        {coreShown.map((f) => input(f.key, f.type, f.label, val(f.key), (v) => setEdits((e) => ({ ...e, [f.key]: v }))))}
        {customShown.map((f) => input(`c-${f.field_key}`, f.field_type === "textarea" ? "textarea" : f.field_type === "date" ? "date" : f.field_type === "checkbox" ? "checkbox" : f.field_type === "number" ? "number" : "text", f.label, cval(f.field_key), (v) => setCustomEdits((e) => ({ ...e, [f.field_key]: v }))))}
        {canViewSalary && PAY_FIELDS.map(([k, label]) => input(k, "number", label, val(k), (v) => setEdits((e) => ({ ...e, [k]: v }))))}
      </div>
      <div className="flex items-center justify-end gap-4 mt-3">
        {msg && <span className={`text-xs ${msg === "Saved" ? "text-jade-700" : "text-rust-500"}`}>{msg}</span>}
        <button onClick={save} disabled={!dirty || busy} className="bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-40">{busy ? "Saving…" : "Save details"}</button>
      </div>
    </div>
  );
}

function SubmissionDetail({ id, onBack, onResolved, canViewSalary }) {
  const [submission, setSubmission] = useState(null);
  const [employeeCode, setEmployeeCode] = useState("");
  const [nextCode, setNextCode] = useState("");
  const [password, setPassword] = useState("");
  const [employeeCategory, setEmployeeCategory] = useState("factory_retail");
  // Interns draw from their own code series, so the suggested code follows the chosen category.
  useEffect(() => {
    api.get("/api/onboarding/next-code", { params: { category: employeeCategory } }).then(({ data }) => setNextCode(data.employee_code)).catch(() => {});
  }, [employeeCategory]);
  // Optional overrides: blank keeps the category default shift and the pay already on the form.
  const [timeSlot, setTimeSlot] = useState("");
  const [shiftHours, setShiftHours] = useState("");
  const [slotOptions, setSlotOptions] = useState(["10:00 AM – 6:30 PM", "10:00 AM – 7:00 PM", "11:00 AM – 8:00 PM", "Flexible", "Intern (10:00 AM – 6:00 PM)"]);
  const [payOverride, setPayOverride] = useState({ basic: "", hra: "", conveyance: "", other_allowance: "" });
  useEffect(() => {
    api.get("/api/time-slots").then(({ data }) => {
      const labels = data.map((t) => t.label);
      setSlotOptions(["Flexible", ...labels.filter((l) => l !== "Flexible"), ...(labels.includes("Intern (10:00 AM – 6:00 PM)") ? [] : ["Intern (10:00 AM – 6:00 PM)"])]);
    }).catch(() => {});
  }, []);
  // Official details come from the candidate's offer letter when there is one; HR can still correct them before approving.
  const [official, setOfficial] = useState({ company: "", department: "", designation: "", reporting_to_id: "" });
  const [offerFound, setOfferFound] = useState(null);
  const [managers, setManagers] = useState([]);
  useEffect(() => {
    api.get("/api/employees", { params: { lite: true } }).then(({ data }) => setManagers(Array.isArray(data) ? data : [])).catch(() => {});
  }, []);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api.get(`/api/onboarding/submissions/${id}`).then(({ data }) => {
      setSubmission(data);
      // Pre-select Intern when the joiner's designation/department says so; HR can still change it.
      if (/intern/i.test(`${data.designation || ""} ${data.department || ""}`)) setEmployeeCategory("intern");
      setOfficial((o) => ({ ...o, department: data.department || "", designation: data.designation || "" }));
    });
    api.get(`/api/onboarding/submissions/${id}/offer-details`).then(({ data }) => {
      const o = data.offer || {};
      setOfferFound(!!o.letter_type);
      if (!o.letter_type) return;
      setOfficial((cur) => ({
        company: o.company || cur.company, department: o.department || cur.department,
        designation: o.designation || cur.designation, reporting_to_id: o.reporting_to_id || cur.reporting_to_id,
      }));
      if (o.employee_category) setEmployeeCategory(o.employee_category);
      if (o.shift_hours) setShiftHours(String(o.shift_hours));
    }).catch(() => setOfferFound(false));
  }, [id]);

  const resolve = async (action) => {
    setError("");
    setBusy(true);
    try {
      const { data } = await api.put(`/api/onboarding/submissions/${id}`, {
        action, admin_note: note, employee_code: employeeCode, password, employee_category: employeeCategory,
        company: official.company || null, department: official.department || null,
        designation: official.designation || null, reporting_to_id: official.reporting_to_id || null,
        time_slot: timeSlot || null,
        standard_hours_per_day: shiftHours ? Number(shiftHours) : null,
        pay: Object.fromEntries(Object.entries(payOverride).filter(([, v]) => v !== "")),
      });
      // The result (incl. any issued login) is shown on the list as a
      // success card that stays until dismissed, instead of a browser alert.
      onResolved({ action, name: submission?.full_name || "", issued: data.issued || null });
    } catch (err) {
      setError(err.response?.data?.detail || "Failed to resolve");
    } finally {
      setBusy(false);
    }
  };

  if (!submission) return <p className="text-ink/70 text-sm"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>;

  const currentAddress = submission.current_same_as_permanent
    ? "Same as permanent address"
    : [submission.current_address_line1, submission.current_address_line2, submission.current_address_line3, submission.current_address_line4].filter(Boolean).join("\n");
  const address = [submission.address_line1, submission.address_line2, submission.address_line3, submission.address_line4]
    .filter(Boolean).join("\n");

  return (
    <div>
      <button onClick={onBack} className="flex items-center gap-1.5 text-sm text-ink/70 hover:text-ink mb-4">
        <ArrowLeft size={15} /> Back to list
      </button>

      <div className="bg-paper rounded-sm shadow-card p-6 space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="font-display text-xl text-ink">{submission.full_name}</h3>
            <p className="text-xs text-ink/70 font-nums">{submission.reference_no ? `Ref #${submission.reference_no} · ` : ""}Submitted {new Date(submission.submitted_at).toLocaleString()}</p>
          </div>
          <StampBadge status={submission.status}>{submission.status}</StampBadge>
        </div>

        {submission.status !== "rejected" && (
          <HrDetailsCard submission={submission} canViewSalary={canViewSalary} onSaved={setSubmission} />
        )}

        <DetailGroup title="Personal">
          <DetailField label="Date of Birth" value={submission.date_of_birth} />
          <DetailField label="Mobile" value={submission.mobile} />
          <DetailField label="Emergency Contact" value={submission.emergency_contact_no} />
          <DetailField label="Email" value={submission.email} />
          <DetailField label="Fresher" value={submission.is_fresher ? "Yes" : "No"} />
        </DetailGroup>

        <div>
          <h4 className="text-xs font-semibold text-ink/70 mb-2">Permanent address</h4>
          <p className="text-sm text-ink whitespace-pre-line">{address || "—"}</p>
        </div>

        <div>
          <h4 className="text-xs font-semibold text-ink/70 mb-2">Current address</h4>
          <p className="text-sm text-ink whitespace-pre-line">{currentAddress || "—"}</p>
        </div>

        <div>
          <DetailGroup title="Employment">
            <DetailField label="Designation" value={submission.designation} />
            <DetailField label="Department" value={submission.department} />
            <DetailField label="Place of work" value={submission.place_of_work} />
            <DetailField label="Date of joining" value={submission.date_of_joining} />
            <DetailField label="Timings + Days" value={submission.timings_and_days} />
            <DetailField label="Date of Offer Letter" value={submission.date_of_offer_letter} />
          </DetailGroup>
          {submission.kra && (
            <div className="mt-3">
              <p className="text-[10px] text-ink/70">KRA</p>
              <p className="text-sm text-ink whitespace-pre-line">{submission.kra}</p>
            </div>
          )}
          {(submission.requires_personal_email || submission.requires_oms_login) && (
            <div className="flex gap-4 mt-3">
              {submission.requires_personal_email && <p className="text-xs text-ochre-700">⚑ Needs a personal/company email set up</p>}
              {submission.requires_oms_login && <p className="text-xs text-ochre-700">⚑ Needs an independent OMS login</p>}
            </div>
          )}
        </div>

        {canViewSalary && (
          <DetailGroup title="Bank">
            <DetailField label="Bank Name and Branch" value={submission.bank_name} />
            <DetailField label="Account no" value={submission.bank_account_no} />
            <DetailField label="IFSC" value={submission.bank_ifsc} />
          </DetailGroup>
        )}

        <div>
          <h4 className="text-xs font-semibold text-ink/70 mb-2">Documents</h4>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-4 mb-2">
            <DetailField label="Aadhar No" value={submission.aadhar_no} />
            <DetailField label="PAN No" value={submission.pan_no} />
          </div>
          <div className="space-y-1">
            <DocLink label="Aadhar Card — Front" url={submission.aadhar_front_url} downloadUrl={submission.aadhar_front_download_url} />
            <DocLink label="Aadhar Card — Back" url={submission.aadhar_back_url} downloadUrl={submission.aadhar_back_download_url} />
            <DocLink label="PAN Card" url={submission.pan_card_url} downloadUrl={submission.pan_card_download_url} />
            <DocLink label="Photo" url={submission.photo_url} downloadUrl={submission.photo_download_url} />
            <DocLink label="Resume" url={submission.resume_url} downloadUrl={submission.resume_download_url} />
            {canViewSalary && (submission.salary_slip_urls || []).map((u, i) => (
              <DocLink key={i} label={`Salary Slip ${i + 1}`} url={u} downloadUrl={(submission.salary_slip_download_urls || [])[i]} />
            ))}
          </div>
        </div>

        {canViewSalary && (
          <DetailGroup title="Compensation (self-reported)">
            <DetailField label="Basic" value={submission.basic} />
            <DetailField label="HRA" value={submission.hra} />
            <DetailField label="Conveyance" value={submission.conveyance} />
            <DetailField label="Other Allowance" value={submission.other_allowance} />
            <DetailField label="Monthly CTC" value={submission.monthly_ctc} />
          </DetailGroup>
        )}

        {Object.keys(submission.custom_values || {}).length > 0 && (
          <DetailGroup title="Additional details">
            {Object.entries(submission.custom_values).map(([k, v]) => (
              <DetailField key={k} label={k.replace(/_/g, " ")} value={typeof v === "boolean" ? (v ? "Yes" : "No") : Array.isArray(v) ? v.join(", ") : v} />
            ))}
          </DetailGroup>
        )}

        <DetailGroup title="Authorization">
          <DetailField label="Signatory" value={submission.signatory_name} />
          <DetailField label="Signatory Designation" value={submission.signatory_designation} />
          <DetailField label="Signatory Email" value={submission.signatory_email} />
          <DetailField label="Approver" value={submission.approver_name} />
          <DetailField label="Approver Email" value={submission.approver_email} />
          <DetailField label="Confirmed by submitter" value={submission.signature_confirmed ? "Yes" : "No"} />
        </DetailGroup>

        {submission.status !== "rejected" && (
          <div className="border-t border-ink/10 pt-5 flex flex-wrap items-center justify-between gap-4">
            <p className="text-xs text-ink/70">Next step: the offer letter fills in from this form. Add pay and any other details, then send it for approval.</p>
            <Link
              to={`/admin/letters?type=offer_employment&submission=${submission.id}`}
              className="px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold bg-jade-600 text-white hover:bg-jade-700 whitespace-nowrap"
            >
              Create offer letter
            </Link>
          </div>
        )}

        {submission.status === "pending" ? (
          <div className="border-t border-ink/10 pt-5">
            <h4 className="text-xs font-semibold text-ink/70 mb-1">Resolve</h4>
            <p className="text-xs text-ink/70 mb-3">
              Approving creates the real employee record. Leave Employee Code and Password blank to auto-assign the next free ID and a temporary password (shown to you here, NOT emailed — send it with the signed offer letter). If you type a code, it must match the biometric device.
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-3">
              <div>
                <label htmlFor="fld-533" className="block text-xs font-semibold text-ink/70 mb-1.5">Employee code</label>
                <input id="fld-533"
                  value={employeeCode}
                  onChange={(e) => setEmployeeCode(e.target.value)}
                  placeholder={nextCode ? `Auto: ${nextCode}` : "Auto-assign next free ID"}
                  className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm font-nums text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
                />
              </div>
              <div>
                <label htmlFor="fld-542" className="block text-xs font-semibold text-ink/70 mb-1.5">Initial password</label>
                <input id="fld-542"
                  value={password}
                  placeholder="Auto-generate"
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm font-nums text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
                />
              </div>
              <p className="sm:col-span-2 text-xs text-ink/70">
                {offerFound ? "Company, department, designation and category below were taken from this person's offer letter. Correct them if needed."
                  : offerFound === false ? "No offer letter found for this person yet, so these are what they typed on the form." : ""}
              </p>
              {[["company", "Company"], ["department", "Department"], ["designation", "Designation"]].map(([k, l]) => (
                <div key={k}>
                  <label className="block text-xs font-semibold text-ink/70 mb-1.5">{l}</label>
                  <input value={official[k]} onChange={(e) => setOfficial((o) => ({ ...o, [k]: e.target.value }))}
                    className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500" />
                </div>
              ))}
              <div>
                <label className="block text-xs font-semibold text-ink/70 mb-1.5">Reporting manager</label>
                <select value={official.reporting_to_id} onChange={(e) => setOfficial((o) => ({ ...o, reporting_to_id: e.target.value }))}
                  className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500">
                  <option value="">Not set</option>
                  {managers.filter((m) => m.is_active !== false).map((m) => (
                    <option key={m.id} value={m.id}>{`${m.first_name || ""} ${m.last_name || ""}`.trim()}{m.designation ? ` — ${m.designation}` : ""}</option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="fld-551" className="block text-xs font-semibold text-ink/70 mb-1.5">Employee category</label>
                <select id="fld-551"
                  value={employeeCategory}
                  onChange={(e) => setEmployeeCategory(e.target.value)}
                  className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
                >
                  <option value="factory_retail">Factory / Retail</option>
                  <option value="corporate">Corporate</option>
                  <option value="intern">Intern (10:00 AM – 6:30 PM)</option>
                </select>
              </div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-3">
              <div>
                <label htmlFor="fld-hours" className="block text-xs font-semibold text-ink/70 mb-1.5">Shift hours per day</label>
                <select id="fld-hours" value={shiftHours} onChange={(e) => setShiftHours(e.target.value)}
                  className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500">
                  <option value="">Default: 8 hours</option>
                  <option value="8">8 hours</option>
                  <option value="8.5">8.5 hours</option>
                  <option value="9">9 hours</option>
                </select>
                <p className="text-[11px] text-ink/50 mt-1">Filled from the offer letter's hours of work when it can be read.</p>
              </div>
              <div>
                <label htmlFor="fld-slot" className="block text-xs font-semibold text-ink/70 mb-1.5">Shift timing</label>
                <select id="fld-slot" value={timeSlot} onChange={(e) => setTimeSlot(e.target.value)}
                  className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500">
                  <option value="">{employeeCategory === "intern" ? "Default: Intern (10:00 AM – 6:30 PM)" : "Keep default"}</option>
                  {slotOptions.map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
              </div>
            </div>
            {canViewSalary && (
              <div className="mb-3">
                <p className="text-xs font-semibold text-ink/70 mb-1.5">Monthly pay / stipend <span className="font-normal">(leave blank to keep the figures on the form)</span></p>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                  {[["basic", "Basic / stipend"], ["hra", "HRA"], ["conveyance", "Conveyance"], ["other_allowance", "Other allowance"]].map(([k, l]) => (
                    <input key={k} type="number" min="0" aria-label={l} placeholder={l} value={payOverride[k]}
                      onChange={(e) => setPayOverride((o) => ({ ...o, [k]: e.target.value }))}
                      className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm font-nums text-ink focus:outline-none focus:ring-2 focus:ring-jade-500" />
                  ))}
                </div>
              </div>
            )}
            <input aria-label="Note"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="Note (optional)"
              className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 mb-3"
            />
            {error && <p className="text-sm text-rust-500 mb-3">{error}</p>}
            <div className="flex gap-6">
              <button
                disabled={busy}
                onClick={() => resolve("approve")}
                className="flex items-center gap-1.5 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors"
              >
                <Check size={14} /> Approve and create employee
              </button>
              <button
                disabled={busy}
                onClick={() => resolve("reject")}
                className="flex items-center gap-1.5 bg-paper border border-rust-500 text-rust-500 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-rust-50 disabled:opacity-50 transition-colors"
              >
                <X size={14} /> Reject submission
              </button>
            </div>
          </div>
        ) : (
          <div className="border-t border-ink/10 pt-4">
            {submission.admin_note && <p className="text-sm text-ink/70">Note: {submission.admin_note}</p>}
            {submission.created_employee_id && (
              <a href={`/admin/employees/${submission.created_employee_id}`} className="text-xs text-jade-600 underline">
                View created employee record →
              </a>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export default function Onboarding() {
  const { can } = useAuth();
  // Compensation figures + bank details are as sensitive here as anywhere
  // else in the app — gated by the same salary.view permission (see
  // backend/routers/onboarding.py's SENSITIVE_SUBMISSION_FIELDS).
  const canViewSalary = can("salary.view");
  const { pendingOnboarding: layoutPending, pendingLoaded } = useOutletContext() || {};
  const hasLayoutData = pendingLoaded && layoutPending !== undefined;
  const [tab, setTab] = useState("pending");
  const [rows, setRows] = useState(() => (hasLayoutData ? layoutPending : []));
  const [loading, setLoading] = useState(!hasLayoutData);
  const [selectedId, setSelectedId] = useState(null);
  const [result, setResult] = useState(null);
  const skipNextLoad = useRef(hasLayoutData);

  const load = () => {
    setLoading(true);
    api.get("/api/onboarding/submissions", { params: { status: tab } }).then(({ data }) => setRows(data)).finally(() => setLoading(false));
  };

  useEffect(() => {
    if (tab === "form") return;
    if (skipNextLoad.current) {
      skipNextLoad.current = false;
      return;
    }
    load();
  }, [tab]);

  if (selectedId) {
    return (
      <SubmissionDetail
        id={selectedId}
        onBack={() => setSelectedId(null)}
        onResolved={(r) => { setResult(r || null); setSelectedId(null); load(); }}
        canViewSalary={canViewSalary}
      />
    );
  }

  return (
    <div>
      <div className="mb-6 flex items-center justify-between">
        <div>
          <h2 className="font-display text-2xl text-ink">New joinee onboarding</h2>
          <p className="text-xs text-ink/70 font-nums mt-0.5">Submissions from the public joining-formalities form</p>
        </div>
        <div className="flex items-center gap-4 text-xs">
          <a href="/onboarding/new" target="_blank" rel="noreferrer" className="text-jade-600 underline">Open public form ↗</a>
          <a href="/onboarding/new?for=intern" target="_blank" rel="noreferrer" className="text-jade-600 underline">Intern onboarding form ↗</a>
          <button type="button" onClick={() => navigator.clipboard?.writeText(`${window.location.origin}/onboarding/new?for=intern`)} className="text-ink/60 underline">Copy intern link</button>
        </div>
      </div>

      <SendLinkBox />

      <SlidingTabs
        tabs={TABS.map((t) => (t.key === "pending" && tab === "pending" && !loading ? { ...t, label: `Pending · ${rows.length}` } : t))}
        value={tab}
        onChange={(t) => { setTab(t); setResult(null); }}
        className="flex gap-1 mb-4"
      />

      {result && (
        <div role="status" className="rise-in mb-4 rounded-sm border-l-2 border-jade-500 bg-jade-500/10 px-4 py-3 text-sm text-ink">
          <div className="flex items-start justify-between gap-4">
            <p className="flex items-center gap-2 font-semibold text-jade-700">
              <CheckCircle2 size={15} className="flex-shrink-0" />
              {result.action === "approve"
                ? `${result.name || "The joiner"} is approved${result.issued ? " and added as an employee" : ""}.`
                : `${result.name || "The joining form"} was rejected.`}
              {tab === "pending" && !loading && ` ${rows.length ? `${rows.length} still waiting.` : "No forms left to review."}`}
            </p>
            <button type="button" onClick={() => setResult(null)} className="text-xs text-ink/60 hover:text-ink whitespace-nowrap">Dismiss</button>
          </div>
          {result.issued && (
            <div className="mt-2 pl-6 space-y-0.5">
              <p>Employee ID: <span className="font-nums font-semibold">{result.issued.employee_code}</span></p>
              {result.issued.password && (
                <>
                  <p>Temporary password: <span className="font-nums font-semibold select-all">{result.issued.password}</span></p>
                  <p className="text-xs text-ink/70">Not emailed to the candidate. Send the login with the offer letter once they have signed and returned it. Note it now: it is not shown again after you dismiss this.</p>
                </>
              )}
            </div>
          )}
        </div>
      )}

      {tab === "form" ? <><Locations /><BuiltInFields /><FormFields /></> : (
      <div className="bg-paper rounded-sm shadow-card overflow-hidden overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left sticky top-0 z-10 bg-paper shadow-edge">
            <tr className="border-b-2 border-ink/10">
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Ref</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Name</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Designation</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Place of work</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Date of joining</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70">Submitted</th>
              <th className="px-5 py-3 font-semibold text-[11px] text-ink/70"></th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="px-5 py-12 text-ink/70 text-center text-sm" colSpan={7}><span className="t-shimmer" data-text="Loading…">Loading…</span></td></tr>
            ) : rows.length === 0 ? (
              <tr><td colSpan={7}><EmptyState title={tab === "pending" ? "All caught up" : `No ${tab} joining forms`} action={tab === "pending" ? { label: "View approved", onClick: () => setTab("approved") } : { label: "View pending", onClick: () => setTab("pending") }}>Forms show here once a candidate submits the joining form.</EmptyState></td></tr>
            ) : (
              // Pending: soonest joining date first (they need an ID before day one).
              (tab === "pending" ? [...rows].sort((a, b) => String(a.date_of_joining || "9").localeCompare(String(b.date_of_joining || "9"))) : rows).map((r) => (
                <tr
                  key={r.id}
                  className="border-b border-ink/[0.06] last:border-0 cursor-pointer hover:bg-manila/30"
                  onClick={() => setSelectedId(r.id)}
                >
                  <td className="px-5 py-3.5 text-ink/70 font-nums">{r.reference_no ? `#${r.reference_no}` : "—"}</td>
                  <td className="px-5 py-3.5 text-ink font-medium">{r.full_name}</td>
                  <td className="px-5 py-3.5 text-ink/70">{r.designation || "—"}</td>
                  <td className="px-5 py-3.5 text-ink/70">{r.place_of_work || "—"}</td>
                  <td className="px-5 py-3.5 text-ink/70 font-nums">{r.date_of_joining || "—"}</td>
                  <td className="px-5 py-3.5 text-ink/70 font-nums">{new Date(r.submitted_at).toLocaleDateString()}</td>
                  <td className="px-5 py-3.5 text-jade-600 text-xs font-semibold">View →</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      )}
    </div>
  );
}
