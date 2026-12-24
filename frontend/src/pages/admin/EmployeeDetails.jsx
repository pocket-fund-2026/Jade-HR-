import { ArrowLeft, CheckCircle2, KeyRound, LogOut, Pencil, Plus, RotateCcw, Trash2, X } from "lucide-react";
import { Fragment, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import AddArrearModal from "../../components/AddArrearModal.jsx";
import EmptyState from "../../components/EmptyState.jsx";
import { useConfirm } from "../../components/ConfirmDialog.jsx";
import MonthPicker from "../../components/MonthPicker.jsx";
import PasswordResetModal from "../../components/PasswordResetModal.jsx";
import PayslipDetail from "../../components/PayslipDetail.jsx";
import StampBadge from "../../components/StampBadge.jsx";
import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";
import { formatINR } from "../../lib/format.js";

const DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const ROLE_LABELS = { employee: "Employee", hr: "HR", accounts: "Accounts" };

// Fields tagged core:true live on hr_employees; everything else lives on
// hr_employee_profile. The renderer doesn't care — it just reads/writes
// form[key] — but save() uses this flag to split the payload in two.
const SECTIONS = [
  {
    key: "personal",
    label: "Personal",
    groups: [
      {
        fields: [
          { k: "gender", l: "Gender", t: "select", options: ["Male", "Female", "Other"] },
          { k: "father_name", l: "Father Name", t: "text" },
          { k: "mother_name", l: "Mother Name", t: "text" },
          { k: "spouse_name", l: "Spouse Name", t: "text" },
          { k: "blood_group", l: "Blood Group", t: "select", options: ["A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-"] },
          { k: "insurance", l: "Insurance", t: "text" },
          { k: "old_employee_code", l: "OLD Employee Code", t: "text" },
          { k: "highest_qualification", l: "Highest Qualification", t: "text" },
          { k: "employee_type", l: "Employee Type", t: "select", options: ["Permanent", "Contract", "Probation", "Intern", "Consultant"] },
          { k: "aadhar_no", l: "Aadhar No", t: "text" },
          { k: "nationality", l: "Nationality", t: "text" },
          { k: "pan_no", l: "PAN No", t: "text" },
          { k: "marital_status", l: "Marital Status", t: "select", options: ["Single", "Married", "Divorced", "Widowed"] },
        ],
      },
    ],
  },
  {
    key: "official",
    label: "Official",
    groups: [
      {
        fields: [
          { k: "company", l: "Company", t: "text" },
          { k: "location", l: "Location", t: "text", core: true },
          { k: "department", l: "Department", t: "text", core: true },
          { k: "sub_department", l: "Sub Department", t: "text" },
          { k: "designation", l: "Designation", t: "text", core: true },
          { k: "grade", l: "Grade", t: "text" },
          { k: "category", l: "Category", t: "text" },
          { k: "level", l: "Level", t: "text" },
          { k: "unit", l: "Unit", t: "text" },
          { k: "shift_roster", l: "Shift Roster", t: "text" },
          { k: "shift_category", l: "Shift Category", t: "text" },
          { k: "holiday_group", l: "Holiday Group", t: "text" },
          { k: "shift_group", l: "Shift Group", t: "text" },
          {
            k: "time_slot", l: "Time Slot", t: "select",
            options: ["10:00 AM – 6:30 PM", "10:00 AM – 7:00 PM", "11:00 AM – 8:00 PM", "Flexible", "Intern (10:00 AM – 6:00 PM)"],
            hint: "OT-eligible employees keep their usual shift on Saturday; OT starts after that shift ends. Non-OT employees on \"10:00 AM – 6:30 PM\" have a shortened Saturday of 10:00 AM – 3:00 PM.",
          },
          {
            k: "flexible_reference_time_slot", l: "Reference Time Slot (Flexible only)", t: "select", options: [],
            hint: "Only shown when Time Slot is \"Flexible\". Doesn’t affect late-mark grading (still hours-based) — it’s what groups this employee into a shift’s own tab on the time-slot-wise attendance sheet, instead of a generic \"Flexible\" tab.",
          },
          {
            k: "saturday_extended_hours", l: "Saturday Extended Hours", t: "boolean",
            hint: "Only meaningful for the Intern time slot — extends this employee’s Saturday to 10:00 AM – 7:00 PM instead of 10:00 AM – 6:00 PM",
          },
          { k: "weekly_off_day", l: "Weekly Off", t: "weekday", core: true },
          { k: "_attendance_cycle", l: "Attendance Cycle", t: "static", staticValue: "23rd (previous month) – 22nd (current month)" },
          { k: "ess_role", l: "ESS Role", t: "text" },
          { k: "head_of_department", l: "Head of Department", t: "boolean" },
          { k: "reporting_to_id", l: "Reporting To", t: "approver", hint: "Designates them as this employee’s actual reporting manager — also grants leave-approval rights for this employee’s reports, same as being their Leave Approver. Pick from this list; it must be someone with a jade-hr record." },
          { k: "reporting_to", l: "Reporting Manager Name (if no login)", t: "text", hint: "Free text — for a manager who isn’t in jade-hr at all (or hasn’t been matched yet). Doesn’t grant any access; use Reporting To above for that. Often pre-filled by the employee themselves during onboarding." },
          { k: "reporting_to_email", l: "Reporting Manager Email (if no login)", t: "text", hint: "Where late/attendance notifications go when Reporting To above isn’t set." },
          { k: "leave_approver_id", l: "Leave Approver", t: "approver", core: true },
          { k: "employee_category", l: "Employee Category", t: "select", options: ["corporate", "factory_retail"], core: true, hint: "Corporate roster staff are covered by the Leave & Attendance Policy v1.1 (Red Card/LOP, holiday calendar, PL/Paternity/Maternity/Compassionate/Comp-Off leave)" },
          { k: "standard_working_days_per_month", l: "Standard Working Days / Month", t: "number", core: true, hint: "Overrides the pay-period length used to compute per-day salary — leave blank to use the default (~30–31 days)" },
          { k: "payment_mode", l: "Payment Mode", t: "select", options: ["Bank Transfer", "Cheque", "Cash"] },
          { k: "bank_name", l: "Bank Name", t: "text" },
          { k: "bank_account_no", l: "Bank Account No", t: "text" },
          { k: "bank_ifsc", l: "Bank IFSC", t: "text" },
          { k: "role", l: "Console Role", t: "role", core: true },
        ],
      },
    ],
  },
  {
    key: "dates",
    label: "Dates",
    groups: [
      {
        fields: [
          { k: "date_of_birth", l: "Date of Birth", t: "date" },
          { k: "date_of_joining", l: "Date of joining", t: "date", core: true },
          { k: "probation_completion_date", l: "Probation Completion Date", t: "date" },
          { k: "confirmation_date", l: "Confirmation Date", t: "date" },
          { k: "last_promotion_date", l: "Last Promotion Date", t: "date" },
          { k: "next_promotion_date", l: "Next Promotion Date", t: "date" },
          { k: "gratuity_date", l: "Gratuity Date", t: "date" },
          { k: "transfer_date", l: "Transfer Date", t: "date" },
          { k: "marriage_date", l: "Marriage Date", t: "date" },
          { k: "retirement_date", l: "Retirement Date", t: "date" },
          { k: "contract_start_date", l: "Contract Start Date", t: "date" },
          { k: "contract_end_date", l: "Contract End Date", t: "date" },
          { k: "last_reappointment_date", l: "Last Reappointment Date", t: "date" },
          { k: "last_exit_date_rejoinee", l: "Last Exit Date (ReJoinee)", t: "date" },
          { k: "scheduled_exit_date", l: "Scheduled Exit Date", t: "date" },
          { k: "exit_date", l: "Exit Date", t: "date" },
          { k: "settlement_date", l: "Settlement Date", t: "date" },
          { k: "reason_of_leaving", l: "Reason Of Leaving", t: "select", options: ["Resign", "Termination", "Retirement", "Death", "Disablement", "Contract End", "Absconding", "Other"], hint: "Death/Disablement waives the Gratuity Act’s 5-year service requirement on the Gratuity report" },
          { k: "employee_status", l: "Employee Status", t: "select", options: ["Active", "Inactive", "On Notice", "Exited", "Absconded", "Terminated"], hint: "Absconded / Terminated show on the Org Chart with that status until a Scheduled/Exit Date is entered" },
        ],
      },
    ],
  },
  {
    key: "communication",
    label: "Communication",
    groups: [
      {
        fields: [
          { k: "phone", l: "Mobile No", t: "text", core: true },
          { k: "emergency_contact_no", l: "Emergency Contact No", t: "text" },
          { k: "email", l: "Official Email Id", t: "text", core: true },
          { k: "personal_email_id", l: "Personal Email Id", t: "text" },
          { k: "current_address", l: "Current Address", t: "textarea" },
          { k: "permanent_address", l: "Permanent Address", t: "textarea" },
          { k: "additional_contact_1_name", l: "Additional Contact 1 — Name", t: "text" },
          { k: "additional_contact_1_phone", l: "Additional Contact 1 — Phone", t: "text" },
          { k: "additional_contact_2_name", l: "Additional Contact 2 — Name", t: "text" },
          { k: "additional_contact_2_phone", l: "Additional Contact 2 — Phone", t: "text" },
          { k: "freeze_salary", l: "Freeze Salary", t: "boolean" },
          { k: "freeze_reason", l: "Freeze Reason", t: "text" },
        ],
      },
      {
        title: "Mobile Attendance Settings",
        fields: [
          { k: "mobile_punch", l: "Mobile Punch", t: "boolean" },
          { k: "mobile_punch_remarks", l: "Remarks", t: "text" },
          { k: "is_remarks_mandatory", l: "Is Remarks Mandatory", t: "boolean" },
          { k: "requires_selfie_checkin", l: "Selfie while Punch", t: "boolean", core: true },
          { k: "market_visit_checkin_enabled", l: "Market Visit Check-in (geotagged)", t: "boolean", core: true },
          { k: "market_visit_checkout_enabled", l: "Market Visit Check-out (geotagged)", t: "boolean", core: true },
          { k: "geo_location_selection", l: "GEO Location Selection", t: "boolean" },
          { k: "geo_fencing", l: "GEO fencing", t: "boolean" },
          { k: "system_punch", l: "System Punch", t: "boolean" },
          { k: "sequential_punch_only", l: "Enable only the Out Punch Button after the In Punch & vice versa", t: "boolean", wide: true },
        ],
      },
    ],
  },
  {
    key: "job_profile",
    label: "Job Profile",
    groups: [
      {
        fields: [
          { k: "job_profile", l: "Job Profile", t: "textarea", wide: true },
          { k: "job_description", l: "Job Description", t: "textarea", wide: true },
        ],
      },
    ],
  },
  {
    key: "compliances",
    label: "Compliances",
    groups: [
      {
        title: "PF Details",
        fields: [
          { k: "pf_registration", l: "PF Registration", t: "text" },
          { k: "pf_applicable", l: "PF Applicable", t: "boolean" },
          { k: "pf_no", l: "PF No", t: "text" },
          { k: "eps_applicable", l: "EPS Applicable", t: "boolean" },
          { k: "uan_no", l: "UAN No", t: "text" },
          { k: "epf_join_date", l: "EPF Join Date", t: "date" },
          { k: "eps_join_date", l: "EPS Join Date", t: "date" },
          { k: "pf_gross_limit", l: "PF Gross Limit (0 = full salary)", t: "number" },
          { k: "eps_exit_date", l: "EPS Exit Date", t: "date" },
          { k: "vpf_amount", l: "VPF (<100 = %, else Amount)", t: "number" },
        ],
      },
      {
        title: "ESIC Details",
        fields: [
          { k: "esic_registration", l: "ESIC Registration", t: "text" },
          { k: "esic_applicable", l: "ESIC Applicable", t: "boolean" },
          { k: "esic_no", l: "ESIC No", t: "text" },
          { k: "dispensary_name", l: "Dispensary Name", t: "text" },
        ],
      },
      {
        title: "PT Details",
        fields: [
          { k: "pt_registration", l: "Profession Tax Registration", t: "text" },
          { k: "pt_applicable", l: "PT Applicable", t: "boolean" },
          { k: "pt_monthly_amount", l: "PT fixed monthly amount (₹)", t: "number", hint: "Leave blank to use the state rule (Maharashtra ₹200, Gujarat ₹200 above ₹12,000, Delhi none). A number here is deducted every month while PT Applicable is on." },
        ],
      },
      {
        title: "Labour Welfare Fund Details",
        fields: [
          { k: "lwf_registration", l: "Labour Welfare Registration", t: "text" },
          { k: "lwf_applicable", l: "LWF Applicable", t: "boolean" },
        ],
      },
    ],
  },
  {
    key: "other",
    label: "Other Details",
    groups: [
      {
        fields: [
          { k: "identification_mark", l: "Identification Mark", t: "text" },
          { k: "is_senior_citizen", l: "Is Senior Citizen", t: "boolean", hint: "Age ≥ 60 and < 80" },
          { k: "is_super_senior_citizen", l: "Is Super Senior Citizen", t: "boolean", hint: "Age ≥ 80" },
          { k: "severe_disability", l: "Severe Disability", t: "boolean" },
          { k: "severe_disability_details", l: "Severe Disability Details", t: "text" },
          { k: "additional_info", l: "Additional Information", t: "textarea", wide: true },
        ],
        note: "If Severe Disability is ticked, ₹1,600 or ₹3,200 per month exemption is allowed for handicap, and conveyance should be paid in the payslip. Profession tax is not applicable.",
      },
      {
        title: "Authorization",
        fields: [
          { k: "signatory_name", l: "Authorized Signatory — Name", t: "text" },
          { k: "signatory_designation", l: "Authorized Signatory — Designation", t: "text" },
          { k: "signatory_email", l: "Authorized Signatory — Email", t: "text" },
          { k: "approver_name", l: "Approver — Name", t: "text" },
          { k: "approver_email", l: "Approver — Email", t: "text" },
        ],
      },
    ],
  },
];

// Bank details are as sensitive as pay figures — gated by the same
// canViewSalary flag as the Salary tab (see backend/routers/employee_profile.py's
// SENSITIVE_PROFILE_FIELDS / employees.py's _sanitize).
const SENSITIVE_OFFICIAL_KEYS = new Set(["bank_name", "bank_account_no", "bank_ifsc"]);

const CORE_KEYS = new Set(
  SECTIONS.flatMap((s) => s.groups.flatMap((g) => g.fields)).filter((f) => f.core).map((f) => f.k),
);
const DATE_KEYS = new Set(
  SECTIONS.flatMap((s) => s.groups.flatMap((g) => g.fields)).filter((f) => f.t === "date").map((f) => f.k),
);
const NUMBER_KEYS = SECTIONS.flatMap((s) => s.groups.flatMap((g) => g.fields)).filter((f) => f.t === "number").map((f) => f.k);
const PROFILE_KEYS = SECTIONS.flatMap((s) => s.groups.flatMap((g) => g.fields))
  .filter((f) => !f.core && f.t !== "static")
  .map((f) => f.k);

const EMPTY_CORE = {
  employee_code: "", first_name: "", last_name: "", designation: "", department: "",
  location: "Madhu Estate, Mumbai", date_of_joining: "", basic: 0, hra: 0, conveyance: 0,
  other_allowance: 0, monthly_bonus: 0, retention: 0, incentive: 0, standing_loan_emi: 0,
  standard_hours_per_day: 8, weekly_off_day: 6, phone: "", email: "",
  role: "employee", password: "", requires_selfie_checkin: false, market_visit_checkin_enabled: false,
  market_visit_checkout_enabled: false, is_active: true,
  leave_approver_id: "", employee_category: "factory_retail", standard_working_days_per_month: "",
  is_intern: false, ot_applicable: true, ot_ceiling_exempt: false,
};
const EMPTY_PROFILE = Object.fromEntries(
  SECTIONS.flatMap((s) => s.groups.flatMap((g) => g.fields))
    .filter((f) => !f.core && f.t !== "static")
    .map((f) => [f.k, f.t === "boolean" ? false : f.t === "number" ? (f.k === "pf_gross_limit" ? 15000 : 0) : ""]),
);
const EMPTY_FORM = { ...EMPTY_CORE, ...EMPTY_PROFILE, udfs: [] };

// Salary Structure — versioned by effective date, a separate resource from
// the fields above (see backend/routers/salary_structure.py).
const SS_MANUAL_FIELDS = [
  { k: "me_basic", l: "Basic" },
  { k: "me_hra", l: "HRA" },
  { k: "me_conv", l: "Conv" },
  { k: "me_other_allow", l: "Other Allow" },
  { k: "me_monthly_bonus", l: "Monthly Bonus" },
  { k: "me_retention", l: "Retention" },
  { k: "me_incentive", l: "Incentive" },
];
const SS_EARNING_FIELDS = [
  { k: "earn_basic", l: "Basic" },
  { k: "earn_hra", l: "HRA" },
  { k: "earn_conv", l: "Conv" },
  { k: "earn_other_allow", l: "Other Allow" },
  { k: "earn_ot_amt", l: "OTAmt" },
  { k: "earn_arrear", l: "Arrear" },
  { k: "earn_bonus", l: "Bonus" },
  { k: "earn_leave_encash", l: "Leave Encash" },
  { k: "earn_monthly_bonus", l: "Monthly Bonus" },
  { k: "earn_performance_linked_pay", l: "Performance Linked Pay (variable)" },
  { k: "earn_retention", l: "Retention" },
  { k: "earn_incentive", l: "Incentive" },
  { k: "earn_ctc", l: "CTC" },
  { k: "earn_total_arr", l: "TotalArr" },
];
const SS_DEDUCTIONS_FIELDS = [
  { k: "ded_pf", l: "PF", computed: true },
  { k: "ded_pt", l: "PT", computed: true },
  { k: "ded_vpf", l: "VPF" },
  { k: "ded_esic", l: "ESIC", computed: true },
  { k: "ded_tds", l: "TDS" },
  { k: "ded_loan", l: "Loan" },
  { k: "ded_advance", l: "Advance" },
  { k: "ded_loan_int", l: "Loan_Int" },
  { k: "ded_lwf", l: "LWF" },
  { k: "ded_other_ded", l: "OtherDed" },
  { k: "ded_salary_advance", l: "Salary Advance" },
  { k: "ded_pf_arrear", l: "PF_Arrear" },
];
const SS_OTHERS_FIELDS = [
  { k: "oth_pt_wages", l: "PT Wages", computed: true },
  { k: "oth_lwf_wages", l: "LWF Wages" },
  { k: "oth_eps_wages", l: "EPS Wages", computed: true },
  { k: "oth_eps", l: "EPS", computed: true },
  { k: "oth_epf", l: "EPF", computed: true },
  { k: "oth_edli_charges", l: "EDLI Charges", computed: true },
  { k: "oth_pf_admin_charges", l: "PF Admin Charges", computed: true },
  { k: "oth_edli_admin_charges", l: "EDLI Admin Charges" },
  { k: "oth_esic_wages", l: "ESIC Wages", computed: true },
  { k: "oth_esic_employer", l: "ESIC Employer", computed: true },
  { k: "oth_pf_wages", l: "PF Wages", computed: true },
  { k: "oth_edli_wages", l: "EDLI Wages", computed: true },
];
const SS_TABS = [
  { key: "manual", label: "Manual Entry (Prorata)", fields: SS_MANUAL_FIELDS },
  { key: "earning", label: "Earning (Calculated)", fields: SS_EARNING_FIELDS },
  { key: "deductions", label: "Deductions (Calculated)", fields: SS_DEDUCTIONS_FIELDS },
  { key: "others", label: "Others (Calculated)", fields: SS_OTHERS_FIELDS },
];
const EMPTY_SALARY_STRUCTURE = {
  effective_date: new Date().toISOString().slice(0, 10),
  ...Object.fromEntries(
    [...SS_MANUAL_FIELDS, ...SS_EARNING_FIELDS, ...SS_DEDUCTIONS_FIELDS, ...SS_OTHERS_FIELDS].map((f) => [f.k, 0]),
  ),
  salary_remarks: "",
};

// PF/ESIC national rates — mirrors backend/statutory.py. Client side is just
// a live preview; the server recomputes and overwrites these on save.
const PF_EMPLOYEE_RATE = 0.12;
const PF_EMPLOYER_RATE = 0.12;
const EPS_RATE = 0.0833;
const EPS_WAGE_CEILING = 15000;
const EDLI_RATE = 0.005;
const EDLI_WAGE_CEILING = 15000;
const PF_ADMIN_RATE = 0.005;
const ESIC_EMPLOYEE_RATE = 0.0075;
const ESIC_EMPLOYER_RATE = 0.0325;
const ESIC_WAGE_CEILING = 21000;
const ESIC_WAGE_KEYS = [
  "earn_basic", "earn_hra", "earn_conv", "earn_other_allow", "earn_bonus",
  "earn_leave_encash", "earn_monthly_bonus", "earn_performance_linked_pay",
  "earn_retention", "earn_incentive",
];
const round2 = (n) => Math.round(n * 100) / 100;
// EPFO convention: PF/EPS/EDLI contribution amounts round to the nearest
// whole rupee (half rounds up) — mirrors backend/statutory.py's
// _round_rupee. Plain Math.round already rounds half-up (unlike Python's
// banker's rounding), but this stays a distinct name for clarity/parity.
const roundRupee = (n) => Math.floor(n + 0.5);

// PT — state-specific, mirrors backend/statutory.py's location_to_state/compute_pt.
const LOCATION_STATE = {
  "Madhu Estate, Mumbai": "maharashtra",
  "Pedder Road, Mumbai": "maharashtra",
  "Mehrauli (Ambawatta), Delhi": "delhi",
  "Emporio, Delhi": "delhi",
  "Ahmedabad": "gujarat",
  "Kolkata": "west_bengal",
};

function locationToState(location) {
  if (location in LOCATION_STATE) return LOCATION_STATE[location];
  const loc = (location || "").toLowerCase();
  if (loc.includes("mumbai")) return "maharashtra";
  if (loc.includes("delhi")) return "delhi";
  if (loc.includes("ahmedabad")) return "gujarat";
  if (loc.includes("kolkata")) return "west_bengal";
  return null;
}

function computePt(grossWages, state, gender, month) {
  if (state === "maharashtra") {
    const isWoman = (gender || "").toLowerCase() === "female";
    const threshold = isWoman ? 25000 : 7500;
    if (grossWages <= threshold) return 0;
    if (!isWoman && grossWages <= 10000) return 175;
    return month === 2 ? 300 : 200;
  }
  if (state === "gujarat") return grossWages > 12000 ? 200 : 0;
  if (state === "west_bengal") {
    if (grossWages <= 10000) return 0;
    if (grossWages <= 15000) return 110;
    if (grossWages <= 25000) return 130;
    if (grossWages <= 40000) return 150;
    return 200;
  }
  return 0;
}

// PF/ESIC/PT are auto-calculated from the employee's Compliances flags and
// can't be hand-edited — forced to 0 when the flag is off. Mirrors
// backend/routers/salary_structure.py's _apply_statutory.
function computeStatutoryPreview(record, compliance) {
  let pf = {
    ded_pf: 0, oth_pf_wages: 0, oth_eps_wages: 0, oth_eps: 0,
    oth_epf: 0, oth_edli_wages: 0, oth_edli_charges: 0, oth_pf_admin_charges: 0,
  };
  if (compliance.pfApplicable) {
    const wageBase = Number(record.earn_basic) || 0;
    const pfGrossLimit = Number(compliance.pfGrossLimit) || 0;
    const cappedWage = pfGrossLimit ? Math.min(wageBase, pfGrossLimit) : wageBase;
    const epsWage = Math.min(cappedWage, EPS_WAGE_CEILING);
    const edliWage = Math.min(cappedWage, EDLI_WAGE_CEILING);
    const eps = compliance.epsApplicable ? roundRupee(epsWage * EPS_RATE) : 0;
    const employerPfTotal = roundRupee(cappedWage * PF_EMPLOYER_RATE);
    pf = {
      ded_pf: roundRupee(cappedWage * PF_EMPLOYEE_RATE),
      oth_pf_wages: round2(cappedWage),
      oth_eps_wages: round2(epsWage),
      oth_eps: eps,
      oth_epf: employerPfTotal - eps,
      oth_edli_wages: round2(edliWage),
      oth_edli_charges: roundRupee(edliWage * EDLI_RATE),
      oth_pf_admin_charges: roundRupee(cappedWage * PF_ADMIN_RATE),
    };
  }

  const grossWages = ESIC_WAGE_KEYS.reduce((s, k) => s + (Number(record[k]) || 0), 0);

  let esic = { ded_esic: 0, oth_esic_wages: 0, oth_esic_employer: 0 };
  if (compliance.esicApplicable && grossWages > 0 && grossWages <= ESIC_WAGE_CEILING) {
    esic = {
      ded_esic: round2(grossWages * ESIC_EMPLOYEE_RATE),
      oth_esic_wages: round2(grossWages),
      oth_esic_employer: round2(grossWages * ESIC_EMPLOYER_RATE),
    };
  }

  let pt = { ded_pt: 0, oth_pt_wages: 0 };
  if (compliance.ptApplicable) {
    const state = locationToState(compliance.location);
    const month = record.effective_date ? new Date(`${record.effective_date}T00:00:00`).getMonth() + 1 : new Date().getMonth() + 1;
    pt = {
      ded_pt: computePt(grossWages, state, compliance.gender, month),
      oth_pt_wages: round2(grossWages),
    };
  }

  return { ...pf, ...esic, ...pt };
}

// Mirrors backend/routers/salary_structure.py's _compute_summary — client
// side is just a live preview, the server recomputes authoritatively on save.
function computeSalarySummary(f) {
  const num = (k) => Number(f[k]) || 0;
  const totalEarnings = [
    "earn_basic", "earn_hra", "earn_conv", "earn_other_allow", "earn_ot_amt", "earn_arrear",
    "earn_bonus", "earn_leave_encash", "earn_monthly_bonus", "earn_performance_linked_pay",
    "earn_retention", "earn_incentive",
  ].reduce((s, k) => s + num(k), 0);
  const totalDeductions = [
    "ded_pf", "ded_pt", "ded_vpf", "ded_esic", "ded_tds", "ded_loan", "ded_advance",
    "ded_loan_int", "ded_lwf", "ded_other_ded", "ded_salary_advance", "ded_pf_arrear",
  ].reduce((s, k) => s + num(k), 0);
  const employerSide = ["oth_eps", "oth_epf", "oth_edli_charges", "oth_pf_admin_charges", "oth_edli_admin_charges", "oth_esic_employer"]
    .reduce((s, k) => s + num(k), 0);
  const ctcMonthly = totalEarnings + employerSide;
  return {
    totalEarnings,
    totalDeductions,
    netSalary: totalEarnings - totalDeductions,
    ctcMonthly,
    ctcYearly: ctcMonthly * 12,
  };
}

function formatFullDate(value) {
  if (!value) return "—";
  return new Date(`${value}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric", timeZone: "Asia/Kolkata" });
}

function Field({ field, value, editing, onChange, extra }) {
  const { l: label, t: type, options, hint, wide } = field;
  const span = wide || type === "textarea" ? "col-span-2" : "";

  if (type === "static") {
    return (
      <div className={span}>
        <label className="block text-xs font-semibold text-ink/70 mb-1.5">{label}</label>
        <p className="text-sm text-ink/70 italic">{field.staticValue}</p>
      </div>
    );
  }

  if (!editing) {
    let display = value;
    if (type === "boolean") display = value ? "Yes" : "No";
    else if (type === "date") display = formatFullDate(value);
    else if (type === "number" && field.k === "pf_gross_limit") display = formatINR(value || 0);
    else if (value === "" || value == null) display = "—";
    return (
      <div className={span}>
        <label className="block text-xs font-semibold text-ink/70 mb-1.5">{label}</label>
        <p className="text-sm text-ink font-medium">{display}</p>
        {hint && <p className="text-[11px] text-ink/65 mt-1">{hint}</p>}
      </div>
    );
  }

  const baseClass = "w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 focus:border-jade-500 disabled:opacity-50 disabled:bg-ink/5";

  const inputId = `field-${field.k}`;

  if (type === "boolean") {
    return (
      <div className={`flex items-center gap-2 pt-6 ${span}`}>
        <input
          id={inputId}
          type="checkbox"
          checked={!!value}
          onChange={(e) => onChange(e.target.checked)}
          className="w-4 h-4 accent-jade-600"
          {...extra}
        />
        <label htmlFor={inputId} className="text-sm text-ink">{label}</label>
        {hint && <span className="text-[11px] text-ink/65">({hint})</span>}
      </div>
    );
  }

  if (type === "select") {
    return (
      <div className={span}>
        <label htmlFor={inputId} className="block text-xs font-semibold text-ink/70 mb-1.5">{label}</label>
        <select id={inputId} className={baseClass} value={value || ""} onChange={(e) => onChange(e.target.value)} {...extra}>
          <option value="">—</option>
          {options.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
      </div>
    );
  }

  if (type === "textarea") {
    return (
      <div className={span}>
        <label htmlFor={inputId} className="block text-xs font-semibold text-ink/70 mb-1.5">{label}</label>
        <textarea id={inputId} className={baseClass} rows={3} value={value || ""} onChange={(e) => onChange(e.target.value)} {...extra} />
      </div>
    );
  }

  return (
    <div className={span}>
      <label htmlFor={inputId} className="block text-xs font-semibold text-ink/70 mb-1.5">{label}</label>
      <input
        id={inputId}
        type={type === "number" ? "number" : type === "date" ? "date" : "text"}
        className={`${baseClass} font-nums`}
        value={value ?? ""}
        onChange={(e) => onChange(type === "number" ? Number(e.target.value) : e.target.value)}
        {...extra}
      />
    </div>
  );
}

function Group({ group, form, editing, onFieldChange }) {
  return (
    <div className={group.title ? "border-t border-ink/10 pt-6 mt-6 first:border-0 first:pt-0 first:mt-0" : ""}>
      {group.title && <p className="text-xs font-semibold text-ochre-700 mb-4">{group.title}</p>}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-5">
        {group.fields.map((field) => (
          <Field
            key={field.k}
            field={field}
            value={form[field.k]}
            editing={editing}
            onChange={(v) => onFieldChange(field.k, v)}
          />
        ))}
      </div>
      {group.note && <p className="text-[11px] text-ink/65 mt-4 leading-relaxed">{group.note}</p>}
    </div>
  );
}

function UDFSection({ udfs, editing, onChange }) {
  const list = udfs || [];
  const update = (i, key, val) => onChange(list.map((u, idx) => (idx === i ? { ...u, [key]: val } : u)));
  const remove = (i) => onChange(list.filter((_, idx) => idx !== i));
  const add = () => onChange([...list, { udf_name: "", udf_value: "" }]);

  if (!editing) {
    return list.length === 0 ? (
      <p className="text-sm text-ink/70">No user defined fields.</p>
    ) : (
      <div className="bg-manila/30 rounded-sm overflow-hidden">
        <table className="w-full text-sm tabular-nums">
          <thead>
            <tr className="border-b border-ink/10 text-left">
              <th className="px-3 py-2 text-xs font-semibold text-ink/70">UDF Name</th>
              <th className="px-3 py-2 text-xs font-semibold text-ink/70">UDF Value</th>
            </tr>
          </thead>
          <tbody>
            {list.map((u, i) => (
              <tr key={i} className="border-b border-ink/[0.06] last:border-0">
                <td className="px-3 py-2 text-ink">{u.udf_name || "—"}</td>
                <td className="px-3 py-2 text-ink/70">{u.udf_value || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {list.map((u, i) => (
        <div key={i} className="flex items-center gap-4">
          <input
            className="flex-1 rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
            aria-label={`Custom field ${i + 1} name`}
            placeholder="e.g. Blood group"
            value={u.udf_name}
            onChange={(e) => update(i, "udf_name", e.target.value)}
          />
          <input
            className="flex-1 rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
            aria-label={`Custom field ${i + 1} value`}
            placeholder="e.g. O+"
            value={u.udf_value}
            onChange={(e) => update(i, "udf_value", e.target.value)}
          />
          <button type="button" onClick={() => remove(i)} aria-label="Remove field" className="text-ink/70 hover:text-rust-500 p-1">
            <X size={16} />
          </button>
        </div>
      ))}
      <button
        type="button"
        onClick={add}
        className="flex items-center gap-1.5 text-xs font-medium text-jade-600 hover:text-jade-700"
      >
        <Plus size={14} /> Add field
      </button>
    </div>
  );
}

function LineItemTable({ fields, form, editing, onChange }) {
  return (
    <table className="w-full text-sm tabular-nums">
      <thead>
        <tr className="border-b border-ink/10 text-left">
          <th className="py-2 pr-4 text-xs font-semibold text-ink/70">Description</th>
          <th className="py-2 text-xs font-semibold text-ink/70">Value</th>
        </tr>
      </thead>
      <tbody>
        {fields.map((f) => (
          <tr key={f.k} className="border-b border-ink/[0.06] last:border-0">
            <td className="py-2 pr-4 text-ink/80">
              {f.l}
              {f.computed && (
                <span className="ml-1.5 text-[10px] font-semibold text-jade-600 bg-jade-50 border border-jade-500/30 rounded-sm px-1 py-0.5">Auto</span>
              )}
            </td>
            <td className="py-2">
              {editing && !f.computed ? (
                <input
                  type="number"
                  aria-label={f.l}
                  className="w-full max-w-[160px] rounded-sm border border-ink/15 bg-manila/40 px-4.5 py-1.5 text-sm font-nums text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
                  value={form[f.k] ?? 0}
                  onChange={(e) => onChange(f.k, Number(e.target.value))}
                />
              ) : (
                <span className="font-nums text-ink">{formatINR(form[f.k] || 0)}</span>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// The actual computed payslip (attendance/LOP/PF/ESIC/TDS all applied) for
// one pay period, inline in the Salary tab — same GET /api/payroll/{id}
// + <PayslipDetail> the standalone Payroll → payslip page uses, so Accounts
// doesn't have to leave Employee Details to see what this month's Basic/
// HRA numbers above actually turn into on the payslip.
const today = new Date();

// HR types this person's own In and Out time; the backend creates/assigns the
// matching time slot ("10:30 AM – 7:30 PM") so late grading and OT follow it.
function ShiftTimingEditor({ employeeId, currentSlot, onSaved }) {
  const [start, setStart] = useState("10:00");
  const [end, setEnd] = useState("19:00");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const save = async () => {
    setBusy(true);
    setMsg("");
    try {
      const { data } = await api.post(`/api/employees/${employeeId}/shift-timing`, { start_time: start, end_time: end });
      onSaved(data.time_slot);
      setMsg(`Saved: ${data.time_slot}`);
    } catch (e) {
      setMsg(e?.response?.data?.detail || "Could not save the shift timing");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mt-6 rounded-sm border border-ink/15 bg-manila/40 p-4">
      <p className="text-xs font-semibold text-ink/70 mb-1">Custom shift timing</p>
      <p className="text-xs text-ink/70 mb-3">
        Current: <span className="font-medium text-ink">{currentSlot || "—"}</span>. Enter this person&apos;s own In and Out time — it replaces their time slot.
      </p>
      <div className="flex flex-wrap items-end gap-4">
        <label className="text-xs text-ink/70">In time
          <input type="time" value={start} onChange={(e) => setStart(e.target.value)} className="block mt-1 rounded-sm border border-ink/15 bg-paper px-3 py-2 text-sm text-ink" />
        </label>
        <label className="text-xs text-ink/70">Out time
          <input type="time" value={end} onChange={(e) => setEnd(e.target.value)} className="block mt-1 rounded-sm border border-ink/15 bg-paper px-3 py-2 text-sm text-ink" />
        </label>
        <button type="button" onClick={save} disabled={busy || !start || !end} className="rounded-sm bg-jade-600 px-4 py-2.5 text-sm font-medium text-white disabled:opacity-50">
          {busy ? "Saving…" : "Set shift timing"}
        </button>
      </div>
      {msg && <p className="mt-2 text-xs text-ink/80">{msg}</p>}
    </div>
  );
}

// Accounts only: set PF/ESIC/PT/LWF/TDS/standing-loan by hand for this one pay month. Blank keeps the calculated figure.
const DED_OVERRIDE_FIELDS = [["ded_pf", "PF"], ["ded_esic", "ESIC"], ["ded_pt", "PT"], ["ded_lwf", "LWF"], ["ded_tds", "TDS"], ["ded_standing_loan", "Loan EMI"]];
function DeductionOverridePanel({ employeeId, year, month, summary, onChanged }) {
  const [open, setOpen] = useState(false);
  const [vals, setVals] = useState({});
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const overridden = summary?.ded_overridden || [];

  const openPanel = async () => {
    setMsg("");
    try {
      const { data } = await api.get(`/api/employees/${employeeId}/deduction-overrides/${year}/${month}`);
      setVals(Object.fromEntries(DED_OVERRIDE_FIELDS.map(([k]) => [k, data[k] ?? ""])));
      setNote(data.note || "");
    } catch {
      setVals({}); setNote("");
    }
    setOpen(true);
  };
  const save = async () => {
    setBusy(true); setMsg("");
    try {
      await api.put(`/api/employees/${employeeId}/deduction-overrides/${year}/${month}`, {
        values: Object.fromEntries(DED_OVERRIDE_FIELDS.map(([k]) => [k, vals[k] === "" || vals[k] == null ? null : Number(vals[k])])),
        note,
      });
      setOpen(false); onChanged();
    } catch (e) { setMsg(e?.response?.data?.detail || "Could not save"); } finally { setBusy(false); }
  };
  const remove = async () => {
    setBusy(true); setMsg("");
    try { await api.delete(`/api/employees/${employeeId}/deduction-overrides/${year}/${month}`); setOpen(false); onChanged(); }
    catch (e) { setMsg(e?.response?.data?.detail || "Could not remove"); } finally { setBusy(false); }
  };
  return (
    <div className="mb-4 rounded-sm border border-ink/10 bg-manila/30 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-ink/70">
          {overridden.length ? `Manual deductions in force this month: ${overridden.map((k) => k.replace("ded_", "").toUpperCase()).join(", ")}.` : "Deductions are calculated automatically."}
        </p>
        {!open && <button type="button" onClick={openPanel} className="text-sm font-semibold text-jade-600 hover:underline">Edit deductions for this month</button>}
      </div>
      {open && (
        <div className="mt-3">
          <p className="text-xs text-ink/70 mb-2">Type an amount to replace the calculated figure for this month only. Leave a box blank to keep it calculated. A reason is required.</p>
          <div className="grid grid-cols-2 sm:grid-cols-6 gap-3 mb-3">
            {DED_OVERRIDE_FIELDS.map(([k, l]) => (
              <label key={k} className="text-xs font-semibold text-ink/70">{l}
                <input type="number" min="0" step="0.01" value={vals[k] ?? ""} placeholder={String(summary?.[k] ?? 0)}
                  onChange={(e) => setVals((v) => ({ ...v, [k]: e.target.value }))}
                  className="mt-1 w-full rounded-sm border border-ink/15 bg-paper px-3 py-2 text-sm font-nums font-normal text-ink focus:outline-none focus:ring-2 focus:ring-jade-500" />
              </label>
            ))}
          </div>
          <input aria-label="Reason" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Reason (required, e.g. Employee opted out of PF)"
            className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 mb-3" />
          {msg && <p className="text-sm text-rust-500 mb-2">{msg}</p>}
          <div className="flex gap-4 items-center">
            <button type="button" disabled={busy || !note.trim()} onClick={save} className="bg-jade-600 text-white px-[1.5em] py-[0.5em] rounded-sm text-sm font-semibold hover:bg-jade-700 disabled:opacity-50">Save for this month</button>
            {overridden.length > 0 && <button type="button" disabled={busy} onClick={remove} className="text-sm text-rust-500 hover:underline">Remove, go back to calculated</button>}
            <button type="button" onClick={() => setOpen(false)} className="text-sm text-ink/70 hover:underline">Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}

// Per-day attendance for the pay period shown above, editable by Accounts / anyone with disputes.manage. Saves through
// the same correction the Attendance Sheet uses, so hours, OT, late marks and the payslip all recompute from it.
const IST_TIME = (iso) => (iso ? new Date(iso).toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" }) : "");
function AttendanceEditPanel({ employeeId, summary, onChanged }) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const days = summary?.daily || [];
  const startEdit = (d) => {
    setMsg("");
    setEditing(d.date);
    setF({
      status: ["present", "absent", "half_day"].includes(d.status) ? d.status : "present",
      first_in: IST_TIME(d.first_in), last_out: IST_TIME(d.last_out), next_day: !!d.last_out_next_day, note: "",
    });
  };
  const save = async (d) => {
    setBusy(true); setMsg("");
    try {
      await api.put(`/api/attendance-overrides/${employeeId}`, {
        date: d.date, status_override: f.status,
        first_in: f.status === "present" && f.first_in ? f.first_in : null,
        last_out: f.status === "present" && f.last_out ? f.last_out : null,
        last_out_next_day: !!f.next_day, note: f.note || "Corrected from Employee Details",
        verification_source: "system_correction",
      });
      setEditing(null); onChanged();
    } catch (e) { setMsg(typeof e?.response?.data?.detail === "string" ? e.response.data.detail : "Could not save"); }
    finally { setBusy(false); }
  };
  const remove = async (d) => {
    setBusy(true); setMsg("");
    try { await api.delete(`/api/attendance-overrides/${employeeId}/${d.date}`); setEditing(null); onChanged(); }
    catch (e) { setMsg(e?.response?.data?.detail || "Could not remove"); } finally { setBusy(false); }
  };
  const inp = "rounded-sm border border-ink/15 bg-paper px-2 py-1 text-xs font-nums";
  return (
    <div className="mb-4 rounded-sm border border-ink/10 bg-manila/30 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-ink/70">Attendance for this pay period: check-in, check-out, hours, OT and leave for every day. Changing the times recalculates hours, OT and late marks.</p>
        <button type="button" onClick={() => setOpen(!open)} className="text-sm font-semibold text-jade-600 hover:underline">{open ? "Hide attendance" : "Edit attendance for this month"}</button>
      </div>
      {open && (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-xs tabular-nums">
            <thead className="text-left"><tr className="border-b border-ink/10">{["Date", "Status", "In", "Out", "Hours", "OT", "Leave", ""].map((h) => <th key={h} className="px-2 py-1.5 font-semibold text-ink/70">{h}</th>)}</tr></thead>
            <tbody>
              {days.map((d) => (
                <Fragment key={d.date}>
                  <tr className={`border-b border-ink/[0.06] ${d.corrected ? "bg-jade-50/40" : ""}`}>
                    <td className="px-2 py-1.5 font-nums">{d.date.slice(8, 10)}-{d.date.slice(5, 7)}</td>
                    <td className="px-2 py-1.5">{String(d.status || "").replace("_", " ")}{d.corrected ? " ✎" : ""}</td>
                    <td className="px-2 py-1.5 font-nums">{IST_TIME(d.first_in) || "—"}</td>
                    <td className="px-2 py-1.5 font-nums">{IST_TIME(d.last_out) || "—"}</td>
                    <td className="px-2 py-1.5 font-nums">{d.hours_worked ?? "—"}</td>
                    <td className="px-2 py-1.5 font-nums">{d.ot_hours || "—"}</td>
                    <td className="px-2 py-1.5">{d.leave_type ? String(d.leave_type).replace("_", " ") : ""}</td>
                    <td className="px-2 py-1.5 text-right"><button type="button" onClick={() => (editing === d.date ? setEditing(null) : startEdit(d))} className="font-semibold text-jade-600 hover:underline">Edit</button></td>
                  </tr>
                  {editing === d.date && (
                    <tr className="bg-paper"><td colSpan={8} className="px-2 py-3">
                      <div className="flex flex-wrap items-end gap-3">
                        <label>Day is <select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })} className={`${inp} block mt-1`}><option value="present">Present</option><option value="half_day">Half day</option><option value="absent">Absent</option></select></label>
                        {f.status === "present" && <>
                          <label>Check-in <input type="time" value={f.first_in} onChange={(e) => setF({ ...f, first_in: e.target.value })} className={`${inp} block mt-1`} /></label>
                          <label>Check-out <input type="time" value={f.last_out} onChange={(e) => setF({ ...f, last_out: e.target.value })} className={`${inp} block mt-1`} /></label>
                          <label className="flex items-center gap-1.5 pb-1"><input type="checkbox" checked={f.next_day} onChange={(e) => setF({ ...f, next_day: e.target.checked })} /> Out is after midnight</label>
                        </>}
                        <label className="flex-1 min-w-[10rem]">Reason <input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} className={`${inp} block mt-1 w-full`} /></label>
                        <button type="button" disabled={busy} onClick={() => save(d)} className="rounded-sm bg-jade-600 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">Save day</button>
                        {d.corrected && <button type="button" disabled={busy} onClick={() => remove(d)} className="rounded-sm border border-ink/20 px-3 py-1.5 text-xs font-semibold text-ink/70">Undo correction</button>}
                      </div>
                    </td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-ink/70">To give leave, use <Link to="/admin/leave-entry" className="text-jade-600 hover:underline">Leave entry</Link>. Leave days then show here and on the payslip. {msg && <span className="text-rust-500">{msg}</span>}</p>
        </div>
      )}
    </div>
  );
}

function EmployeePayslipBreakdown({ employeeId }) {
  const [year, setYear] = useState(today.getFullYear());
  const [month, setMonth] = useState(today.getMonth() + 1);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const { user: authUser, can } = useAuth();

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    api
      .get(`/api/payroll/${employeeId}`, { params: { year, month } })
      .then(({ data }) => {
        if (!cancelled) setSummary(data);
      })
      .catch((err) => {
        if (!cancelled) setError(err.response?.data?.detail || "Could not load this period’s payslip.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [employeeId, year, month, reload]);

  return (
    <div className="mt-8 pt-6 border-t border-ink/10">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-4">
        <h3 className="font-display text-lg text-ink">Payslip breakdown</h3>
        <MonthPicker year={year} month={month} onChange={(y, m) => { setYear(y); setMonth(m); }} />
      </div>
      {loading ? (
        <p className="text-sm text-ink/70"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>
      ) : error ? (
        <p className="text-sm text-rust-500">{error}</p>
      ) : (
        <>
          {authUser?.role === "accounts" && <DeductionOverridePanel employeeId={employeeId} year={year} month={month} summary={summary} onChanged={() => setReload((n) => n + 1)} />}
          {["14570", "14456", "jadehr", "nehal", "14591", "14271"].includes(String(authUser?.employee_code)) && <AttendanceEditPanel employeeId={employeeId} summary={summary} onChanged={() => setReload((n) => n + 1)} />}
          <PayslipDetail summary={summary} />
        </>
      )}
    </div>
  );
}

function SalaryStructureSection({ employeeId, dateOfJoining, canView, canEdit, pfApplicable, epsApplicable, pfGrossLimit, esicApplicable, ptApplicable, location, gender }) {
  const [list, setList] = useState([]);
  const [loadingList, setLoadingList] = useState(true);
  const [mode, setMode] = useState("list");
  const [record, setRecord] = useState(EMPTY_SALARY_STRUCTURE);
  const [recordId, setRecordId] = useState(null);
  const [subTab, setSubTab] = useState("manual");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const askConfirmSS = useConfirm();

  const removeStructure = async (row) => {
    if (!(await askConfirmSS(`Delete the salary structure effective ${formatFullDate(row.effective_date)}? This cannot be undone.`, { danger: true, confirmLabel: "Delete" }))) return;
    try {
      await api.delete(`/api/employees/${employeeId}/salary-structures/${row.id}`);
      setMode("list");
      loadList();
    } catch (err) {
      setError(err.response?.data?.detail || "Delete failed");
    }
  };

  const loadList = () => {
    setLoadingList(true);
    api.get(`/api/employees/${employeeId}/salary-structures`)
      .then(({ data }) => setList(data))
      .finally(() => setLoadingList(false));
  };

  useEffect(() => {
    if (canView) loadList();
  }, [employeeId, canView]);

  const openNew = () => {
    setRecord(EMPTY_SALARY_STRUCTURE);
    setRecordId(null);
    setSubTab("manual");
    setError("");
    setMode("edit");
  };

  const openExisting = (row) => {
    setRecord({ ...EMPTY_SALARY_STRUCTURE, ...row });
    setRecordId(row.id);
    setSubTab("manual");
    setError("");
    setMode("edit");
  };

  const setField = (k, v) => setRecord((r) => ({ ...r, [k]: v }));

  const save = async () => {
    setError("");
    if (dateOfJoining && record.effective_date < dateOfJoining) {
      setError("Effective Date must be on or after the Date of Joining.");
      return;
    }
    setSaving(true);
    try {
      if (recordId) {
        await api.put(`/api/employees/${employeeId}/salary-structures/${recordId}`, record);
      } else {
        await api.post(`/api/employees/${employeeId}/salary-structures`, record);
      }
      setMode("list");
      loadList();
    } catch (err) {
      setError(err.response?.data?.detail || "Save failed");
    } finally {
      setSaving(false);
    }
  };

  if (!canView) {
    return <p className="text-sm text-ink/70">Salary structure is managed by Accounts.</p>;
  }

  if (mode === "list") {
    return (
      <div>
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-4">
          <p className="text-xs text-ink/70">Versioned by effective date — each row is the <abbr className="acr">CTC</abbr> breakdown in effect from that date forward.</p>
          {canEdit && (
            <button
              type="button"
              onClick={openNew}
              className="flex items-center gap-1.5 bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-ledger-700 transition-colors flex-shrink-0"
            >
              <Plus size={14} /> Add salary structure
            </button>
          )}
        </div>
        {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mb-3">{error}</p>}
        {loadingList ? (
          <p className="text-sm text-ink/70"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>
        ) : list.length === 0 ? (
          <EmptyState title="No salary structure recorded yet" action={canEdit ? { label: "Add salary structure", onClick: openNew } : { label: "Back to employees", to: "/admin/employees" }}>Payroll cannot compute this employee until a structure is added.</EmptyState>
        ) : (
          <div className="bg-manila/30 rounded-sm overflow-hidden overflow-x-auto">
            <table className="w-full text-sm tabular-nums">
              <thead className="sticky top-0 z-10 bg-manila">
                <tr className="border-b border-ink/10 text-left">
                  <th className="px-3 py-2 text-xs font-semibold text-ink/70">Effective date</th>
                  <th className="px-3 py-2 text-xs font-semibold text-ink/70">Total earnings</th>
                  <th className="px-3 py-2 text-xs font-semibold text-ink/70">Net salary</th>
                  <th className="px-3 py-2 text-xs font-semibold text-ink/70"><abbr className="acr">CTC</abbr> Monthly</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {list.map((row) => (
                  <tr key={row.id} className="border-b border-ink/[0.06] last:border-0">
                    <td className="px-3 py-2.5 font-nums text-ink">{formatFullDate(row.effective_date)}</td>
                    <td className="px-3 py-2.5 font-nums text-ink/80">{formatINR(row.total_earnings)}</td>
                    <td className="px-3 py-2.5 font-nums text-ink/80">{formatINR(row.net_salary)}</td>
                    <td className="px-3 py-2.5 font-nums text-ink/80">{formatINR(row.ctc_monthly)}</td>
                    <td className="px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => openExisting(row)}
                        className="text-jade-600 hover:text-jade-700 hover:underline text-xs font-medium"
                      >
                        {canEdit ? "Edit" : "View"}
                      </button>
                      {canEdit && (
                        <button
                          type="button"
                          onClick={() => removeStructure(row)}
                          className="ml-4 text-rust-500 hover:underline text-xs font-medium"
                        >
                          Delete
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    );
  }

  const statutoryPreview = computeStatutoryPreview(record, { pfApplicable, epsApplicable, pfGrossLimit, esicApplicable, ptApplicable, location, gender });
  const displayRecord = { ...record, ...statutoryPreview };
  const summary = computeSalarySummary(displayRecord);

  return (
    <div>
      <button
        type="button"
        onClick={() => setMode("list")}
        className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink mb-4"
      >
        <ArrowLeft size={13} /> Back to Salary Structure list
      </button>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-6">
        <div>
          <label htmlFor="ss_effective_date" className="block text-xs font-semibold text-ink/70 mb-1.5">Effective date</label>
          <input
            id="ss_effective_date"
            type="date"
            disabled={!canEdit}
            className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm font-nums text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 disabled:opacity-50"
            value={record.effective_date}
            onChange={(e) => setField("effective_date", e.target.value)}
          />
          <p className="text-[11px] text-ink/65 mt-1">
            Should be on or after Joining Date{dateOfJoining ? ` (${formatFullDate(dateOfJoining)})` : ""}.
          </p>
        </div>
      </div>

      <div className="flex overflow-x-auto border-b border-ink/10 mb-5">
        {SS_TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={() => setSubTab(t.key)}
            className={`px-[1.5em] py-[0.625em] leading-tight text-xs font-semibold whitespace-nowrap border-b-2 transition-colors ${
              subTab === t.key ? "border-jade-500 text-ink" : "border-transparent text-ink/70 hover:text-ink/70"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {SS_TABS.filter((t) => t.key === subTab).map((t) => (
        <LineItemTable key={t.key} fields={t.fields} form={displayRecord} editing={canEdit} onChange={setField} />
      ))}

      <div className="grid grid-cols-2 sm:grid-cols-3 gap-4 mt-6 p-4 bg-manila/30 rounded-sm">
        <div>
          <p className="text-[11px] text-ink/70">Total earnings</p>
          <p className="font-nums text-ink font-semibold">{formatINR(summary.totalEarnings)}</p>
        </div>
        <div>
          <p className="text-[11px] text-ink/70">Total deductions</p>
          <p className="font-nums text-ink font-semibold">{formatINR(summary.totalDeductions)}</p>
        </div>
        <div>
          <p className="text-[11px] text-ink/70">Net salary</p>
          <p className="font-nums text-ink font-semibold">{formatINR(summary.netSalary)}</p>
        </div>
        <div>
          <p className="text-[11px] text-ink/70"><abbr className="acr">CTC</abbr> Monthly</p>
          <p className="font-nums text-ink font-semibold">{formatINR(summary.ctcMonthly)}</p>
        </div>
        <div>
          <p className="text-[11px] text-ink/70"><abbr className="acr">CTC</abbr> Yearly</p>
          <p className="font-nums text-ink font-semibold">{formatINR(summary.ctcYearly)}</p>
        </div>
      </div>

      <div className="mt-5">
        <label htmlFor="salary_remarks" className="block text-xs font-semibold text-ink/70 mb-1.5">Salary remarks</label>
        <textarea
          id="salary_remarks"
          disabled={!canEdit}
          className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 disabled:opacity-50 min-h-[70px]"
          value={record.salary_remarks}
          onChange={(e) => setField("salary_remarks", e.target.value)}
        />
      </div>

      {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mt-4">{error}</p>}

      {canEdit && (
        <div className="flex justify-end gap-4 mt-5">
          {recordId && (
            <button type="button" onClick={() => removeStructure({ id: recordId, effective_date: record.effective_date })} className="mr-auto text-sm text-rust-500 hover:underline px-4 py-2.5">Delete</button>
          )}
          <button type="button" onClick={() => setMode("list")} className="text-sm text-ink/70 hover:text-ink px-4 py-2.5">Cancel</button>
          <button
            type="button"
            onClick={save}
            disabled={saving}
            className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50 transition-colors"
          >
            {saving ? "Saving…" : "Save salary structure"}
          </button>
        </div>
      )}
    </div>
  );
}

// Salary hold is set automatically by the unapproved-absence scan (see
// routers/payroll.py's absence_hold_scan) and only ever cleared by hand —
// returning to work never lifts it on its own. Gated on salary.edit rather
// than employees.manage: it's a pay decision.
function SalaryHoldBanner({ employeeId, form, canEditSalary, onChanged }) {
  const confirm = useConfirm();
  const [busy, setBusy] = useState(false);
  if (!form.salary_hold) return null;

  const release = async () => {
    if (!(await confirm("Release this salary hold? Payroll will treat this employee normally again.", { confirmLabel: "Release hold" }))) return;
    setBusy(true);
    try {
      await api.put(`/api/employees/${employeeId}/salary-hold`, { salary_hold: false, reason: "" });
      onChanged();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="bg-rust-50 border-l-4 border-rust-500 px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
      <div>
        <p className="text-sm font-semibold text-rust-500">Salary on hold</p>
        <p className="text-xs text-ink/70 mt-0.5">
          {form.salary_hold_reason || "No reason recorded."}
          {form.salary_hold_since && ` — since ${form.salary_hold_since}`}
        </p>
      </div>
      {canEditSalary && (
        <button
          type="button"
          onClick={release}
          disabled={busy}
          className="bg-paper border border-ink/15 text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:border-jade-500 disabled:opacity-50 transition-colors whitespace-nowrap self-start sm:self-auto"
        >
          {busy ? "Releasing…" : "Release hold"}
        </button>
      )}
    </div>
  );
}

function InitiateExitModal({ employeeId, onClose, onCreated }) {
  const [resignationDate, setResignationDate] = useState("");
  const [lastWorkingDay, setLastWorkingDay] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const { data } = await api.post("/api/exit-records", {
        employee_id: employeeId, resignation_date: resignationDate, last_working_day: lastWorkingDay,
      });
      onCreated(data.id);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not initiate exit");
    } finally {
      setBusy(false);
    }
  };

  const inputCls = "w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";

  return (
    <div className="fixed inset-0 bg-ledger-900/60 flex items-center justify-center px-4 z-50">
      <div className="bg-paper rounded-sm shadow-stamp w-full max-w-md p-6 border-t-4 border-jade-500">
        <p className="font-display text-lg text-ink mb-1.5">Initiate exit</p>
        <p className="text-xs text-ink/70 mb-5">Starts the departmental clearance checklist and exit interview, and sets this employee to “On Notice”.</p>
        <form onSubmit={submit} className="space-y-4">
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label htmlFor="ed_resignation_date" className="block text-xs font-semibold text-ink/70 mb-1.5">Resignation date</label>
              <input id="ed_resignation_date" type="date" required className={`${inputCls} font-nums`} value={resignationDate} onChange={(e) => setResignationDate(e.target.value)} />
            </div>
            <div>
              <label htmlFor="ed_last_working_day" className="block text-xs font-semibold text-ink/70 mb-1.5">Last working day</label>
              <input id="ed_last_working_day" type="date" required className={`${inputCls} font-nums`} value={lastWorkingDay} onChange={(e) => setLastWorkingDay(e.target.value)} />
            </div>
          </div>
          {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5">{error}</p>}
          <div className="flex justify-end gap-4 pt-1">
            <button type="button" onClick={onClose} className="text-sm text-ink/70 hover:text-ink px-2">Cancel</button>
            <button type="submit" disabled={busy} className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50 transition-colors">
              {busy ? "Starting…" : "Start exit process"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

function KycDocumentRow({ employeeId, label, docType, url, canManage, onUploaded }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const upload = async (file) => {
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const content_base64 = await fileToBase64(file);
      const { data } = await api.post(`/api/employees/${employeeId}/documents/upload`, {
        filename: file.name, content_base64, content_type: file.type || "application/octet-stream", doc_type: docType,
      });
      onUploaded(data);
    } catch (err) {
      setError(err.response?.data?.detail || "Upload failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex items-center justify-between gap-4 py-2 border-b border-ink/[0.06] last:border-0">
      <div>
        <p className="text-sm text-ink font-medium">{label}</p>
        {url ? (
          <a href={url} target="_blank" rel="noreferrer" className="text-xs text-jade-600 hover:underline">View uploaded document</a>
        ) : (
          <p className="text-xs text-ink/50">Not uploaded yet</p>
        )}
        {error && <p className="text-xs text-rust-500 mt-0.5">{error}</p>}
      </div>
      {canManage && (
        <label className="flex items-center gap-1.5 bg-paper border border-ink/15 text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:border-jade-500 cursor-pointer transition-colors whitespace-nowrap">
          {busy ? "Uploading…" : url ? "Replace" : "Upload"}
          <input type="file" accept="image/*,.pdf" className="hidden" disabled={busy} onChange={(e) => upload(e.target.files?.[0])} />
        </label>
      )}
    </div>
  );
}

function KycDocumentsSection({ employeeId, aadharUrl, panUrl, canManage, canViewSalary, onUploaded }) {
  if (!canViewSalary) return null; // same gate as the aadhar_no/pan_no numbers themselves
  return (
    <div className="mt-6">
      <p className="text-xs font-semibold text-ink/70 mb-2"><abbr className="acr">KYC</abbr> Documents</p>
      <p className="text-xs text-ink/70 mb-3">Stored centrally, not on a local computer — visible only to Accounts/<abbr className="acr">HR</abbr> with salary access, or the employee themselves.</p>
      <div className="bg-manila/30 rounded-sm px-4">
        <KycDocumentRow employeeId={employeeId} label="Aadhaar Card" docType="aadhar" url={aadharUrl} canManage={canManage} onUploaded={onUploaded} />
        <KycDocumentRow employeeId={employeeId} label="PAN Card" docType="pan" url={panUrl} canManage={canManage} onUploaded={onUploaded} />
      </div>
    </div>
  );
}

export default function EmployeeDetails() {
  const { id } = useParams();
  const isNew = !id;
  const navigate = useNavigate();
  const { user, can } = useAuth();
  const canManage = can("employees.manage");
  // Deliberately broader than canManage: lets a policy.manage-only login
  // (Nimit, Rushikesh) reset a password without unlocking full record
  // editing (name/department/designation/active-status stay employees.manage-only).
  const canResetPassword = can("employees.manage", "policy.manage");
  // salary.edit deliberately does NOT imply salary.view — HR can be granted
  // the ability to set salary figures without being able to see anyone's
  // existing pay (see backend/routers/employees.py's _sanitize).
  const canViewSalary = can("salary.view");
  const canEditSalary = can("salary.edit");
  const canAssignRole = can("roles.manage");
  // Separate permission from salary.view — gates GET /api/payroll/{id} on
  // the backend (routers/payroll.py's payroll_for_employee), so someone with
  // salary.view but not payroll.view still sees the raw Basic/HRA fields
  // above but not the computed payslip breakdown.
  const canViewPayroll = can("payroll.view");

  const [form, setForm] = useState(EMPTY_FORM);
  const [mode, setMode] = useState(isNew ? "edit" : "view");
  const [showPasswordReset, setShowPasswordReset] = useState(false);
  const [showAddArrear, setShowAddArrear] = useState(false);
  const [showInitiateExit, setShowInitiateExit] = useState(false);
  const [activeTab, setActiveTab] = useState("personal");
  const [loading, setLoading] = useState(!isNew);
  const [saving, setSaving] = useState(false);
  const [createdInfo, setCreatedInfo] = useState(null);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState("");
  const askConfirm = useConfirm();
  const [employeesList, setEmployeesList] = useState([]);
  // Falls back to the 4 slots always registered in payroll.py until this
  // loads, so the field never renders empty.
  const [timeSlotOptions, setTimeSlotOptions] = useState([
    "10:00 AM – 6:30 PM", "10:00 AM – 7:00 PM", "11:00 AM – 8:00 PM", "Flexible", "Intern (10:00 AM – 6:00 PM)",
  ]);

  useEffect(() => {
    api.get("/api/employees", { params: { lite: true } }).then(({ data }) => {
      setEmployeesList(
        data
          .filter((e) => e.is_active)
          .map((e) => ({ id: e.id, employee_code: e.employee_code, name: `${e.first_name} ${e.last_name || ""}`.trim() }))
          .sort((a, b) => a.name.localeCompare(b.name)),
      );
    });
  }, [canManage]);

  useEffect(() => {
    api.get("/api/time-slots").then(({ data }) => {
      const labels = data.map((t) => t.label);
      // "Flexible" has no shift start to register (graded on hours, not
      // arrival) so it isn't in hr_time_slots — keep it in the option list.
      setTimeSlotOptions([...labels, "Flexible"]);
    }).catch(() => {});
  }, []);

  const load = () => {
    setLoading(true);
    setError("");
    Promise.all([
      api.get(`/api/employees/${id}`),
      api.get(`/api/employees/${id}/profile`),
    ])
      .then(([coreRes, profileRes]) => {
        const { udfs, employee_id, ...profileFields } = profileRes.data;
        setForm({
          ...EMPTY_FORM,
          ...coreRes.data,
          ...profileFields,
          date_of_joining: coreRes.data.date_of_joining || "",
          password: "",
          udfs: udfs || [],
        });
      })
      .catch((err) => setError(err.response?.data?.detail || "Could not load employee"))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    setFlash("");
    if (isNew) {
      setForm(EMPTY_FORM);
      setMode("edit");
      setActiveTab("personal");
    } else {
      setMode("view");
      load();
    }
  }, [id]);

  const setField = (key, value) => setForm((f) => ({ ...f, [key]: value }));

  const save = async (andThen) => {
    setError("");
    if (isNew && !form.first_name.trim()) {
      setError("First Name is required. Leave Employee Code and Password blank to auto-assign them.");
      return;
    }
    if (!form.first_name.trim()) {
      setError("First Name is required.");
      return;
    }
    setSaving(true);
    try {
      const corePayload = Object.fromEntries(
        Object.keys(EMPTY_CORE).map((k) => [k, form[k]]),
      );
      if (!corePayload.password) delete corePayload.password;
      if (corePayload.date_of_joining === "") corePayload.date_of_joining = null;
      if (corePayload.standard_working_days_per_month === "") corePayload.standard_working_days_per_month = null;
      delete corePayload.is_active;
      // Without salary.view the salary fields were never loaded (they stay 0 in the form), so never send them on an
      // edit: that used to wipe the employee's Basic/HRA/... while the Salary Structure still had the real pay.
      if (!isNew && !canViewSalary) for (const k of ["basic", "hra", "conveyance", "other_allowance", "monthly_bonus", "retention", "incentive", "standing_loan_emi"]) delete corePayload[k];

      const buildProfilePayload = () => {
        const profilePayload = Object.fromEntries(PROFILE_KEYS.map((k) => [k, form[k]]));
        for (const dateKey of DATE_KEYS) {
          if (dateKey in profilePayload && !profilePayload[dateKey]) profilePayload[dateKey] = null;
        }
        // An emptied number box is "not set", not "" (which the server used to reject, failing the whole save).
        for (const k of NUMBER_KEYS) if (k in profilePayload && profilePayload[k] === "") profilePayload[k] = null;
        profilePayload.udfs = (form.udfs || []).filter((u) => u.udf_name || u.udf_value);
        return profilePayload;
      };

      let employeeId = id;
      if (isNew) {
        // The profile PUT needs the id the POST returns — must stay sequential.
        const { data } = await api.post("/api/employees", corePayload);
        employeeId = data.id;
        await api.put(`/api/employees/${employeeId}/profile`, buildProfilePayload());
        // Show the one-time password in a dialog (not window.alert) so it can be copied; leave after it is dismissed.
        setCreatedInfo({ code: data.employee_code, password: data.generated_password || "", employeeId, andThen });
        return;
      } else {
        // Both PUTs target an already-known id and don't depend on each
        // other's result — run them concurrently instead of one after another.
        const { employee_code, ...updates } = corePayload;
        await Promise.all([
          api.put(`/api/employees/${employeeId}`, updates),
          api.put(`/api/employees/${employeeId}/profile`, buildProfilePayload()),
        ]);
      }

      afterSave(employeeId, andThen);
    } catch (err) {
      setError(err.response?.data?.detail || "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const afterSave = (employeeId, andThen) => {
    if (andThen === "list") {
      navigate("/admin/employees");
    } else if (andThen === "new") {
      navigate("/admin/employees/new");
    } else {
      navigate(`/admin/employees/${employeeId}`, { replace: true });
      if (employeeId === id) {
        setMode("view");
        setFlash(`Saved changes to ${`${form.first_name} ${form.last_name || ""}`.trim()}’s record.`);
        load();
      }
    }
  };

  const cancel = () => {
    if (isNew) {
      navigate("/admin/employees");
    } else {
      setMode("view");
      load();
    }
  };

  const deleteEmployee = async () => {
    if (!(await askConfirm("Deactivate this employee? Their attendance/payroll history is kept — this does not erase their record.", { danger: true, confirmLabel: "Deactivate" }))) return;
    await api.delete(`/api/employees/${id}`);
    navigate("/admin/employees");
  };

  const reactivateEmployee = async () => {
    if (!(await askConfirm("Reactivate this employee? They’ll be able to log in again and show up as an active employee.", { confirmLabel: "Reactivate" }))) return;
    await api.put(`/api/employees/${id}/reactivate`);
    setField("is_active", true);
    setFlash("Reactivated. They can log in again and count as active.");
    load();
  };

  const editing = mode === "edit" || mode === "create" || isNew;

  const tabs = [
    ...SECTIONS.map((s) => ({ key: s.key, label: s.label })),
    { key: "udf", label: "User Defined Fields" },
    { key: "salary", label: "Salary" },
    ...(isNew ? [] : [{ key: "salary_structure", label: "Salary Structure" }]),
  ];

  if (loading) {
    return <p className="text-ink/70">Loading ledger…</p>;
  }

  if (error && !isNew && !form.employee_code) {
    return (
      <div>
        <Link to="/admin/employees" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink mb-3 transition-colors">
          <ArrowLeft size={13} /> Back to employees
        </Link>
        <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5">{error}</p>
      </div>
    );
  }

  return (
    <div className="max-w-5xl">
      {createdInfo && (
        <div role="dialog" aria-modal="true" aria-label="Employee created" className="fixed inset-0 z-50 flex items-center justify-center bg-ink/50 p-4">
          <div className="w-full max-w-md rounded-sm bg-paper p-6 shadow-card">
            <h3 className="font-display text-xl text-ink">Employee created</h3>
            <p className="mt-3 text-sm text-ink/80">Employee ID: <strong className="font-nums">{createdInfo.code}</strong></p>
            {createdInfo.password && (
              <>
                <p className="mt-2 text-sm text-ink/80">Temporary password:</p>
                <div className="mt-1 flex items-center gap-2">
                  <code className="flex-1 select-all rounded-sm bg-ink/5 px-3 py-2 font-nums text-sm">{createdInfo.password}</code>
                  <button type="button" onClick={() => navigator.clipboard?.writeText(createdInfo.password)} className="rounded-sm border border-ink/15 px-3 py-2 text-xs font-semibold hover:border-jade-500">Copy</button>
                </div>
                <p className="mt-2 text-xs text-ink/70">Note it down now; it is not shown again.</p>
              </>
            )}
            <button
              type="button" autoFocus
              onClick={() => { const c = createdInfo; setCreatedInfo(null); afterSave(c.employeeId, c.andThen); }}
              className="mt-5 w-full rounded-sm bg-ledger-800 px-4 py-2 text-sm font-semibold text-manila"
            >Done</button>
          </div>
        </div>
      )}
      <Link to="/admin/employees" className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink mb-3 transition-colors">
        <ArrowLeft size={13} /> Back to employees
      </Link>

      {flash && !editing && (
        <p role="status" className="rise-in flex items-center justify-between gap-4 mb-3 rounded-sm border-l-2 border-jade-500 bg-jade-500/10 px-4 py-2.5 text-sm text-jade-700">
          <span className="flex items-center gap-2"><CheckCircle2 size={15} className="flex-shrink-0" /> {flash}</span>
          <button type="button" onClick={() => setFlash("")} aria-label="Dismiss" className="text-ink/50 hover:text-ink"><X size={14} /></button>
        </p>
      )}
      <div className="bg-paper rounded-sm shadow-card border-t-4 border-jade-500 overflow-hidden">
        {/* Header: identity + account fields, always visible regardless of active tab */}
        <div className="p-7 border-b border-ink/10">
          {editing ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label htmlFor="employee_code" className="block text-xs font-semibold text-ink/70 mb-1.5">Employee Code (biometric ID)</label>
                <input
                  id="employee_code"
                  className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm font-nums text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 disabled:opacity-50 disabled:bg-ink/5"
                  value={form.employee_code}
                  disabled={!isNew}
                  placeholder={isNew ? "Leave blank to auto-assign the next free ID" : ""}
                  onChange={(e) => setField("employee_code", e.target.value)}
                />
              </div>
              <div>
                <label htmlFor="password" className="block text-xs font-semibold text-ink/70 mb-1.5">
                  {isNew ? "Password" : "Reset Password (leave blank to keep)"}
                </label>
                <input
                  id="password"
                  type="password"
                  className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
                  value={form.password}
                  placeholder={isNew ? "Leave blank to auto-generate" : ""}
                  onChange={(e) => setField("password", e.target.value)}
                />
              </div>
              <div>
                <label htmlFor="first_name" className="block text-xs font-semibold text-ink/70 mb-1.5">First name</label>
                <input
                  id="first_name"
                  className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
                  value={form.first_name}
                  required
                  onChange={(e) => setField("first_name", e.target.value)}
                />
              </div>
              <div>
                <label htmlFor="last_name" className="block text-xs font-semibold text-ink/70 mb-1.5">Last name</label>
                <input
                  id="last_name"
                  className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
                  value={form.last_name}
                  onChange={(e) => setField("last_name", e.target.value)}
                />
              </div>
            </div>
          ) : (
            <div className="flex items-center justify-between gap-4">
              <div>
                <h2 className="font-display text-2xl text-ink">{form.first_name} {form.last_name}</h2>
                <p className="text-xs text-ink/70 mt-0.5">
                  <span className="font-nums">{form.employee_code}</span>
                  {[form.designation, form.department, form.location].filter(Boolean).map((v) => <span key={v}> · {v}</span>)}
                </p>
              </div>
              <div className="flex items-center gap-4">
                {canEditSalary && !isNew && (
                  <button
                    type="button"
                    onClick={() => setShowAddArrear(true)}
                    className="flex items-center gap-1.5 text-sm text-ochre-700 hover:text-ochre-800 hover:underline whitespace-nowrap"
                  >
                    <Plus size={14} /> Add arrear
                  </button>
                )}
                <StampBadge status={form.is_active ? "active" : "inactive"}>
                  {form.is_active ? "Working" : "Inactive"}
                </StampBadge>
              </div>
            </div>
          )}
        </div>

        {!isNew && (
          <SalaryHoldBanner
            employeeId={id}
            form={form}
            canEditSalary={canEditSalary}
            onChanged={load}
          />
        )}

        {/* Tabs */}
        <div className="flex overflow-x-auto border-b border-ink/10 bg-manila/20">
          {tabs.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => setActiveTab(t.key)}
              className={`px-[1.5em] py-[0.625em] leading-tight text-xs font-semibold whitespace-nowrap border-b-2 transition-colors ${
                activeTab === t.key
                  ? "border-jade-500 text-ink"
                  : "border-transparent text-ink/70 hover:text-ink/70"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="p-7">
          {SECTIONS.filter((s) => s.key === activeTab).map((section) => (
            <div key={section.key}>
              {section.groups.map((group, i) => {
                if (group.fields.some((f) => f.t === "role")) {
                  return (
                    <div key={i}>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-5">
                        {group.fields.map((field) => {
                          if (SENSITIVE_OFFICIAL_KEYS.has(field.k) && !canViewSalary) {
                            return null;
                          }
                          if (field.k === "flexible_reference_time_slot" && form.time_slot !== "Flexible") {
                            return null;
                          }
                          if (field.t === "role") {
                            return (
                              <div key={field.k}>
                                <label htmlFor={field.k} className="block text-xs font-semibold text-ink/70 mb-1.5">{field.l}</label>
                                {editing && canAssignRole ? (
                                  <select
                                    id={field.k}
                                    className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
                                    value={form.role}
                                    onChange={(e) => setField("role", e.target.value)}
                                  >
                                    {Object.entries(ROLE_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                                  </select>
                                ) : (
                                  <p className="text-sm text-ink font-medium">{ROLE_LABELS[form.role] || form.role}</p>
                                )}
                                {editing && !canAssignRole && (
                                  <p className="text-[11px] text-ink/65 mt-1">You don’t have permission to change this — ask Accounts for access.</p>
                                )}
                              </div>
                            );
                          }
                          if (field.t === "weekday") {
                            return (
                              <div key={field.k}>
                                <label htmlFor={field.k} className="block text-xs font-semibold text-ink/70 mb-1.5">{field.l}</label>
                                {editing ? (
                                  <select
                                    id={field.k}
                                    className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
                                    value={form.weekly_off_day}
                                    onChange={(e) => setField("weekly_off_day", Number(e.target.value))}
                                  >
                                    {DAY_NAMES.map((name, idx) => <option key={idx} value={idx}>{name}</option>)}
                                  </select>
                                ) : (
                                  <p className="text-sm text-ink font-medium">{DAY_NAMES[form.weekly_off_day]}</p>
                                )}
                              </div>
                            );
                          }
                          if (field.t === "approver") {
                            const current = employeesList.find((e) => e.id === form[field.k]);
                            return (
                              <div key={field.k}>
                                <label htmlFor={field.k} className="block text-xs font-semibold text-ink/70 mb-1.5">{field.l}</label>
                                {editing ? (
                                  <select
                                    id={field.k}
                                    className="w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
                                    value={form[field.k] || ""}
                                    onChange={(e) => setField(field.k, e.target.value)}
                                  >
                                    <option value="">— None —</option>
                                    {employeesList.map((e) => (
                                      <option key={e.id} value={e.id}>{e.name} ({e.employee_code})</option>
                                    ))}
                                  </select>
                                ) : (
                                  <p className="text-sm text-ink font-medium">{current ? `${current.name} (${current.employee_code})` : "—"}</p>
                                )}
                              </div>
                            );
                          }
                          return (
                            <Field
                              key={field.k}
                              field={
                                field.k === "time_slot" ? { ...field, options: timeSlotOptions }
                                : field.k === "flexible_reference_time_slot" ? { ...field, options: timeSlotOptions.filter((o) => o !== "Flexible") }
                                : field
                              }
                              value={form[field.k]}
                              editing={editing}
                              onChange={(v) => setField(field.k, v)}
                            />
                          );
                        })}
                      </div>
                    </div>
                  );
                }
                return <Group key={i} group={group} form={form} editing={editing} onFieldChange={setField} />;
              })}
            </div>
          ))}

          {activeTab === "official" && !isNew && canManage && (
            <ShiftTimingEditor
              employeeId={id}
              currentSlot={form.time_slot}
              onSaved={(label) => {
                setField("time_slot", label);
                setTimeSlotOptions((opts) => (opts.includes(label) ? opts : [label, ...opts]));
              }}
            />
          )}

          {activeTab === "personal" && !isNew && (
            <KycDocumentsSection
              employeeId={id}
              aadharUrl={form.aadhar_card_url}
              panUrl={form.pan_card_url}
              canManage={canManage}
              canViewSalary={canViewSalary}
              onUploaded={(data) => {
                const field = data.path.includes("/aadhar_") ? "aadhar_card_url" : "pan_card_url";
                setField(field, data.url);
              }}
            />
          )}

          {activeTab === "udf" && (
            <UDFSection udfs={form.udfs} editing={editing} onChange={(udfs) => setField("udfs", udfs)} />
          )}

          {activeTab === "salary" && (
            canViewSalary ? (
              <div>
                <p className="text-xs text-ink/70 mb-5">Used for <abbr className="acr">OT</abbr> calc: Total Salary = Basic + HRA + Conveyance, divided across days/hours in the month.</p>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                  <Field field={{ k: "basic", l: "Basic", t: "number" }} value={form.basic} editing={editing && canEditSalary} onChange={(v) => setField("basic", v)} />
                  <Field field={{ k: "hra", l: "HRA", t: "number" }} value={form.hra} editing={editing && canEditSalary} onChange={(v) => setField("hra", v)} />
                  <Field field={{ k: "conveyance", l: "Conveyance", t: "number" }} value={form.conveyance} editing={editing && canEditSalary} onChange={(v) => setField("conveyance", v)} />
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mt-5">
                  <Field field={{ k: "other_allowance", l: "Other Allowance", t: "number" }} value={form.other_allowance} editing={editing && canEditSalary} onChange={(v) => setField("other_allowance", v)} />
                  <Field field={{ k: "standard_hours_per_day", l: "Standard Hours / Day", t: "number" }} value={form.standard_hours_per_day} editing={editing && canEditSalary} onChange={(v) => setField("standard_hours_per_day", v)} />
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mt-5">
                  <Field field={{ k: "monthly_bonus", l: "Monthly Bonus", t: "number" }} value={form.monthly_bonus} editing={editing && canEditSalary} onChange={(v) => setField("monthly_bonus", v)} />
                  <Field field={{ k: "retention", l: "Retention", t: "number" }} value={form.retention} editing={editing && canEditSalary} onChange={(v) => setField("retention", v)} />
                  <Field field={{ k: "incentive", l: "Incentive", t: "number" }} value={form.incentive} editing={editing && canEditSalary} onChange={(v) => setField("incentive", v)} />
                  <Field
                    field={{ k: "standing_loan_emi", l: "Standing Loan EMI", t: "number", hint: "Fixed monthly deduction, every period, regardless of attendance — until changed back to 0" }}
                    value={form.standing_loan_emi} editing={editing && canEditSalary} onChange={(v) => setField("standing_loan_emi", v)}
                  />
                </div>
                {!isNew && (canViewPayroll ? (
                  <EmployeePayslipBreakdown employeeId={id} />
                ) : (
                  <p className="text-xs text-ink/70 mt-8 pt-6 border-t border-ink/10">
                    Ask Accounts for Payroll access to see this period’s computed payslip breakdown.
                  </p>
                ))}
              </div>
            ) : (
              <p className="text-sm text-ink/70">Salary structure is managed by Accounts.</p>
            )
          )}

          {activeTab === "salary_structure" && !isNew && (
            <SalaryStructureSection
              employeeId={id}
              dateOfJoining={form.date_of_joining}
              canView={canViewSalary}
              canEdit={canEditSalary}
              pfApplicable={form.pf_applicable}
              epsApplicable={form.eps_applicable}
              pfGrossLimit={form.pf_gross_limit}
              esicApplicable={form.esic_applicable}
              ptApplicable={form.pt_applicable}
              location={form.location}
              gender={form.gender}
            />
          )}
        </div>

        {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mx-7 mb-4">{error}</p>}

        {/* Action bar */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 px-5 sm:px-7 py-5 border-t border-ink/10 bg-manila/20">
          <div className="flex flex-wrap items-center gap-5">
            {!editing && canManage && (
              form.is_active ? (
                <button type="button" onClick={deleteEmployee} className="flex items-center gap-1.5 text-sm text-rust-500 hover:text-rust-600 hover:underline">
                  <Trash2 size={14} /> Deactivate
                </button>
              ) : (
                <button type="button" onClick={reactivateEmployee} className="flex items-center gap-1.5 text-sm text-jade-600 hover:text-jade-700 hover:underline">
                  <RotateCcw size={14} /> Reactivate
                </button>
              )
            )}
            {!isNew && !editing && can("exit.manage") && form.employee_status !== "Exited" && (
              <button
                type="button"
                onClick={() => setShowInitiateExit(true)}
                className="flex items-center gap-1.5 text-sm text-ochre-700 hover:text-ochre-800 hover:underline"
              >
                <LogOut size={14} /> Initiate exit
              </button>
            )}
            {/* Intern is available on a brand-new employee too, so people can be added as interns without any onboarding form. */}
            <label className={`flex items-center gap-2 text-sm text-ink ${editing ? "cursor-pointer" : "opacity-70"}`}>
              <input
                type="checkbox"
                checked={!!form.is_intern}
                disabled={!editing}
                onChange={(e) => {
                  setField("is_intern", e.target.checked);
                  // Ticking Intern on someone with no shift yet gives them the intern shift (10-6:30); they can still change it under Time Slot.
                  if (e.target.checked && !form.time_slot) setField("time_slot", "10:00 AM – 6:30 PM");
                }}
                className="rounded border-ink/30 text-jade-600 focus:ring-jade-500"
              />
              Intern
            </label>
            {!isNew && (
              <>
                <label className={`flex items-center gap-2 text-sm text-ink ${editing ? "cursor-pointer" : "opacity-70"}`}>
                  <input
                    type="checkbox"
                    checked={form.ot_applicable !== false}
                    disabled={!editing}
                    onChange={(e) => setField("ot_applicable", e.target.checked)}
                    className="rounded border-ink/30 text-jade-600 focus:ring-jade-500"
                  />
                  OT Applicable
                </label>
                <label className={`flex items-center gap-2 text-sm text-ink ${editing ? "cursor-pointer" : "opacity-70"}`}>
                  <input
                    type="checkbox"
                    checked={!!form.ot_ceiling_exempt}
                    disabled={!editing || form.ot_applicable === false}
                    onChange={(e) => setField("ot_ceiling_exempt", e.target.checked)}
                    className="rounded border-ink/30 text-jade-600 focus:ring-jade-500"
                  />
                  Pay OT even above ₹25,000
                </label>
                <p className="basis-full text-[11px] text-ink/70">
                  Company policy: OT is only paid when Basic + HRA + Conveyance is ₹25,000 or less. Tick "Pay OT even above ₹25,000" to switch OT on for this person regardless of their gross (OT Applicable must also be on). OT is then worked out for every day in the period being calculated.
                </p>
              </>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-4">
            {!editing ? (
              <>
                <Link to="/admin/employees" className="text-sm text-ink/70 hover:text-ink px-4 py-2.5">Back</Link>
                {!isNew && canResetPassword && (
                  <button
                    type="button"
                    onClick={() => setShowPasswordReset(true)}
                    className="flex items-center gap-2 bg-paper border border-ink/15 text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:border-jade-500 transition-colors"
                  >
                    <KeyRound size={14} /> Reset password
                  </button>
                )}
                {canManage && (
                  <button
                    type="button"
                    onClick={() => setMode("edit")}
                    className="flex items-center gap-2 bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 transition-colors"
                  >
                    <Pencil size={14} /> Edit
                  </button>
                )}
              </>
            ) : (
              <>
                <button type="button" onClick={cancel} className="text-sm text-ink/70 hover:text-ink px-4 py-2.5">Cancel</button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => save("list")}
                  className="bg-paper border border-ink/15 text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:border-jade-500 disabled:opacity-50 transition-colors"
                >
                  Save and go to list
                </button>
                {isNew && (
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => save("new")}
                    className="bg-paper border border-ink/15 text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:border-jade-500 disabled:opacity-50 transition-colors"
                  >
                    Save and add another
                  </button>
                )}
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => save("stay")}
                  className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50 transition-colors"
                >
                  {saving ? "Saving…" : isNew ? "Save employee" : "Save changes"}
                </button>
              </>
            )}
          </div>
        </div>
      </div>

      {showPasswordReset && (
        <PasswordResetModal
          employeeId={id}
          employeeName={`${form.first_name} ${form.last_name || ""}`.trim()}
          onClose={() => setShowPasswordReset(false)}
          onDone={() => setShowPasswordReset(false)}
        />
      )}

      {showAddArrear && (
        <AddArrearModal
          employee={{ id, name: `${form.first_name} ${form.last_name || ""}`.trim() }}
          onClose={() => setShowAddArrear(false)}
          onSaved={() => setShowAddArrear(false)}
        />
      )}

      {showInitiateExit && (
        <InitiateExitModal
          employeeId={id}
          onClose={() => setShowInitiateExit(false)}
          onCreated={(exitId) => navigate(`/admin/exit/${exitId}`)}
        />
      )}
    </div>
  );
}
