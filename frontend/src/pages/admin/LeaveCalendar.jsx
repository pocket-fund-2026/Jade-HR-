import { ArrowLeft, ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import api from "../../lib/api.js";
import { LEAVE_LABELS } from "../../lib/leaveTypes.js";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const iso = (y, m, d) => `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
const name = (r) => `${r.hr_employees?.first_name || ""} ${r.hr_employees?.last_name || ""}`.trim();

export default function LeaveCalendar() {
  const now = new Date();
  const [year, setYear] = useState(now.getFullYear());
  const [month, setMonth] = useState(now.getMonth() + 1);
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [location, setLocation] = useState("all");
  const [department, setDepartment] = useState("all");

  useEffect(() => {
    setRows(null); setError("");
    api.get("/api/leave-calendar", { params: { year, month } }).then(({ data }) => setRows(data.rows)).catch((err) => { setError(err.response?.data?.detail || "Could not load"); setRows([]); });
  }, [year, month]);

  const days = new Date(year, month, 0).getDate();
  const locations = useMemo(() => [...new Set((rows || []).map((r) => r.hr_employees?.location).filter(Boolean))].sort(), [rows]);
  const departments = useMemo(() => [...new Set((rows || []).map((r) => r.hr_employees?.department).filter(Boolean))].sort(), [rows]);
  const shown = useMemo(() => (rows || []).filter((r) => (location === "all" || r.hr_employees?.location === location) && (department === "all" || r.hr_employees?.department === department)), [rows, location, department]);

  // one line per person, a cell per day; counts per day along the bottom
  const people = useMemo(() => {
    const by = new Map();
    for (const r of shown) {
      if (!by.has(r.employee_id)) by.set(r.employee_id, { id: r.employee_id, name: name(r), code: r.hr_employees?.employee_code, location: r.hr_employees?.location, cells: {} });
      const p = by.get(r.employee_id);
      for (let d = 1; d <= days; d++) {
        const day = iso(year, month, d);
        if (day >= r.start_date && day <= r.end_date) p.cells[d] = { status: r.status, type: r.leave_type };
      }
    }
    return [...by.values()].sort((a, b) => (a.location || "").localeCompare(b.location || "") || a.name.localeCompare(b.name));
  }, [shown, days, year, month]);
  const perDay = Array.from({ length: days }, (_, i) => people.filter((p) => p.cells[i + 1]).length);

  const shift = (delta) => { const d = new Date(year, month - 1 + delta, 1); setYear(d.getFullYear()); setMonth(d.getMonth() + 1); };
  const selectCls = "rounded-sm border border-ink/15 bg-paper px-3 py-1.5 text-sm text-ink";

  return (
    <div>
      <Link to="/admin/leave" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink"><ArrowLeft size={13} /> Back to leave requests</Link>
      <div className="flex flex-wrap items-center justify-between gap-4 mt-2 mb-4">
        <h2 className="font-display text-2xl text-ink">Leave calendar</h2>
        <div className="flex flex-wrap items-center gap-3">
          <button onClick={() => shift(-1)} aria-label="Previous month" className="p-1.5 rounded-sm border border-ink/15"><ChevronLeft size={15} /></button>
          <span className="font-semibold text-ink w-36 text-center">{MONTHS[month - 1]} {year}</span>
          <button onClick={() => shift(1)} aria-label="Next month" className="p-1.5 rounded-sm border border-ink/15"><ChevronRight size={15} /></button>
          <select aria-label="Store" value={location} onChange={(e) => setLocation(e.target.value)} className={selectCls}><option value="all">All stores</option>{locations.map((l) => <option key={l}>{l}</option>)}</select>
          <select aria-label="Department" value={department} onChange={(e) => setDepartment(e.target.value)} className={selectCls}><option value="all">All departments</option>{departments.map((l) => <option key={l}>{l}</option>)}</select>
        </div>
      </div>
      <p className="text-xs text-ink/65 mb-3 flex items-center gap-4">
        <span className="inline-flex items-center gap-1.5"><i className="w-3 h-3 rounded-sm bg-jade-500 inline-block" /> Approved</span>
        <span className="inline-flex items-center gap-1.5"><i className="w-3 h-3 rounded-sm bg-ochre-500/60 inline-block border border-ochre-700" /> Pending</span>
      </p>
      {error && <p role="alert" className="text-sm text-rust-500 mb-3">{error}</p>}
      <div className="bg-paper rounded-sm shadow-card overflow-x-auto">
        <table className="text-xs border-collapse">
          <thead>
            <tr className="border-b-2 border-ink/10">
              <th className="text-left px-3 py-2 sticky left-0 bg-paper min-w-[11rem]">Employee</th>
              {Array.from({ length: days }, (_, i) => {
                const wd = new Date(year, month - 1, i + 1).getDay();
                return <th key={i} className={`w-7 py-2 font-nums font-semibold ${wd === 0 ? "text-rust-500" : "text-ink/70"}`}>{i + 1}</th>;
              })}
            </tr>
          </thead>
          <tbody>
            {rows === null && <tr><td className="p-5 text-ink/70" colSpan={days + 1}>Loading…</td></tr>}
            {rows && people.length === 0 && <tr><td className="p-5 text-ink/70" colSpan={days + 1}>Nobody is on leave in this view.</td></tr>}
            {people.map((p) => (
              <tr key={p.id} className="border-b border-ink/[0.06]">
                <td className="px-3 py-1.5 sticky left-0 bg-paper"><span className="text-ink">{p.name}</span> <span className="text-ink/55">{p.location}</span></td>
                {Array.from({ length: days }, (_, i) => {
                  const c = p.cells[i + 1];
                  return <td key={i} title={c ? `${p.name}: ${LEAVE_LABELS[c.type] || c.type}, ${c.status}` : undefined}
                    className={`w-7 h-7 ${c ? (c.status === "approved" ? "bg-jade-500" : "bg-ochre-500/60 border border-ochre-700") : ""}`} />;
                })}
              </tr>
            ))}
          </tbody>
          {people.length > 0 && (
            <tfoot>
              <tr className="border-t-2 border-ink/10 font-semibold">
                <td className="px-3 py-2 sticky left-0 bg-paper">People off</td>
                {perDay.map((n, i) => <td key={i} className={`text-center font-nums ${n >= 3 ? "text-rust-500" : "text-ink/70"}`}>{n || ""}</td>)}
              </tr>
            </tfoot>
          )}
        </table>
      </div>
    </div>
  );
}
