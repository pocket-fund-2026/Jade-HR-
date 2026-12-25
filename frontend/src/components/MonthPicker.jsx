import { useState } from "react";

import { payPeriodLabel } from "../lib/format.js";

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

// The pay month HR last picked on any payroll/report screen, kept for this
// browser tab so moving Salary Sheet -> Bank Transfer -> PF -> ESIC keeps the
// same cycle instead of snapping back to today's month on every page.
// sessionStorage only: a fresh tab starts from today's month again, and any
// storage failure (private mode, blocked site data) just falls back to it.
const STORAGE_KEY = "jadehr.payMonth";

// Pay cycles run 23rd-22nd and are labelled by the month they end in. From the
// 23rd the cycle labelled with this month has just closed; before that, the
// latest closed cycle is last month's. That is the one HR is working on.
export function latestClosedPayMonth() {
  const today = new Date();
  let year = today.getFullYear();
  let month = today.getMonth() + 1;
  if (today.getDate() < 23) {
    month -= 1;
    if (month < 1) { month = 12; year -= 1; }
  }
  return { year, month };
}

export function readStoredPayMonth() {
  const fallback = latestClosedPayMonth();
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return fallback;
    const { year, month } = JSON.parse(raw);
    if (Number.isInteger(year) && Number.isInteger(month) && month >= 1 && month <= 12) return { year, month };
  } catch { /* storage unavailable: use today's month */ }
  return fallback;
}

export function rememberPayMonth(year, month) {
  try {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ year: Number(year), month: Number(month) }));
  } catch { /* storage unavailable: nothing to remember */ }
}

// Drop-in replacement for the `useState(today.getFullYear())` /
// `useState(today.getMonth() + 1)` pair every month-based screen used.
export function usePayMonth() {
  const [period, setPeriodState] = useState(readStoredPayMonth);
  const setPeriod = (year, month) => {
    rememberPayMonth(year, month);
    setPeriodState({ year, month });
  };
  return [period.year, period.month, setPeriod];
}

// "Dec 1 – Dec 31, 2026": for the returns that run on the calendar month rather than the 23rd-22nd cycle.
function calendarMonthLabel(year, month) {
  const short = MONTHS[month - 1].slice(0, 3);
  return `${short} 1 – ${short} ${new Date(year, month, 0).getDate()}, ${year}`;
}

export default function MonthPicker({ year, month, onChange, calendar = false }) {
  const shift = (delta) => {
    let m = month + delta;
    let y = year;
    if (m < 1) { m = 12; y -= 1; }
    if (m > 12) { m = 1; y += 1; }
    onChange(y, m);
  };
  const latest = latestClosedPayMonth();
  const isCurrent = year === latest.year && month === latest.month;

  return (
    <div className="flex items-center gap-1 bg-paper rounded-sm shadow-card px-1 py-1" role="group" aria-label="Pay month">
      <button
        type="button"
        onClick={() => shift(-1)}
        className="w-8 h-8 flex-shrink-0 flex items-center justify-center rounded-sm text-ink/70 hover:bg-ink/5 hover:text-ink transition-colors"
        aria-label="Previous month"
      >
        ‹
      </button>
      <span className="w-40 text-center leading-tight" aria-live="polite">
        <span className="block font-nums text-sm font-medium text-ink">
          {MONTHS[month - 1]} {year}
        </span>
        <span className="block font-nums text-[10px] text-ink/70">
          {calendar ? calendarMonthLabel(year, month) : payPeriodLabel(year, month)}
        </span>
      </span>
      <button
        type="button"
        onClick={() => shift(1)}
        className="w-8 h-8 flex-shrink-0 flex items-center justify-center rounded-sm text-ink/70 hover:bg-ink/5 hover:text-ink transition-colors"
        aria-label="Next month"
      >
        ›
      </button>
      {!isCurrent && (
        <button
          type="button"
          onClick={() => onChange(latest.year, latest.month)}
          className="h-8 px-2 flex-shrink-0 rounded-sm text-[11px] font-semibold text-jade-600 hover:bg-ink/5 hover:text-jade-700 transition-colors"
          title={`Jump back to ${MONTHS[latest.month - 1]} ${latest.year}`}
        >
          Latest cycle
        </button>
      )}
    </div>
  );
}
