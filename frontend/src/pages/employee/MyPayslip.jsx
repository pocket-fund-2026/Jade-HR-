import { useEffect, useState } from "react";

import MonthPicker from "../../components/MonthPicker.jsx";
import PayslipDetail from "../../components/PayslipDetail.jsx";
import api from "../../lib/api.js";
import { currentPayPeriod } from "../../lib/format.js";

const currentPeriod = currentPayPeriod();

// Same /api/me/payroll data and PayslipDetail component as the console's
// admin/MyPayslip — that page is only reachable by hr/accounts console
// logins (Protected roles={CONSOLE_ROLES} in App.jsx), so plain "employee"
// role accounts (which is what HODs are — see head_of_department flag on
// hr_employee_profile, not a distinct role) had no payslip page at all.
export default function MyPayslip() {
  const [year, setYear] = useState(currentPeriod.year);
  const [month, setMonth] = useState(currentPeriod.month);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    setLoading(true);
    setFailed(false);
    api.get("/api/me/payroll", { params: { year, month } })
      .then(({ data }) => setSummary(data))
      // A failed fetch used to leave "Loading ledger…" on screen for good.
      .catch(() => { setSummary(null); setFailed(true); })
      .finally(() => setLoading(false));
  }, [year, month, attempt]);

  return (
    <div>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-6 no-print">
        <div>
          <h2 className="font-display text-2xl text-ink">My payslip</h2>
          <p className="text-xs text-ink/70 mt-0.5">Pick a month to view or print your payslip</p>
        </div>
        <MonthPicker year={year} month={month} onChange={(y, m) => { setYear(y); setMonth(m); }} />
      </div>

      {failed && !loading ? (
        <div role="alert" className="bg-paper rounded-sm shadow-card px-4 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <p className="text-sm text-ink/80">This payslip could not be loaded. Check your connection, or pick another month.</p>
          <button onClick={() => setAttempt((n) => n + 1)} className="min-h-[44px] bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 transition-colors self-start sm:self-auto">
            Try again
          </button>
        </div>
      ) : loading || !summary ? <p className="text-ink/70">Loading ledger…</p> : <PayslipDetail summary={summary} selfService />}
    </div>
  );
}
