import { Search } from "lucide-react";
import { useMemo, useState } from "react";

// Name/code search + location for the payroll and statutory reports. These screens produce money and challan
// files, so the filter is deliberately never remembered: every visit starts with everyone.
export function useReportFilter(rows) {
  const [query, setQuery] = useState("");
  const [location, setLocation] = useState("all");

  const locations = useMemo(() => [...new Set(rows.map((r) => r.location).filter(Boolean))].sort(), [rows]);
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return rows.filter((r) =>
      (location === "all" || r.location === location)
      && (!q || `${r.name} ${r.employee_code}`.toLowerCase().includes(q)));
  }, [rows, query, location]);
  const active = query.trim() !== "" || location !== "all";

  return {
    query, setQuery, location, setLocation, locations, filtered, active,
    total: rows.length,
    clear: () => { setQuery(""); setLocation("all"); },
    fileSuffix: active ? "-filtered" : "",
    exportLabel: (shown = filtered.length, total = rows.length) => (active ? `Export filtered (${shown} of ${total})` : "Export Excel"),
  };
}

const field = "rounded-sm border border-ink/15 bg-paper py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

export default function ReportFilter({ filter }) {
  const { query, setQuery, location, setLocation, locations, filtered, total, active, clear } = filter;
  // A location picked in one month stays visible in the select even if nobody is there in the next.
  const options = location !== "all" && !locations.includes(location) ? [...locations, location] : locations;
  return (
    <div className="flex flex-wrap items-center gap-4 mb-4">
      <div className="relative">
        <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink/65" />
        <input
          aria-label="Search employees by name or code"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search name or code"
          className={`${field} pl-9 pr-3`}
        />
      </div>
      <select aria-label="Filter by location" value={location} onChange={(e) => setLocation(e.target.value)} className={`${field} px-4`}>
        <option value="all">All locations</option>
        {options.map((loc) => <option key={loc} value={loc}>{loc}</option>)}
      </select>
      <span className="text-xs text-ink/70 font-nums">Showing {filtered.length} of {total}</span>
      {active && (
        <button type="button" onClick={clear} className="text-xs font-semibold text-jade-600 hover:text-jade-700 hover:underline">
          Clear
        </button>
      )}
    </div>
  );
}
