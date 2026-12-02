import { Check, CheckCheck, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation, useOutletContext } from "react-router-dom";

import PersonAvatar from "./PersonAvatar.jsx";

// Sub-menu shared by every team page. The same pages are mounted under both
// /employee and /admin, so links keep whichever prefix we're under.
export function TeamTabs() {
  const { pathname } = useLocation();
  const base = pathname.startsWith("/admin") ? "/admin" : "/employee";
  const ctx = useOutletContext() || {};
  const p = ctx.pendingTeam || {};
  const tabs = [
    { to: `${base}/my-team`, label: "Team" },
    { to: `${base}/team-leave`, label: "Leave", badge: p.leave },
    { to: `${base}/team-disputes`, label: "Disputes", badge: p.disputes },
    { to: `${base}/team-wfh`, label: "WFH" },
    { to: `${base}/team-absence`, label: "Absence", badge: p.absence },
    { to: `${base}/team-exits`, label: "Exits", badge: p.exits },
    { to: `${base}/team-market-visits`, label: "Market visits", badge: p.visits },
  ];
  return (
    <nav aria-label="Team" className="flex gap-1.5 overflow-x-auto nav-scroll -mx-4 px-4 sm:mx-0 sm:px-0 mb-5">
      {tabs.map((t) => (
        <NavLink
          key={t.to} to={t.to}
          className={({ isActive }) => `flex flex-shrink-0 items-center gap-1.5 whitespace-nowrap rounded-sm px-[1.25em] py-[0.5em] leading-tight text-sm font-semibold border transition-colors ${
            isActive ? "bg-ledger-800 text-manila border-ledger-800" : "bg-paper text-ink/70 border-ink/15 hover:border-jade-500 hover:text-ink"
          }`}
        >
          {t.label}
          {t.badge > 0 && <span className="bg-ochre-500 text-ledger-900 text-[10px] font-bold rounded-full min-w-[18px] h-[18px] px-1 flex items-center justify-center font-nums">{t.badge}</span>}
        </NavLink>
      ))}
    </nav>
  );
}

export function PageHeader({ title, subtitle, children }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3 mb-4">
      <div className="min-w-0">
        <h2 className="font-display text-2xl text-ink">{title}</h2>
        {subtitle && <p className="text-sm text-ink/65 mt-0.5 max-w-2xl">{subtitle}</p>}
      </div>
      {children}
    </div>
  );
}

// One request = one card. Wraps on any width; nothing scrolls sideways.
export function ApprovalCard({ person, meta, title, children, aside, footer }) {
  const name = `${person?.first_name || ""} ${person?.last_name || ""}`.trim();
  return (
    <li className="bg-paper rounded-sm shadow-card p-4 sm:p-5">
      <div className="flex items-start gap-3">
        {person && <PersonAvatar person={person} />}
        <div className="flex-1 min-w-0">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <p className="text-sm font-semibold text-ink">
              {name || "—"}
              {person?.employee_code && <span className="ml-1.5 text-xs font-normal text-ink/55 font-nums">{person.employee_code}</span>}
            </p>
            {title && <p className="text-sm font-semibold text-ink font-nums">{title}</p>}
          </div>
          {meta && <p className="text-xs text-ink/60 mt-0.5 break-words">{meta}</p>}
          {children && <div className="mt-2.5 text-sm text-ink/80 break-words space-y-1.5">{children}</div>}
        </div>
        {aside}
      </div>
      {footer && <div className="mt-4 pt-3 border-t border-ink/[0.07]">{footer}</div>}
    </li>
  );
}

// Approve is the one filled button (the common, expected answer). A typed remark
// is still required to approve (noteRequired). Reject is a quieter outline and
// takes two taps: the first opens a short list of usual reasons so a manager on
// a phone picks one instead of composing a sentence; the second confirms.
// With noteRequired={false} both act on the first tap (WFH / market visits).
export const DEFAULT_REJECT_REASONS = ["Not enough detail. Please add more and resend", "Does not match our records", "Please speak to me first"];

