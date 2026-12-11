import { useEffect, useMemo, useState } from "react";

import api from "../../lib/api.js";
import { formatDate } from "../../lib/format.js";

const FILTERS = ["All", "Resigned (serving notice)", "Left", "Absconded"];

export default function Leavers() {
  const [rows, setRows] = useState(null);
  const [filter, setFilter] = useState("All");
  const [q, setQ] = useState("");
  useEffect(() => { api.get("/api/leavers").then(({ data }) => setRows(data)).catch(() => setRows([])); }, []);
  const shown = useMemo(() => (rows || []).filter((r) => (filter === "All" || r.category === filter) && (!q || `${r.name} ${r.employee_code}`.toLowerCase().includes(q.toLowerCase()))), [rows, filter, q]);
  if (!rows) return <p className="text-ink/70">Loading…</p>;
  return (
    <div>
      <h2 className="font-display text-2xl text-ink mb-1">Leavers</h2>
      <p className="text-sm text-ink/70 mb-5">Employees who have resigned, left or absconded. View only.</p>
      <div className="flex flex-wrap items-center gap-3 mb-4">
        {FILTERS.map((f) => (
          <button key={f} type="button" onClick={() => setFilter(f)} className={`px-3 py-1.5 rounded-sm text-xs font-semibold border ${filter === f ? "bg-jade-600 text-white border-jade-600" : "border-ink/15 text-ink/80 hover:bg-manila/60"}`}>
            {f} <span className="font-nums opacity-70">({f === "All" ? rows.length : rows.filter((r) => r.category === f).length})</span>
          </button>
        ))}
        <input aria-label="Search leavers" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name or code" className="rounded-sm border border-ink/15 bg-manila/40 px-3 py-1.5 text-sm" />
      </div>
      <div className="bg-paper rounded-sm shadow-card overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="text-left text-xs text-ink/70 border-b border-ink/10">
            {["Code", "Name", "Department", "Location", "Status", "Resigned", "Last day", "Reason"].map((h) => <th key={h} className="px-4 py-3 font-semibold">{h}</th>)}
          </tr></thead>
          <tbody className="divide-y divide-ink/[0.06]">
            {shown.map((r) => (
              <tr key={r.employee_id}>
                <td className="px-4 py-3 font-nums">{r.employee_code}</td>
                <td className="px-4 py-3 text-ink">{r.name}</td>
                <td className="px-4 py-3 text-ink/80">{r.department || "—"}</td>
                <td className="px-4 py-3 text-ink/80">{r.location || "—"}</td>
                <td className="px-4 py-3">{r.category}</td>
                <td className="px-4 py-3 font-nums">{r.resignation_date ? formatDate(r.resignation_date) : "—"}</td>
                <td className="px-4 py-3 font-nums">{r.last_working_day ? formatDate(r.last_working_day) : "—"}</td>
                <td className="px-4 py-3 text-ink/80">{r.reason || "—"}</td>
              </tr>
            ))}
            {shown.length === 0 && <tr><td colSpan={8} className="px-4 py-6 text-center text-ink/60">Nobody matches.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
