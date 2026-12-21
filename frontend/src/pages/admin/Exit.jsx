import EmptyState from "../../components/EmptyState.jsx";
import { ArrowLeft, Check, CheckCircle2, Circle } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { useConfirm } from "../../components/ConfirmDialog.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import api from "../../lib/api.js";
import { formatDate } from "../../lib/format.js";

const inputCls =
  "w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

function ChecklistRow({ item, exitId, onUpdated }) {
  const [signedBy, setSignedBy] = useState(item.signed_by || "");
  const [notes, setNotes] = useState(item.notes || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const save = async (status) => {
    setBusy(true);
    setError("");
    try {
      const { data } = await api.put(`/api/exit-records/${exitId}/checklist/${item.id}`, {
        status, signed_by: signedBy, notes,
      });
      onUpdated(data);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <tr className="border-b border-ink/[0.06] last:border-0 align-top">
      <td className="px-4 py-3 text-ink font-medium whitespace-nowrap">{item.department}</td>
      <td className="px-4 py-3 text-ink/70 whitespace-nowrap">{item.item_label}</td>
      <td className="px-4 py-3">
        <input
          value={signedBy}
          onChange={(e) => setSignedBy(e.target.value)}
          onBlur={() => item.status === "completed" && save("completed")}
          aria-label={`Signed by, ${item.item_label}`}
          placeholder="Signed by…"
          className={`${inputCls} w-36`}
        />
      </td>
      <td className="px-4 py-3">
        <input
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          onBlur={() => item.status === "completed" && save("completed")}
          aria-label={`Notes, ${item.item_label} (optional)`}
          placeholder="Notes (optional)"
          className={`${inputCls} w-48`}
        />
      </td>
      <td className="px-4 py-3">
        {item.status === "completed" ? (
          <button
            type="button" disabled={busy} onClick={() => save("pending")}
            className="flex items-center gap-1.5 text-xs font-semibold text-jade-600 hover:text-jade-700"
          >
            <CheckCircle2 size={15} /> Completed
          </button>
        ) : (
          <button
            type="button" disabled={busy} onClick={() => save("completed")}
            className="flex items-center gap-1.5 text-xs font-semibold text-ink/70 hover:text-ink"
          >
            <Circle size={15} /> Mark complete
          </button>
        )}
        {item.signed_at && <div className="text-[10px] text-ink/50 mt-0.5">{formatDate(item.signed_at)}</div>}
        {error && <div role="alert" className="text-[11px] text-rust-500 mt-0.5">{error}</div>}
      </td>
    </tr>
  );
}

function AssetSection({ record, onUpdated }) {
  const [systemNo, setSystemNo] = useState(record.system_no || "");
  const [showPw, setShowPw] = useState(false);
  const flags = [
    ["monitor_returned", "Monitor returned"],
    ["keyboard_returned", "Keyboard returned"],
    ["mouse_returned", "Mouse returned"],
    ["system_password_reset", "System password reset"],
    ["email_password_reset", "Email password reset"],
  ];

  const toggle = async (key, value) => {
    const { data } = await api.put(`/api/exit-records/${record.id}`, { [key]: value });
    onUpdated(data);
  };

  const saveSystemNo = async () => {
    if (systemNo === (record.system_no || "")) return;
    const { data } = await api.put(`/api/exit-records/${record.id}`, { system_no: systemNo });
    onUpdated(data);
  };

  return (
    <div className="bg-paper rounded-sm shadow-card p-5 mb-6">
      <p className="text-xs font-semibold text-ink/70 mb-3">Asset & Access Return</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <div>
          <label htmlFor="exit_asset_system_no" className="block text-xs font-semibold text-ink/70 mb-1.5">System No.</label>
          <input id="exit_asset_system_no" value={systemNo} onChange={(e) => setSystemNo(e.target.value)} onBlur={saveSystemNo} className={inputCls} />
        </div>
        <div className="sm:col-span-2 rounded-sm border border-ink/10 bg-manila/40 px-3 py-2.5">
          <p className="text-xs font-semibold text-ink/70 mb-1">System password (from the employee)</p>
          {record.system_password ? (
            <p className="text-sm text-ink font-nums">
              {showPw ? record.system_password : "••••••••"}{" "}
              <button type="button" onClick={() => setShowPw((v) => !v)} className="text-xs text-jade-600 hover:underline ml-2">{showPw ? "Hide" : "Show"}</button>
            </p>
          ) : (
            <p className="text-sm text-rust-500">Not provided yet. The employee enters it from their dashboard (required).</p>
          )}
        </div>
        <div className="flex flex-col gap-2 justify-center">
          {flags.map(([key, label]) => (
            <label key={key} className="flex items-center gap-2 text-sm text-ink cursor-pointer">
              <input
                type="checkbox" checked={!!record[key]}
                onChange={(e) => toggle(key, e.target.checked)}
                className="rounded border-ink/30 text-jade-600 focus:ring-jade-500"
              />
              {label}
            </label>
          ))}
        </div>
      </div>
    </div>
  );
}

// Read-only: the exit interview is filled in by the RESIGNING EMPLOYEE from
// their own dashboard (HR instruction, 10 Sept 2026 — "should be only filled
// by the employees who has resigned"), so HR sees the answers here but never
// types them. The only write path is POST /api/me/exit-interview.
function InterviewSection({ record }) {
  const existing = record.interview;
  return (
    <div className="bg-paper rounded-sm shadow-card p-5 mb-6">
      <p className="text-xs font-semibold text-ink/70 mb-3">JADE exit form</p>
      {existing?.confidential ? (
        <div className="text-sm text-ink/80">
          <p><strong>Submitted</strong> by the employee on {formatDate(existing.submitted_at)}.</p>
          <p className="text-xs text-ink/60 mt-1">The answers are confidential. Only NVS and MNS can read them. This is the status FNF needs.</p>
        </div>
      ) : existing ? (
        <div className="space-y-4 text-sm text-ink/80">
          {(existing.reasons_for_leaving || []).length > 0 && (
            <p><strong>Reasons for leaving (older form):</strong> {existing.reasons_for_leaving.join(", ")}</p>
          )}
          <p><strong>Single biggest reason for leaving:</strong> {existing.reason_other || "—"}</p>
          <p><strong>What they would change about the way the company works, and why:</strong> {existing.retention_insight || "—"}</p>
          <p><strong>Anything else for management:</strong> {existing.work_environment_feedback || "—"}</p>
          {(existing.role_feedback || existing.management_feedback) && (
            <p className="text-xs text-ink/60"><strong>Older form:</strong> role: {existing.role_feedback || "—"}; management: {existing.management_feedback || "—"}</p>
          )}
          <p className="text-xs text-ink/50">Submitted by the employee on {formatDate(existing.submitted_at)}</p>
        </div>
      ) : (
        <p className="text-sm text-ink/70">
          Not submitted yet. The exit form is mandatory: it appears on the employee's dashboard while the exit is in
          progress and blocks their login from the last working day until it is sent. The exit cannot be finalized without it.
        </p>
      )}
    </div>
  );
}

// Who signs each row of THIS exit. Each row lists its owners as chips: remove
// any, add anyone by employee ID or work email, or reset the row to its standing
// owners. `edits` holds only the rows HR touched: an array of {ref,label}
// (replaces that row's owners; empty = nobody, HR ticks it by hand) or "reset".
function ownersOf(row) {
  return row.owners.map((o) => ({ ref: o.code || o.email, label: `${o.name} (${o.code || o.email})` }));
}

function OwnerRow({ row, edit, onEdit }) {
  const [draft, setDraft] = useState("");
  const list = Array.isArray(edit) ? edit : ownersOf(row);
  const add = () => {
    const ref = draft.trim();
    if (!ref || list.some((o) => o.ref.toLowerCase() === ref.toLowerCase())) { setDraft(""); return; }
    onEdit([...list, { ref, label: ref }]);
    setDraft("");
  };
  return (
    <div className="grid grid-cols-1 sm:grid-cols-[150px_1fr] gap-x-4 gap-y-1.5 items-start border-b border-ink/[0.06] pb-2.5 last:border-0">
      <span className="text-xs font-semibold text-ink pt-1.5">{row.row_department}</span>
      <div>
        <div className="flex flex-wrap gap-1.5 mb-1.5">
          {list.length === 0 && <span className="text-xs text-ink/50 pt-1">No signer — <abbr className="acr">HR</abbr> ticks this row by hand.</span>}
          {list.map((o) => (
            <span key={o.ref} className="inline-flex items-center gap-1 bg-jade-50 border border-jade-500/30 text-xs text-ink rounded-sm pl-2 pr-1 py-0.5">
              {o.label}
              <button type="button" onClick={() => onEdit(list.filter((x) => x.ref !== o.ref))} aria-label={`Remove ${o.label}`} className="text-ink/50 hover:text-rust-500 px-1">×</button>
            </span>
          ))}
        </div>
        <div className="flex gap-1.5">
          <input
            value={draft} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }}
            aria-label="Add a signer by employee ID or work email" placeholder="e.g. JADE0123 or name@jadecouture.com" className={inputCls}
          />
          <button type="button" onClick={add} disabled={!draft.trim()} className="bg-ledger-800 text-manila px-3 rounded-sm text-xs font-semibold disabled:opacity-40 whitespace-nowrap">Add signer</button>
          {(edit !== undefined || row.custom) && (
            <button type="button" onClick={() => onEdit(edit === "reset" ? undefined : "reset")} className="text-xs text-ink/60 hover:text-ink whitespace-nowrap px-1">
              {edit === "reset" ? "Undo reset" : "Reset"}
            </button>
          )}
        </div>
        {edit === "reset" && <p className="text-[11px] text-ink/50 mt-0.5">Goes back to the standing owners when you save.</p>}
      </div>
    </div>
  );
}