export function DecisionBar({
  note, onNote, onReject, onApprove, busy, rejectLabel = "Reject", approveLabel = "Approve", noteRequired = true,
  notePlaceholder, extra, rejectReasons = DEFAULT_REJECT_REASONS,
}) {
  const [rejecting, setRejecting] = useState(false);
  const inputRef = useRef(null);
  const rejectBlocked = noteRequired && note.trim().length < 5;
  const approveBlocked = noteRequired && note.trim().length < 5;
  const approve = () => {
    if (approveBlocked) { inputRef.current?.focus(); return; }
    onApprove(note);
  };
  const reject = () => {
    if (noteRequired && !rejecting) { setRejecting(true); setTimeout(() => inputRef.current?.focus(), 0); return; }
    if (rejectBlocked) { inputRef.current?.focus(); return; }
    onReject(note);
  };
  return (
    <div className="space-y-2.5">
      {rejecting && (
        <div>
          <p className="text-xs font-semibold text-ink/70 mb-1.5">Why reject? Pick a reason or write your own. They will see it.</p>
          <div className="flex flex-wrap gap-1.5">
            {rejectReasons.map((r) => (
              <button
                key={r} type="button" onClick={() => onNote(r)} aria-pressed={note === r}
                className={`rounded-sm border px-2.5 py-1.5 text-xs text-left transition-colors ${note === r ? "bg-ledger-800 text-manila border-ledger-800" : "bg-paper text-ink/75 border-ink/15 hover:border-jade-500"}`}
              >
                {r}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="flex flex-col md:flex-row md:items-center gap-2.5">
        {extra}
        <input
          ref={inputRef} value={note} onChange={(e) => onNote(e.target.value)}
          aria-label={rejecting ? "Reason for rejecting (required)" : noteRequired ? "Remark (required)" : "Note (optional)"}
          placeholder={notePlaceholder || (rejecting ? "Reason for rejecting (required)" : noteRequired ? "Remark, say why (required)" : "Note (optional)")}
          className="flex-1 min-w-0 rounded-sm border border-ink/15 bg-manila/40 px-3.5 py-2 min-h-[44px] text-sm focus:outline-none focus:ring-2 focus:ring-jade-500"
        />
        <div className="grid grid-cols-2 gap-2 md:flex md:flex-shrink-0">
          {rejecting ? (
            <button
              type="button" disabled={busy}
              onClick={() => { setRejecting(false); onNote(""); }}
              className="flex items-center justify-center min-h-[44px] bg-paper border border-ink/15 text-ink/70 px-4 rounded-sm text-sm font-semibold hover:text-ink disabled:opacity-50 transition-colors whitespace-nowrap"
            >
              Cancel
            </button>
          ) : (
            <button
              type="button" disabled={busy} onClick={reject}
              className="flex items-center justify-center gap-1.5 min-h-[44px] bg-paper border border-ink/15 text-rust-600 px-4 rounded-sm text-sm font-semibold hover:border-rust-500 hover:bg-rust-50 disabled:opacity-50 transition-colors whitespace-nowrap"
            >
              <X size={14} /> {rejectLabel}
            </button>
          )}
          {rejecting ? (
            <button
              type="button" disabled={busy || rejectBlocked} onClick={reject} title={rejectBlocked ? "Pick or write a reason first" : undefined}
              className="flex items-center justify-center gap-1.5 min-h-[44px] bg-rust-500 text-white px-4 rounded-sm text-sm font-semibold hover:opacity-90 disabled:opacity-50 transition-colors whitespace-nowrap"
            >
              <X size={14} /> {busy ? "Saving…" : `Confirm ${rejectLabel.toLowerCase()}`}
            </button>
          ) : (
            <button
              type="button" disabled={busy || approveBlocked} onClick={approve} title={approveBlocked ? "Write a remark first" : undefined}
              className="flex items-center justify-center gap-1.5 min-h-[44px] bg-jade-600 text-white px-4 rounded-sm text-sm font-semibold hover:bg-jade-700 disabled:opacity-50 transition-colors whitespace-nowrap"
            >
              <Check size={14} /> {busy ? "Saving…" : approveLabel}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

// Long free text (a reason, an explanation) shows three lines; tap for the rest.
export function MoreText({ text, className = "" }) {
  const [open, setOpen] = useState(false);
  if (!text) return null;
  const long = text.length > 160;
  return (
    <div className={className}>
      <p className={long && !open ? "clamp-3" : "whitespace-pre-line"}>{text}</p>
      {long && (
        <button type="button" onClick={() => setOpen((o) => !o)} className="text-xs font-semibold text-jade-700 hover:underline mt-0.5">
          {open ? "Show less" : "Show more"}
        </button>
      )}
    </div>
  );
}

// "3 of 7 reviewed" for this visit to the page. `reviewed` counts decisions made
// here; `remaining` is what is still in the list. Hidden until there is
// something to measure, so a single request does not get a progress bar.
export function ReviewProgress({ reviewed, remaining, noun = "request" }) {
  const total = reviewed + remaining;
  if (total < 2 || remaining === 0) {
    if (remaining > 0) return <p className="text-xs text-ink/65 mb-3 font-nums">{remaining} {noun} waiting for you</p>;
    return null;
  }
  const pct = Math.round((reviewed / total) * 100);
  return (
    <div className="mb-3" role="status" aria-live="polite">
      <div className="flex items-baseline justify-between gap-3 text-xs mb-1">
        <span className="text-ink/75 font-nums">
          {reviewed > 0 ? <><strong className="text-ink">{reviewed} of {total}</strong> reviewed</> : <><strong className="text-ink">{remaining}</strong> {noun}s waiting for you</>}
        </span>
        {reviewed > 0 && <span className="text-ink/55 font-nums">{remaining} left</span>}
      </div>
      <div className="h-1.5 bg-ink/[0.08] rounded-sm overflow-hidden">
        <div className="h-full bg-jade-600 transition-[width] duration-300" style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

// End state after the last decision in a sitting: a clear finish, not a blank list.
export function AllCaughtUp({ reviewed, noun = "request", next }) {
  const { pathname } = useLocation();
  const base = pathname.startsWith("/admin") ? "/admin" : "/employee";
  next = next || { label: "Back to my dashboard", to: base };
  return (
    <div className="bg-paper rounded-sm shadow-card px-6 py-10 flex flex-col items-center text-center gap-2" role="status">
      <CheckCheck size={30} className="text-jade-600" aria-hidden="true" />
      <p className="font-display text-xl text-ink">All caught up</p>
      <p className="text-sm text-ink/70 font-nums">You reviewed {reviewed} {noun}{reviewed === 1 ? "" : "s"}. Nothing else is waiting.</p>
      {next.to && (
        <Link to={next.to} className="mt-2 bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 transition-colors">
          {next.label}
        </Link>
      )}
    </div>
  );
}

// Counts decisions made while the page is open, for ReviewProgress / AllCaughtUp.
// Resets when the tab changes.
export function useReviewSession(resetKey) {
  const [reviewed, setReviewed] = useState(0);
  useEffect(() => { setReviewed(0); }, [resetKey]);
  return [reviewed, () => setReviewed((n) => n + 1)];
}

// Oldest first, so whoever has waited longest is decided first.
export const oldestFirst = (key) => (a, b) => String(a[key] || "").localeCompare(String(b[key] || ""));

// "Asked 3 days ago": how long the person has been waiting. Ochre after two days.
export function Waiting({ since }) {
  if (!since) return null;
  const days = Math.floor((Date.now() - new Date(since).getTime()) / 86400000);
  const label = days <= 0 ? "Asked today" : days === 1 ? "Asked yesterday" : `Asked ${days} days ago`;
  return <span className={days >= 2 ? "text-ochre-700 font-semibold" : undefined}>{label}</span>;
}

export function CardList({ loading, empty, children }) {
  if (loading) return <p className="text-sm text-ink/60 py-8 text-center">Loading…</p>;
  const arr = Array.isArray(children) ? children.filter(Boolean) : children ? [children] : [];
  if (!arr.length) return <div className="bg-paper rounded-sm shadow-card">{empty}</div>;
  return <ul className="space-y-3">{children}</ul>;
}
