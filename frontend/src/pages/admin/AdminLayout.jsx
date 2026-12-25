import { Building2, Bug, ChevronDown, Coins, Database, UserX, GraduationCap, Briefcase, Gauge, BookOpen, CalendarCheck, CalendarClock, CalendarDays, CalendarPlus, CheckSquare, ClipboardList, DoorOpen, FileBarChart, FileText, Flag, GitBranch, HelpCircle, Home, KeyRound, LayoutDashboard, LogOut, Mail, ReceiptText, MapPin, Menu, Network, Plane, Receipt, Search, Shield, ShieldAlert, ShieldCheck, Stamp, UserPlus, Users, Users2, Wallet, X } from "lucide-react";
import AskHRLauncher from "../../components/AskHRLauncher.jsx";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useDrawerDrag } from "../../lib/useDrawerDrag.js";
import { Navigate, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";

import Avatar from "../../components/Avatar.jsx";
import ChangePasswordModal from "../../components/ChangePasswordModal.jsx";
import { hasUnseenSignoff } from "../../lib/exitPopup.js";
import ExitSignoffModal from "../../components/ExitSignoffModal.jsx";
import ConfirmationNoticeModal from "../../components/ConfirmationNoticeModal.jsx";
import PendingSignaturesModal from "../../components/PendingSignaturesModal.jsx";
import NotificationBell, { NotificationToasts } from "../../components/NotificationCenter.jsx";
import { ConfirmProvider } from "../../components/ConfirmDialog.jsx";
import SearchableSelects from "../../components/SearchableSelects.jsx";
import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";
import useTeamPending from "../../lib/useTeamPending.js";
import { useAppBadge } from "../../lib/appBadge.js";
import { canSeeHrTasks } from "../../lib/hrTasksAccess.js";
import { REPORT_CATEGORIES } from "../../lib/reportsCatalog.js";

const POLL_MS = 25000;

const navItems = [
  // Overview
  { to: "/admin", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/admin/needs-you", label: "Needs you", icon: ShieldAlert, badgeKey: "needsYou", permission: "leave.manage" },

  // People — headcount, hiring, absence
  { to: "/admin/employees", label: "Employees", icon: Users, permission: "employees.view", group: "People" },
  { to: "/admin/org-chart", label: "Org chart", icon: Network, permission: "employees.view", group: "People" },
  { to: "/admin/service-staff", label: "Service staff", icon: Building2, permission: "employees.view", group: "People" },
  { to: "/admin/reporting-managers", label: "Reporting managers", icon: GitBranch, permission: "employees.manage", group: "People" },
  { to: "/admin/onboarding", label: "Onboarding", icon: UserPlus, badgeKey: "onboarding", permission: "onboarding.manage", group: "People" },
  { to: "/admin/careers", label: "Careers", icon: Users2, badgeKey: "careers", permission: "careers.manage", group: "People" },
  { to: "/admin/work-absence", label: "Work Absence", icon: Briefcase, badgeKey: "workAbsence", permission: "absence.manage", group: "People" },
  { to: "/admin/confirmations", label: "Confirmations", icon: CalendarCheck, permission: "employees.manage", group: "People" },
  { to: "/admin/training", label: "New joiner training", icon: GraduationCap, permission: "training.view", group: "People" },
  { to: "/admin/exit", label: "Exit procedure", icon: DoorOpen, badgeKey: "accessRevoke", permission: "exit.manage", group: "People" },

  // Time & Leave — requests, tracking, policy
  { to: "/admin/leave", label: "Leave", icon: Plane, badgeKey: "leave", permission: "leave.manage", sectionBreak: true, group: "Time & Leave" },
  { to: "/admin/problems", label: "Problems", icon: Bug, permission: "problems.report", group: "Time & Leave" },
  { to: "/admin/all-requests", label: "All requests", icon: ClipboardList, nimitOnly: true, sectionBreak: true, group: "Time & Leave" },
  { to: "/admin/leave-entry", label: "Leave entry", icon: ClipboardList, permission: "leave.manage", group: "Time & Leave" },
  { to: "/admin/wfh-requests", label: "WFH Requests", icon: Home, badgeKey: "wfh", permission: ["leave.manage", "wfh.approve"], group: "Time & Leave" },
  { to: "/admin/market-visits", label: "Market Visits", icon: MapPin, badgeKey: "marketVisits", permission: "market_visits.review", group: "Time & Leave" },
  { to: "/admin/comp-off", label: "Comp-Off", icon: CalendarClock, permission: ["employees.manage", "policy.manage", "comp_off.manage"], group: "Time & Leave" },
  { to: "/admin/aip", label: "AIP", icon: ShieldAlert, permission: "leave.manage", group: "Time & Leave" },
  { to: "/admin/policy", label: "Leave policy", icon: CalendarDays, permission: ["employees.manage", "policy.manage", "comp_off.manage"], group: "Time & Leave" },

  // Payroll & Finance
  { to: "/admin/payroll", label: "Payroll & OT", icon: Receipt, permission: "payroll.view", sectionBreak: true, group: "Payroll & Finance" },
  { to: "/admin/payslip-approvals", label: "Payslip approvals", icon: Stamp, badgeKey: "payslipApprovals", permission: "payslip_approvals.manage", group: "Payroll & Finance" },
  { to: "/admin/reports", label: "Reports", icon: FileBarChart, permission: ["payroll.view", "attendance.restricted_reports"], group: "Payroll & Finance" },
  { to: "/admin/arrears", label: "Arrears", icon: Coins, permission: ["payroll.view", "arrears.add_days"], group: "Payroll & Finance" },
  { to: "/admin/loans", label: "Loan requests", icon: Wallet, badgeKey: "loans", permission: "loans.manage", group: "Payroll & Finance" },

  // Documents & Compliance
  { to: "/admin/invoices", label: "Invoices", icon: ReceiptText, permission: ["invoices.view", "invoices.reconcile"], group: "Payroll & Finance" },
  { to: "/admin/bill-approvers", label: "Bill approvers", icon: ShieldCheck, billAdmin: true, group: "Payroll & Finance" },
  { to: "/admin/letters", label: "Letters", icon: FileText, permission: ["letters.generate", "letters.manage"], sectionBreak: true, group: "Documents" },
  { to: "/admin/data-readiness", label: "Data readiness", icon: Gauge, permission: "data_readiness.view", group: "Documents" },
  { to: "/admin/email-log", label: "Email log", icon: Mail, permission: "email_log.view", group: "Documents" },
  { to: "/admin/disputes", label: "Disputes", icon: Flag, badgeKey: "disputes", permission: "disputes.manage", group: "Documents" },
  { to: "/admin/policy-document", label: "Company policy", icon: BookOpen, group: "Documents" },
  { to: "/admin/policy-acknowledgements", label: "Policy Sign-off", icon: ShieldCheck, permission: "policy.acknowledgements.view", group: "Documents" },

  // HR-team-internal
  { to: "/admin/hr-tasks", label: "HR Tasks", icon: CheckSquare, hrOnly: true, sectionBreak: true, group: "HR team" },

  // Personal / self-service
  // requiresApprover items only show for a login who is actually someone's
  // leave approver / reporting manager (is_leave_approver from /api/auth/me)
  // — an HR/Accounts login CAN be set as an employee's approver (the picker
  // on Employees doesn't restrict by role) but, unlike a role:"employee"
  // login, has no /employee/* console to see that team in — these reuse the
  // exact same pages (My Team / Team Leave / Team WFH / Team Market Visits)
  // under /admin/* instead, so that assignment actually works.
  { to: "/admin/my-team", label: "My team", icon: Users2, requiresApprover: true, sectionBreak: true, group: "My account & team" },
  { to: "/admin/team-leave", label: "Team leave", icon: Plane, requiresApprover: true, group: "My account & team" },
  { to: "/admin/team-wfh", label: "Team WFH", icon: Home, requiresApprover: true, group: "My account & team" },
  { to: "/admin/team-disputes", label: "Team disputes", icon: ShieldAlert, requiresApprover: true, group: "My account & team" },
  { to: "/admin/team-market-visits", label: "Team market visits", icon: MapPin, requiresApprover: true, group: "My account & team" },
  { to: "/admin/department", label: "Change decisions", icon: ShieldAlert, requiresHead: true, group: "My account & team" },
  { to: "/admin/my-leave", label: "My leave", icon: CalendarPlus, group: "My account & team" },
  { to: "/admin/my-absence", label: "My work absence", icon: Briefcase, group: "My account & team" },
  { to: "/admin/my-payslip", label: "My payslip", icon: Receipt, group: "My account & team" },
  { to: "/admin/my-bills", label: "My reimbursements", icon: ReceiptText, group: "My account & team" },
  { to: "/admin/bill-approvals", label: "Bills to approve", icon: ReceiptText, group: "My account & team", billApprover: true },
  { to: "/admin/help", label: "Help", icon: HelpCircle, group: "My account & team" },

  // Console administration
  { to: "/admin/team-access", label: "Team access", icon: Shield, permission: ["permissions.manage", "roles.manage"], sectionBreak: true, group: "Admin" },

  // Employee records — reference lists, kept at the bottom of the sidebar
  { to: "/admin/master-data", label: "Master data", icon: Database, permission: "employees.view", sectionBreak: true, group: "Employee records" },
  { to: "/admin/deactivated-employees", label: "Deactivated employees", icon: UserX, permission: "employees.view", group: "Employee records" },
  { to: "/admin/absconding", label: "Absconded employees", icon: ShieldAlert, permission: "employees.manage", group: "Employee records" },
  { to: "/admin/leavers", label: "Leavers", icon: DoorOpen, permission: "leavers.view", group: "Employee records" },
];

// Every navigable section — top-level nav items plus each Reports sub-page
// (which otherwise has no entry in the left panel at all, just a card on
// the Reports hub) — searched by the sidebar box below.
const SECTION_INDEX = [
  ...navItems.map((n) => ({ to: n.to, label: n.label, permission: n.permission, hrOnly: n.hrOnly, requiresApprover: n.requiresApprover, requiresHead: n.requiresHead, nimitOnly: n.nimitOnly, billApprover: n.billApprover, billAdmin: n.billAdmin })),
  ...REPORT_CATEGORIES.flatMap((cat) =>
    cat.items.map((item) => ({ to: item.to, label: item.label, permission: item.permission, group: cat.title })),
  ),
];

// Recently opened search results (sections and people), newest first, kept
// per browser so the box can offer them before anything is typed.
const RECENT_KEY = "jadehr.search.recent";
function readRecent() {
  try { return JSON.parse(localStorage.getItem(RECENT_KEY) || "[]").slice(0, 5); } catch { return []; }
}
function pushRecent(entry) {
  try {
    const next = [entry, ...readRecent().filter((r) => r.to !== entry.to)].slice(0, 5);
    localStorage.setItem(RECENT_KEY, JSON.stringify(next));
  } catch { /* private mode */ }
}

// Sidebar search — finds a SECTION (any page in the left panel, including
// Reports sub-pages that don't otherwise appear there) by name, and
// secondarily an employee by name/code, so either "salary paid" or "Nimit"
// typed here jumps straight to the right place.
function SidebarSearch({ user, can, onNavigate }) {
  const [query, setQuery] = useState("");
  const [employees, setEmployees] = useState(null);
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const boxRef = useRef(null);
  const canSearchEmployees = can("employees.view");

  useEffect(() => {
    const onClickOutside = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, []);

  const loadEmployeesIfNeeded = () => {
    if (canSearchEmployees && employees === null) {
      api.get("/api/employees", { params: { lite: true } }).then(({ data }) => setEmployees(data)).catch(() => setEmployees([]));
    }
  };

  const q = query.trim().toLowerCase();
  const sectionMatches = q
    ? SECTION_INDEX.filter(({ to, label, permission, hrOnly, requiresApprover, requiresHead, nimitOnly, billApprover, billAdmin }) => {
        if (user?.bills_only && !inBillsOnlyPaths(to)) return false;
        if (hrOnly && !canSeeHrTasks(user)) return false;
        if (nimitOnly && !(user?.employee_code === "14456" || can("requests.view_all"))) return false;
        if (requiresApprover && !user?.is_leave_approver) return false;
        if (requiresHead && !user?.is_dept_head) return false;
        if (billApprover && !isBillApprover(user)) return false;
        if (billAdmin && !isBillAdmin(user)) return false;
        if (permission && !can(...[].concat(permission))) return false;
        return label.toLowerCase().includes(q);
      }).slice(0, 8)
    : [];
  const employeeMatches = q && employees
    ? employees.filter((e) => `${e.first_name} ${e.last_name}`.toLowerCase().includes(q) || e.employee_code.toLowerCase().includes(q)).slice(0, 6)
    : [];

  const [recent, setRecent] = useState(readRecent);
  const go = (to, label, sub) => {
    if (label) { pushRecent({ to, label, sub: sub || "" }); setRecent(readRecent()); }
    setQuery("");
    setOpen(false);
    navigate(to);
    onNavigate?.();
  };

  return (
    <div ref={boxRef} className="relative px-3 pb-3">
      <div className="relative">
        <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-manila/50" />
        <input
          value={query}
          onChange={(e) => { setQuery(e.target.value); setOpen(true); loadEmployeesIfNeeded(); }}
          onFocus={() => { setOpen(true); loadEmployeesIfNeeded(); }}
          onKeyDown={(e) => {
            if (e.key === "Escape") { setOpen(false); e.currentTarget.blur(); }
            if (e.key === "Enter") {
              const s = sectionMatches[0];
              const emp = employeeMatches[0];
              if (s) go(s.to, s.label, s.group);
              else if (emp) go(`/admin/employees/${emp.id}`, `${emp.first_name} ${emp.last_name}`, emp.employee_code);
            }
          }}
          placeholder="Search pages or people…"
          aria-label="Search pages or people by name or employee code"
          className="w-full rounded-sm bg-manila/10 border border-manila/15 pl-8 pr-2 py-2 min-h-[44px] md:min-h-0 text-base md:text-xs text-manila placeholder:text-manila/55 focus:outline-none focus:ring-2 focus:ring-jade-500 focus:border-jade-500"
        />
      </div>
      {open && !q && recent.length > 0 && (
        <div className="pop-in absolute left-3 right-3 mt-1 bg-paper rounded-sm shadow-stamp overflow-hidden z-20 max-h-80 overflow-y-auto">
          <p className="px-3 pt-2 pb-1 text-[10px] font-semibold text-ink/50">Recent</p>
          {recent.map((r) => (
            <button
              key={r.to}
              type="button"
              onClick={() => go(r.to, r.label, r.sub)}
              className="w-full text-left px-3 py-2 text-sm hover:bg-manila/50 active:bg-manila/70 transition-colors min-h-[44px] md:min-h-0 border-b border-ink/[0.06] last:border-0"
            >
              <span className="text-ink font-medium">{r.label}</span>
              {r.sub && <span className="ml-1.5 text-[11px] text-ink/50 font-nums">{r.sub}</span>}
            </button>
          ))}
          <p className="px-3 py-1.5 text-[10.5px] text-ink/45 bg-manila/40">Type a page name, a person’s name or an employee code. Enter opens the first match.</p>
        </div>
      )}
      {open && q && (
        <div className="pop-in absolute left-3 right-3 mt-1 bg-paper rounded-sm shadow-stamp overflow-hidden z-20 max-h-80 overflow-y-auto">
          {sectionMatches.length === 0 && employeeMatches.length === 0 ? (
            <p className="px-3 py-2.5 text-xs text-ink/60">
              No page or person matches “{query.trim()}”.{canSearchEmployees ? " Try part of a first name or the employee code." : ""}
            </p>
          ) : (
            <>
              {sectionMatches.length > 0 && (
                <div>
                  <p className="px-3 pt-2 pb-1 text-[10px] font-semibold text-ink/50">Sections</p>
                  {sectionMatches.map((s) => (
                    <button
                      key={s.to}
                      type="button"
                      onClick={() => go(s.to, s.label, s.group)}
                      className="w-full text-left px-3 py-2 text-sm hover:bg-manila/50 active:bg-manila/70 transition-colors min-h-[44px] md:min-h-0 border-b border-ink/[0.06] last:border-0"
                    >
                      <span className="text-ink font-medium">{s.label}</span>
                      {s.group && <span className="ml-1.5 text-[11px] text-ink/50">— {s.group}</span>}
                    </button>
                  ))}
                </div>
              )}
              {employeeMatches.length > 0 && (
                <div>
                  <p className="px-3 pt-2 pb-1 text-[10px] font-semibold text-ink/50">Employees</p>
                  {employeeMatches.map((e) => (
                    <button
                      key={e.id}
                      type="button"
                      onClick={() => go(`/admin/employees/${e.id}`, `${e.first_name} ${e.last_name}`, e.employee_code)}
                      className="w-full text-left px-3 py-2 text-sm hover:bg-manila/50 active:bg-manila/70 transition-colors min-h-[44px] md:min-h-0 border-b border-ink/[0.06] last:border-0"
                    >
                      <span className="text-ink font-medium">{e.first_name} {e.last_name}</span>
                      <span className="block text-[11px] text-ink/60 font-nums">{e.employee_code} · {e.location || "—"}</span>
                    </button>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}

// Same list as INVOICE_ALL_STAGES_CODES in backend/routers/invoices.py: these logins manage the bill approvers.
const isBillAdmin = (user) => ["jadehr", "nehal", "14456"].includes(String(user?.employee_code || "").toLowerCase());
// "Bills to approve" shows for anyone on the bill-approver list (Invoices > Bill approvers) and the all-stage logins.
const isBillApprover = (user) => !!user?.invoice_hod || isBillAdmin(user);
// Bills-only login (Nehal sir): the only pages he gets.
const BILLS_ONLY_PATHS = ["/admin/invoices", "/admin/bill-approvals", "/admin/bill-approvers"];
const inBillsOnlyPaths = (to) => BILLS_ONLY_PATHS.some((p) => to === p || to.startsWith(p + "/"));

function SidebarContent({ user, can, logout, pendingCounts, onNavigate, bell }) {
  const visibleItems = navItems.filter(({ to, permission, hrOnly, requiresApprover, requiresHead, nimitOnly, billApprover, billAdmin }) => {
    if (user?.bills_only) return inBillsOnlyPaths(to);
    if (hrOnly) return canSeeHrTasks(user);
    if (nimitOnly && !(user?.employee_code === "14456" || can("requests.view_all"))) return false;
    if (requiresApprover && !user?.is_leave_approver) return false;
    if (requiresHead && !user?.is_dept_head) return false;
    if (billApprover && !isBillApprover(user)) return false;
    if (billAdmin && !isBillAdmin(user)) return false;
    return permission ? can(...[].concat(permission)) : true;
  });
  const [showPw, setShowPw] = useState(false);
  const { pathname } = useLocation();
  // Sidebar sections can be folded; the choice is remembered per browser. A section holding the
  // page you are on always stays open.
  const [collapsed, setCollapsed] = useState(() => {
    try { return JSON.parse(localStorage.getItem("jadehr.nav.collapsed") || "[]"); } catch { return []; }
  });
  const toggleGroup = (name) => setCollapsed((c) => {
    const next = c.includes(name) ? c.filter((x) => x !== name) : [...c, name];
    try { localStorage.setItem("jadehr.nav.collapsed", JSON.stringify(next)); } catch { /* private mode */ }
    return next;
  });
  const groups = [];
  for (const item of visibleItems) {
    const name = item.group || "";
    const last = groups[groups.length - 1];
    if (last && last.name === name) last.items.push(item); else groups.push({ name, items: [item] });
  }
  return (
    <>
      <div className="px-6 py-6 relative flex items-center gap-4">
        <img src="/jade-logo.png" alt="" className="w-9 h-9 flex-shrink-0" />
        <div className="min-w-0">
          <p className="font-display text-manila text-xl leading-none">JADE HR</p>
          <p className="text-manila/75 text-[11px] mt-1.5">
            {user?.role === "accounts" ? "Accounts Ledger" : "HR Ledger"}
          </p>
        </div>
        {bell && <div className="ml-auto -mr-2">{bell}</div>}
      </div>
      <SidebarSearch user={user} can={can} onNavigate={onNavigate} />
      <nav className="flex-1 px-3 py-2 space-y-0.5 relative overflow-y-auto nav-scroll overscroll-contain">
        {groups.map(({ name, items }) => {
          const hasActive = items.some((i) => (i.end ? pathname === i.to : pathname.startsWith(i.to)));
          const isOpen = !name || !collapsed.includes(name) || hasActive;
          const groupBadge = items.reduce((n, i) => n + (i.badgeKey ? pendingCounts[i.badgeKey] || 0 : 0), 0);
          return (
            <div key={name || "top"} className={name ? "mt-3 pt-3 border-t border-manila/10" : ""}>
              {name && (
                <button
                  type="button" aria-expanded={isOpen} onClick={() => toggleGroup(name)}
                  className="w-full flex items-center gap-2 px-3 py-1.5 text-[10px] font-semibold text-manila/60 hover:text-manila"
                >
                  <ChevronDown size={12} className={`transition-transform ${isOpen ? "" : "-rotate-90"}`} />
                  <span>{name}</span>
                  {!isOpen && groupBadge > 0 && (
                    <span className="ml-auto bg-ochre-500 text-ledger-900 text-[10px] font-bold rounded-full min-w-5 h-5 px-1 flex items-center justify-center">{groupBadge}</span>
                  )}
                </button>
              )}
              {isOpen && items.map(({ to, label, icon: Icon, end, badgeKey }) => (
                <div key={to}>
                  <NavLink
                    to={to}
                    end={end}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      `group relative flex items-center gap-4 px-[1.5em] py-[0.625em] leading-tight min-h-[44px] md:min-h-0 rounded-md text-sm font-medium transition-all duration-150 ${
                        isActive
                          ? "bg-manila text-ledger-900 shadow-sm before:absolute before:left-0 before:top-2 before:bottom-2 before:w-[3px] before:rounded-r before:bg-jade-500"
                          : "text-white/75 hover:bg-manila/10 hover:text-white hover:translate-x-0.5"
                      }`
                    }
                  >
                    <Icon size={17} strokeWidth={2} className="flex-shrink-0 opacity-90 group-hover:opacity-100" />
                    <span className="truncate">{label}</span>
                    {badgeKey && pendingCounts[badgeKey] > 0 && (
                      <span key={pendingCounts[badgeKey]} className="t-pop ml-auto bg-ochre-500 text-ledger-900 text-[10px] font-bold rounded-full min-w-5 h-5 px-1 flex items-center justify-center">
                        {pendingCounts[badgeKey]}
                      </span>
                    )}
                  </NavLink>
                </div>
              ))}
            </div>
          );
        })}
      </nav>
      <div className="px-3 py-4 relative">
        <div className="border-t border-manila/10 pt-4">
          <div className="px-3 pb-3 flex items-center gap-4">
            <Avatar className="w-10 h-10" />
            <div className="min-w-0">
              <p className="text-manila text-sm font-medium truncate">{user?.name}</p>
              <p className="text-manila/75 text-xs font-nums">{user?.employee_code}</p>
            </div>
          </div>
          <button
            onClick={() => setShowPw(true)}
            className="flex items-center gap-4 px-3 py-2 min-h-[44px] md:min-h-0 rounded-md text-sm font-medium text-manila/75 hover:bg-manila/10 hover:text-manila w-full transition-colors"
          >
            <KeyRound size={16} />
            Change password
          </button>
          <button
            onClick={logout}
            className="flex items-center gap-4 px-3 py-2 min-h-[44px] md:min-h-0 rounded-md text-sm font-medium text-manila/75 hover:bg-manila/10 hover:text-manila w-full transition-colors"
          >
            <LogOut size={16} />
            Sign out
          </button>
        </div>
      </div>
      {showPw && <ChangePasswordModal onClose={() => setShowPw(false)} />}
    </>
  );
}

// Exit-clearance e-sign prompt for console users (e.g. Head-HR) who are a
// named sign-off owner — same list the employee dashboard shows.
function ExitSignoffPrompt({ user }) {
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const poll = () => api.get("/api/me/exit-signoffs").then(({ data }) => {
      setItems(data);
      if (hasUnseenSignoff(data)) setOpen(true);
    }).catch(() => {});
    poll();
    const t = setInterval(poll, 60000); // a sign-off HR assigns mid-session pops up within a minute
    return () => clearInterval(t);
  }, []);
  if (!items.length) return null;
  return (
    <>
      <div className="bg-rust-50 border border-rust-500/40 rounded-sm px-4 py-3 mb-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="text-sm text-ink/80">
          <strong className="text-ink">Exit clearance</strong> — {items.length === 1 ? `${items[0].employee_name} is leaving and` : `${items.length} people are leaving and`} needs your e-sign.
        </div>
        <button onClick={() => setOpen(true)} className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-ledger-700 transition-colors whitespace-nowrap self-start sm:self-auto">
          Review &amp; sign
        </button>
      </div>
      {open && (
        <ExitSignoffModal items={items} fullName={user?.name || ""} onClose={() => setOpen(false)} onChanged={(left) => { setItems(left); if (!left.length) setOpen(false); }} />
      )}
    </>
  );
}

export default function AdminLayout() {
  const { user } = useAuth();
  const { pathname } = useLocation();
  // Bills-only login (Nehal sir): any other page sends him to the bills he has to approve.
  if (user?.bills_only && !inBillsOnlyPaths(pathname)) return <Navigate to="/admin/bill-approvals" replace />;
  return <AdminLayoutInner />;
}

function AdminLayoutInner() {
  const { user, can, logout } = useAuth();
  const { pendingTeam, refetchPendingCount } = useTeamPending(!!user?.is_leave_approver);
  const location = useLocation();
  const [pendingDisputes, setPendingDisputes] = useState([]);
  const [pendingLeave, setPendingLeave] = useState([]);
  const [pendingPayslipApprovals, setPendingPayslipApprovals] = useState([]);
  const [pendingOnboarding, setPendingOnboarding] = useState([]);
  const [pendingCareers, setPendingCareers] = useState([]);
  const [pendingWorkAbsence, setPendingWorkAbsence] = useState([]);
  const [pendingWfh, setPendingWfh] = useState([]);
  const [pendingMarketVisits, setPendingMarketVisits] = useState([]);
  const [pendingLoans, setPendingLoans] = useState([]);
  const [pendingNewEmployees, setPendingNewEmployees] = useState([]);
  const [pendingAccessRevoke, setPendingAccessRevoke] = useState([]);
  const [pendingNeedsYou, setPendingNeedsYou] = useState([]);
  const [needsYouCount, setNeedsYouCount] = useState(0);
  // True once the first poll below has resolved — lets pages seed their own
  // "pending" tab from this data instead of re-fetching it themselves on
  // mount (an empty pending* array is ambiguous with "not fetched yet"
  // otherwise).
  const [pendingLoaded, setPendingLoaded] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const closeDrawer = useCallback(() => setMobileOpen(false), []);
  const drawerRef = useDrawerDrag(closeDrawer, mobileOpen);
  const pendingCounts = {
    disputes: pendingDisputes.length, leave: pendingLeave.length,
    payslipApprovals: pendingPayslipApprovals.length, onboarding: pendingOnboarding.length,
    workAbsence: pendingWorkAbsence.length, wfh: pendingWfh.length,
    marketVisits: pendingMarketVisits.length, loans: pendingLoans.length,
    careers: pendingCareers.length, accessRevoke: pendingAccessRevoke.length, needsYou: needsYouCount,
  };
  // needsYou repeats the leave/dispute queues, so it has a sidebar badge but stays out of the app-icon sum.
  useAppBadge(Object.entries(pendingCounts).reduce((n, [k, v]) => (k === "needsYou" ? n : n + v), 0) + (pendingTeam.leave || 0) + (pendingTeam.disputes || 0) + (pendingTeam.visits || 0) + (pendingTeam.absence || 0) + (pendingTeam.exits || 0));
  const pendingByType = useMemo(() => ({
    leave: pendingLeave, disputes: pendingDisputes, payslipApprovals: pendingPayslipApprovals,
    onboarding: pendingOnboarding, workAbsence: pendingWorkAbsence, wfh: pendingWfh,
    marketVisits: pendingMarketVisits, loans: pendingLoans, careers: pendingCareers, newEmployees: pendingNewEmployees, accessRevoke: pendingAccessRevoke, needsYou: pendingNeedsYou,
  }), [pendingNeedsYou, pendingAccessRevoke, pendingLeave, pendingDisputes, pendingPayslipApprovals, pendingOnboarding, pendingWorkAbsence, pendingWfh, pendingMarketVisits, pendingLoans, pendingCareers, pendingNewEmployees]);
  const canDisputes = can("disputes.manage");
  const canLeave = can("leave.manage");
  const canPayslipApprovals = can("payslip_approvals.manage");
  const canOnboarding = can("onboarding.manage");
  const canWorkAbsence = can("absence.manage");
  const canWfh = can("leave.manage", "wfh.approve");
  const canMarketVisits = can("market_visits.review");
  const canLoans = can("loans.manage");
  const canCareers = can("careers.manage");
  const canNewEmployees = can("employees.view");
  const canExit = can("exit.manage");

  useEffect(() => {
    let cancelled = false;
    let latest = 0; // an older poll that answers late must not bring decided items back
    const poll = () => {
      const mine = ++latest;
      Promise.all([
        canDisputes ? api.get("/api/disputes", { params: { status: "pending" } }) : Promise.resolve({ data: [] }),
        canLeave ? api.get("/api/leave-requests", { params: { status: "pending" } }) : Promise.resolve({ data: [] }),
        canPayslipApprovals ? api.get("/api/payslip-approvals", { params: { status: "pending" } }) : Promise.resolve({ data: [] }),
        canOnboarding ? api.get("/api/onboarding/submissions", { params: { status: "pending" } }) : Promise.resolve({ data: [] }),
        canWorkAbsence ? api.get("/api/absence-requests", { params: { status: "pending" } }) : Promise.resolve({ data: [] }),
        canWfh ? api.get("/api/wfh-requests", { params: { status: "pending" } }) : Promise.resolve({ data: [] }),
        canMarketVisits ? api.get("/api/market-visits", { params: { status: "pending" } }) : Promise.resolve({ data: [] }),
        canLoans ? api.get("/api/loan-requests", { params: { status: "pending" } }) : Promise.resolve({ data: [] }),
        canCareers ? api.get("/api/careers/applications", { params: { status: "New" } }) : Promise.resolve({ data: [] }),
        canNewEmployees ? api.get("/api/employees/recent-additions") : Promise.resolve({ data: [] }),
        canExit ? api.get("/api/exit-records/access-pending") : Promise.resolve({ data: [] }),
      ])
        .then(([disputesRes, leaveRes, payslipApprovalsRes, onboardingRes, workAbsenceRes, wfhRes, marketVisitsRes, loansRes, careersRes, newEmployeesRes, accessRevokeRes]) => {
          if (cancelled || mine !== latest) return;
          setPendingDisputes(disputesRes.data);
          setPendingLeave(leaveRes.data);
          setPendingPayslipApprovals(payslipApprovalsRes.data);
          setPendingOnboarding(onboardingRes.data);
          setPendingWorkAbsence(workAbsenceRes.data);
          setPendingWfh(wfhRes.data);
          setPendingMarketVisits(marketVisitsRes.data);
          setPendingLoans(loansRes.data);
          setPendingNewEmployees(newEmployeesRes.data);
          setPendingAccessRevoke(accessRevokeRes.data);
          // careers rows carry SQLite UTC timestamps ("YYYY-MM-DD HH:MM:SS");
          // normalise to ISO so the dashboard's "since last seen" compare works.
          setPendingCareers((careersRes.data || []).map((a) => ({ ...a, created_at: String(a.created_at).replace(" ", "T") + "Z" })));
          setPendingLoaded(true);
        })
        .catch(() => {});
    };
    poll();
    const interval = setInterval(poll, POLL_MS);
    window.addEventListener("jadehr:queue-changed", poll);
    return () => { cancelled = true; clearInterval(interval); window.removeEventListener("jadehr:queue-changed", poll); };
  }, [canDisputes, canLeave, canPayslipApprovals, canOnboarding, canWorkAbsence, canWfh, canMarketVisits, canLoans, canCareers, canNewEmployees]);

  // "Needs you" is heavier than the other queues (several queries), so it refreshes every 5 minutes, not every 25 seconds.
  useEffect(() => {
    if (!canLeave) return undefined;
    let cancelled = false;
    let latest = 0;
    const load = () => {
      const mine = ++latest;
      api.get("/api/hr-actions").then(({ data }) => {
        if (cancelled || mine !== latest) return;
        // These items are old by definition (they escalated), so "new" means new to this browser: an item not
        // seen on an earlier load gets today's time and triggers the pop-up once; seen ones stay in the bell quietly.
        let seen = [];
        try { seen = JSON.parse(localStorage.getItem("jade_hr_needsyou_seen") || "[]"); } catch { seen = []; }
        const now = new Date().toISOString();
        // The bell keeps to these four; the other sections have their own bell entries.
        const items = ["aip", "leave", "disputes", "wfh"].flatMap((k) => data?.items?.[k] || []).map((a) => ({ id: a.id, name: a.who, created_at: seen.includes(a.id) ? "" : now }));
        try { localStorage.setItem("jade_hr_needsyou_seen", JSON.stringify(items.map((i) => i.id))); } catch { /* private mode */ }
        setPendingNeedsYou(items);
        setNeedsYouCount(data?.total || 0);
      }).catch(() => {});
    };
    load();
    const id = setInterval(load, 5 * 60 * 1000);
    window.addEventListener("jadehr:queue-changed", load);
    return () => { cancelled = true; clearInterval(id); window.removeEventListener("jadehr:queue-changed", load); };
  }, [canLeave]);

  return (
    <div className="h-screen flex bg-manila overflow-hidden">
      <NotificationToasts pending={pendingByType} loaded={pendingLoaded} />
      {/* Desktop sidebar — fixed height, never scrolls with page content */}
      <aside className="hidden md:flex w-60 h-screen bg-ledger-800 flex-col relative flex-shrink-0">
        <div className="pointer-events-none absolute inset-0 bg-ledger-weave" />
        <SidebarContent
          user={user} can={can} logout={logout} pendingCounts={pendingCounts}
          bell={<NotificationBell pending={pendingByType} variant="sidebar" />}
        />
      </aside>

      {/* Mobile top bar — Sign out sits here directly (not just inside the
          drawer) to match the employee layout’s header, where it’s always
          one tap away rather than requiring the menu to be opened first. */}
      <div className="md:hidden fixed top-0 inset-x-0 z-30 bg-ledger-800 flex items-center justify-between px-4 py-3">
        <div className="flex items-center gap-2">
          <img src="/jade-logo.png" alt="" className="w-7 h-7" />
          <div>
            <span className="font-display text-manila text-lg leading-none block">JADE HR</span>
            <span className="text-manila/75 text-[9px] leading-none">
              {user?.role === "accounts" ? "Accounts Ledger" : "HR Ledger"}
            </span>
          </div>
        </div>
        <div className="flex items-center gap-1">
          <NotificationBell pending={pendingByType} variant="mobile" />
          <button onClick={logout} aria-label="Sign out" title="Sign out" className="text-manila/80 hover:text-manila w-11 h-11 flex items-center justify-center">
            <LogOut size={20} />
          </button>
          <button onClick={() => setMobileOpen(true)} aria-label="Open menu" className="text-manila w-11 h-11 flex items-center justify-center -mr-1">
            <Menu size={22} />
          </button>
        </div>
      </div>

      {/* Mobile off-canvas drawer */}
      {mobileOpen && (
        <div className="md:hidden fixed inset-0 z-40 flex">
          <div className="absolute inset-0 bg-ledger-900/60" onClick={() => setMobileOpen(false)} />
          <aside ref={drawerRef} className="drawer-in relative touch-pan-y w-64 max-w-[85vw] h-screen bg-ledger-800 flex flex-col">
            <button onClick={() => setMobileOpen(false)} aria-label="Close menu" className="absolute top-3 right-3 w-11 h-11 flex items-center justify-center text-manila/80 hover:text-manila">
              <X size={20} />
            </button>
            <SidebarContent user={user} can={can} logout={logout} pendingCounts={pendingCounts} onNavigate={() => setMobileOpen(false)} />
          </aside>
        </div>
      )}

      <main className="flex-1 px-5 pb-4 pt-20 md:px-12 md:py-8 overflow-y-auto overflow-x-hidden max-w-[1400px]">
        <ConfirmProvider>
          <SearchableSelects emails />
          {!user?.bills_only && <ExitSignoffPrompt user={user} />}
          <div key={location.pathname} className="page-transition">
          <Outlet
            context={{
              pendingDisputes, pendingLeave, pendingPayslipApprovals, pendingOnboarding, pendingWorkAbsence,
              pendingWfh, pendingMarketVisits, pendingCareers, pendingAccessRevoke, pendingLoans, pendingLoaded,
              pendingTeam, pendingTeamLeave: pendingTeam.leave, refetchPendingCount, refreshTeamLeaveBadge: refetchPendingCount,
            }}
          />
          </div>
          {!user?.bills_only && <PendingSignaturesModal />}
          {!user?.bills_only && <ConfirmationNoticeModal />}
        </ConfirmProvider>
      </main>
      <AskHRLauncher />
    </div>
  );
}