function OwnersEditor({ rows, values, onChange }) {
  return (
    <div className="space-y-2.5">
      {rows.map((r) => (
        <OwnerRow
          key={r.row_department} row={r} edit={values[r.row_department]}
          onEdit={(v) => { const next = { ...values }; if (v === undefined) delete next[r.row_department]; else next[r.row_department] = v; onChange(next); }}
        />
      ))}
    </div>
  );
}

const ownersPayload = (values) =>
  Object.entries(values).map(([row_department, v]) =>
    v === "reset" ? { row_department, revert: true } : { row_department, owners: v.map((o) => o.ref) });

function SignoffOwnersSection({ exitId }) {
  const [rows, setRows] = useState(null);
  const [values, setValues] = useState({});
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => api.get(`/api/exit-records/${exitId}/signers`).then(({ data }) => { setRows(data.rows); setValues({}); }).catch(() => setRows([]));
  useEffect(() => { load(); }, [exitId]);
  if (!rows) return null;
  const save = async () => {
    setBusy(true); setMsg("");
    try {
      const { data } = await api.put(`/api/exit-records/${exitId}/signers`, { signers: ownersPayload(values) });
      setRows(data.rows); setValues({});
      setMsg(data.emailed ? `Saved. ${data.emailed} newly named signer(s) emailed; it now shows in their console with a pop-up.` : "Saved.");
    } catch (err) {
      setMsg(err.response?.data?.detail || "Could not save");
    } finally { setBusy(false); }
  };
  return (
    <div className="bg-paper rounded-sm shadow-card p-5 mb-6">
      <p className="font-display text-lg text-ink mb-1">Who signs off this exit</p>
      <p className="text-xs text-ink/60 mb-4">Add or remove signers for any row of this exit only. Anyone newly added is emailed straight away and the sign-off appears in their console with a pop-up.</p>
      <OwnersEditor rows={rows} values={values} onChange={setValues} />
      <div className="flex items-center gap-4 mt-4">
        <button onClick={save} disabled={busy || !Object.keys(values).length} className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-ledger-700 disabled:opacity-40">{busy ? "Saving…" : "Save sign-off owners"}</button>
        {msg && <span className="text-xs text-ink/70">{msg}</span>}
      </div>
    </div>
  );
}

