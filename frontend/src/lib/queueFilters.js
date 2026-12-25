// Filters shared by the request queues (no JSX here, so `node --test` can import it).
import { useEffect, useRef, useState } from "react";

import { nextDayIso } from "./format.js";

const STORE = "jadehr.queue.";

/** State that survives leaving the page and coming back (per tab session). `override` wins on this visit
 *  (a ?q= deep link) and is not written back, so the remembered choice is still there next time. */
export function useStickyState(key, initial, override) {
  const [value, setValue] = useState(() => {
    if (override !== undefined) return override;
    try {
      const saved = sessionStorage.getItem(STORE + key);
      return saved === null ? initial : JSON.parse(saved);
    } catch { return initial; }
  });
  const unsaved = useRef(override);
  useEffect(() => {
    if (unsaved.current !== undefined && value === unsaved.current) return;
    unsaved.current = undefined;
    try { sessionStorage.setItem(STORE + key, JSON.stringify(value)); } catch { /* private mode */ }
  }, [key, value]);
  return [value, setValue];
}

export function todayIst(now = new Date()) {
  return now.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
}

export const CYCLE_OPTIONS = [["all", "All pay cycles"], ["closed", "Latest closed cycle (23rd–22nd)"], ["open", "Running cycle"]];

// A pay cycle runs from the 23rd of the previous month to the 22nd of its label month.
const isoDay = (year, monthIndex, day) => new Date(Date.UTC(year, monthIndex, day)).toISOString().slice(0, 10);

/** {start, end} of the running ("open") or latest closed ("closed") cycle; null for "all". */
export function cycleBounds(which, now = new Date()) {
  if (which !== "open" && which !== "closed") return null;
  const [year, month, day] = todayIst(now).split("-").map(Number);
  // Zero-based month in which the running cycle started.
  const started = month - 1 - (day >= 23 ? 0 : 1) - (which === "closed" ? 1 : 0);
  return { start: isoDay(year, started, 23), end: isoDay(year, started + 1, 22) };
}

/** True when the dates overlap the chosen cycle. */
export function inCycle(startIso, endIso, which, now = new Date()) {
  const bounds = cycleBounds(which, now);
  if (!bounds) return true;
  const start = String(startIso || "").slice(0, 10);
  const end = String(endIso || startIso || "").slice(0, 10);
  return !!start && start <= bounds.end && end >= bounds.start;
}

/** A chosen value that the current rows do not contain stays listed, so the select never shows "All" while filtering. */
export function withSelected(options, value) {
  if (!value || value === "all" || options.includes(value)) return options;
  return [...options, value].sort();
}

/** Tells the layout to refresh its queue counts after a decision. */
export function notifyQueueChanged() {
  window.dispatchEvent(new Event("jadehr:queue-changed"));
}

/** Pending disputes that may be approved in bulk: the records back the claim and nothing about it needs a second look. */
export function canBulkApproveDispute(d, userId) {
  if (d.status !== "pending" || d.hint?.verdict !== "supports") return false;
  if (!["missed_clock_in", "missed_clock_out", "both"].includes(d.issue_type)) return false;
  if (d.issue_type !== "missed_clock_out" && !d.claimed_in) return false;
  if (d.issue_type !== "missed_clock_in" && !d.claimed_out) return false;
  if (d.appeal_of || (d.rule_flags || []).length > 0) return false;
  if (d.employee_id === userId) return false;
  if (d.claims_store_visit && !d.store_visit_verified) return false;
  return true;
}

export const isNextDayClaim = (d) => !!d.claimed_out_date && String(d.claimed_out_date).slice(0, 10) > String(d.date).slice(0, 10);

/** The body a single dispute row sends when nothing on it has been edited. */
export function disputeApproveBody(d, note) {
  const firstIn = d.claimed_in?.slice(0, 5) || "";
  const lastOut = d.claimed_out?.slice(0, 5) || "";
  return {
    action: "approve",
    admin_note: note,
    first_in: firstIn ? `${firstIn}:00` : null,
    last_out: lastOut ? `${lastOut}:00` : null,
    last_out_date: lastOut ? nextDayIso(d.date, isNextDayClaim(d)) : null,
    status_override: "present",
  };
}

/** For a tabbed list: call at the start of each fetch; `accept()` is false when the answer belongs to another tab
 *  or is older than one already shown. */
export function useTabGuard(tab) {
  const current = useRef(tab);
  current.current = tab;
  const sent = useRef(0);
  const shown = useRef(0);
  return () => {
    const seq = ++sent.current;
    return {
      sameTab: () => current.current === tab,
      accept: () => {
        if (current.current !== tab || seq < shown.current) return false;
        shown.current = seq;
        return true;
      },
    };
  };
}
