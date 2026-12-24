import { lazy, Suspense, useEffect, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";

import { AuthProvider, useAuth } from "./lib/auth.jsx";
import RequestsWindowBanner from "./components/RequestsWindowBanner.jsx";
import { canSeeHrTasks } from "./lib/hrTasksAccess.js";
import api from "./lib/api.js";
import MatrixLoader from "./components/MatrixLoader.jsx";
import CelebrationPopup from "./components/CelebrationPopup.jsx";
import TrainingPopup from "./components/TrainingPopup.jsx";
import BillGuidePopup from "./components/BillGuide.jsx";
import ManagerAppPrompt from "./components/ManagerAppPrompt.jsx";
import SafeBoundary from "./components/SafeBoundary.jsx";
import Login from "./pages/Login.jsx";
import { ForgotPassword, ResetPassword } from "./pages/PasswordRecovery.jsx";
import Onboarding from "./pages/Onboarding.jsx";
import InvoiceSubmit from "./pages/InvoiceSubmit.jsx";
import InvoiceSignoff from "./pages/InvoiceSignoff.jsx";
import Setup from "./pages/Setup.jsx";
import ExitInterviewModal from "./components/ExitInterviewModal.jsx";

// From the last working day, an employee with an open exit cannot use the app
// until the JADE exit form is submitted. Fails open: if the status call errors,
// the app renders normally rather than locking anyone out on a network blip.
function ExitFormGate({ children }) {
  const [status, setStatus] = useState(null);
  const load = () => api.get("/api/me/exit-interview").then((r) => setStatus(r.data)).catch(() => setStatus({}));
  useEffect(() => { load(); }, []);
  if (status?.mandatory_now) {
    return (
      <ExitInterviewModal
        mandatory
        existing={status.interview}
        employeeCode={status.employee_code}
        lastWorkingDay={status.last_working_day}
        onSubmitted={load}
      />
    );
  }
  return children;
}

// Shown exactly once, ever, per policy version, after a successful login,
// surfacing the score from their last policy-quiz attempt — separate from
// the score shown at the end of the quiz itself (PolicyAcknowledgement.jsx
// marks the same server-side flag there, so this doesn't double up right
// after). "Seen" is tracked server-side (popup_seen on the acknowledgement
// row) rather than in sessionStorage, which used to reset — and re-show the
// popup — on every new tab or browser session.
function QuizScorePopup({ policyAck, reloadPolicyAck }) {
  const [dismissed, setDismissed] = useState(false);

  if (dismissed || policyAck?.popup_seen || !policyAck?.acknowledged || policyAck.quiz_last_score == null) return null;

  const dismiss = () => {
    setDismissed(true);
    api.post("/api/policy/acknowledgement/popup-seen").then(reloadPolicyAck).catch(() => {});
  };

  return (
    <div className="fixed inset-0 bg-ledger-900/60 flex items-center justify-center px-4 z-[100]">
      <div className="bg-paper rounded-sm shadow-stamp w-full max-w-sm p-6 border-t-4 border-jade-500 text-center">
        <p className="text-xs font-semibold text-jade-600 mb-1">Policy quiz</p>
        <p className="font-display text-3xl text-ink mb-2 font-nums">
          {policyAck.quiz_last_score} / {policyAck.quiz_last_total}
        </p>
        <p className="text-sm text-ink/70 mb-5">
          Your last recorded score on the company policy comprehension quiz.
        </p>
        <button
          type="button"
          onClick={dismiss}
          className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 transition-colors"
        >
          Got it
        </button>
      </div>
    </div>
  );
}

// Vite fingerprints each lazy chunk's filename per build. A tab left open
// across a deploy holds stale filenames — the dynamic import() 404s and
// that page just never renders until the user manually refreshes. Retry
// once via a full reload (which re-fetches index.html and the current
// chunk graph) before giving up for real.
const CHUNK_RELOAD_KEY = "jade_hr_chunk_reload";
function lazyWithReload(importer) {
  return lazy(async () => {
    try {
      const mod = await importer();
      sessionStorage.removeItem(CHUNK_RELOAD_KEY);
      return mod;
    } catch (err) {
      if (!sessionStorage.getItem(CHUNK_RELOAD_KEY)) {
        sessionStorage.setItem(CHUNK_RELOAD_KEY, "1");
        window.location.reload();
        return new Promise(() => {}); // reload takes over before this matters
      }
      throw err;
    }
  });
}

// Route-level code splitting: most logins are the 285 self-service employees,
// who should never have to download the admin console's JS (or vice versa).
const AdminLayout = lazyWithReload(() => import("./pages/admin/AdminLayout.jsx"));
const Dashboard = lazyWithReload(() => import("./pages/admin/Dashboard.jsx"));
const Disputes = lazyWithReload(() => import("./pages/admin/Disputes.jsx"));
const NimitRequests = lazyWithReload(() => import("./pages/admin/NimitRequests.jsx"));
const Problems = lazyWithReload(() => import("./pages/admin/Problems.jsx"));
const EmployeeDetails = lazyWithReload(() => import("./pages/admin/EmployeeDetails.jsx"));
const Employees = lazyWithReload(() => import("./pages/admin/Employees.jsx"));
const Leave = lazyWithReload(() => import("./pages/admin/Leave.jsx"));
const LeaveEntry = lazyWithReload(() => import("./pages/admin/LeaveEntry.jsx"));
const MyLeave = lazyWithReload(() => import("./pages/admin/MyLeave.jsx"));
const MyAbsence = lazyWithReload(() => import("./pages/admin/MyAbsence.jsx"));
const MyBills = lazyWithReload(() => import("./pages/MyBills.jsx"));
const HodBills = lazyWithReload(() => import("./pages/HodBills.jsx"));
const MyPayslip = lazyWithReload(() => import("./pages/admin/MyPayslip.jsx"));
const PayslipApprovals = lazyWithReload(() => import("./pages/admin/PayslipApprovals.jsx"));
const Letters = lazyWithReload(() => import("./pages/admin/Letters.jsx"));
const EmailLog = lazyWithReload(() => import("./pages/admin/EmailLog.jsx"));
const DataReadiness = lazyWithReload(() => import("./pages/admin/DataReadiness.jsx"));
const Payroll = lazyWithReload(() => import("./pages/admin/Payroll.jsx"));
const PayrollDetail = lazyWithReload(() => import("./pages/admin/PayrollDetail.jsx"));
const Policy = lazyWithReload(() => import("./pages/admin/Policy.jsx"));
const PolicyDocument = lazyWithReload(() => import("./pages/PolicyDocument.jsx"));
const PolicyAcknowledgement = lazyWithReload(() => import("./pages/PolicyAcknowledgement.jsx"));
const PersonalInfoGate = lazyWithReload(() => import("./pages/PersonalInfoGate.jsx"));
const ChangePasswordGate = lazyWithReload(() => import("./pages/ChangePasswordGate.jsx"));
const PolicyAcknowledgements = lazyWithReload(() => import("./pages/admin/PolicyAcknowledgements.jsx"));
const Reports = lazyWithReload(() => import("./pages/admin/Reports.jsx"));
const SalarySheetReport = lazyWithReload(() => import("./pages/admin/reports/SalarySheetReport.jsx"));
const YearlySalaryReport = lazyWithReload(() => import("./pages/admin/reports/YearlySalaryReport.jsx"));
const CtcAsPerSalaryReport = lazyWithReload(() => import("./pages/admin/reports/CtcAsPerSalaryReport.jsx"));
const SalaryComponentsReport = lazyWithReload(() => import("./pages/admin/reports/SalaryComponentsReport.jsx"));
const CtcAsPerPayslipReport = lazyWithReload(() => import("./pages/admin/reports/CtcAsPerPayslipReport.jsx"));
const Arrears = lazyWithReload(() => import("./pages/admin/Arrears.jsx"));
const ArrearDetailsReport = lazyWithReload(() => import("./pages/admin/reports/ArrearDetailsReport.jsx"));
const SalaryPaidReport = lazyWithReload(() => import("./pages/admin/reports/SalaryPaidReport.jsx"));
const HrTasks = lazyWithReload(() => import("./pages/admin/HrTasks.jsx"));
const HrTasksReport = lazyWithReload(() => import("./pages/admin/HrTasksReport.jsx"));
const FullAndFinalReport = lazyWithReload(() => import("./pages/admin/reports/FullAndFinalReport.jsx"));
const AccountsJvReport = lazyWithReload(() => import("./pages/admin/reports/AccountsJvReport.jsx"));
const BankTransferReport = lazyWithReload(() => import("./pages/admin/reports/BankTransferReport.jsx"));
const AttendanceFinalReport = lazyWithReload(() => import("./pages/admin/reports/AttendanceFinalReport.jsx"));
const HeadCountReport = lazyWithReload(() => import("./pages/admin/reports/HeadCountReport.jsx"));
const PfReport = lazyWithReload(() => import("./pages/admin/reports/PfReport.jsx"));
const EsicReport = lazyWithReload(() => import("./pages/admin/reports/EsicReport.jsx"));
const PtReport = lazyWithReload(() => import("./pages/admin/reports/PtReport.jsx"));
const LwfReport = lazyWithReload(() => import("./pages/admin/reports/LwfReport.jsx"));
const TdsProjectionReport = lazyWithReload(() => import("./pages/admin/reports/TdsProjectionReport.jsx"));
const BonusReport = lazyWithReload(() => import("./pages/admin/reports/BonusReport.jsx"));
const GratuityReport = lazyWithReload(() => import("./pages/admin/reports/GratuityReport.jsx"));
const SelfieCheckinsReport = lazyWithReload(() => import("./pages/admin/reports/SelfieCheckinsReport.jsx"));
const LeaveCalendar = lazyWithReload(() => import("./pages/admin/LeaveCalendar.jsx"));
const NeedsYou = lazyWithReload(() => import("./pages/admin/NeedsYou.jsx"));
const AdminTraining = lazyWithReload(() => import("./pages/admin/Training.jsx"));
const Leavers = lazyWithReload(() => import("./pages/admin/Leavers.jsx"));
const EmployeeTraining = lazyWithReload(() => import("./pages/employee/Training.jsx"));
const Absconding = lazyWithReload(() => import("./pages/admin/Absconding.jsx"));
const LeaveLedgerReport = lazyWithReload(() => import("./pages/admin/reports/LeaveLedgerReport.jsx"));
const InternLeaveLedgerReport = lazyWithReload(() => import("./pages/admin/reports/InternLeaveLedgerReport.jsx"));
const LumpsumReport = lazyWithReload(() => import("./pages/admin/reports/LumpsumReport.jsx"));
const AttendanceReport = lazyWithReload(() => import("./pages/admin/reports/AttendanceReport.jsx"));
const TeamAccess = lazyWithReload(() => import("./pages/admin/TeamAccess.jsx"));
const InvoicesAdmin = lazyWithReload(() => import("./pages/admin/Invoices.jsx"));
const BillApprovers = lazyWithReload(() => import("./pages/admin/BillApprovers.jsx"));
const OnboardingReview = lazyWithReload(() => import("./pages/admin/Onboarding.jsx"));
const WorkAbsence = lazyWithReload(() => import("./pages/admin/WorkAbsence.jsx"));
const Exit = lazyWithReload(() => import("./pages/admin/Exit.jsx"));
const OrgChart = lazyWithReload(() => import("./pages/admin/OrgChart.jsx"));
const ServiceStaff = lazyWithReload(() => import("./pages/admin/ServiceStaff.jsx"));
const ReportingManagers = lazyWithReload(() => import("./pages/admin/ReportingManagers.jsx"));
const Confirmations = lazyWithReload(() => import("./pages/admin/Confirmations.jsx"));
const CompOff = lazyWithReload(() => import("./pages/admin/CompOff.jsx"));
const Loans = lazyWithReload(() => import("./pages/admin/Loans.jsx"));
const Tds = lazyWithReload(() => import("./pages/admin/Tds.jsx"));
const WFHRequests = lazyWithReload(() => import("./pages/admin/WFHRequests.jsx"));
const MarketVisits = lazyWithReload(() => import("./pages/admin/MarketVisits.jsx"));
const AIP = lazyWithReload(() => import("./pages/admin/AIP.jsx"));
const Careers = lazyWithReload(() => import("./pages/admin/Careers.jsx"));
const CareersJobForm = lazyWithReload(() => import("./pages/admin/CareersJobForm.jsx"));
const CareersApplicants = lazyWithReload(() => import("./pages/admin/CareersApplicants.jsx"));
const CareersApplicantDetail = lazyWithReload(() => import("./pages/admin/CareersApplicantDetail.jsx"));
const CareersDashboard = lazyWithReload(() => import("./pages/admin/CareersDashboard.jsx"));
const CareersPipeline = lazyWithReload(() => import("./pages/admin/CareersPipeline.jsx"));
const CareersScreening = lazyWithReload(() => import("./pages/admin/CareersScreening.jsx"));
const CareersInbox = lazyWithReload(() => import("./pages/admin/CareersInbox.jsx"));
const CareersSchools = lazyWithReload(() => import("./pages/admin/CareersSchools.jsx"));
const CareersInternships = lazyWithReload(() => import("./pages/admin/CareersInternships.jsx"));
const CareersSlots = lazyWithReload(() => import("./pages/admin/CareersSlots.jsx"));
const CareersRules = lazyWithReload(() => import("./pages/admin/CareersRules.jsx"));
const MyInterviewAvailability = lazyWithReload(() => import("./pages/MyInterviewAvailability.jsx"));
const CareersAgents = lazyWithReload(() => import("./pages/admin/CareersAgents.jsx"));
const PunctualityReport = lazyWithReload(() => import("./pages/admin/reports/PunctualityReport.jsx"));
const LateNightSafetyReport = lazyWithReload(() => import("./pages/admin/reports/LateNightSafetyReport.jsx"));
const EmployeeLayout = lazyWithReload(() => import("./pages/employee/EmployeeLayout.jsx"));
const EmployeeDashboard = lazyWithReload(() => import("./pages/employee/Dashboard.jsx"));
const TeamLeave = lazyWithReload(() => import("./pages/employee/TeamLeave.jsx"));
const TeamWFH = lazyWithReload(() => import("./pages/employee/TeamWFH.jsx"));
const TeamAbsence = lazyWithReload(() => import("./pages/employee/TeamAbsence.jsx"));
const TeamExit = lazyWithReload(() => import("./pages/employee/TeamExit.jsx"));
const TeamMarketVisits = lazyWithReload(() => import("./pages/employee/TeamMarketVisits.jsx"));
const MyTeam = lazyWithReload(() => import("./pages/employee/MyTeam.jsx"));
const TaxDeclaration = lazyWithReload(() => import("./pages/employee/TaxDeclaration.jsx"));
const EmployeeMyPayslip = lazyWithReload(() => import("./pages/employee/MyPayslip.jsx"));
const EmployeeMyOnboarding = lazyWithReload(() => import("./pages/employee/MyOnboarding.jsx"));
const SignLetter = lazyWithReload(() => import("./pages/SignLetter.jsx"));
const ExitSignoffLink = lazyWithReload(() => import("./pages/ExitSignoffLink.jsx"));
const TeamDisputes = lazyWithReload(() => import("./pages/employee/TeamDisputes.jsx"));
const Help = lazyWithReload(() => import("./pages/Help.jsx"));
const Assistant = lazyWithReload(() => import("./pages/employee/Assistant.jsx"));
const DeptHead = lazyWithReload(() => import("./pages/DeptHead.jsx"));

const CONSOLE_ROLES = ["accounts", "hr"];

function PageFallback() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-manila">
      <div className="flex flex-col items-center gap-4">
        <MatrixLoader />
        <p className="font-display text-lg"><span className="t-shimmer" data-text="Opening the ledger…">Opening the ledger…</span></p>
      </div>
    </div>
  );
}

