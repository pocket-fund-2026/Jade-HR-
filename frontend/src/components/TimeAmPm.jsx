// Explicit hour / minute / AM-PM selects. A native <input type="time"> only shows
// AM/PM when the device locale is 12-hour, so many people could not pick AM/PM.
// Value in/out is "HH:MM" in 24-hour form (what the API expects), "" when unset.
const selectCls = "rounded-sm border border-ink/15 bg-manila/40 px-2 text-sm font-nums text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

export default function TimeAmPm({ id, value, onChange, label = "", compact = false }) {
  const [h24, m] = value ? value.split(":").map(Number) : [null, null];
  const hour12 = h24 == null ? "" : h24 % 12 === 0 ? 12 : h24 % 12;
  const minute = m == null ? "" : m;
  const ampm = h24 == null ? "" : h24 >= 12 ? "PM" : "AM";
  const size = compact ? "min-h-[36px] py-1.5" : "min-h-[44px] py-2.5";
  const emit = (hh, mm, ap) => {
    if (hh === "" || ap === "") { onChange(""); return; }
    const base = Number(hh) % 12;
    const h = ap === "PM" ? base + 12 : base;
    onChange(`${String(h).padStart(2, "0")}:${String(mm === "" ? 0 : Number(mm)).padStart(2, "0")}`);
  };
  return (
    <div className="flex gap-1.5" id={id}>
      <select aria-label={`${label} hour`.trim()} className={`${selectCls} ${size}`} value={hour12} onChange={(e) => emit(e.target.value, minute, ampm || "AM")}>
        <option value="">Hr</option>
        {Array.from({ length: 12 }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
      </select>
      <select aria-label={`${label} minute`.trim()} className={`${selectCls} ${size}`} value={minute} onChange={(e) => emit(hour12, e.target.value, ampm)}>
        <option value="">Min</option>
        {Array.from({ length: 60 }, (_, i) => i).map((n) => <option key={n} value={n}>{String(n).padStart(2, "0")}</option>)}
      </select>
      <div className="flex rounded-sm border border-ink/15 overflow-hidden" role="group" aria-label={`${label} AM or PM`.trim()}>
        {["AM", "PM"].map((p) => (
          <button key={p} type="button" onClick={() => emit(hour12 || 12, minute, p)}
            aria-pressed={ampm === p}
            className={`px-2.5 min-w-[40px] text-xs font-semibold transition-colors ${ampm === p ? "bg-ledger-800 text-manila" : "bg-manila/40 text-ink/70 hover:text-ink"}`}>
            {p}
          </button>
        ))}
      </div>
    </div>
  );
}
