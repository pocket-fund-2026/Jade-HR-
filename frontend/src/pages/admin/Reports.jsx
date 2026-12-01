import { Search } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { REPORT_CATEGORIES } from "../../lib/reportsCatalog.js";
import { useAuth } from "../../lib/auth.jsx";

// The reports Accounts and HR open every month, in the order of the monthly
// close: register -> payment file -> paid checklist -> challans. Shown first
// so the everyday 20% isn't buried among the yearly/occasional reports.
const MONTHLY_CLOSE = [
  "/admin/reports/salary-sheet",
  "/admin/reports/bank-transfer",
  "/admin/reports/salary-paid",
  "/admin/reports/pf",
  "/admin/reports/esic",
  "/admin/reports/pt",
];

// Last few reports this browser opened, so a report used last month is one
// click away instead of something to hunt for. Per-viewer convenience only.
const RECENT_KEY = "jadehr.reports.recent";
const RECENT_MAX = 4;
function readRecent() {
  try {
    const v = JSON.parse(window.localStorage.getItem(RECENT_KEY) || "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string") : [];
  } catch { return []; }
}
function rememberRecent(to) {
  try {
    const next = [to, ...readRecent().filter((x) => x !== to)].slice(0, RECENT_MAX);
    window.localStorage.setItem(RECENT_KEY, JSON.stringify(next));
  } catch { /* storage unavailable */ }
}

function ReportCard({ item, compact = false }) {
  const { to, label, desc, icon: Icon } = item;
  if (compact) {
    return (
      <Link
        to={to}
        onClick={() => rememberRecent(to)}
        title={desc}
        className="flex items-center gap-2.5 bg-paper rounded-sm shadow-card px-4 py-3 border-l-2 border-ink/10 hover:border-jade-500 transition-colors"
      >
        <Icon size={16} className="text-jade-600 flex-shrink-0" />
        <span className="text-sm text-ink font-medium leading-tight">{label}</span>
      </Link>
    );
  }
  return (
    <Link
      to={to}
      onClick={() => rememberRecent(to)}
      className="bg-paper rounded-sm shadow-card p-5 border-t-2 border-ink/10 hover:border-jade-500 transition-colors"
    >
      <Icon size={20} className="text-jade-600 mb-3" />
      <p className="font-display text-ink text-base">{label}</p>
      <p className="text-xs text-ink/70 mt-1.5 leading-snug">{desc}</p>
    </Link>
  );
}

export default function Reports() {
  const { can } = useAuth();
  const [query, setQuery] = useState("");
  const [recent] = useState(readRecent);

  const visibleCategories = REPORT_CATEGORIES
    .map((cat) => ({ ...cat, items: cat.items.filter(({ permission }) => !permission || can(...[].concat(permission))) }))
    .filter((cat) => cat.items.length > 0);

  const byPath = new Map();
  visibleCategories.forEach((cat) => cat.items.forEach((it) => byPath.set(it.to, it)));

  const monthly = MONTHLY_CLOSE.map((to) => byPath.get(to)).filter(Boolean);
  const recentItems = recent.map((to) => byPath.get(to)).filter(Boolean);

  const q = query.trim().toLowerCase();
  const shownCategories = q
    ? visibleCategories
      .map((cat) => ({
        ...cat,
        items: cat.items.filter((it) => `${it.label} ${it.desc} ${cat.title}`.toLowerCase().includes(q)),
      }))
      .filter((cat) => cat.items.length > 0)
    : visibleCategories;

  return (
    <div>
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 mb-6">
        <div>
          <h2 className="font-display text-2xl text-ink mb-1">Reports</h2>
          <p className="text-sm text-ink/70">Statutory and salary reports, computed from the same figures as the payslip.</p>
        </div>
        <div className="relative">
          <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink/65" />
          <input
            aria-label="Find a report"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Find a report (e.g. PF, gratuity)"
            className="w-full sm:w-72 rounded-sm border border-ink/15 bg-paper pl-9 pr-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 focus:border-jade-500"
          />
        </div>
      </div>

      {!q && (monthly.length > 0 || recentItems.length > 0) && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-8">
          {monthly.length > 0 && (
            <section className={recentItems.length ? "lg:col-span-2" : "lg:col-span-3"}>
              <p className="text-xs font-semibold text-ink/70 mb-1">Monthly close</p>
              <p className="text-[11px] text-ink/70 mb-3">The reports most pay months need, in the order they’re usually run.</p>
              <ol className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
                {monthly.map((item, i) => (
                  <li key={item.to} className="flex items-center gap-2">
                    <span className="w-5 h-5 flex-shrink-0 rounded-full bg-ink/10 text-ink/70 text-[10px] font-semibold flex items-center justify-center">{i + 1}</span>
                    <div className="flex-1 min-w-0"><ReportCard item={item} compact /></div>
                  </li>
                ))}
              </ol>
            </section>
          )}
          {recentItems.length > 0 && (
            <section>
              <p className="text-xs font-semibold text-ink/70 mb-1">Recently opened</p>
              <p className="text-[11px] text-ink/70 mb-3">On this device.</p>
              <div className="grid grid-cols-1 gap-3">
                {recentItems.map((item) => <ReportCard key={item.to} item={item} compact />)}
              </div>
            </section>
          )}
        </div>
      )}

      {!q && <p className="text-xs font-semibold text-ink/70 mb-4 pt-2 border-t border-ink/10">All reports</p>}

      {shownCategories.length === 0 ? (
        <p className="text-sm text-ink/70">
          No report matches “{query.trim()}”.{" "}
          <button type="button" onClick={() => setQuery("")} className="text-jade-600 hover:text-jade-700 hover:underline font-medium">Show all reports</button>
        </p>
      ) : (
        <div className="space-y-8">
          {shownCategories.map((cat) => (
            <div key={cat.title}>
              <p className="text-xs font-semibold text-ink/70 mb-3">{cat.title}</p>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                {cat.items.map((item) => <ReportCard key={item.to} item={item} />)}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
