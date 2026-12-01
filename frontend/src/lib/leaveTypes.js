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
  half_day: "Half Day (half-day pay)",
};

// Offered on new leave-request forms — excludes the discontinued types and
// (separately) whatever CORPORATE_ONLY_TYPES filters out for non-corporate staff.
// "unpaid" and "other" were retired from new requests Jul 2026 (HR request):
// unpaid days are derived automatically from attendance/LOP, and "other" was a
// catch-all HR wanted removed. Both stay in LEAVE_LABELS so old requests render.
// Only Paid Leave is offered on new requests (HR request, Dec 2026). Half day, comp-off, paternity, maternity and compassionate
// stay in LEAVE_LABELS so existing requests still render.
export const SELECTABLE_LEAVE_TYPES = ["paid"];

// comp_off is available to everyone — both the Retail and Corporate policy
// documents grant it, and the nightly accrual credits the whole roster.
// Keep in step with routers/leave.py's CORPORATE_ONLY_TYPES.
export const CORPORATE_ONLY_TYPES = new Set(["paternity", "maternity", "compassionate"]);

export function selectableLeaveTypes(isCorporate) {
  return SELECTABLE_LEAVE_TYPES.filter((t) => isCorporate || !CORPORATE_ONLY_TYPES.has(t));
}
