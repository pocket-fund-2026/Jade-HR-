// jade-careers' own public site — resumes/assignment files are served from
// its /uploads/ path (unauthenticated, same as the live public careers site
// itself). Update once careers.jadecouture.com's DNS is live.
export const CAREERS_SITE_URL = "https://jade-careers.vercel.app";

// Applicant statuses, in pipeline order. Auto-Rejected is set only by the screening rules.
export const APPLICANT_STATUSES = ["New", "Assignment Submitted", "Shortlisted", "Interviewing", "Offered", "Offer Accepted", "Hired", "Rejected", "Auto-Rejected"];
export const VERDICT_LABEL = { shortlist: "Strong fit", review: "Review", reject: "Fails brief" };
// Interns (JADE Praxis Program): the criteria sort and annotate, they never reject.
export const INTERN_VERDICT_LABEL = { shortlist: "Meets criteria", review: "Needs a look" };
// "Arts and textiles" is no longer offered on the page; it stays here so earlier applicants can still be filtered.
export const PRAXIS_TRACKS = ["Fashion Designing", "Fashion Communication", "Graphic Design & Visual Art", "Marketing", "Arts and textiles"];
// Names a track was saved under before 23 Dec 2026.
export const OLD_TRACK_NAMES = { "Fashion design and styling": "Fashion Designing" };
export const INTERVIEW_STATUSES = ["Scheduled", "Completed", "Cancelled", "No-show"];
export const INTERVIEW_MODES = ["In person", "Video call", "Phone"];
export const RECOMMENDATIONS = ["Strong hire", "Hire", "Hold", "No hire"];

// jade-careers stores sqlite UTC ("YYYY-MM-DD HH:MM:SS") for system timestamps but
// interview times as the local datetime-local value the HR user typed.
export function utcToDate(s) {
  if (!s) return null;
  return new Date(s.includes("T") ? s : `${s.replace(" ", "T")}Z`);
}

export function formatDateTime(d) {
  if (!d) return "";
  const date = d instanceof Date ? d : new Date(d);
  if (Number.isNaN(date.getTime())) return String(d);
  return date.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

export function downloadCsv(filename, rows) {
  const esc = (v) => {
    let s = v == null ? "" : String(v);
    // Applicants type these values: a leading = + - @ must not run as a spreadsheet formula (phone numbers are left alone).
    if (/^[=@\t\r]/.test(s) || /^[+-](?![\d\s().-]*$)/.test(s)) s = `'${s}`;
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const csv = rows.map((r) => r.map(esc).join(",")).join("\n");
  const url = URL.createObjectURL(new Blob([`﻿${csv}`], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

// Phone is mandatory for every applicant. Digits only, 10-13 long (matches jade-careers server/phone.js).
export const isValidPhone = (p) => { const n = String(p || "").replace(/\D/g, "").length; return n >= 10 && n <= 13; };

// wa.me link for a candidate; bare 10-digit numbers are treated as Indian (+91).
export function whatsappLink(phone, text) {
  let d = String(phone || "").replace(/\D/g, "");
  if (d.length === 10) d = `91${d}`;
  if (d.length === 11 && d.startsWith("0")) d = `91${d.slice(1)}`;
  return `https://wa.me/${d}${text ? `?text=${encodeURIComponent(text)}` : ""}`;
}

// Interview times are IST wall-clock strings (YYYY-MM-DDTHH:MM). True once 30 minutes past the start.
export const interviewMissedWindow = (ist) => !!ist && new Date(`${String(ist).slice(0, 16)}:00+05:30`).getTime() < Date.now() - 30 * 60 * 1000;
