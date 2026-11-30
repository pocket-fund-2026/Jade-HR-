import { useState } from "react";

import api from "../lib/api.js";
import { whatsappLink } from "../lib/careers.js";

// "Didn't show up" actions for an interview that is past its time: marks it No-show and emails the candidate
// a reschedule reminder (one click, asks first), plus a WhatsApp nudge link built from the mandatory phone number.
export default function CareersNoShow({ interview, name, phone, onDone, noShow = false }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const first = (name || "").split(" ")[0] || "there";
  const wa = whatsappLink(phone, `Hi ${first}, this is JADE Careers. We missed you at your ${interview.round || "interview"} today. Could you let us know a time that works to reschedule? Thank you.`);

  const run = async () => {
    const ask = noShow ? `Send ${name} another reminder email?` : `Mark ${name} as a no-show and email them a reminder to reschedule?`;
    if (!confirm(ask)) return;
    setBusy(true); setMsg("");
    try {
      const { data } = await api.post(`/api/careers/interviews/${interview.id}/no-show`, {});
      setMsg(data.recent ? "A reminder was just sent." : data.queued ? `Reminder emailed to ${data.to}.` : "Marked as no-show (no email sent).");
      await onDone?.();
    } catch (e) { setMsg(e?.response?.data?.detail || "Could not send the reminder"); }
    finally { setBusy(false); }
  };

  return (
    <div className="mt-1.5">
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <button type="button" disabled={busy} onClick={run} className="px-2.5 py-1 rounded-sm font-semibold border border-rust-500/40 text-rust-500 hover:bg-rust-50 disabled:opacity-50">
          {noShow ? "Send reminder again" : "No-show, send reminder"}
        </button>
        {phone && <a href={wa} target="_blank" rel="noreferrer" className="text-jade-700 font-semibold hover:underline">WhatsApp {phone}</a>}
      </div>
      {msg && <p className="text-[11px] text-ink/60 mt-1">{msg}</p>}
    </div>
  );
}
