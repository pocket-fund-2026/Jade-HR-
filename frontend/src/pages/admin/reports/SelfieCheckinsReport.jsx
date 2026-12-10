import { ArrowLeft, MapPin } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import api from "../../../lib/api.js";

const STATE = {
  verified: ["At the store", "text-jade-700"], outside: ["Outside the store", "text-rust-500"], imprecise: ["Near the store (weak GPS)", "text-ochre-700"],
  unconfirmed: ["Store location not set", "text-ink/60"], no_location: ["No location sent", "text-ochre-700"], no_fence: ["No store match", "text-ink/60"],
};
const iso = (d) => d.toISOString().slice(0, 10);
const fmt = (t) => (t ? new Date(t).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: true }) : "—");

export default function SelfieCheckinsReport() {
  const [from, setFrom] = useState(iso(new Date(Date.now() - 6 * 864e5)));
  const [to, setTo] = useState(iso(new Date()));
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [onlyFlagged, setOnlyFlagged] = useState(false);

  const load = () => {
    setRows(null); setError("");
    api.get("/api/selfie-checkins", { params: { from_date: from, to_date: to } }).then(({ data }) => setRows(data)).catch((err) => { setError(err.response?.data?.detail || "Could not load"); setRows([]); });
  };
  useEffect(load, []);

  const shown = (rows || []).filter((r) => !onlyFlagged || !["verified"].includes(r.fence_state));
  const inputCls = "rounded-sm border border-ink/15 bg-paper px-3 py-1.5 text-sm text-ink";

  return (
    <div>
      <Link to="/admin/reports" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink"><ArrowLeft size={13} /> Back to reports</Link>
      <h2 className="font-display text-2xl text-ink mt-2 mb-1">Selfie check-ins</h2>
      <p className="text-sm text-ink/70 mb-5 max-w-2xl">Proof of arrival: the photo (with time and place stamped on it), the server time, the phone's own time, and whether the phone was at the person's store.</p>
      <div className="bg-paper rounded-sm shadow-card p-4 mb-5 flex flex-wrap items-end gap-4">
        <label className="text-xs font-semibold text-ink/70">From <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className={`${inputCls} block mt-1`} /></label>
        <label className="text-xs font-semibold text-ink/70">To <input type="date" value={to} onChange={(e) => setTo(e.target.value)} className={`${inputCls} block mt-1`} /></label>
        <button onClick={load} className="bg-ledger-800 text-manila px-5 py-2 rounded-sm text-sm font-semibold">Show</button>
        <label className="flex items-center gap-2 text-sm text-ink/75 ml-auto"><input type="checkbox" checked={onlyFlagged} onChange={(e) => setOnlyFlagged(e.target.checked)} /> Only those not confirmed at the store</label>
      </div>
      {error && <p role="alert" className="text-sm text-rust-500 mb-3">{error}</p>}
      <div className="bg-paper rounded-sm shadow-card overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left border-b-2 border-ink/10"><tr>{["Photo", "Employee", "In/Out", "Server time", "Phone time", "Where"].map((h) => <th key={h} className="px-3 py-2.5 text-[11px] font-semibold text-ink/70">{h}</th>)}</tr></thead>
          <tbody>
            {rows === null && <tr><td colSpan={6} className="p-5 text-ink/70">Loading…</td></tr>}
            {rows && shown.length === 0 && <tr><td colSpan={6} className="p-5 text-ink/70">No check-ins in this range.</td></tr>}
            {shown.map((r) => {
              const e = r.hr_employees || {};
              const [label, cls] = STATE[r.fence_state] || [r.fence_state || "—", "text-ink/60"];
              return (
                <tr key={r.id} className="border-b border-ink/[0.06] align-top">
                  <td className="px-3 py-2">{r.photo_url ? <a href={r.photo_url} target="_blank" rel="noreferrer"><img src={r.photo_url} alt="Selfie" className="w-14 h-14 rounded-sm object-cover" /></a> : "—"}</td>
                  <td className="px-3 py-2">{`${e.first_name || ""} ${e.last_name || ""}`.trim()}<div className="text-xs text-ink/60 font-nums">{r.employee_code} · {e.location}</div></td>
                  <td className="px-3 py-2">{r.direction === "IN" ? "In" : "Out"}</td>
                  <td className="px-3 py-2 font-nums">{fmt(r.server_time)}</td>
                  <td className="px-3 py-2 font-nums text-ink/70">{fmt(r.device_time)}</td>
                  <td className="px-3 py-2">
                    <span className={`font-semibold ${cls}`}>{label}</span>{r.distance_m != null && <span className="text-xs text-ink/60"> · {r.distance_m} m from {r.fence_name}</span>}
                    {r.latitude != null && <a className="inline-flex items-center gap-1 text-xs text-jade-700 hover:underline ml-2" target="_blank" rel="noreferrer" href={`https://www.google.com/maps?q=${r.latitude},${r.longitude}`}><MapPin size={11} /> map</a>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
