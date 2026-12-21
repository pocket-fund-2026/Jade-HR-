// One-click ways to fill the weekly pattern, so nobody types seven rows of times by hand.
// days state shape: { 1: { on: true, w: [["10:00","13:00"],["14:00","18:00"]] }, ... } (0 = Sunday)
const mk = (dows, w) => Object.fromEntries(dows.map((d) => [d, { on: true, w: w.map((x) => [...x]) }]));
const SPLIT = [["10:00", "13:00"], ["14:00", "18:00"]];

export default function AvailabilityQuickFill({ days, setDays }) {
  const first = Object.keys(days).map(Number).sort((a, b) => ((a || 7) - (b || 7))).find((d) => days[d]?.on);
  const copyFirst = () => {
    if (first === undefined) return;
    const src = days[first].w;
    setDays(Object.fromEntries([1, 2, 3, 4, 5, 6].map((d) => [d, { on: true, w: src.map((x) => [...x]) }])));
  };
  const btn = "px-2.5 py-1 rounded-sm border border-ink/15 text-xs font-semibold text-ink hover:bg-manila/40";
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-[11px] font-semibold text-ink/50 mr-1">Quick fill</span>
      <button type="button" className={btn} onClick={() => setDays(mk([1, 2, 3, 4, 5, 6], SPLIT))}>Mon–Sat, 10–1 and 2–6</button>
      <button type="button" className={btn} onClick={() => setDays(mk([1, 2, 3, 4, 5], SPLIT))}>Mon–Fri, 10–1 and 2–6</button>
      <button type="button" className={btn} onClick={() => setDays(mk([1, 2, 3, 4, 5, 6], [["10:00", "18:00"]]))}>Mon–Sat, 10–6 straight</button>
      <button type="button" className={btn} onClick={copyFirst} disabled={first === undefined}>Copy first day to Mon–Sat</button>
      <button type="button" className="px-2.5 py-1 text-xs text-rust-500 hover:underline" onClick={() => setDays({})}>Clear</button>
    </div>
  );
}
