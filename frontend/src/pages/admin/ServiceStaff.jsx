import { Building2, ChevronDown, ChevronRight, Plus, Search, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import EmptyState from "../../components/EmptyState.jsx";
import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";

const inputCls = "w-full rounded-sm border border-ink/15 bg-manila/40 px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";
const labelCls = "block text-xs font-semibold text-ink/70 mb-1.5";
const btnCls = "inline-flex items-center gap-1.5 rounded-sm bg-jade-600 px-4 py-2 text-sm font-semibold text-white hover:bg-jade-700 disabled:opacity-50";
const ghostCls = "inline-flex items-center gap-1.5 rounded-sm border border-ink/15 px-3 py-1.5 text-xs font-semibold text-ink/80 hover:bg-manila/60";

const thisMonth = () => new Date().toISOString().slice(0, 7);
const fmtTime = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "no punch yet");

function PersonForm({ agencies, categories, locations, initial, onSave, onCancel, busy, error, submitLabel }) {
  const [f, setF] = useState({
    full_name: "", phone: "", agency_id: agencies[0]?.id || "", category: "security", location: "", designation: "", biometric_code: "",
    date_of_joining: "", notes: "", ...initial,
  });
  const set = (k) => (e) => setF((p) => ({ ...p, [k]: e.target.value }));
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSave(f); }} className="grid grid-cols-1 sm:grid-cols-3 gap-4">
      <div><label className={labelCls}>Full name</label><input required className={inputCls} value={f.full_name} onChange={set("full_name")} /></div>
      <div><label className={labelCls}>Phone</label><input className={inputCls} value={f.phone} onChange={set("phone")} inputMode="tel" placeholder="10 digits, optional" /></div>
      <div>
        <label className={labelCls}>Agency</label>
        <select className={inputCls} value={f.agency_id} onChange={set("agency_id")}>
          {agencies.filter((a) => a.is_active || a.id === f.agency_id).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
      </div>
      <div>
        <label className={labelCls}>Category</label>
        <select className={inputCls} value={f.category} onChange={set("category")}>
          {Object.entries(categories).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </div>
      <div>
        <label className={labelCls}>City / location</label>
        <input list="svc-locations" className={inputCls} value={f.location} onChange={set("location")} placeholder="e.g. Mumbai" />
        <datalist id="svc-locations">{locations.map((l) => <option key={l} value={l} />)}</datalist>
      </div>
      <div><label className={labelCls}>Role (optional)</label><input className={inputCls} value={f.designation} onChange={set("designation")} placeholder="Guard, Cleaner..." /></div>
      <div>
        <label className={labelCls}>Biometric code</label>
        <input className={inputCls} value={f.biometric_code || ""} onChange={set("biometric_code")} placeholder="Code enrolled on the SmartOffice device" />
        <p className="text-[11px] text-ink/60 mt-1">Attendance is pulled from SmartOffice automatically (several times a day, last 7 days on the first pull). Leave blank to use the SV code.</p>
      </div>
      <div><label className={labelCls}>Joined (optional)</label><input type="date" className={inputCls} value={f.date_of_joining || ""} onChange={set("date_of_joining")} /></div>
      <div><label className={labelCls}>Notes</label><input className={inputCls} value={f.notes || ""} onChange={set("notes")} /></div>
      <div className="sm:col-span-3 flex items-center gap-3">
        <button className={btnCls} disabled={busy}>{submitLabel}</button>
        {onCancel && <button type="button" className={ghostCls} onClick={onCancel}>Cancel</button>}
        {error && <span className="text-xs text-rust-500">{error}</span>}
      </div>
    </form>
  );
}

