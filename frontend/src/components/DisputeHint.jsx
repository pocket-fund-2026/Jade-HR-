// The advice shown on a pending dispute (from punches, leave and proof). The reviewer decides.
export default function DisputeHint({ hint }) {
  if (!hint) return null;
  return (
    <div className="mt-1.5 text-[11px]" title="Advice only, based on punches, leave and proof. You decide.">
      <span className={`inline-block rounded-sm px-2 py-0.5 font-semibold ${hint.verdict === "supports" ? "bg-jade-500/15 text-jade-700" : hint.verdict === "against" ? "bg-rust-500/10 text-rust-500" : "bg-ochre-500/15 text-ochre-700"}`}>
        Suggested: {hint.verdict === "supports" ? "records support this" : hint.verdict === "against" ? "records contradict this" : "check before deciding"}
      </span>
      <ul className="mt-1 text-ink/65 list-disc pl-4">{hint.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
    </div>
  );
}
