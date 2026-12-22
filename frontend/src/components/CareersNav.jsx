import ReserveBold from "./ReserveBold.jsx";
import { ChevronDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";

// Daily-use sections stay in the bar; set-up and rarely-touched pages live under "More".
const MAIN = [
  { to: "/admin/careers/dashboard", label: "Dashboard" },
  { to: "/admin/careers/applicants", label: "Applicants" },
  { to: "/admin/careers/pipeline", label: "Pipeline" },
  { to: "/admin/careers/inbox", label: "Inbox" },
  { to: "/admin/careers/slots", label: "Interviews" },
];
const MORE = [
  { to: "/admin/careers", label: "Job Postings", end: true },
  { to: "/admin/careers/internships", label: "Internships" },
  { to: "/admin/careers/schools", label: "Schools" },
  { to: "/admin/careers/screening", label: "Screening Rules" },
  { to: "/admin/careers/auto-reject", label: "Auto-reject Rules" },
  { to: "/admin/careers/agents", label: "Agents" },
];

const TAB = "px-[1.5em] py-[0.625em] leading-tight text-sm -mb-px border-b-2 whitespace-nowrap transition-colors";
const tabClass = (active) => `${TAB} ${active ? "border-jade-600 text-ink font-semibold" : "border-transparent text-ink/60 hover:text-ink"}`;

// Section tabs shared by every Careers page in the admin console.
export default function CareersNav() {
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const moreActive = MORE.some((t) => (t.end ? pathname === t.to || /^\/admin\/careers\/(new|\d+\/edit)/.test(pathname) : pathname.startsWith(t.to)));
  const current = MORE.find((t) => (t.end ? pathname === t.to : pathname.startsWith(t.to)));

  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);

  return (
    <nav className="flex flex-wrap gap-x-1 mb-6 border-b border-ink/10" aria-label="Careers sections">
      {MAIN.map((t) => (
        <NavLink key={t.to} to={t.to} className={({ isActive }) => tabClass(isActive)}>
          <ReserveBold>{t.label}</ReserveBold>
        </NavLink>
      ))}
      <div ref={box} className="relative">
        <button type="button" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((v) => !v)} className={`${tabClass(moreActive)} inline-flex items-center gap-1`}>
          <ReserveBold>{current ? current.label : "More"}</ReserveBold>
          <ChevronDown size={14} aria-hidden="true" />
        </button>
        {open && (
          <div role="menu" className="absolute left-0 top-full z-20 mt-1 min-w-[12rem] rounded-sm border border-ink/15 bg-paper shadow-lg py-1">
            {MORE.map((t) => (
              <NavLink key={t.to} to={t.to} end={t.end} role="menuitem" className={({ isActive }) => `block px-4 py-2 text-sm hover:bg-ink/5 ${isActive ? "font-semibold text-ink" : "text-ink/70"}`}>
                {t.label}
              </NavLink>
            ))}
          </div>
        )}
      </div>
    </nav>
  );
}