function ExitDatesEditor({ record, onSaved }) {
  const [open, setOpen] = useState(false);
  const [resignation, setResignation] = useState(record.resignation_date || "");
  const [lastDay, setLastDay] = useState(record.last_working_day || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inputCls = "rounded-sm border border-ink/15 bg-manila/40 px-3 py-1.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";
  const save = async () => {
    setBusy(true);
    setError("");
    try {
      const { data } = await api.put(`/api/exit-records/${record.id}/dates`, { resignation_date: resignation, last_working_day: lastDay });
      onSaved(data);
      setOpen(false);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not change the dates");
    } finally {
      setBusy(false);
    }
  };
  if (!open) {
    return <button type="button" onClick={() => setOpen(true)} className="mt-1.5 text-xs font-semibold text-jade-600 hover:text-jade-700 underline">Revise dates</button>;
  }
  return (
    <div className="mt-2 flex flex-wrap items-end gap-3">
      <div>
        <label htmlFor="exit_edit_resignation" className="block text-xs font-semibold text-ink/70 mb-1">Resignation date</label>
        <input id="exit_edit_resignation" type="date" className={`${inputCls} font-nums`} value={resignation} onChange={(e) => setResignation(e.target.value)} />
      </div>
      <div>
        <label htmlFor="exit_edit_last_day" className="block text-xs font-semibold text-ink/70 mb-1">Last working day</label>
        <input id="exit_edit_last_day" type="date" className={`${inputCls} font-nums`} value={lastDay} onChange={(e) => setLastDay(e.target.value)} />
      </div>
      <button type="button" onClick={save} disabled={busy || !resignation || !lastDay} className="bg-jade-600 text-white px-4 py-2 rounded-sm text-xs font-semibold hover:bg-jade-700 disabled:opacity-50">{busy ? "Saving…" : "Save dates"}</button>
      <button type="button" onClick={() => { setOpen(false); setError(""); }} className="text-xs text-ink/70 hover:text-ink">Cancel</button>
      {error && <p role="alert" className="w-full text-xs text-rust-500">{error}</p>}
    </div>
  );
}

function ExitDetail({ id }) {
  const confirm = useConfirm();
  const [record, setRecord] = useState(null);
  const [loading, setLoading] = useState(true);
  const [finalizing, setFinalizing] = useState(false);
  const [error, setError] = useState("");

  const load = () => {
    api.get(`/api/exit-records/${id}`).then(({ data }) => setRecord(data)).finally(() => setLoading(false));
  };
  useEffect(load, [id]);

  const finalize = async () => {
    if (!(await confirm("Finalize this exit? This marks the employee as Exited and locks the checklist.", { confirmLabel: "Finalize exit" }))) return;
    setFinalizing(true);
    setError("");
    try {
      const { data } = await api.post(`/api/exit-records/${id}/finalize`);
      setRecord((r) => ({ ...r, ...data }));
    } catch (err) {
      setError(err.response?.data?.detail || "Could not finalize");
    } finally {
      setFinalizing(false);
    }
  };

  if (loading) return <p className="text-ink/70"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>;
  if (!record) return <p className="text-ink/70">Exit record not found.</p>;

  const emp = record.employee || {};
  const completedCount = record.checklist.filter((i) => i.status === "completed").length;

  return (
    <div>
      <Link to="/admin/exit" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink transition-colors mb-4">
        <ArrowLeft size={13} /> Back to exit procedure
      </Link>

      <div className="flex items-center justify-between gap-4 mb-6">
        <div>
          <h2 className="font-display text-2xl text-ink">{emp.first_name} {emp.last_name}</h2>
          <p className="text-xs text-ink/70 font-nums mt-0.5">
            {emp.employee_code} · {emp.department || "—"} · Resigned {formatDate(record.resignation_date)} · Last day {formatDate(record.last_working_day)}
          </p>
          {record.status !== "completed" && <ExitDatesEditor record={record} onSaved={(r) => setRecord((cur) => ({ ...cur, ...r }))} />}
        </div>
        <StampBadge status={record.status === "completed" ? "approved" : "pending"}>
          {record.status === "completed" ? "Completed" : "In Progress"}
        </StampBadge>
      </div>

      <div className="bg-paper rounded-sm shadow-card overflow-hidden mb-6">
        <div className="px-5 py-3 border-b border-ink/10 flex items-center justify-between gap-4">
          <p className="text-xs font-semibold text-ink/70 whitespace-nowrap">
            Departmental Clearance ({completedCount}/{record.checklist.length})
          </p>
          {record.checklist.length > 0 && (
            <div className="flex items-center gap-2 flex-1 max-w-xs">
              <div
                className="h-1.5 flex-1 rounded-full bg-ink/10 overflow-hidden"
                role="progressbar" aria-label="Clearance progress"
                aria-valuenow={completedCount} aria-valuemin={0} aria-valuemax={record.checklist.length}
              >
                <div className="h-full bg-jade-600 transition-all" style={{ width: `${(completedCount / record.checklist.length) * 100}%` }} />
              </div>
              <span className="text-[11px] text-ink/60 font-nums whitespace-nowrap">
                {completedCount === record.checklist.length ? "All signed" : `${record.checklist.length - completedCount} to go`}
              </span>
            </div>
          )}
        </div>
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left">
            <tr className="border-b border-ink/10">
              <th className="px-4 py-2.5 font-semibold text-[11px] text-ink/70">Department</th>
              <th className="px-4 py-2.5 font-semibold text-[11px] text-ink/70">Item</th>
              <th className="px-4 py-2.5 font-semibold text-[11px] text-ink/70">Signed by</th>
              <th className="px-4 py-2.5 font-semibold text-[11px] text-ink/70">Notes</th>
              <th className="px-4 py-2.5 font-semibold text-[11px] text-ink/70">Status</th>
            </tr>
          </thead>
          <tbody>
            {record.checklist.map((item) => (
              <ChecklistRow
                key={item.id} item={item} exitId={record.id}
                onUpdated={(updated) => setRecord(updated)}
              />
            ))}
          </tbody>
        </table>
      </div>

      {record.status !== "completed" && <SignoffOwnersSection exitId={record.id} />}
      <AssetSection record={record} onUpdated={(updated) => setRecord(updated)} />
      <InterviewSection record={record} />

      {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mb-4">{error}</p>}

      {record.status !== "completed" && (
        <div className="flex items-center justify-between bg-manila border border-ink/15 rounded-sm px-5 py-4">
          <p className="text-sm text-ink/70">
            {record.all_completed
              ? "All departments have signed off. Ready for Final Authorization."
              : `${record.checklist.length - completedCount} of ${record.checklist.length} clearance item${record.checklist.length === 1 ? "" : "s"} still pending. Final Authorization unlocks when all are complete.`}
          </p>
          <button
            onClick={finalize}
            disabled={!record.all_completed || finalizing}
            className="flex items-center gap-2 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-jade-700 disabled:opacity-40 transition-colors"
          >
            <Check size={15} /> {finalizing ? "Finalizing…" : "Final Authorization"}
          </button>
        </div>
      )}
      {record.status === "completed" && (
        <div className="bg-manila border border-ink/15 rounded-sm px-5 py-4 text-sm text-ink/70">
          Exit finalized {formatDate(record.completed_at)}. Generate the Relieving Letter from the{" "}
          <Link to="/admin/letters" className="text-jade-600 hover:underline">Letters</Link> page for this employee.
        </div>
      )}
    </div>
  );
}

function InitiateExitModal({ onClose, onCreated, initial = null }) {
  const [employees, setEmployees] = useState([]);
  const [employeeId, setEmployeeId] = useState(initial?.employeeId || "");
  const [resignationDate, setResignationDate] = useState("");
  const [lastWorkingDay, setLastWorkingDay] = useState(initial?.lastWorkingDay || "");
  const [search, setSearch] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [ownerRows, setOwnerRows] = useState([]);
  const [ownerValues, setOwnerValues] = useState({});
  useEffect(() => {
    if (!employeeId) { setOwnerRows([]); return; }
    api.get("/api/exit-records/signers/preview", { params: { employee_id: employeeId } }).then(({ data }) => { setOwnerRows(data.rows); setOwnerValues({}); }).catch(() => setOwnerRows([]));
  }, [employeeId]);

  useEffect(() => {
    api.get("/api/employees", { params: { lite: true } }).then(({ data }) => {
      setEmployees(data.filter((e) => e.is_active).sort((a, b) => `${a.first_name} ${a.last_name || ""}`.localeCompare(`${b.first_name} ${b.last_name || ""}`)));
    });
  }, []);

  const selected = employees.find((e) => e.id === employeeId) || null;
  const matches = useMemo(() => {
    const words = search.toLowerCase().split(/\s+/).filter(Boolean);
    return employees
      .filter((e) => {
        const hay = `${e.employee_code} ${e.first_name} ${e.last_name || ""} ${e.department || ""}`.toLowerCase();
        return words.every((w) => hay.includes(w));
      })
      .slice(0, 60);
  }, [employees, search]);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (!employeeId) { setError("Pick an employee first"); return; }
    setBusy(true);
    try {
      const { data } = await api.post("/api/exit-records", {
        employee_id: employeeId, resignation_date: resignationDate, last_working_day: lastWorkingDay,
        signers: ownersPayload(ownerValues),
      });
      onCreated(data.id);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not initiate exit");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-ledger-900/60 flex items-center justify-center px-4 z-50">
      <div className="bg-paper rounded-sm shadow-stamp w-full max-w-xl max-h-[92vh] overflow-y-auto p-6 border-t-4 border-jade-500">
        <p className="font-display text-lg text-ink mb-5">Initiate exit</p>
        <form onSubmit={submit} className="space-y-4">
          <div>
            <label htmlFor="exit_employee_search" className="block text-xs font-semibold text-ink/70 mb-1.5">Employee</label>
            {selected ? (
              <div className="flex items-center justify-between rounded-sm border border-jade-500/40 bg-jade-50 px-3 py-2 text-sm text-ink">
                <span><span className="font-nums">{selected.employee_code}</span> — {selected.first_name} {selected.last_name}{selected.department ? ` · ${selected.department}` : ""}</span>
                <button type="button" onClick={() => { setEmployeeId(""); setSearch(""); }} className="text-xs text-ink/60 hover:text-ink">Change</button>
              </div>
            ) : (
              <>
                <input
                  id="exit_employee_search" autoFocus value={search} onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search by name, code or department…" className={inputCls}
                />
                <div className="mt-1.5 max-h-48 overflow-y-auto rounded-sm border border-ink/10 bg-paper">
                  {matches.length === 0 ? (
                    <p className="px-3 py-3 text-xs text-ink/60">No active employee matches “{search}”.</p>
                  ) : matches.map((e) => (
                    <button
                      type="button" key={e.id} onClick={() => setEmployeeId(e.id)}
                      className="block w-full text-left px-3 py-2 text-sm hover:bg-manila/60 border-b border-ink/[0.06] last:border-0"
                    >
                      <span className="font-nums text-ink/70">{e.employee_code}</span> — <span className="text-ink">{e.first_name} {e.last_name}</span>
                      {e.department ? <span className="text-xs text-ink/60"> · {e.department}</span> : null}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label htmlFor="exit_resignation_date" className="block text-xs font-semibold text-ink/70 mb-1.5">Resignation date</label>
              <input id="exit_resignation_date" type="date" required className={`${inputCls} font-nums`} value={resignationDate} onChange={(e) => setResignationDate(e.target.value)} />
            </div>
            <div>
              <label htmlFor="exit_last_working_day" className="block text-xs font-semibold text-ink/70 mb-1.5">Last working day</label>
              <input id="exit_last_working_day" type="date" required className={`${inputCls} font-nums`} value={lastWorkingDay} onChange={(e) => setLastWorkingDay(e.target.value)} />
            </div>
          </div>
          {ownerRows.length > 0 && (
            <div>
              <label className="block text-xs font-semibold text-ink/70 mb-1.5">Who signs off each row</label>
              <p className="text-[11px] text-ink/55 mb-2">Prefilled with the standing owners. Remove anyone or add others by employee ID or work email, for this exit only. They are emailed today and it appears in their console.</p>
              <div className="max-h-56 overflow-y-auto pr-1"><OwnersEditor rows={ownerRows} values={ownerValues} onChange={setOwnerValues} /></div>
            </div>
          )}
          {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5">{error}</p>}
          <div className="flex justify-end gap-4 pt-1">
            <button type="button" onClick={onClose} className="text-sm text-ink/70 hover:text-ink px-2">Cancel</button>
            <button type="submit" disabled={busy} className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50 transition-colors">
              {busy ? "Starting…" : "Start exit process"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function SignerConfig() {
  const [data, setData] = useState(null);
  const [employees, setEmployees] = useState([]);
  const [row, setRow] = useState("Costing/Purchase");
  const [person, setPerson] = useState("");
  const [scope, setScope] = useState("");
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);

  const load = () => api.get("/api/exit-records/signers").then(({ data }) => setData(data)).catch(() => setData(null));
  useEffect(() => {
    load();
    api.get("/api/employees", { params: { lite: true } }).then(({ data }) => setEmployees(data.filter((e) => e.is_active)));
  }, []);

  const label = (e) => `${e.employee_code} — ${e.first_name} ${e.last_name || ""}`.trim();
  const add = async (ev) => {
    ev.preventDefault();
    setError("");
    const emp = employees.find((e) => label(e) === person.trim());
    if (!emp) { setError("Pick a person from the list"); return; }
    try {
      await api.post("/api/exit-records/signers", { row_department: row, employee_id: emp.id, scope_department: scope || null });
      setPerson(""); setScope("");
      load();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not add");
    }
  };
  const remove = async (id) => { await api.delete(`/api/exit-records/signers/${id}`); load(); };

  if (!data) return null;
  const byRow = (d) => data.signers.filter((x) => x.row_department === d);
  return (
    <div className="bg-paper rounded-sm shadow-card mb-6">
      <button onClick={() => setOpen((v) => !v)} className="w-full px-5 py-3 flex items-center justify-between text-left">
        <p className="text-xs font-semibold text-ink/70">Who e-signs which row</p>
        <span className="text-xs text-ink/50">{open ? "Hide" : `${data.signers.length} assigned · Edit`}</span>
      </button>
      {open && (
        <div className="px-5 pb-5 border-t border-ink/10 pt-4">
          <p className="text-xs text-ink/60 mb-3">
            The person named for a row gets a popup on their dashboard when someone is leaving, and e-signs it there. A row with nobody named stays HR-typed.
            For "Department Head", name the HOD together with the department they head: they sign for people leaving that department.
          </p>
          <table className="w-full text-sm mb-4">
            <tbody>
              {data.row_departments.map((d) => (
                <tr key={d} className="border-b border-ink/[0.06] last:border-0 align-top">
                  <td className="py-2 pr-4 text-ink font-medium whitespace-nowrap">{d}</td>
                  <td className="py-2 text-ink/80">
                    {byRow(d).length === 0 ? <span className="text-ink/40"><abbr className="acr">HR</abbr> types it in</span> : byRow(d).map((x) => (
                      <span key={x.id} className="inline-flex items-center gap-1.5 mr-3 mb-1 bg-manila rounded-sm px-2 py-0.5 text-xs">
                        {x.employee?.first_name} {x.employee?.last_name}{x.scope_department ? ` (${x.scope_department})` : ""}
                        <button onClick={() => remove(x.id)} aria-label="Remove" className="text-rust-500 hover:text-rust-600">×</button>
                      </span>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <form onSubmit={add} className="flex flex-wrap items-end gap-4">
            <div>
              <label htmlFor="exit_signer_row" className="block text-[11px] font-semibold text-ink/70 mb-1">Row</label>
              <select id="exit_signer_row" className={inputCls} value={row} onChange={(e) => setRow(e.target.value)}>
                {data.row_departments.map((d) => <option key={d}>{d}</option>)}
              </select>
            </div>
            <div className="flex-1 min-w-[220px]">
              <label htmlFor="exit_signer_person" className="block text-[11px] font-semibold text-ink/70 mb-1">Person</label>
              <input id="exit_signer_person" list="exit-signer-people" className={inputCls} value={person} onChange={(e) => setPerson(e.target.value)} placeholder="Type a name or code…" />
              <datalist id="exit-signer-people">{employees.map((e) => <option key={e.id} value={label(e)} />)}</datalist>
            </div>
            {row === "Department Head" && (
              <div>
                <label htmlFor="exit_signer_scope" className="block text-[11px] font-semibold text-ink/70 mb-1">Department they head</label>
                <input id="exit_signer_scope" className={inputCls} value={scope} onChange={(e) => setScope(e.target.value)} placeholder="e.g. Costing" />
              </div>
            )}
            <button type="submit" className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700">Add signer</button>
          </form>
          {error && <p className="text-sm text-rust-500 mt-2">{error}</p>}
        </div>
      )}
    </div>
  );
}

function ExitList() {
  const navigate = useNavigate();
  const [tab, setTab] = useState("in_progress");
  const [records, setRecords] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showModal, setShowModal] = useState(false);
  const [prefill, setPrefill] = useState(null);
  const [soon, setSoon] = useState([]);
  const [q, setQ] = useState("");

  const load = () => {
    setLoading(true);
    api.get("/api/exit-records", { params: { status: tab } }).then(({ data }) => setRecords(data)).finally(() => setLoading(false));
  };
  useEffect(load, [tab]);
  useEffect(() => {
    api.get("/api/exit-records/exiting-soon").then(({ data }) => setSoon(data)).catch(() => setSoon([]));
  }, []);

  const needle = q.trim().toLowerCase();
  const shown = needle
    ? records.filter((r) => `${r.employee?.employee_code} ${r.employee?.first_name} ${r.employee?.last_name || ""} ${r.employee?.department || ""}`.toLowerCase().includes(needle))
    : records;

  return (
    <div>
      <div className="flex items-center justify-between gap-4 mb-1">
        <h2 className="font-display text-2xl text-ink">Exit procedure</h2>
        <button
          onClick={() => { setPrefill(null); setShowModal(true); }}
          className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 transition-colors"
        >
          Initiate exit
        </button>
      </div>
      <p className="text-sm text-ink/70 mb-6">Departmental clearance checklist and exit interview, matching the Final Settlement Form.</p>

      <div className="bg-paper rounded-sm shadow-card overflow-hidden mb-6">
        <div className="px-5 py-3 border-b border-ink/10 flex items-center justify-between">
          <p className="text-xs font-semibold text-ink/70">Exiting Soon ({soon.length})</p>
          <p className="text-[11px] text-ink/50">Everyone with a Scheduled Exit Date or Exit Date on their profile who hasn’t exited yet</p>
        </div>
        {soon.length === 0 ? (
          <p className="px-5 py-6 text-sm text-ink/60">Nobody is scheduled to leave. Set a Scheduled Exit Date on an employee’s profile and they appear here.</p>
        ) : (
          <table className="w-full text-sm tabular-nums">
            <tbody>
              {[...soon].sort((a, b) => (b.overdue ? 1 : 0) - (a.overdue ? 1 : 0) || String(a.exit_on || "9").localeCompare(String(b.exit_on || "9"))).map((r) => {
                const days = r.exit_on ? Math.round((new Date(r.exit_on) - new Date(new Date().toISOString().slice(0, 10))) / 86400000) : null;
                return (
                  <tr key={r.employee_id} className="border-b border-ink/[0.06] last:border-0">
                    <td className="px-5 py-3">
                      <span className="text-ink font-medium">{r.employee.first_name} {r.employee.last_name}</span>
                      <div className="text-xs text-ink/70 font-nums">{r.employee.employee_code} · {r.employee.department || "—"}</div>
                    </td>
                    <td className="px-5 py-3 text-ink/70 font-nums">
                      {r.exit_date ? "Exit date" : "Scheduled exit"} {formatDate(r.exit_on)}
                    </td>
                    <td className="px-5 py-3">
                      <span className={`text-xs font-semibold ${r.overdue ? "text-rust-500" : "text-ink/70"}`}>
                        {days === null ? "" : r.overdue ? `${Math.abs(days)} day${Math.abs(days) === 1 ? "" : "s"} overdue` : days === 0 ? "Today" : `in ${days} day${days === 1 ? "" : "s"}`}
                      </span>
                    </td>
                    <td className="px-5 py-3 text-right">
                      {r.exit_id ? (
                        <button onClick={() => navigate(`/admin/exit/${r.exit_id}`)} className="text-xs font-semibold text-jade-600 hover:text-jade-700">Open exit →</button>
                      ) : (
                        <button
                          onClick={() => { setPrefill({ employeeId: r.employee_id, lastWorkingDay: r.exit_on || "" }); setShowModal(true); }}
                          className="text-xs font-semibold text-ledger-800 hover:underline"
                        >
                          Start exit process
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      <div className="flex gap-1 mb-4">
        {[["in_progress", "In progress"], ["completed", "Completed"]].map(([key, label]) => (
          <button
            key={key} onClick={() => setTab(key)}
            className={`px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-medium transition-colors ${tab === key ? "bg-ledger-800 text-manila" : "bg-paper text-ink/70 hover:text-ink"}`}
          >
            {label}{tab === key && !loading ? <span className="font-nums opacity-80"> · {records.length}</span> : null}
          </button>
        ))}
        <input
          aria-label="Filter exits by name, code or department"
          value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by name, code or department…"
          className={`${inputCls} ml-auto max-w-xs`}
        />
      </div>

      <div className="bg-paper rounded-sm shadow-card overflow-hidden">
        <table className="w-full text-sm tabular-nums">
          <tbody>
            {loading ? (
              <tr><td className="px-5 py-12 text-ink/70 text-center text-sm"><span className="t-shimmer" data-text="Loading…">Loading…</span></td></tr>
            ) : shown.length === 0 ? (
              <tr><td><EmptyState title={needle ? "No exits match that filter" : `No ${tab === "in_progress" ? "exits in progress" : "completed exits"}`} action={needle ? { label: "Clear filter", onClick: () => setQ("") } : tab === "completed" ? { label: "Show exits in progress", onClick: () => setTab("in_progress") } : { label: "Start an exit", onClick: () => { setPrefill(null); setShowModal(true); } }}>{needle ? "Try a different name, code or department." : tab === "completed" ? "Exits you finalize are listed here." : "Start an exit when an employee resigns."}</EmptyState></td></tr>
            ) : (
              shown.map((r) => (
                <tr key={r.id} className="border-b border-ink/[0.06] last:border-0 hover:bg-manila/30 cursor-pointer" onClick={() => navigate(`/admin/exit/${r.id}`)}>
                  <td className="px-5 py-3.5">
                    <span className="text-ink font-medium">{r.employee?.first_name} {r.employee?.last_name}</span>
                    <div className="text-xs text-ink/70 font-nums">{r.employee?.employee_code} · {r.employee?.department || "—"}</div>
                  </td>
                  <td className="px-5 py-3.5 text-ink/70 font-nums">Resigned {formatDate(r.resignation_date)}</td>
                  <td className="px-5 py-3.5 text-ink/70 font-nums">Last day {formatDate(r.last_working_day)}</td>
                  <td className="px-5 py-3.5"><StampBadge status={r.status === "completed" ? "approved" : "pending"}>{r.status === "completed" ? "Completed" : "In Progress"}</StampBadge></td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Occasional set-up, so it sits below the daily lists. */}
      <div className="mt-6">
        <SignerConfig />
      </div>

      {showModal && (
        <InitiateExitModal
          initial={prefill}
          onClose={() => setShowModal(false)}
          onCreated={(id) => { setShowModal(false); navigate(`/admin/exit/${id}`); }}
        />
      )}
    </div>
  );
}

export default function Exit() {
  const { id } = useParams();
  return id ? <ExitDetail id={id} /> : <ExitList />;
}
