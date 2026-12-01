import { Check, FileSpreadsheet } from "lucide-react";
import { useEffect, useRef, useState } from "react";

// The one standout action on a payroll/report screen: filled jade, so it is
// the first thing the eye lands on among the grey filters (von Restorff).
// It only wraps the page's own export function — the file it writes, its
// columns and its numbers are whatever that function already produces.
// After the download it confirms in place for a few seconds (peak-end), so
// HR is not left wondering whether the click did anything.
export default function ExportButton({
  onExport, disabled = false, rowCount, label = "Export Excel", variant = "primary", className = "",
}) {
  const [state, setState] = useState("idle"); // idle | busy | done | error
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);

  const run = async () => {
    clearTimeout(timer.current);
    setState("busy");
    try {
      await onExport();
      setState("done");
    } catch {
      setState("error");
    }
    timer.current = setTimeout(() => setState("idle"), 6000);
  };

  const base = "flex items-center gap-2 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold disabled:opacity-40 transition-colors whitespace-nowrap";
  const look = variant === "primary"
    ? "bg-jade-600 text-white hover:bg-jade-700"
    : "bg-paper border border-ink/15 text-ink hover:border-jade-500";

  return (
    <span className="relative inline-flex">
      <button type="button" onClick={run} disabled={disabled || state === "busy"} className={`${base} ${look} ${className}`}>
        {state === "done" ? <Check size={15} /> : <FileSpreadsheet size={15} />}
        {state === "busy" ? "Exporting…" : state === "done" ? "Downloaded" : label}
      </button>
      <span role="status" aria-live="polite" className="absolute left-0 top-full mt-1 text-[11px] leading-tight whitespace-nowrap">
        {state === "done" && (
          <span className="text-jade-700">
            Saved to your downloads{typeof rowCount === "number" ? ` · ${rowCount} row${rowCount === 1 ? "" : "s"}` : ""}
          </span>
        )}
        {state === "error" && <span className="text-rust-500">Export failed. Try again.</span>}
      </span>
    </span>
  );
}