function BulkForm({ agencies, categories, locations, onDone }) {
  const [f, setF] = useState({ agency_id: agencies[0]?.id || "", category: "security", location: "", designation: "", people: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (k) => (e) => setF((p) => ({ ...p, [k]: e.target.value }));
  const lines = f.people.split("\n").filter((l) => l.trim()).length;
  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setError("");
    try { const { data } = await api.post("/api/service-staff/bulk", f); onDone(`${data.added} people added`); setF((p) => ({ ...p, people: "" })); }
    catch (err) { setError(err.response?.data?.detail || "Could not add them"); }
    finally { setBusy(false); }
  };
  return (
    <form onSubmit={submit} className="grid grid-cols-1 sm:grid-cols-4 gap-4">
      <div><label className={labelCls}>Agency</label><select className={inputCls} value={f.agency_id} onChange={set("agency_id")}>{agencies.filter((a) => a.is_active).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></div>
      <div><label className={labelCls}>Category</label><select className={inputCls} value={f.category} onChange={set("category")}>{Object.entries(categories).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></div>
      <div><label className={labelCls}>City / location</label><input list="svc-locations" className={inputCls} value={f.location} onChange={set("location")} /></div>
      <div><label className={labelCls}>Role (optional)</label><input className={inputCls} value={f.designation} onChange={set("designation")} /></div>
      <div className="sm:col-span-4">
        <label className={labelCls}>One person per line: name, phone (phone optional)</label>
        <textarea rows={6} className={inputCls} value={f.people} onChange={set("people")} placeholder={"Ramesh Kumar, 9820012345\nSita Devi"} />
      </div>
      <div className="sm:col-span-4 flex items-center gap-3">
        <button className={btnCls} disabled={busy || !lines}>{busy ? "Adding…" : `Add ${lines || ""} ${lines === 1 ? "person" : "people"}`}</button>
        {error && <span className="text-xs text-rust-500">{error}</span>}
      </div>
    </form>
  );
}

export default function ServiceStaff() {
  const { can } = useAuth();
  const canEdit = can("employees.manage");
  const [month, setMonth] = useState(thisMonth());
  const [data, setData] = useState(null);
  const [locations, setLocations] = useState([]);
  const [error, setError] = useState("");
  const [agencyF, setAgencyF] = useState("");
  const [cityF, setCityF] = useState("");
  const [catF, setCatF] = useState("");
  const [q, setQ] = useState("");
  const [showInactive, setShowInactive] = useState(false);
  const [panel, setPanel] = useState(""); // "one" | "many" | "agency" | ""
  const [editing, setEditing] = useState(null);
  const [openDays, setOpenDays] = useState(null);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState("");
  const [note, setNote] = useState("");
  const [newAgency, setNewAgency] = useState("");
  const [collapsed, setCollapsed] = useState({});

  const load = useCallback(async () => {
    try {
      const [{ data: d }, { data: l }] = await Promise.all([api.get("/api/service-staff", { params: { month } }), api.get("/api/service-staff/locations")]);
      setData(d); setLocations(l); setError("");
    } catch (err) { setError(err.response?.data?.detail || "Could not load service staff"); }
  }, [month]);
  useEffect(() => { load(); }, [load]);

  const agencyName = useMemo(() => Object.fromEntries((data?.agencies || []).map((a) => [a.id, a.name])), [data]);
  const cities = useMemo(() => [...new Set([...(data?.known_locations || []), ...locations])].sort(), [data, locations]);

  const rows = useMemo(() => (data?.staff || []).filter((s) =>
    (showInactive || s.status === "active") && (!agencyF || s.agency_id === agencyF) && (!cityF || s.location === cityF) && (!catF || s.category === catF)
    && (!q || `${s.full_name} ${s.code} ${s.phone} ${s.biometric_code || ""} ${s.designation}`.toLowerCase().includes(q.toLowerCase()))), [data, agencyF, cityF, catF, q, showInactive]);

  // Agency -> location -> category
  const tree = useMemo(() => {
    const t = {};
    for (const s of rows) ((t[agencyName[s.agency_id] || "?"] ||= {})[s.location || "No location yet"] ||= {})[s.category] = [...(((t[agencyName[s.agency_id] || "?"] || {})[s.location || "No location yet"] || {})[s.category] || []), s];
    return t;
  }, [rows, agencyName]);

  const run = async (fn, okMsg) => {
    setBusy(true); setFormError(""); setNote("");
    try { await fn(); await load(); if (okMsg) setNote(okMsg); return true; }
    catch (err) { setFormError(err.response?.data?.detail || "Something went wrong"); return false; }
    finally { setBusy(false); }
  };
  const addOne = async (f) => { if (await run(() => api.post("/api/service-staff", { ...f, date_of_joining: f.date_of_joining || null, biometric_code: f.biometric_code || null }), "Person added")) setPanel(""); };
  const saveEdit = async (f) => {
    const body = { full_name: f.full_name, phone: f.phone, agency_id: f.agency_id, category: f.category, location: f.location, designation: f.designation,
      biometric_code: f.biometric_code || "", date_of_joining: f.date_of_joining || null, notes: f.notes };
    if (await run(() => api.put(`/api/service-staff/${editing.id}`, body), "Saved")) setEditing(null);
  };
  const setStatus = (s, status) => run(() => api.put(`/api/service-staff/${s.id}`, { status }), status === "inactive" ? `${s.full_name} marked inactive` : `${s.full_name} is active again`);
  const addAgency = async (e) => { e.preventDefault(); if (await run(() => api.post("/api/service-staff/agencies", { name: newAgency }), "Agency added")) setNewAgency(""); };

  if (error) return <EmptyState title="Service staff unavailable" description={error} />;
  if (!data) return <p className="text-sm text-ink/60">Loading…</p>;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold text-jade-600 mb-1">People</p>
          <h1 className="font-display text-2xl text-ink">Service staff</h1>
          <p className="text-xs text-ink/60 mt-1 max-w-xl">Housekeeping, security and support staff supplied by agencies. They are not employees: no payroll, no leave, no login, and they stay out of the employee list and org chart. Each gets an SV code.</p>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-xs text-ink/60">Presence month</label>
          <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} className="rounded-sm border border-ink/15 bg-manila/40 px-3 py-1.5 text-sm" />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative">
          <Search size={13} className="absolute left-2.5 top-2.5 text-ink/40" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name, code, phone" className="rounded-sm border border-ink/15 bg-manila/40 pl-8 pr-3 py-2 text-sm" />
        </div>
        <select aria-label="Agency" value={agencyF} onChange={(e) => setAgencyF(e.target.value)} className="rounded-sm border border-ink/15 bg-manila/40 px-3 py-2 text-sm"><option value="">All agencies</option>{data.agencies.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select>
        <select aria-label="City" value={cityF} onChange={(e) => setCityF(e.target.value)} className="rounded-sm border border-ink/15 bg-manila/40 px-3 py-2 text-sm"><option value="">All cities</option>{cities.map((c) => <option key={c} value={c}>{c}</option>)}</select>
        <select aria-label="Category" value={catF} onChange={(e) => setCatF(e.target.value)} className="rounded-sm border border-ink/15 bg-manila/40 px-3 py-2 text-sm"><option value="">All categories</option>{Object.entries(data.categories).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <label className="flex items-center gap-1.5 text-xs text-ink/70"><input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} /> Show inactive</label>
        {canEdit && (
          <div className="ml-auto flex gap-2">
            <button className={btnCls} onClick={() => setPanel(panel === "one" ? "" : "one")}><Plus size={14} /> Add person</button>
            <button className={ghostCls} onClick={() => setPanel(panel === "many" ? "" : "many")}>Add several</button>
            <button className={ghostCls} onClick={() => setPanel(panel === "agency" ? "" : "agency")}><Building2 size={13} /> Agencies</button>
          </div>
        )}
      </div>

      {note && <p className="text-xs text-jade-700">{note}</p>}

      {panel === "one" && canEdit && (
        <div className="bg-paper rounded-sm shadow-card p-5">
          <p className="font-display text-base text-ink mb-3">Add a person</p>
          <PersonForm agencies={data.agencies} categories={data.categories} locations={cities} onSave={addOne} onCancel={() => setPanel("")} busy={busy} error={formError} submitLabel="Add person" />
          <p className="text-[11px] text-ink/50 mt-3">The SV code is given when you save. Ask whoever sets up the biometric device to enrol the person under that code (or under the biometric code you type here).</p>
        </div>
      )}
      {panel === "many" && canEdit && (
        <div className="bg-paper rounded-sm shadow-card p-5">
          <p className="font-display text-base text-ink mb-3">Add several people to one agency, city and category</p>
          <BulkForm agencies={data.agencies} categories={data.categories} locations={cities} onDone={(m) => { setNote(m); setPanel(""); load(); }} />
        </div>
      )}
      {panel === "agency" && canEdit && (
        <div className="bg-paper rounded-sm shadow-card p-5 space-y-3">
          <p className="font-display text-base text-ink">Agencies</p>
          <ul className="text-sm divide-y divide-ink/10">
            {data.agencies.map((a) => (
              <li key={a.id} className="py-2 flex items-center justify-between">
                <span className={a.is_active ? "" : "text-ink/40 line-through"}>{a.name}</span>
                <button className={ghostCls} onClick={() => run(() => api.put(`/api/service-staff/agencies/${a.id}`, { is_active: !a.is_active }))}>{a.is_active ? "Stop using" : "Use again"}</button>
              </li>
            ))}
          </ul>
          <form onSubmit={addAgency} className="flex gap-2">
            <input className={inputCls} value={newAgency} onChange={(e) => setNewAgency(e.target.value)} placeholder="New agency name" />
            <button className={btnCls} disabled={busy || newAgency.trim().length < 2}>Add agency</button>
          </form>
          {formError && <p className="text-xs text-rust-500">{formError}</p>}
        </div>
      )}

      <p className="text-xs text-ink/60">{data.counts.active} active · {data.counts.total} in total{rows.length !== data.counts.active ? ` · ${rows.length} shown` : ""}. "Days present" counts days with punches at least an hour apart in {data.month}.</p>

      {!data.counts.total ? (
        <EmptyState title="No service staff yet" description="Add the first person, or paste a list with Add several. Agencies Servco, AV Hind and Jam Security are already set up." />
      ) : !rows.length ? (
        <EmptyState title="Nobody matches" description="Clear a filter or the search." />
      ) : (
        Object.entries(tree).sort(([a], [b]) => a.localeCompare(b)).map(([agency, byLoc]) => (
          <section key={agency} className="bg-paper rounded-sm shadow-card">
            <button className="w-full flex items-center gap-2 px-5 py-3 text-left" onClick={() => setCollapsed((c) => ({ ...c, [agency]: !c[agency] }))}>
              {collapsed[agency] ? <ChevronRight size={15} /> : <ChevronDown size={15} />}
              <span className="font-display text-lg text-ink">{agency}</span>
              <span className="text-xs text-ink/50">{Object.values(byLoc).flatMap((c) => Object.values(c)).flat().length} people</span>
            </button>
            {!collapsed[agency] && Object.entries(byLoc).sort(([a], [b]) => a.localeCompare(b)).map(([loc, byCat]) => (
              <div key={loc} className="border-t border-ink/10 px-5 py-3">
                <p className="text-sm font-semibold text-ink mb-2">{loc}</p>
                {Object.entries(byCat).map(([cat, list]) => (
                  <div key={cat} className="mb-3">
                    <p className="text-[11px] font-semibold text-jade-700 mb-1">{data.categories[cat] || cat} · {list.length}</p>
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm">
                        <tbody>
                          {list.map((s) => (
                            <>
                              <tr key={s.id} className={`border-t border-ink/10 ${s.status === "inactive" ? "text-ink/40" : ""}`}>
                                <td className="py-1.5 pr-3 font-mono text-xs whitespace-nowrap">{s.code}</td>
                                <td className="pr-3">{s.full_name}{s.designation ? <span className="text-ink/50"> · {s.designation}</span> : null}</td>
                                <td className="pr-3 text-ink/70 whitespace-nowrap">{s.phone || "-"}</td>
                                <td className="pr-3 text-xs text-ink/60 whitespace-nowrap">biometric {s.biometric_code || s.code}</td>
                                <td className="pr-3 whitespace-nowrap">
                                  <button className="text-jade-700 hover:underline text-xs" onClick={() => setOpenDays(openDays === s.id ? null : s.id)}>{s.days_present} day{s.days_present === 1 ? "" : "s"} present</button>
                                  <span className="text-[11px] text-ink/50 ml-2">last punch: {fmtTime(s.last_punch)}</span>
                                </td>
                                <td className="text-right whitespace-nowrap">
                                  {canEdit && <>
                                    <button className={ghostCls} onClick={() => { setEditing(editing?.id === s.id ? null : s); setFormError(""); }}>Edit</button>{" "}
                                    <button className={ghostCls} onClick={() => setStatus(s, s.status === "active" ? "inactive" : "active")}>{s.status === "active" ? "Mark inactive" : "Make active"}</button>
                                  </>}
                                </td>
                              </tr>
                              {openDays === s.id && (
                                <tr key={`${s.id}-d`}><td colSpan={6} className="pb-2">
                                  <div className="flex flex-wrap gap-1.5 text-[11px]">
                                    {Object.keys(s.days).sort().map((d) => (
                                      <span key={d} className={`rounded-sm px-2 py-0.5 ${s.days[d].present ? "bg-jade-500/15 text-jade-700" : "bg-ochre-500/15 text-ochre-700"}`} title={s.days[d].present ? "" : "Only one punch, or punches under an hour apart"}>
                                        {d.slice(8)}: {s.days[d].first}-{s.days[d].last}
                                      </span>
                                    ))}
                                    {!Object.keys(s.days).length && <span className="text-ink/50">No punches this month.</span>}
                                  </div>
                                </td></tr>
                              )}
                              {editing?.id === s.id && (
                                <tr key={`${s.id}-e`}><td colSpan={6} className="py-3">
                                  <PersonForm agencies={data.agencies} categories={data.categories} locations={cities} initial={s} onSave={saveEdit} onCancel={() => setEditing(null)} busy={busy} error={formError} submitLabel="Save" />
                                </td></tr>
                              )}
                            </>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ))}
              </div>
            ))}
          </section>
        ))
      )}
    </div>
  );
}
