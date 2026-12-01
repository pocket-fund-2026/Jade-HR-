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

export function readStoredPayMonth() {
  const today = new Date();
  const fallback = { year: today.getFullYear(), month: today.getMonth() + 1 };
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

export default function MonthPicker({ year, month, onChange }) {
  const shift = (delta) => {
    let m = month + delta;
    let y = year;
    if (m < 1) { m = 12; y -= 1; }
    if (m > 12) { m = 1; y += 1; }
    onChange(y, m);
  };
  const today = new Date();
  const isCurrent = year === today.getFullYear() && month === today.getMonth() + 1;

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
          {payPeriodLabel(year, month)}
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
          onClick={() => onChange(today.getFullYear(), today.getMonth() + 1)}
          className="h-8 px-2 flex-shrink-0 rounded-sm text-[11px] font-semibold text-jade-600 hover:bg-ink/5 hover:text-jade-700 transition-colors"
          title={`Jump back to ${MONTHS[today.getMonth()]} ${today.getFullYear()}`}
        >
          This month
        </button>
      )}
    </div>
  );
}
