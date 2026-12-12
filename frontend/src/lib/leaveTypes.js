// Canonical leave-type labels — single source of truth (previously
// duplicated by hand across ~7 files). Casual/Sick/Earned are kept here so
// old requests still display a real label, but are no longer offered for
// new requests (see SELECTABLE_LEAVE_TYPES) — Jul 2026's Paid Leave merge
// (24/yr, carries forward) replaced them company-wide.
export const LEAVE_LABELS = {
  paid: "Paid Leave",
  casual: "Casual Leave (discontinued)",
  sick: "Sick Leave (discontinued)",
  earned: "Privilege Leave (discontinued)",
  unpaid: "Unpaid Leave",
  other: "Other",
  paternity: "Paternity Leave",
  maternity: "Maternity Leave",
  compassionate: "Compassionate Leave",
  comp_off: "Comp-Off",
  half_day: "Half Day (0.5 Paid Leave)",
};

// Offered on new leave-request forms — excludes the discontinued types and
// (separately) whatever CORPORATE_ONLY_TYPES filters out for non-corporate staff.
// "unpaid" and "other" were retired from new requests Jul 2026 (HR request):
// unpaid days are derived automatically from attendance/LOP, and "other" was a
// catch-all HR wanted removed. Both stay in LEAVE_LABELS so old requests render.
// Leave the policy grants (Retail and Corporate alike, Dec 2026): Paid Leave, Comp-Off, and the statutory & special
// leave (maternity 26 weeks, paternity 3 days, compassionate 2 days). Half Day was retired on 1 Dec 2026 and
// brought back on 12 Dec 2026 (HR): an approved half day draws 0.5 from the Paid Leave balance.
export const SELECTABLE_LEAVE_TYPES = ["paid", "half_day", "comp_off", "maternity", "paternity", "compassionate"];

// Shown only when the employee's leave-balance rows include them: the server leaves maternity out for men and
// paternity out for women (by the gender on their profile). HR filing on someone's behalf sees all of them.
export const GENDERED_TYPES = new Set(["maternity", "paternity"]);

// comp_off is available to everyone — both the Retail and Corporate policy
// documents grant it, and the nightly accrual credits the whole roster.
// Keep in step with routers/leave.py's CORPORATE_ONLY_TYPES.
// Empty since Dec 2026: the Retail policy grants maternity, paternity and compassionate leave too.
export const CORPORATE_ONLY_TYPES = new Set();

export function selectableLeaveTypes(isCorporate) {
  return SELECTABLE_LEAVE_TYPES.filter((t) => isCorporate || !CORPORATE_ONLY_TYPES.has(t));
}
