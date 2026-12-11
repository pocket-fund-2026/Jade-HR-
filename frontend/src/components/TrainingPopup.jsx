import { GraduationCap, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import api from "../lib/api.js";
import { formatDate } from "../lib/format.js";

// Re-appears every login/refresh while a joiner still has no schedule (trainers) or a
// reminder is open (people allowed to view training); a joiner just gets their own schedule.
export default function TrainingPopup() {
  const [info, setInfo] = useState(null);
  const [open, setOpen] = useState(true);

  useEffect(() => {
    let live = true;
    api.get("/api/training/me", { skipAuthRedirect: true }).then(async ({ data }) => {
      let reminders = data.pending;
      let link = "/employee/training";
      if (!data.is_trainer && data.can_view_all) {
        const ov = await api.get("/api/training/overview").then((r) => r.data).catch(() => null);
        reminders = ov?.reminders || [];
        link = "/admin/training";
      }
      if (live) setInfo({ reminders, link, trainer: data.is_trainer, mine: data.my_schedule || [] });
    }).catch(() => {});
    return () => { live = false; };
  }, []);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  if (!info || !open || (info.reminders.length === 0 && info.mine.length === 0)) return null;
  return (
    <div className="fixed inset-0 bg-ledger-900/60 flex items-center justify-center px-4 z-50" role="dialog" aria-modal="true" aria-label="New joiner training">
      <div className="bg-paper rounded-sm shadow-stamp w-full max-w-md p-6 border-t-4 border-jade-500">
        <div className="flex items-start justify-between gap-3 mb-3">
          <p className="flex items-center gap-2 font-display text-lg text-ink"><GraduationCap size={18} className="text-jade-600" />
            {info.reminders.length > 0 ? (info.trainer ? "New joiners need a training schedule" : "Training schedule reminders") : "Your training schedule"}
          </p>
          <button type="button" aria-label="Close" onClick={() => setOpen(false)} className="text-ink/60 hover:text-ink"><X size={16} /></button>
        </div>
        {info.reminders.length > 0 && (
          <ul className="text-sm text-ink space-y-1 mb-4">
            {info.reminders.slice(0, 8).map((r) => (
              <li key={r.employee_id}>{r.name} <span className="font-nums text-ink/60">({r.employee_code})</span> · joined {formatDate(r.date_of_joining)}</li>
            ))}
            {info.reminders.length > 8 && <li className="text-ink/60">and {info.reminders.length - 8} more</li>}
          </ul>
        )}
        {info.reminders.length === 0 && info.mine.map((s) => (
          <p key={s.id} className="text-sm text-ink mb-2"><strong>{s.topic}</strong> · <span className="font-nums">{formatDate(s.start_date)}{s.end_date && s.end_date !== s.start_date ? ` to ${formatDate(s.end_date)}` : ""}{s.start_time ? ` · ${s.start_time}${s.end_time ? ` to ${s.end_time}` : ""}` : ""}</span>{s.venue ? ` · ${s.venue}` : ""}</p>
        ))}
        <div className="flex items-center gap-3">
          {info.reminders.length > 0 && <Link to={info.link} onClick={() => setOpen(false)} className="bg-jade-600 text-white px-4 py-2 rounded-sm text-xs font-semibold hover:bg-jade-700">{info.trainer ? "Set schedules" : "View schedules"}</Link>}
          <button type="button" onClick={() => setOpen(false)} className="text-xs text-ink/70 hover:text-ink">Close</button>
        </div>
      </div>
    </div>
  );
}
