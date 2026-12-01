import { Home } from "lucide-react";
import { useState } from "react";

import api from "../lib/api.js";
import { formatDate } from "../lib/format.js";
import RequestSheet, {
  ErrorNote, QuickPick, SectionLabel, SubmitRow, dayCount, inputCls, isoDate, shiftDays,
} from "./RequestSheet.jsx";

// Same bottom-sheet shell as the leave / absence / attendance forms so every
// request looks and behaves the same (sticky submit, confirmation screen).
export default function WFHRequestModal({ onClose, onSubmitted }) {
  const today = isoDate(new Date());
  const tomorrow = shiftDays(today, 1);
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  const days = dayCount(startDate, endDate || startDate);

  // Picking the first day fills the last day too, so a one-day request is one tap.
  const pickStart = (v) => {
    setStartDate(v);
    if (!endDate || endDate < v) setEndDate(v);
  };

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (!startDate || !endDate) {
      setError("Start and end date are required.");
      return;
    }
    if (endDate < startDate) {
      setError("End date must be on/after the start date.");
      return;
    }
    setBusy(true);
    try {
      await api.post("/api/wfh-requests", { start_date: startDate, end_date: endDate, reason });
      setDone(true);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not submit — try again");
    } finally {
      setBusy(false);
    }
  };

  return (
    <RequestSheet
      icon={Home}
      eyebrow="Request work from home"
      title="Not an entitlement — approved only in exceptional circumstances"
      onClose={onClose}
      progress={{ done: (startDate && endDate ? 1 : 0) + (reason.trim() ? 1 : 0), total: 2 }}
      done={done && {
        title: "Your WFH request is in",
        text: `${days} day${days === 1 ? "" : "s"} from ${formatDate(startDate)}.`,
        next: [
          "Senior Management / HR Head reviews it.",
          "If approved, your Reporting Manager confirms the assigned work was completed.",
          "You'll see each step under My requests.",
        ],
        onDone: onSubmitted,
      }}
      footer={<SubmitRow form="wfh-form" onCancel={onClose} busy={busy} label="Submit WFH request" />}
    >
      <form id="wfh-form" onSubmit={submit}>
        <p className="text-xs text-ink/65 bg-manila/60 rounded-sm px-3 py-2 mb-5">
          Needs Senior Management / HR Head approval, and your Reporting Manager confirming the assigned work was
          completed. Only then does the day pay at 50%; otherwise it falls back to normal attendance/leave rules.
        </p>

        <SectionLabel>Which day(s)?</SectionLabel>
        <div className="mb-2">
          <QuickPick
            value={startDate === endDate ? startDate : ""}
            onPick={(v) => { setStartDate(v); setEndDate(v); }}
            options={[{ value: today, label: "Today" }, { value: tomorrow, label: "Tomorrow" }]}
          />
        </div>
        <div className="grid grid-cols-2 gap-3 mb-2">
          <div>
            <label htmlFor="wfh_from" className="block text-[11px] text-ink/60 mb-1">From</label>
            <input id="wfh_from" type="date" required className={`${inputCls} font-nums`}
              value={startDate} onChange={(e) => pickStart(e.target.value)} />
          </div>
          <div>
            <label htmlFor="wfh_to" className="block text-[11px] text-ink/60 mb-1">To</label>
            <input id="wfh_to" type="date" required min={startDate || undefined} className={`${inputCls} font-nums`}
              value={endDate} onChange={(e) => setEndDate(e.target.value)} />
          </div>
        </div>
        {days > 0 && (
          <p className="text-sm text-ink mb-4"><span className="font-nums font-semibold">{days}</span> day{days === 1 ? "" : "s"}</p>
        )}

        <SectionLabel htmlFor="wfh_reason" required>Reason</SectionLabel>
        <textarea id="wfh_reason" required rows={2} className={inputCls}
          placeholder="What makes this exceptional, and what work you'll complete"
          value={reason} onChange={(e) => setReason(e.target.value)} />

        <ErrorNote>{error}</ErrorNote>
      </form>
    </RequestSheet>
  );
}
