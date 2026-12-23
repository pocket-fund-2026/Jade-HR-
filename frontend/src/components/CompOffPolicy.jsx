export default function CompOffPolicy({ className = "" }) {
  return (
    <section aria-label="Revised Comp-Off policy" className={`border-l-2 border-jade-500 bg-jade-500/5 p-4 text-sm text-ink/80 ${className}`}>
      <p className="font-semibold text-ink">Compensatory Off · Effective 1 November 2025</p>
      <ul className="list-disc pl-5 mt-2 space-y-1">
        <li>Earn Comp-Off for work on a declared public holiday or your weekly off.</li>
        <li>Corporate staff who are not paid overtime also earn 1 full day for working to 12:30 AM or later.</li>
        <li>Holiday or weekly off work, up to and including 4 hours: ½ day. More than 4 hours: 1 full day.</li>
        <li>Use it within 120 days of the day worked. Club a maximum of 2 Comp-Off days at a time.</li>
        <li>It cannot be taken on, or joined to, a weekly off, public holiday or festival break. This applies to retail teams too. It cannot be encashed or transferred.</li>
      </ul>
      <p className="mt-3">Confirm the work with <abbr className="acr">HR</abbr>, who will apply the <strong>Comp-Off</strong> for you from the Leave section. Check the expiry date in your balance before choosing your leave dates.</p>
    </section>
  );
}