function Protected({ roles, children }) {
  const { user, loading, policyAck, personalInfo, reloadPolicyAck } = useAuth();
  if (loading) return <PageFallback />;
  if (!user) return <Navigate to="/login" replace />;
  if (roles && !roles.includes(user.role)) {
    return <Navigate to={CONSOLE_ROLES.includes(user.role) ? "/admin" : "/employee"} replace />;
  }
  // Policy read & acknowledge gate: until it's signed off for the current
  // policy version, every protected route renders the acknowledgement screen
  // instead of its own content. Rendered in place rather than redirected to,
  // so the URL the user was heading for survives and they land on it the
  // moment they accept. `policyAck === null` means the status hasn't arrived
  // yet — don't decide either way on it.
  if (policyAck && !policyAck.acknowledged) return <PolicyAcknowledgement />;
  if (!policyAck) return <PageFallback />;
  // Mandatory personal-information gate, shown right after policy
  // acknowledgement — same in-place-render / null-means-"don't decide" contract.
  if (personalInfo && !personalInfo.complete) return <PersonalInfoGate />;
  if (!personalInfo) return <PageFallback />;
  // Mandatory one-time password-change gate, last in the chain — everyone
  // starts with password_changed_by_employee = false (new joiners and every
  // pre-existing account alike) until they use POST /api/auth/change-password
  // themselves, which is the only thing that flips it.
  if (!user.password_changed_by_employee) return <ChangePasswordGate />;
  return (
    <ExitFormGate>
      {children}
      <SafeBoundary name="celebrations"><CelebrationPopup /></SafeBoundary>
      <SafeBoundary name="training-popup"><TrainingPopup /></SafeBoundary>
      <SafeBoundary name="bill-guide"><BillGuidePopup /></SafeBoundary>
      <SafeBoundary name="app-install"><ManagerAppPrompt /></SafeBoundary>
      <SafeBoundary name="quiz-score"><QuizScorePopup policyAck={policyAck} reloadPolicyAck={reloadPolicyAck} /></SafeBoundary>
    </ExitFormGate>
  );
}

// Gates a section behind an hr_permissions key — accounts always passes.
// Used for whole pages (Payroll, Disputes, Leave) and Team Access, which is
// accounts by default but can be delegated via the permissions.manage key.
function RequirePermission({ anyOf, children }) {
  const { user, can, permissionsLoading } = useAuth();
  // hr's permissions arrive one round-trip after `user` — on a direct
  // nav/hard-refresh into a gated route, deciding before they land would
  // read the still-empty permission set as "denied" and bounce a user who
  // actually has access. accounts doesn't need this (can() short-circuits
  // true for that role without ever consulting `permissions`).
  if (user?.role === "hr" && permissionsLoading) return <PageFallback />;
  if (!can(...anyOf)) return <Navigate to="/admin" replace />;
  return children;
}

// HR Tasks is deliberately HR-team-internal — unlike RequirePermission,
// Accounts does NOT get a pass here (mirrors backend/auth.py's require_hr_role).
function RequireHrRole({ children }) {
  const { user } = useAuth();
  if (!user) return <PageFallback />;
  if (!canSeeHrTasks(user)) return <Navigate to="/admin" replace />;
  return children;
}

export default function App() {
  return (
    <AuthProvider>
      <RequestsWindowBanner />
      <Suspense fallback={<PageFallback />}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          <Route path="/setup" element={<Setup />} />
          <Route path="/onboarding/new" element={<Onboarding />} />
          <Route path="/invoices/submit" element={<InvoiceSubmit />} />
          <Route path="/invoices/signoff/:token" element={<InvoiceSignoff />} />
          <Route path="/sign/:token" element={<SignLetter />} />
          <Route path="/exit-signoff/:token" element={<ExitSignoffLink />} />

          <Route
            path="/admin"
            element={
              <Protected roles={CONSOLE_ROLES}>
                <AdminLayout />
              </Protected>
            }
          >
            <Route index element={<Dashboard />} />
            <Route path="employees" element={<RequirePermission anyOf={["employees.view"]}><Employees /></RequirePermission>} />
            <Route path="master-data" element={<RequirePermission anyOf={["employees.view"]}><Employees mode="master" /></RequirePermission>} />
            <Route path="deactivated-employees" element={<RequirePermission anyOf={["employees.view"]}><Employees mode="deactivated" /></RequirePermission>} />
            <Route path="employees/new" element={<RequirePermission anyOf={["employees.manage"]}><EmployeeDetails /></RequirePermission>} />
            <Route path="employees/:id" element={<RequirePermission anyOf={["employees.view"]}><EmployeeDetails /></RequirePermission>} />
            <Route path="payroll" element={<RequirePermission anyOf={["payroll.view"]}><Payroll /></RequirePermission>} />
            <Route path="payroll/:id" element={<RequirePermission anyOf={["payroll.view"]}><PayrollDetail /></RequirePermission>} />
            <Route path="reports" element={<RequirePermission anyOf={["payroll.view", "attendance.restricted_reports"]}><Reports /></RequirePermission>} />
            <Route path="reports/salary-sheet" element={<RequirePermission anyOf={["payroll.view"]}><SalarySheetReport /></RequirePermission>} />
            <Route path="reports/yearly-salary" element={<RequirePermission anyOf={["payroll.view"]}><YearlySalaryReport /></RequirePermission>} />
            <Route path="reports/ctc-as-per-salary" element={<RequirePermission anyOf={["payroll.view"]}><CtcAsPerSalaryReport /></RequirePermission>} />
            <Route path="reports/salary-components" element={<RequirePermission anyOf={["payroll.view"]}><SalaryComponentsReport /></RequirePermission>} />
            <Route path="reports/ctc-as-per-payslip" element={<RequirePermission anyOf={["payroll.view"]}><CtcAsPerPayslipReport /></RequirePermission>} />
            <Route path="arrears" element={<RequirePermission anyOf={["payroll.view", "arrears.add_days"]}><Arrears /></RequirePermission>} />
            <Route path="reports/arrears" element={<RequirePermission anyOf={["payroll.view"]}><ArrearDetailsReport /></RequirePermission>} />
            <Route path="reports/salary-paid" element={<RequirePermission anyOf={["payroll.view"]}><SalaryPaidReport /></RequirePermission>} />
            <Route path="reports/full-and-final" element={<RequirePermission anyOf={["payroll.view"]}><FullAndFinalReport /></RequirePermission>} />
            <Route path="reports/accounts-jv" element={<RequirePermission anyOf={["payroll.view"]}><AccountsJvReport /></RequirePermission>} />
            <Route path="reports/bank-transfer" element={<RequirePermission anyOf={["payroll.view"]}><BankTransferReport /></RequirePermission>} />
            <Route path="reports/head-count" element={<RequirePermission anyOf={["payroll.view", "employees.view"]}><HeadCountReport /></RequirePermission>} />
            <Route path="reports/pf" element={<RequirePermission anyOf={["payroll.view"]}><PfReport /></RequirePermission>} />
            <Route path="reports/esic" element={<RequirePermission anyOf={["payroll.view"]}><EsicReport /></RequirePermission>} />
            <Route path="reports/pt" element={<RequirePermission anyOf={["payroll.view"]}><PtReport /></RequirePermission>} />
            <Route path="reports/lwf" element={<RequirePermission anyOf={["payroll.view"]}><LwfReport /></RequirePermission>} />
            <Route path="reports/tds" element={<RequirePermission anyOf={["tds.manage"]}><Tds /></RequirePermission>} />
            <Route path="reports/tds-projection" element={<RequirePermission anyOf={["payroll.view"]}><TdsProjectionReport /></RequirePermission>} />
            <Route path="reports/bonus" element={<RequirePermission anyOf={["payroll.view"]}><BonusReport /></RequirePermission>} />
            <Route path="reports/gratuity" element={<RequirePermission anyOf={["payroll.view"]}><GratuityReport /></RequirePermission>} />
            <Route path="reports/intern-leave-ledger" element={<RequirePermission anyOf={["intern_ledger.edit", "leave.manage", "payroll.view"]}><InternLeaveLedgerReport /></RequirePermission>} />
            <Route path="reports/leave-ledger" element={<RequirePermission anyOf={["leave.manage", "payroll.view"]}><LeaveLedgerReport /></RequirePermission>} />
            <Route path="reports/lumpsum" element={<RequirePermission anyOf={["payroll.view"]}><LumpsumReport /></RequirePermission>} />
            <Route path="reports/attendance-final" element={<RequirePermission anyOf={["attendance.restricted_reports"]}><AttendanceFinalReport /></RequirePermission>} />
            <Route path="reports/attendance" element={<RequirePermission anyOf={["attendance.restricted_reports"]}><AttendanceReport /></RequirePermission>} />
            <Route path="reports/punctuality" element={<RequirePermission anyOf={["attendance.restricted_reports"]}><PunctualityReport /></RequirePermission>} />
            <Route path="reports/late-night-safety" element={<RequirePermission anyOf={["attendance.restricted_reports"]}><LateNightSafetyReport /></RequirePermission>} />
            <Route path="disputes" element={<RequirePermission anyOf={["disputes.manage"]}><Disputes /></RequirePermission>} />
            <Route path="all-requests" element={<NimitRequests />} />
            <Route path="problems" element={<RequirePermission anyOf={["problems.report"]}><Problems /></RequirePermission>} />
            <Route path="leave" element={<RequirePermission anyOf={["leave.manage"]}><Leave /></RequirePermission>} />
            <Route path="wfh-requests" element={<RequirePermission anyOf={["leave.manage", "wfh.approve"]}><WFHRequests /></RequirePermission>} />
            <Route path="market-visits" element={<RequirePermission anyOf={["market_visits.review"]}><MarketVisits /></RequirePermission>} />
            <Route path="aip" element={<RequirePermission anyOf={["leave.manage"]}><AIP /></RequirePermission>} />
            <Route path="work-absence" element={<RequirePermission anyOf={["absence.manage"]}><WorkAbsence /></RequirePermission>} />
            <Route path="comp-off" element={<RequirePermission anyOf={["employees.manage", "policy.manage", "comp_off.manage"]}><CompOff /></RequirePermission>} />
            <Route path="org-chart" element={<RequirePermission anyOf={["employees.view"]}><OrgChart /></RequirePermission>} />
            <Route path="service-staff" element={<RequirePermission anyOf={["employees.view"]}><ServiceStaff /></RequirePermission>} />
            <Route path="reporting-managers" element={<RequirePermission anyOf={["employees.manage"]}><ReportingManagers /></RequirePermission>} />
            <Route path="confirmations" element={<RequirePermission anyOf={["employees.manage"]}><Confirmations /></RequirePermission>} />
            <Route path="leave-calendar" element={<RequirePermission anyOf={["leave.manage", "payroll.view"]}><LeaveCalendar /></RequirePermission>} />
            <Route path="needs-you" element={<RequirePermission anyOf={["leave.manage"]}><NeedsYou /></RequirePermission>} />
            <Route path="training" element={<RequirePermission anyOf={["training.view"]}><AdminTraining /></RequirePermission>} />
            <Route path="leavers" element={<RequirePermission anyOf={["leavers.view"]}><Leavers /></RequirePermission>} />
            <Route path="absconding" element={<RequirePermission anyOf={["employees.manage"]}><Absconding /></RequirePermission>} />
            <Route path="reports/selfie-checkins" element={<RequirePermission anyOf={["employees.view"]}><SelfieCheckinsReport /></RequirePermission>} />
            <Route path="exit" element={<RequirePermission anyOf={["exit.manage"]}><Exit /></RequirePermission>} />
            <Route path="exit/:id" element={<RequirePermission anyOf={["exit.manage"]}><Exit /></RequirePermission>} />
            <Route path="loans" element={<RequirePermission anyOf={["loans.manage"]}><Loans /></RequirePermission>} />
            <Route path="leave-entry" element={<RequirePermission anyOf={["leave.manage"]}><LeaveEntry /></RequirePermission>} />
            <Route path="my-team" element={<MyTeam />} />
            <Route path="interview-availability" element={<MyInterviewAvailability />} />
            <Route path="team-leave" element={<TeamLeave />} />
            <Route path="team-wfh" element={<TeamWFH />} />
            <Route path="team-absence" element={<TeamAbsence />} />
            <Route path="team-exits" element={<TeamExit />} />
            <Route path="team-disputes" element={<TeamDisputes />} />
            <Route path="team-market-visits" element={<TeamMarketVisits />} />
            <Route path="my-leave" element={<MyLeave />} />
            <Route path="ask" element={<Assistant />} />
            <Route path="my-absence" element={<MyAbsence />} />
            <Route path="my-payslip" element={<MyPayslip />} />
            <Route path="my-bills" element={<MyBills />} />
            <Route path="bill-approvals" element={<HodBills />} />
            <Route path="payslip-approvals" element={<RequirePermission anyOf={["payslip_approvals.manage"]}><PayslipApprovals /></RequirePermission>} />
            <Route path="letters" element={<RequirePermission anyOf={["letters.generate", "letters.manage"]}><Letters /></RequirePermission>} />
            <Route path="data-readiness" element={<RequirePermission anyOf={["data_readiness.view"]}><DataReadiness /></RequirePermission>} />
            <Route path="email-log" element={<RequirePermission anyOf={["email_log.view"]}><EmailLog /></RequirePermission>} />
            <Route path="policy" element={<RequirePermission anyOf={["employees.manage", "policy.manage", "comp_off.manage"]}><Policy /></RequirePermission>} />
            <Route path="policy-document" element={<PolicyDocument />} />
            <Route path="policy-acknowledgements" element={<RequirePermission anyOf={["policy.acknowledgements.view"]}><PolicyAcknowledgements /></RequirePermission>} />
            <Route path="team-access" element={<RequirePermission anyOf={["permissions.manage", "roles.manage"]}><TeamAccess /></RequirePermission>} />
            <Route path="invoices" element={<RequirePermission anyOf={["invoices.view", "invoices.reconcile"]}><InvoicesAdmin /></RequirePermission>} />
            <Route path="bill-approvers" element={<BillApprovers />} />
            <Route path="onboarding" element={<RequirePermission anyOf={["onboarding.manage"]}><OnboardingReview /></RequirePermission>} />
            <Route path="hr-tasks" element={<RequireHrRole><HrTasks /></RequireHrRole>} />
            <Route path="hr-tasks/report" element={<RequireHrRole><HrTasksReport /></RequireHrRole>} />
            <Route path="careers" element={<RequirePermission anyOf={["careers.manage"]}><Careers /></RequirePermission>} />
            <Route path="careers/new" element={<RequirePermission anyOf={["careers.manage"]}><CareersJobForm /></RequirePermission>} />
            <Route path="careers/:id/edit" element={<RequirePermission anyOf={["careers.manage"]}><CareersJobForm /></RequirePermission>} />
            <Route path="careers/dashboard" element={<RequirePermission anyOf={["careers.manage"]}><CareersDashboard /></RequirePermission>} />
            <Route path="careers/pipeline" element={<RequirePermission anyOf={["careers.manage"]}><CareersPipeline /></RequirePermission>} />
            <Route path="careers/schools" element={<RequirePermission anyOf={["careers.manage"]}><CareersSchools /></RequirePermission>} />
            <Route path="careers/internships" element={<RequirePermission anyOf={["careers.manage"]}><CareersInternships /></RequirePermission>} />
            <Route path="careers/slots" element={<RequirePermission anyOf={["careers.manage"]}><CareersSlots /></RequirePermission>} />
            <Route path="careers/agents" element={<RequirePermission anyOf={["careers.manage"]}><CareersAgents /></RequirePermission>} />
            <Route path="careers/inbox" element={<RequirePermission anyOf={["careers.manage"]}><CareersInbox /></RequirePermission>} />
            <Route path="careers/screening" element={<RequirePermission anyOf={["careers.manage"]}><CareersScreening /></RequirePermission>} />
            <Route path="careers/auto-reject" element={<RequirePermission anyOf={["careers.manage"]}><CareersRules /></RequirePermission>} />
            <Route path="careers/my-availability" element={<MyInterviewAvailability />} />
            <Route path="careers/applicants" element={<RequirePermission anyOf={["careers.manage"]}><CareersApplicants /></RequirePermission>} />
            <Route path="careers/applicants/:id" element={<RequirePermission anyOf={["careers.manage"]}><CareersApplicantDetail /></RequirePermission>} />
            <Route path="department" element={<DeptHead />} />
            <Route path="help" element={<Help scope="admin" />} />
          </Route>

          <Route
            path="/employee"
            element={
              <Protected roles={["employee"]}>
                <EmployeeLayout />
              </Protected>
            }
          >
            <Route index element={<EmployeeDashboard />} />
            <Route path="my-team" element={<MyTeam />} />
            <Route path="interview-availability" element={<MyInterviewAvailability />} />
            <Route path="team-leave" element={<TeamLeave />} />
            <Route path="team-wfh" element={<TeamWFH />} />
            <Route path="team-absence" element={<TeamAbsence />} />
            <Route path="training" element={<EmployeeTraining />} />
            <Route path="team-exits" element={<TeamExit />} />
            <Route path="team-disputes" element={<TeamDisputes />} />
            <Route path="team-market-visits" element={<TeamMarketVisits />} />
            <Route path="tax-declaration" element={<TaxDeclaration />} />
            <Route path="my-payslip" element={<EmployeeMyPayslip />} />
            <Route path="my-bills" element={<MyBills />} />
            <Route path="bill-approvals" element={<HodBills />} />
            <Route path="my-onboarding" element={<EmployeeMyOnboarding />} />
            <Route path="policy" element={<PolicyDocument scope="employee" />} />
            <Route path="department" element={<DeptHead />} />
            <Route path="help" element={<Help scope="employee" />} />
            <Route path="ask" element={<Assistant />} />
            <Route path="*" element={<Navigate to="/employee" replace />} />
          </Route>

          <Route path="*" element={<Navigate to="/login" replace />} />
        </Routes>
      </Suspense>
    </AuthProvider>
  );
}
