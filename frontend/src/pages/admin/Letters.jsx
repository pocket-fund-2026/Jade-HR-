import {
  AlignCenter, AlignLeft, AlignRight, ArrowLeft, Bold, Briefcase, CheckCircle2, Code2, Download, FileSignature, FileText,
  GraduationCap, Heading2, Italic, List, ListOrdered, Mail, Pencil, Plus, Printer, RemoveFormatting, Redo2, RotateCcw,
  Save, Send, ShieldAlert, Underline, Undo2, UserCheck, UserMinus,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
// Static, not a dynamic import(): it was fetched lazily at send time, and a
// stale/renamed chunk after a deploy made every "Send email" fail with "Failed
// to fetch dynamically imported module". Letters is itself a lazy route chunk,
// so this costs nothing for other pages.
import html2pdf from "html2pdf.js/dist/html2pdf.bundle.min.js";

import { useConfirm } from "../../components/ConfirmDialog.jsx";
import SortableList from "../../components/SortableList.jsx";
import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";
import { formatOrdinalDate } from "../../lib/format.js";

import EmptyState from "../../components/EmptyState.jsx";
const TOKEN_RE = /\{\{\s*([a-zA-Z0-9_]+)\s*\}\}/g;

const escapeHtml = (v) => String(v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// Empty tokens show as a soft highlighted blank in the PREVIEW only, so HR
// can see at a glance what's still to fill — the saved letter (backend
// _substitute) just gets an empty string.
function substitute(body, values, { markBlanks = false } = {}) {
  return body.replace(TOKEN_RE, (_, key) => {
    const v = values[key];
    if (v == null || v === "") return markBlanks ? `<span class="lt-blank">${escapeHtml(TOKEN_LABELS[key] || key)}</span>` : "";
    return v;
  });
}

// Multi-line tokens get a textarea instead of a single-line input, and each
// non-blank line is wrapped into the given HTML structure before substitution.
const MULTILINE_TOKENS = {
  kras: "numbered",
  termination_reasons: "bullets",
  warning_body: "paragraphs",
};

// Tokens whose value is pre-built HTML (multiline wraps above, or generated
// server-side like the Quarter Red Card month list) — everything else typed
// into the form is escaped, matching the backend's html.escape.
function wrapMultiline(text, mode) {
  const lines = text.split("\n").map((l) => escapeHtml(l.trim())).filter(Boolean);
  if (!lines.length) return "";
  if (mode === "numbered") return `<ol>${lines.map((l) => `<li>${l}</li>`).join("")}</ol>`;
  if (mode === "bullets") return `<ul>${lines.map((l) => `<li>${l}</li>`).join("")}</ul>`;
  return lines.map((l) => `<p>${l}</p>`).join("");
}

// Per-person clauses, mirrored from backend render_clauses/place_clauses so
// the live preview matches the issued letter exactly.
const COND_OPS = [
  ["eq", "is"], ["neq", "is not"], ["in", "is one of (comma list)"], ["contains", "contains"],
  ["gt", ">"], ["gte", "≥"], ["lt", "<"], ["lte", "≤"],
];
const condNum = (t) => { const n = parseFloat(String(t).replace(/,/g, "").trim()); return Number.isNaN(n) ? null : n; };
// Mirrors backend condition_matches: blank/missing field never matches.
function conditionMatches(c, values) {
  const actual = String(values[c.field] ?? "").trim();
  if (!actual) return false;
  const a = actual.toLowerCase(), w = String(c.value ?? "").trim().toLowerCase();
  switch (c.op) {
    case "eq": return a === w;
    case "neq": return a !== w;
    case "in": return w.split(",").map((x) => x.trim()).filter(Boolean).includes(a);
    case "contains": return a.includes(w);
    case "gt": case "gte": case "lt": case "lte": {
      const x = condNum(actual), y = condNum(c.value);
      if (x === null || y === null) return false;
      return { gt: x > y, gte: x >= y, lt: x < y, lte: x <= y }[c.op];
    }
    default: return false;
  }
}
const clauseApplies = (conds, values) => Array.isArray(conds) && conds.length > 0 && conds.every((c) => conditionMatches(c, values));

function renderClauses(clauses) {
  const items = clauses
    .filter((c) => c.included !== false && (c.title.trim() || c.body.trim()))
    .map((c) => {
      const t = escapeHtml(c.title.trim()), b = escapeHtml(c.body.trim()).replace(/\n/g, "<br>");
      const lead = t && b ? `<strong>${t}.</strong> ` : t ? `<strong>${t}</strong>` : "";
      return `<li>${lead}${b}</li>`;
    });
  return items.length ? `<div class="lt-clauses"><p class="lt-clauses-h">Additional terms</p><ol>${items.join("")}</ol></div>` : "";
}

function placeClauses(body, clausesHtml) {
  if (/\{\{\s*clauses\s*\}\}/.test(body)) return body.replace(/\{\{\s*clauses\s*\}\}/g, () => clausesHtml);
  if (!clausesHtml) return body;
  const idx = body.indexOf('<div class="lt-sign"');
  return idx === -1 ? body + clausesHtml : body.slice(0, idx) + clausesHtml + body.slice(idx);
}

// Tokens auto-filled from an existing employee record — anything else on a
// template is left for HR to type in per letter, always editable afterward.
function autofillFromEmployee(employee, profile) {
  if (!employee) return {};
  return {
    employee_name: `${employee.first_name} ${employee.last_name || ""}`.trim(),
    employee_code: employee.employee_code,
    designation: employee.designation || "",
    department: employee.department || "",
    date_of_joining: formatOrdinalDate(employee.date_of_joining),
    joining_date: formatOrdinalDate(employee.date_of_joining),
    start_date: formatOrdinalDate(employee.date_of_joining),
    email: employee.email || "",
    address: profile?.current_address || profile?.permanent_address || "",
  };
}

function autofillFromSubmission(sub) {
  if (!sub) return {};
  const address = [sub.address_line1, sub.address_line2, sub.address_line3, sub.address_line4].filter(Boolean).join(", ");
  const out = {
    employee_name: sub.full_name || "",
    designation: sub.designation || "",
    department: sub.department || "",
    email: sub.email || "",
    address,
  };
  if (sub.date_of_joining) {
    const d = formatOrdinalDate(sub.date_of_joining);
    out.date_of_joining = d; out.joining_date = d; out.start_date = d;
  }
  // Compensation HR entered on the form (only components that were actually filled).
  for (const [from, to] of [["basic", "basic_salary"], ["hra", "hra"], ["conveyance", "conveyance"], ["other_allowance", "other_allowance"]]) {
    if (Number(sub[from]) > 0) out[to] = String(sub[from]);
  }
  if (sub.date_of_offer_letter) out.letter_date = formatOrdinalDate(sub.date_of_offer_letter);
  if (sub.kra) out.kras = sub.kra;
  if (sub.timings_and_days) out.work_hours = sub.timings_and_days;
  return out;
}

const WORK_LOCATION = "Jade Lifestyles India, Madhu Estate, 2nd Floor B wing, Pandurang Budhkar Marg, Lower Parel, Mumbai 400013.";

// Starting values for tokens no employee record can supply — every one of
// these stays editable in the form before the letter is generated.
function defaultsFor(letterType, todayLabel, signatoryName, employeeName) {
  const common = {
    company_name: "JADE Lifestyles India",
    // Every letter is e-signed by Head-HR, so default to that signatory rather than whoever is logged in.
    signatory_name: "Nimit Bavishi",
    signatory_title: "Head - HR",
    letter_date: todayLabel,
  };
  const kv = { ...common };
  if (letterType === "offer_internship") {
    kv.work_location = WORK_LOCATION;
    kv.work_hours = "Monday to Friday - 10:00 am to 6:30 pm; Saturday – 10:00 am to 3:00 pm.";
    kv.duration = "2 months";
  }
  if (letterType === "offer_employment") {
    kv.work_location = WORK_LOCATION;
    kv.work_hours = "10:00am to 07:00pm Monday to Saturday";
    kv.probation_days = "90";
    kv.leave_days = "24";
    kv.acceptance_days = "3";
    kv.kras = "";
  }
  if (letterType === "warning") {
    kv.warning_subject = "Formal Warning Regarding Work Performance and Conduct";
    kv.warning_body = "";
  }
  if (letterType === "termination") {
    kv.termination_reasons = "";
  }
  if (letterType === "relieving") {
    kv.conduct_remark = `We found ${employeeName || "them"} to be hardworking and sincere.`;
  }
  if (letterType === "review_form") {
    kv.review_period = "";
    kv.reviewer_title = "";
  }
  return kv;
}

const TOKEN_LABELS = {
  employee_name: "Employee name", employee_code: "Employee code", designation: "Designation",
  department: "Department", date_of_joining: "Date of joining", email: "Email", address: "Address",
  letter_date: "Letter date", signatory_name: "Signatory name", signatory_title: "Signatory title",
  company_name: "Company name", work_location: "Work location", work_hours: "Hours of work",
  internship_role: "Internship role", stipend: "Stipend", commencement_date: "Commencement date",
  duration: "Duration", joining_date: "Joining date", probation_days: "Probation (days)",
  kras: "Key Responsibility Areas (one per line)", basic_salary: "Basic Salary", hra: "HRA",
  conveyance: "Conveyance", other_allowance: "Other Allowance", total_ctc: "Total CTC",
  leave_days: "Paid leave days/year", acceptance_days: "Days to accept offer",
  offer_letter_date: "Offer letter date", termination_reasons: "Reasons (one per line)",
  start_date: "Start date", end_date: "Last working day", conduct_remark: "Conduct remark",
  warning_subject: "Subject", warning_body: "Details of the issue (one paragraph per line)",
  review_period: "Period of review", reviewer_title: "Reviewer title",
  quarter_label: "Quarter", late_mark_summary: "Late-marking summary", pl_forfeited: "PL days forfeited",
  action_date: "Forfeiture effective date",
};

// Form sections, so a long template (the offer letter has 25+ tokens)
// reads as a few short groups instead of one undifferentiated column.
const TOKEN_GROUPS = [
  { title: "Recipient", keys: ["employee_name", "employee_code", "designation", "department", "email", "address", "date_of_joining"] },
  { title: "Role & terms", keys: ["internship_role", "joining_date", "commencement_date", "duration", "work_location", "work_hours", "probation_days", "leave_days", "acceptance_days", "kras", "offer_letter_date", "start_date", "end_date", "review_period", "reviewer_title"] },
  { title: "Compensation", keys: ["stipend", "basic_salary", "hra", "conveyance", "other_allowance", "total_ctc"] },
  { title: "Letter content", keys: ["warning_subject", "warning_body", "termination_reasons", "conduct_remark", "quarter_label", "late_mark_summary", "pl_forfeited", "action_date"] },
  { title: "Sign-off", keys: ["letter_date", "signatory_name", "signatory_title", "company_name"] },
];

const MONEY_TOKENS = new Set(["basic_salary", "hra", "conveyance", "other_allowance", "total_ctc"]);

// Hub card metadata for the built-in letter types. HR-created types fall
// back to the "Custom" group with a generic description.
const LETTER_META = {
  offer_employment: { group: "Hiring", icon: Briefcase, blurb: "Full-time offer with role, CTC breakup, probation and policy terms, plus an acceptance slip." },
  offer_internship: { group: "Hiring", icon: GraduationCap, blurb: "Internship offer with role, stipend, duration and an acceptance slip." },
  confirmation: { group: "During employment", icon: UserCheck, blurb: "Confirms employment after a successful probation period." },
  review_form: { group: "During employment", icon: FileSignature, blurb: "Probation review form for the reviewer and HOD to rate and sign." },
  warning: { group: "Conduct", icon: ShieldAlert, blurb: "Formal warning for performance or conduct, with acknowledgement of receipt." },
  final_warning: { group: "Conduct", icon: ShieldAlert, blurb: "Quarter Red Card final warning. Issued automatically by the late-arrival policy run." },
  termination: { group: "Exit", icon: UserMinus, blurb: "Termination of employment, listing the reasons and handover steps." },
  relieving: { group: "Exit", icon: FileText, blurb: "Relieving and experience letter with service dates and conduct remark." },
};
const GROUP_ORDER = ["Hiring", "During employment", "Conduct", "Exit", "Custom"];

const OFFICE_ADDRESS = "101 Raheja Xion, Dr. Ambedkar Road, Byculla (East), Mumbai 400027, India";
const HR_CONTACT = "team.hr@jadecouture.com";

// The printable page: letterhead, letter body, footer. One component for
// the generator preview, issued-letter view, print and PDF, so all four
// are guaranteed to match.
function LetterSheet({ html, sheetRef }) {
  return (
    <article ref={sheetRef} className="letter-sheet relative mx-auto w-full max-w-[794px] bg-white shadow-stamp px-6 py-8 sm:px-14 sm:py-12">
      <header className="flex flex-col items-center text-center mb-8">
        <img src="/jade-letterhead-logo.png" alt="JADE" className="h-[60px] w-auto" crossOrigin="anonymous" />
        <div className="w-full mt-5 border-t border-ink/70" />
        <div className="w-full mt-[3px] border-t border-ink/20" />
      </header>
      <div className="letter-doc" dangerouslySetInnerHTML={{ __html: html }} />
      <footer className="mt-12 pt-3 border-t border-ink/15 text-center text-[9.5px] leading-relaxed tracking-[0.06em] text-ink/50">
        <p>JADE Lifestyles India · {OFFICE_ADDRESS}</p>
        <p>{HR_CONTACT}</p>
      </footer>
    </article>
  );
}

// Prints JUST the letter: the admin layout is a fixed-height flex shell
// with an always-visible dark sidebar, so window.print() on the page
// printed the sidebar and clipped the letter at one screen. A throwaway
// iframe with the app's stylesheets and only the sheet inside gives a
// clean multi-page A4 print.
function printSheet(el, title) {
  if (!el) return;
  const iframe = document.createElement("iframe");
  iframe.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;visibility:hidden";
  document.body.appendChild(iframe);
  const styles = [...document.querySelectorAll('link[rel="stylesheet"], style')].map((n) => n.outerHTML).join("\n");
  const doc = iframe.contentDocument;
  doc.open();
  doc.write(`<!doctype html><html><head><meta charset="utf-8"><title>${escapeHtml(title || "Letter")}</title>${styles}
<style>
  @page { size: A4; margin: 14mm 0 16mm; }
  html, body { background: #fff !important; margin: 0; }
  .letter-sheet { box-shadow: none !important; max-width: none !important; padding: 0 18mm !important; }
  .lt-blank { background: none !important; border-bottom: 1px solid #999; color: transparent !important; }
</style></head><body>${el.outerHTML}</body></html>`);
  doc.close();
  const go = () => {
    iframe.contentWindow.focus();
    iframe.contentWindow.print();
    setTimeout(() => iframe.remove(), 1000);
  };
  const fonts = doc.fonts?.ready || Promise.resolve();
  const imgs = [...doc.images].map((img) => (img.complete ? null : new Promise((r) => { img.onload = img.onerror = r; })));
  Promise.all([fonts, ...imgs]).then(() => setTimeout(go, 150));
}

// html2pdf's worker is a thenable, so it must never be returned from an
// async function or awaited directly — that "resolves" it to undefined and
// .save()/.outputPdf() are lost. Run the final step here instead.
async function sheetToPdf(el, filename, output = "save") {
  const worker = html2pdf()
    .set({
      margin: [12, 0, 14, 0],
      filename,
      image: { type: "jpeg", quality: 0.92 },
      html2canvas: { scale: 2, useCORS: true, backgroundColor: "#ffffff" },
      jsPDF: { unit: "mm", format: "a4", orientation: "portrait" },
      pagebreak: { mode: ["css", "legacy"], avoid: ["p", "li", "tr", ".lt-to", ".lt-sign", ".lt-accept", ".lt-callout", ".lt-lines", "header"] },
    })
    .from(el);
  if (output === "save") {
    await worker.save();
    return null;
  }
  return worker.outputPdf("datauristring");
}

function pdfFilename(title, name) {
  const slug = (s) => (s || "").trim().replace(/[^a-zA-Z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return `${[slug(title), slug(name)].filter(Boolean).join("_") || "Letter"}.pdf`;
}

const inputCls = "w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500";
const labelCls = "block text-[11px] font-semibold text-ink/70 mb-1";
const primaryBtn = "flex items-center justify-center gap-2 bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50 transition-colors";
const secondaryBtn = "flex items-center justify-center gap-2 border border-ink/15 bg-paper text-ink px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:border-jade-500 hover:text-jade-700 disabled:opacity-50 transition-colors";

const NEW_TEMPLATE_SCAFFOLD = `<p class="lt-dateline"><span>Mumbai</span><span><strong>{{letter_date}}</strong></span></p>
<div class="lt-to"><span class="lt-label">To</span><strong>{{employee_name}}</strong><br>{{designation}}, {{department}}</div>
<p class="lt-subject">Subject of the letter</p>
<p>Dear {{employee_name}},</p>
<p>[Letter body goes here.]</p>
<div class="lt-sign"><p>Yours sincerely,<br>For <strong>{{company_name}}</strong></p><div class="lt-sign-space"></div><p><span class="lt-sign-name"><strong>{{signatory_name}}</strong></span><br><span class="lt-sign-meta">{{signatory_title}}</span></p></div>
`;

function slugify(title) {
  return title.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "letter";
}

// A word-processor style editor for letters: type text, format it, drop in fields
// ({{employee_name}} etc.) from a menu — no HTML knowledge needed. It produces the
// <p>/<strong>/<ol>/<ul> markup the letter pipeline expects. Used to write letter
// templates, to edit a whole letter before it is issued, and on issued drafts.
// `bare` removes the box so it can sit inside the letter sheet and look like the letter.
function RichTextEditor({ value, onChange, fields = [], bare = false, minHeight = 420 }) {
  const editorRef = useRef(null);
  const loadedValue = useRef(null);
  const savedRange = useRef(null);
  const [source, setSource] = useState(false);

  useEffect(() => {
    if (editorRef.current && loadedValue.current !== value) {
      editorRef.current.innerHTML = value;
      loadedValue.current = value;
    }
  }, [value, source]);

  const emit = () => {
    if (!editorRef.current) return;
    loadedValue.current = editorRef.current.innerHTML;
    onChange(editorRef.current.innerHTML);
  };

  const remember = () => {
    const sel = window.getSelection();
    if (sel && sel.rangeCount && editorRef.current?.contains(sel.anchorNode)) savedRange.current = sel.getRangeAt(0).cloneRange();
  };
  const restore = () => {
    editorRef.current?.focus();
    if (savedRange.current) {
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(savedRange.current);
    }
  };

  const exec = (command, arg) => {
    restore();
    document.execCommand(command, false, arg);
    emit();
  };

  const insertField = (key) => {
    if (!key) return;
    let token = key;
    if (key === "__new") {
      const name = window.prompt("Name of the new field (e.g. notice_period). It becomes a blank you fill in for each letter.");
      token = slugify(name || "");
      if (!name || !token) return;
    }
    restore();
    document.execCommand("insertText", false, `{{${token}}}`);
    emit();
  };

  const btn = (command, label, Icon, arg) => (
    <button
      key={label} type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => exec(command, arg)} title={label} aria-label={label}
      className="p-1.5 rounded-sm border border-ink/15 bg-paper text-ink hover:border-jade-500 hover:text-jade-600 transition-colors"
    >
      <Icon size={14} />
    </button>
  );
  const sep = <span className="w-px bg-ink/15 mx-0.5" />;

  return (
    <div>
      <div className={`flex flex-wrap items-center gap-1.5 mb-2 ${bare ? "sticky top-0 z-10 bg-manila/90 backdrop-blur py-1.5 px-2 rounded-sm" : ""}`}>
        {btn("undo", "Undo", Undo2)}{btn("redo", "Redo", Redo2)}{sep}
        {btn("bold", "Bold", Bold)}{btn("italic", "Italic", Italic)}{btn("underline", "Underline", Underline)}{sep}
        {btn("formatBlock", "Heading", Heading2, "h3")}<button key="para" type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => exec("formatBlock", "p")} title="Normal paragraph" aria-label="Normal paragraph" className="px-2 py-1 rounded-sm border border-ink/15 bg-paper text-ink text-sm hover:border-jade-500 hover:text-jade-600 transition-colors">¶</button>{sep}
        {btn("justifyLeft", "Align left", AlignLeft)}{btn("justifyCenter", "Align centre", AlignCenter)}{btn("justifyRight", "Align right", AlignRight)}{sep}
        {btn("insertOrderedList", "Numbered list", ListOrdered)}{btn("insertUnorderedList", "Bullet list", List)}{sep}
        {btn("removeFormat", "Clear formatting", RemoveFormatting)}
        {fields.length > 0 && (
          <select
            value="" onChange={(e) => insertField(e.target.value)} onMouseDown={remember}
            className="ml-1 rounded-sm border border-ink/15 bg-paper px-2 py-1.5 text-xs text-ink"
            aria-label="Insert a field"
          >
            <option value="">+ Insert field…</option>
            {fields.map((f) => <option key={f.key} value={f.key}>{f.label}</option>)}
            <option value="__new">New field…</option>
          </select>
        )}
        <button
          type="button" onClick={() => setSource((v) => !v)} title="Edit the raw HTML"
          className={`ml-auto inline-flex items-center gap-1 px-2 py-1.5 rounded-sm border text-xs ${source ? "border-jade-500 text-jade-700 bg-jade-50" : "border-ink/15 text-ink/70 bg-paper"}`}
        >
          <Code2 size={13} /> HTML
        </button>
      </div>
      {source ? (
        <textarea aria-label="HTML source"
          value={value} onChange={(e) => onChange(e.target.value)} spellCheck={false}
          className="w-full font-mono text-xs rounded-sm border border-ink/15 bg-paper px-4 py-2 text-ink focus:outline-none focus:ring-2 focus:ring-jade-500"
          style={{ minHeight }}
        />
      ) : (
        <div
          ref={editorRef} contentEditable suppressContentEditableWarning onInput={emit} onBlur={remember} onKeyUp={remember} onMouseUp={remember}
          onFocus={() => document.execCommand("defaultParagraphSeparator", false, "p")}
          style={{ minHeight }}
          className={`letter-doc w-full text-sm text-ink focus:outline-none ${bare ? "" : "rounded-sm border border-ink/15 bg-paper px-4 py-2 focus:ring-2 focus:ring-jade-500"}`}
        />
      )}
    </div>
  );
}

// The letter sheet (letterhead + footer stay fixed company branding) with the body editable in place.
function EditableLetterSheet({ html, onChange, fields }) {
  return (
    <article className="letter-sheet relative mx-auto w-full max-w-[794px] bg-white shadow-stamp px-6 py-8 sm:px-14 sm:py-12 ring-2 ring-jade-500/40">
      <header className="flex flex-col items-center text-center mb-6">
        <img src="/jade-letterhead-logo.png" alt="JADE" className="h-[60px] w-auto" crossOrigin="anonymous" />
        <div className="w-full mt-5 border-t border-ink/70" />
        <div className="w-full mt-[3px] border-t border-ink/20" />
      </header>
      <RichTextEditor bare value={html} onChange={onChange} fields={fields} minHeight={360} />
      <footer className="mt-12 pt-3 border-t border-ink/15 text-center text-[9.5px] leading-relaxed tracking-[0.06em] text-ink/50">
        <p>JADE Lifestyles India · {OFFICE_ADDRESS}</p>
        <p>{HR_CONTACT}</p>
      </footer>
    </article>
  );
}

const FIELD_OPTIONS = Object.entries(TOKEN_LABELS).map(([key, label]) => ({ key, label }));

function TemplateEditor({ template, onClose, onSaved, onDeleted, templates = [] }) {
  const confirm = useConfirm();
  const isNew = !template;
  const [letterType, setLetterType] = useState(template?.letter_type || "");
  const [typeEdited, setTypeEdited] = useState(false);
  const [title, setTitle] = useState(template?.title || "");
  const [body, setBody] = useState(template?.body || NEW_TEMPLATE_SCAFFOLD);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");
  const tokens = useMemo(() => [...new Set([...body.matchAll(TOKEN_RE)].map((m) => m[1]))].filter((t) => t !== "clauses"), [body]);
  // Order HR wants the input fields filled in. null = untouched (default order, nothing sent on save).
  const [fieldOrder, setFieldOrder] = useState(null);
  const orderedTokens = useMemo(() => {
    const saved = fieldOrder ?? template?.field_order ?? [];
    return [...tokens].sort((a, b) => {
      const ia = saved.indexOf(a), ib = saved.indexOf(b);
      return (ia === -1 ? 1e6 : ia) - (ib === -1 ? 1e6 : ib);
    });
  }, [tokens, fieldOrder, template]);
  // Fields HR can insert: the standard ones plus any custom field already used in this letter.
  const insertable = useMemo(() => [
    ...FIELD_OPTIONS,
    ...tokens.filter((t) => !TOKEN_LABELS[t]).map((t) => ({ key: t, label: t.replace(/_/g, " ") })),
  ], [tokens]);
  const [startFrom, setStartFrom] = useState("");
  const useAsStart = (type) => {
    setStartFrom(type);
    const t = templates.find((x) => x.letter_type === type);
    setBody(t ? t.body : NEW_TEMPLATE_SCAFFOLD);
  };

  const onTitleChange = (value) => {
    setTitle(value);
    if (isNew && !typeEdited) setLetterType(slugify(value));
  };

  const save = async () => {
    setSaving(true);
    setError("");
    try {
      if (isNew) {
        const { data } = await api.post("/api/letters/templates", { letter_type: letterType, title, body });
        onSaved(data, true);
      } else {
        const { data } = await api.put(`/api/letters/templates/${template.letter_type}`, { title, body, ...(fieldOrder ? { field_order: fieldOrder } : {}) });
        onSaved(data, false);
      }
    } catch (err) {
      setError(err.response?.data?.detail || "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!(await confirm(`Delete the "${template.title}" template? This can’t be undone.`, { danger: true, confirmLabel: "Delete" }))) return;
    setDeleting(true);
    setError("");
    try {
      await api.delete(`/api/letters/templates/${template.letter_type}`);
      onDeleted(template.letter_type);
    } catch (err) {
      setError(err.response?.data?.detail || "Delete failed");
      setDeleting(false);
    }
  };

  return (
    <div>
      <button onClick={onClose} className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink transition-colors mb-4">
        <ArrowLeft size={13} /> Back to letters
      </button>
      <h2 className="font-display text-2xl text-ink mb-1">{isNew ? "Create a letter" : "Edit letter template"}</h2>
      <p className="text-sm text-ink/70 mb-5">
        Write the letter as you would in a word processor. Use <strong>Insert field</strong> for anything that changes per person (name, designation, salary…); you’ll fill those in each time you issue the letter.
      </p>

      <div className="bg-paper rounded-sm shadow-card p-6 mb-4">
        <label htmlFor="fld-526" className="block text-xs font-semibold text-ink/70 mb-1.5">Title</label>
        <input id="fld-526"
          value={title}
          onChange={(e) => onTitleChange(e.target.value)}
          placeholder="e.g. Increment Letter"
          className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink mb-4 focus:outline-none focus:ring-2 focus:ring-jade-500"
        />
        {isNew && (
          <>
            <label htmlFor="fld-535" className="block text-xs font-semibold text-ink/70 mb-1.5">Type key</label>
            <input id="fld-535"
              value={letterType}
              onChange={(e) => { setTypeEdited(true); setLetterType(slugify(e.target.value)); }}
              className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink font-nums mb-4 focus:outline-none focus:ring-2 focus:ring-jade-500"
            />
          </>
        )}
        {isNew && templates.length > 0 && (
          <div className="mb-4">
            <label htmlFor="fld-545" className="block text-xs font-semibold text-ink/70 mb-1.5">Start from</label>
            <select id="fld-545" value={startFrom} onChange={(e) => useAsStart(e.target.value)} className="w-full rounded-sm border border-ink/15 bg-paper px-4 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-jade-500">
              <option value="">A blank letter (date, recipient, subject, signature)</option>
              {templates.map((t) => <option key={t.letter_type} value={t.letter_type}>A copy of: {t.title}</option>)}
            </select>
          </div>
        )}
        <label className="block text-xs font-semibold text-ink/70 mb-1.5">Letter body</label>
        <RichTextEditor value={body} onChange={setBody} fields={insertable} />
        {tokens.length > 0 && (
          <p className="text-xs text-ink/70 mt-2">Tokens found: {tokens.join(", ")}</p>
        )}
        {orderedTokens.length > 1 && (
          <div className="mt-4 border border-ink/10 rounded-sm p-3">
            <p className="text-xs font-semibold text-ink/80">Order of the input fields</p>
            <p className="text-[11px] text-ink/60 mb-2">Drag the grip (or use the arrows) to set the order HR fills these in when issuing this letter. Fields stay inside their section.</p>
            <SortableList
              as="ol" className="grid sm:grid-cols-2 gap-1.5" items={orderedTokens} getKey={(t) => t} onReorder={setFieldOrder}
              renderItem={(t, i, handle) => (
                <div className="flex items-center gap-2 rounded-sm border border-ink/10 bg-paper px-2 py-1 text-xs text-ink">
                  {handle}<span className="truncate">{TOKEN_LABELS[t] || t.replace(/_/g, " ")}</span>
                </div>
              )}
            />
          </div>
        )}
        {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5 mt-3">{error}</p>}
        <div className="flex justify-between items-center mt-4">
          {!isNew ? (
            <button
              onClick={remove}
              disabled={deleting}
              className="text-xs text-rust-500 hover:underline disabled:opacity-50"
            >
              {deleting ? "Deleting…" : "Delete template"}
            </button>
          ) : <span />}
          <button
            onClick={save}
            disabled={saving || !title.trim() || (isNew && !letterType.trim())}
            className="flex items-center gap-2 bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50 transition-colors"
          >
            <Save size={15} /> {saving ? "Saving…" : isNew ? "Create Template" : "Save Template"}
          </button>
        </div>
      </div>
    </div>
  );
}

function FieldInput({ token, value, onChange }) {
  if (MULTILINE_TOKENS[token]) {
    return <textarea aria-label="Field value" value={value} onChange={(e) => onChange(e.target.value)} rows={4} className={inputCls} />;
  }
  if (MONEY_TOKENS.has(token)) {
    return (
      <div className="relative">
        <span className="absolute left-3 top-1/2 -translate-y-1/2 text-sm text-ink/50">₹</span>
        <input aria-label="Field value" value={value} onChange={(e) => onChange(e.target.value)} className={`${inputCls} pl-7 font-nums`} inputMode="decimal" />
      </div>
    );
  }
  return <input aria-label="Field value" value={value} onChange={(e) => onChange(e.target.value)} className={inputCls} />;
}

function LetterGenerator({ template, onClose, onIssued, candidateId = null, submissionId = null, initialEmployeeId = null }) {
  const { user, can } = useAuth();
  const confirm = useConfirm();
  const todayLabel = formatOrdinalDate(new Date().toISOString());
  const [mode, setMode] = useState(candidateId ? "new" : submissionId ? "form" : "existing"); // existing | new | form
  const [submissions, setSubmissions] = useState([]);
  const [submissionPick, setSubmissionPick] = useState(submissionId || "");
  const [employees, setEmployees] = useState([]);
  const [employeeId, setEmployeeId] = useState("");
  const [fieldValues, setFieldValues] = useState(() => defaultsFor(template.letter_type, todayLabel, user?.name));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  // null = the letter follows the template + form + clauses. A string = HR has edited the whole
  // letter by hand; that text is what gets issued and the form on the left no longer rewrites it.
  const [editedHtml, setEditedHtml] = useState(null);
  // Clause picker: library clauses (ticked/edited per person) + one-off custom ones.
  const [clauses, setClauses] = useState([]); // {key, title, body, included, custom}

  useEffect(() => {
    api.get("/api/letters/clauses", { params: { letter_type: template.letter_type } })
      .then(({ data }) => {
        const list = data.map((c) => ({ key: c.id, title: c.title, body: c.body, included: !!c.default_on, custom: false, conditions: c.conditions || [], touched: false }));
        setClauses([...list.filter((c) => c.included), ...list.filter((c) => !c.included)]);
      })
      .catch(() => {});
  }, [template.letter_type]);

  useEffect(() => {
    // Every employee, active or not — Relieving/Termination letters are
    // almost always written for someone who has already been deactivated.
    api.get("/api/employees", { params: { lite: true, include_inactive: true } }).then(({ data }) => {
      const sorted = [...data].sort((a, b) => {
        if (a.is_active !== b.is_active) return a.is_active ? -1 : 1;
        return `${a.first_name} ${a.last_name || ""}`.localeCompare(`${b.first_name} ${b.last_name || ""}`);
      });
      setEmployees(sorted);
    });
  }, []);

  // Arrived from a Careers applicant ("Create offer letter"): prefill the candidate's details. HR still enters pay, joining date and the rest.
  useEffect(() => {
    if (!candidateId) return;
    api.get(`/api/careers/applications/${candidateId}`).then(({ data }) => {
      const a = data.application || {}, job = data.job || {};
      setFieldValues((prev) => ({ ...prev, employee_name: a.full_name || "", designation: job.title || "", department: job.department || "", email: a.email || "", address: prev.address || "" }));
      setEditedHtml(null); // never keep a hand-edit snapshot taken before these details arrived
    }).catch(() => {});
  }, [candidateId]);

  // Joining-form candidates (onboarding is filled in BEFORE the offer letter): HR picks the submission and the letter fills itself in.
  // Needs onboarding.manage; without it the list is simply empty and the other sources still work.
  useEffect(() => {
    api.get("/api/onboarding/submissions").then(({ data }) => setSubmissions(data.filter((x) => x.status !== "rejected"))).catch(() => {});
  }, []);

  const applySubmission = async (id) => {
    setSubmissionPick(id);
    if (!id) return;
    try {
      const { data } = await api.get(`/api/onboarding/submissions/${id}`);
      setFieldValues((prev) => ({
        ...prev,
        ...defaultsFor(template.letter_type, todayLabel, user?.name),
        ...autofillFromSubmission(data),
      }));
      // A "whole letter" edit snapshot taken before these details loaded still has them
      // blank, and issuing it sent the blanks out. Follow the form again instead.
      setEditedHtml(null);
    } catch {
      setError("Could not load that joining form");
    }
  };

  useEffect(() => { if (submissionId) applySubmission(submissionId); }, [submissionId]); // eslint-disable-line react-hooks/exhaustive-deps

  const applyEmployee = async (id) => {
    setEmployeeId(id);
    if (!id) return;
    const [{ data: employee }, { data: profile }] = await Promise.all([
      api.get(`/api/employees/${id}`),
      api.get(`/api/employees/${id}/profile`),
    ]);
    setFieldValues((prev) => ({
      ...prev,
      ...defaultsFor(template.letter_type, todayLabel, user?.name, `${employee.first_name} ${employee.last_name || ""}`.trim()),
      ...autofillFromEmployee(employee, profile),
    }));
    // Same as applySubmission: drop a stale hand-edit snapshot so the filled details show.
    setEditedHtml(null);
  };

  // Arrived from "Prepare letter" (?employee=): fill in that person once. Only prefills; issuing stays a click.
  const prefilled = useRef(false);
  const [prefillError, setPrefillError] = useState("");
  useEffect(() => {
    if (!initialEmployeeId || mode !== "existing" || prefilled.current) return;
    prefilled.current = true;
    const unknown = () => {
      setEmployeeId("");
      setPrefillError("Could not find that employee. Pick one from the list.");
    };
    if (!/^[\w-]+$/.test(initialEmployeeId)) { unknown(); return; }
    applyEmployee(initialEmployeeId).catch(unknown);
  }, [initialEmployeeId]);

  const setField = (key, value) => setFieldValues((prev) => ({ ...prev, [key]: value }));

  const previewValues = useMemo(() => {
    const out = {};
    for (const [key, v] of Object.entries(fieldValues)) {
      out[key] = MULTILINE_TOKENS[key] ? wrapMultiline(v || "", MULTILINE_TOKENS[key]) : escapeHtml(v ?? "");
    }
    return out;
  }, [fieldValues]);

  const previewHtml = useMemo(
    () => substitute(placeClauses(template.body, renderClauses(clauses)), previewValues, { markBlanks: true }),
    [template.body, previewValues, clauses],
  );
  const startEditingLetter = () =>
    setEditedHtml(substitute(placeClauses(template.body, renderClauses(clauses)), previewValues, { markBlanks: false }));
  const letterFields = useMemo(() => [
    ...FIELD_OPTIONS,
    ...template.tokens.filter((t) => !TOKEN_LABELS[t]).map((t) => ({ key: t, label: t.replace(/_/g, " ") })),
  ], [template.tokens]);

  // Conditional clauses follow the form values until HR ticks/unticks one by hand.
  useEffect(() => {
    setClauses((cs) => {
      let changed = false;
      const next = cs.map((c) => {
        if (c.touched || !c.conditions?.length) return c;
        const on = clauseApplies(c.conditions, fieldValues);
        if (on === c.included) return c;
        changed = true;
        return { ...c, included: on };
      });
      return changed ? inLetterFirst(next) : cs;
    });
  }, [fieldValues, clauses.length]);
  // Invariant: clauses in the letter come first, in the order HR gave them; the rest of the library follows.
  const inLetterFirst = (cs) => [...cs.filter((c) => c.included), ...cs.filter((c) => !c.included)];
  const updateClause = (key, patch) => setClauses((cs) => inLetterFirst(cs.map((c) => (c.key === key ? { ...c, ...patch, ...("included" in patch ? { touched: true } : {}) } : c))));
  const removeClause = (key) => setClauses((cs) => cs.filter((c) => c.key !== key));
  const reorderIncluded = (next) => setClauses((cs) => [...next, ...cs.filter((c) => !c.included)]);
  const [clauseSearch, setClauseSearch] = useState("");
  const [newClause, setNewClause] = useState(null); // { title, body, saveToLibrary }
  const [clauseError, setClauseError] = useState("");
  const inLetter = clauses.filter((c) => c.included);
  const availableClauses = clauses.filter((c) => !c.included && `${c.title} ${c.body}`.toLowerCase().includes(clauseSearch.trim().toLowerCase()));
  const addNewClause = async () => {
    setClauseError("");
    if (!newClause.title.trim() || !newClause.body.trim()) { setClauseError("Give the clause a title and its text"); return; }
    let entry = { key: `custom-${Date.now()}`, title: newClause.title.trim(), body: newClause.body.trim(), included: true, custom: true, touched: true };
    if (newClause.saveToLibrary) {
      try {
        const { data } = await api.post("/api/letters/clauses", { title: entry.title, body: entry.body, letter_type: template.letter_type });
        entry = { ...entry, key: data.id, custom: false, conditions: [] };
      } catch (err) { setClauseError(err.response?.data?.detail || "Could not save it to the library"); return; }
    }
    setClauses((cs) => inLetterFirst([...cs, entry]));
    setNewClause(null);
  };

  const groups = useMemo(() => {
    const placed = new Set();
    const out = TOKEN_GROUPS.map((g) => {
      const order = template.field_order || [];
      const keys = g.keys.filter((k) => template.tokens.includes(k));
      if (order.length) keys.sort((a, b) => (order.indexOf(a) === -1 ? 1e6 : order.indexOf(a)) - (order.indexOf(b) === -1 ? 1e6 : order.indexOf(b)));
      keys.forEach((k) => placed.add(k));
      return { ...g, keys };
    });
    const rest = template.tokens.filter((t) => !placed.has(t));
    const ord = template.field_order || [];
    if (ord.length) rest.sort((a, b) => (ord.indexOf(a) === -1 ? 1e6 : ord.indexOf(a)) - (ord.indexOf(b) === -1 ? 1e6 : ord.indexOf(b)));
    if (rest.length) out.splice(out.length - 1, 0, { title: "Other details", keys: rest });
    return out.filter((g) => g.keys.length);
  }, [template.tokens, template.field_order]);

  const missing = template.tokens.filter((t) => !(fieldValues[t] || "").trim());

  const generate = async () => {
    setSaving(true);
    setError("");
    try {
      const { data } = await api.post("/api/letters/generate", {
        letter_type: template.letter_type,
        employee_id: mode === "existing" ? (employeeId || null) : null,
        // Raw values — the backend escapes them and wraps the multi-line ones.
        field_values: { ...Object.fromEntries(template.tokens.map((t) => [t, fieldValues[t] || ""])), signatory_email: fieldValues.signatory_email || "",
          ...(fieldValues.reporting_manager ? { reporting_manager: fieldValues.reporting_manager } : {}) },
        clauses: clauses.filter((c) => c.included).map((c) => ({ title: c.title, body: c.body })),
        ...(editedHtml !== null ? { rendered_body: editedHtml } : {}),
      });
      onIssued(data.id);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not generate letter");
      setSaving(false);
    }
  };

  return (
    <div>
      <button onClick={onClose} className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink transition-colors mb-4">
        <ArrowLeft size={13} /> Back to letters
      </button>
      <div className="flex flex-wrap items-end justify-between gap-4 mb-5">
        <div>
          <p className="text-[11px] font-semibold text-jade-600 mb-1">New letter</p>
          <h2 className="font-display text-2xl text-ink">{template.title}</h2>
        </div>
        <p className="text-xs text-ink/60">
          {missing.length ? `${missing.length} field${missing.length === 1 ? "" : "s"} still blank, highlighted in the preview` : "All fields filled"}
        </p>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[minmax(320px,400px)_1fr] gap-6 items-start">
        <div className="xl:sticky xl:top-4 space-y-4">
          <div className="bg-paper rounded-sm shadow-card p-5">
            <p className={labelCls}>Letter for</p>
            <div className="grid grid-cols-3 gap-1 p-1 bg-manila rounded-sm mb-3 text-xs font-semibold">
              {[["form", "Joining form"], ["existing", "Existing employee"], ["new", "New / not in system"]].map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setMode(k)}
                  className={`py-1.5 rounded-sm transition-colors ${mode === k ? "bg-paper text-ink shadow-card" : "text-ink/60 hover:text-ink"}`}
                >
                  {label}
                </button>
              ))}
            </div>
            {mode === "form" ? (
              <>
                <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Joining form</span><select value={submissionPick} onChange={(e) => applySubmission(e.target.value)} className={inputCls}>
                  <option value="">Select a joining form…</option>
                  {submissions.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.full_name}{x.designation ? ` — ${x.designation}` : ""}{x.status === "approved" ? " (approved)" : ""}
                    </option>
                  ))}
                </select></label>
                <p className="text-xs text-ink/60 mt-2">The candidate’s joining-form details fill in below. Add pay and anything else, then generate and send for approval.</p>
              </>
            ) : mode === "existing" ? (
              <><label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Employee</span><select value={employeeId} onChange={(e) => { setPrefillError(""); applyEmployee(e.target.value); }} className={inputCls}>
                <option value="">Select an employee…</option>
                {employees.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.employee_code} — {e.first_name} {e.last_name}{!e.is_active ? " (Inactive)" : ""}
                  </option>
                ))}
              </select></label>
              {prefillError && <p role="alert" className="text-xs text-rust-500 mt-2">{prefillError}</p>}</>
            ) : (
              <p className="text-xs text-ink/60">Type the candidate’s details below. Add their email so the letter can be sent to them.</p>
            )}
          </div>

          <div className="bg-paper rounded-sm shadow-card divide-y divide-ink/10 xl:max-h-[calc(100vh-330px)] xl:overflow-y-auto">
            {groups.map((g) => (
              <fieldset key={g.title} className="p-5 space-y-4">
                <legend className="sr-only">{g.title}</legend>
                <p className="font-display text-base text-ink">{g.title}</p>
                {g.keys.includes("designation") && String(template.letter_type || "").startsWith("offer") && (
                  <div>
                    <label className={labelCls}>Reports to (feeds the org chart)</label>
                    <select aria-label="Reports to" value={fieldValues.reporting_manager || ""} onChange={(e) => setFieldValues((prev) => ({ ...prev, reporting_manager: e.target.value }))} className={inputCls}>
                      <option value="">Not decided yet</option>
                      {employees.filter((e) => e.is_active).map((e) => (
                        <option key={e.id} value={`${e.first_name} ${e.last_name || ""}`.trim()}>{e.first_name} {e.last_name || ""}{e.designation ? `, ${e.designation}` : ""}</option>
                      ))}
                    </select>
                    <p className="text-[11px] text-ink/50 mt-1">Not printed on the letter. When this person joins, approving their onboarding form fills in their reporting manager from here.</p>
                  </div>
                )}
                {g.keys.includes("signatory_name") && (
                  <div>
                    <label className={labelCls}>Signatory from Team JADE</label>
                    <select aria-label="Signatory" value={fieldValues.signatory_email || ""} onChange={(e) => {
                      // Keep the live preview in step; the server re-derives the printed name/title from the employee record.
                      const emp = employees.find((x) => x.employee_code === e.target.value);
                      setFieldValues((prev) => ({
                        ...prev,
                        signatory_email: e.target.value,
                        signatory_name: emp ? `${emp.first_name} ${emp.last_name || ""}`.trim() : "Nimit Bavishi",
                        signatory_title: emp ? (emp.designation || prev.signatory_title) : "Head - HR",
                      }));
                    }} className={inputCls}>
                      <option value="">Default: Nimit Bavishi, Head - HR</option>
                      {employees.filter((e) => e.is_active).map((e) => (
                        <option key={e.id} value={e.employee_code}>{e.employee_code} - {e.first_name} {e.last_name || ""}{e.designation ? `, ${e.designation}` : ""}</option>
                      ))}
                    </select>
                    <p className="text-[11px] text-ink/50 mt-1">The name and designation printed under the signature are taken from this person's employee record, not typed in.</p>
                  </div>
                )}
                {g.keys.filter((token) => token !== "signatory_name" && token !== "signatory_title").map((token) => (
                  <div key={token}>
                    <label className={labelCls}>{TOKEN_LABELS[token] || token.replace(/_/g, " ")}</label>
                    <FieldInput token={token} value={fieldValues[token] || ""} onChange={(v) => setField(token, v)} />
                  </div>
                ))}
              </fieldset>
            ))}
            <fieldset className="p-5 space-y-4">
              <legend className="sr-only">Clauses for this person</legend>
              <div>
                <p className="font-display text-base text-ink">Clauses in this letter ({inLetter.length})</p>
                <p className="text-xs text-ink/60">They print above the signature in this order. Drag to re-sequence; edit the wording for this letter only.</p>
              </div>
              {inLetter.length === 0 && <p className="text-xs text-ink/60 border border-dashed border-ink/20 rounded-sm px-3 py-4 text-center">No clauses yet. Add one from the library below, or write a new one.</p>}
              <SortableList
                as="ol" className="space-y-2" items={inLetter} getKey={(c) => c.key} onReorder={reorderIncluded}
                renderItem={(c, i, handle) => (
                  <div className="rounded-sm border border-jade-500/50 bg-jade-50/40 p-3 space-y-2">
                    <div className="flex items-center gap-2">
                      {handle}
                      <span className="text-xs font-nums text-ink/50 w-4 text-right">{i + 1}.</span>
                      <input aria-label="Clause title" value={c.title} onChange={(e) => updateClause(c.key, { title: e.target.value })} placeholder="Clause title" className={`${inputCls} py-1`} />
                      {c.conditions?.length > 0 && (
                        <span className="text-[10px] text-jade-700 whitespace-nowrap" title={c.conditions.map((k) => `${k.field} ${k.op} ${k.value}`).join(" AND ")}>{c.touched ? "manual" : "auto"}</span>
                      )}
                      <button
                        type="button" aria-label="Take this clause out of the letter"
                        onClick={() => (c.custom ? removeClause(c.key) : updateClause(c.key, { included: false }))}
                        className="text-xs text-rust-500 whitespace-nowrap"
                      >Take out</button>
                    </div>
                    <textarea aria-label="Clause text" value={c.body} onChange={(e) => updateClause(c.key, { body: e.target.value })} rows={3} placeholder="Clause text (edits apply to this letter only)" className={inputCls} />
                  </div>
                )}
              />

              <div className="border-t border-ink/10 pt-3 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-sm font-semibold text-ink">Add a clause</p>
                  {!newClause && (
                    <button type="button" onClick={() => setNewClause({ title: "", body: "", saveToLibrary: false })} className="inline-flex items-center gap-1 text-xs font-semibold text-jade-700 hover:text-jade-600">
                      <Plus size={13} /> Write a new clause
                    </button>
                  )}
                </div>
                {newClause && (
                  <div className="rounded-sm border border-ink/15 p-3 space-y-2 bg-manila/30">
                    <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Clause title</span><input autoFocus value={newClause.title} onChange={(e) => setNewClause({ ...newClause, title: e.target.value })} placeholder="Clause title, e.g. Non-compete" className={inputCls} /></label>
                    <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Clause text</span><textarea value={newClause.body} onChange={(e) => setNewClause({ ...newClause, body: e.target.value })} rows={4} placeholder="Clause text" className={inputCls} /></label>
                    {can("letters.manage") && (
                      <label className="flex items-center gap-2 text-xs text-ink/70">
                        <input type="checkbox" checked={newClause.saveToLibrary} onChange={(e) => setNewClause({ ...newClause, saveToLibrary: e.target.checked })} />
                        Also save it to the clause library for future letters
                      </label>
                    )}
                    {clauseError && <p className="text-xs text-rust-500">{clauseError}</p>}
                    <div className="flex justify-end gap-2">
                      <button type="button" onClick={() => { setNewClause(null); setClauseError(""); }} className="text-xs text-ink/70 px-2">Cancel</button>
                      <button type="button" onClick={addNewClause} className="bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-jade-700">Add to letter</button>
                    </div>
                  </div>
                )}
                {clauses.length > inLetter.length || clauseSearch ? (
                  <>
                    <input aria-label="Search the clause library" value={clauseSearch} onChange={(e) => setClauseSearch(e.target.value)} placeholder="Search the clause library…" className={inputCls} />
                    <ul className="max-h-60 overflow-y-auto divide-y divide-ink/[0.07] border border-ink/10 rounded-sm">
                      {availableClauses.length === 0 && <li className="px-3 py-3 text-xs text-ink/60">No clause in the library matches.</li>}
                      {availableClauses.map((c) => (
                        <li key={c.key} className="flex items-start gap-2 px-3 py-2">
                          <div className="min-w-0 flex-1">
                            <p className="text-sm text-ink leading-tight">{c.title}{c.conditions?.length > 0 && <span className="ml-1.5 text-[10px] text-jade-700">auto when {c.conditions.map((k) => `${k.field} ${k.op} ${k.value}`).join(" and ")}</span>}</p>
                            <p className="text-xs text-ink/60 line-clamp-2">{c.body}</p>
                          </div>
                          <button type="button" onClick={() => updateClause(c.key, { included: true })} className="text-xs font-semibold text-jade-700 hover:text-jade-600 whitespace-nowrap">+ Add</button>
                        </li>
                      ))}
                    </ul>
                  </>
                ) : (
                  <p className="text-xs text-ink/60">Every clause in the library is already in this letter.</p>
                )}
              </div>
            </fieldset>
          </div>

          {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5">{error}</p>}
          <button onClick={generate} disabled={saving} className={`${primaryBtn} w-full py-2.5`}>
            <FileSignature size={15} /> {saving ? "Issuing…" : "Issue letter"}
          </button>
          <p className="text-[11px] text-ink/55 -mt-2">Saves it to Issued Letters, where you can print, download or email it.</p>
        </div>

        <div>
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            {editedHtml === null ? (
              <>
                <p className="text-xs text-ink/60">Preview. The form on the left fills this in.</p>
                <button type="button" onClick={startEditingLetter} className={secondaryBtn}><Pencil size={14} /> Edit the whole letter</button>
              </>
            ) : (
              <>
                <p className="text-xs text-jade-700 font-semibold">You are editing the letter directly. Click in the letter and type; the form on the left no longer changes it.</p>
                <button
                  type="button"
                  onClick={async () => { if (await confirm("Throw away your manual edits and go back to the template and form?", { confirmLabel: "Reset letter" })) setEditedHtml(null); }}
                  className={secondaryBtn}
                ><RotateCcw size={14} /> Reset to template</button>
              </>
            )}
          </div>
          <div className="bg-manila/60 rounded-sm p-3 sm:p-6 overflow-x-auto">
            {editedHtml === null
              ? <LetterSheet html={previewHtml} />
              : <EditableLetterSheet html={editedHtml} onChange={setEditedHtml} fields={letterFields} />}
          </div>
        </div>
      </div>
    </div>
  );
}

function defaultCoverMessage(letter, senderName) {
  const first = (letter.employee_name || "").split(" ")[0] || "there";
  const sign = `\n\nWarm regards,\n${senderName || "HR Team"}\nHR, JADE Lifestyles India`;
  const fv = letter.field_values || {};
  switch (letter.letter_type) {
    case "offer_employment":
      return `Dear ${first},\n\nWe are delighted to share your offer of employment with JADE Lifestyles India. Please review it, sign the acceptance at the end, and send a copy back to us within ${fv.acceptance_days || "3"} days.\n\nWe look forward to welcoming you.${sign}`;
    case "offer_internship":
      return `Dear ${first},\n\nPlease find your internship offer from JADE Lifestyles India. Kindly sign the acceptance at the end and reply with a copy to confirm.${sign}`;
    case "confirmation":
      return `Dear ${first},\n\nCongratulations on completing your probation. Your confirmation letter is below and attached.${sign}`;
    case "relieving":
      return `Dear ${first},\n\nPlease find your relieving and experience letter below and attached. Thank you for your time with JADE, and all the best for what's next.${sign}`;
    default:
      return `Dear ${first},\n\nPlease find your ${letter.title} below and attached as a PDF. If you have any questions, simply reply to this email.${sign}`;
  }
}

function EmailPanel({ letter, sheetRef, onSent }) {
  const { user } = useAuth();
  const [to, setTo] = useState(letter.employee_email || "");
  const [cc, setCc] = useState(HR_CONTACT);
  const [subject, setSubject] = useState(`${letter.title} | JADE Lifestyles India`);
  const [message, setMessage] = useState(() => defaultCoverMessage(letter, user?.name));
  const [attachPdf, setAttachPdf] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [sentTo, setSentTo] = useState("");

  const send = async () => {
    setSending(true);
    setError("");
    setSentTo("");
    try {
      let pdf_base64 = null;
      const pdf_filename = pdfFilename(letter.title, letter.employee_name);
      if (attachPdf && sheetRef.current) {
        const uri = await sheetToPdf(sheetRef.current, pdf_filename, "datauri");
        pdf_base64 = uri.slice(uri.indexOf(",") + 1);
      }
      const { data } = await api.post(`/api/letters/history/${letter.id}/email`, {
        to, cc: cc.split(/[,;\s]+/).filter(Boolean), subject, message, pdf_base64, pdf_filename,
      });
      setSentTo(data.emailed_to);
      onSent(data);
    } catch (err) {
      setError(err.response?.data?.detail || err.message || "Could not send the email");
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="bg-paper rounded-sm shadow-card p-5 space-y-4">
      <div className="flex items-center gap-2">
        <Mail size={16} className="text-jade-600" />
        <p className="font-display text-lg text-ink">Email this letter</p>
      </div>
      <p className="text-xs text-ink/60 -mt-1">Sent from Tina at JADE HR. Replies go to {HR_CONTACT}.</p>
      <div>
        <label htmlFor="fld-1023" className={labelCls}>To</label>
        <input id="fld-1023" value={to} onChange={(e) => setTo(e.target.value)} placeholder="name@example.com" className={inputCls} type="email" />
        {!letter.employee_email && <p className="text-[11px] text-ochre-700 mt-1">No email on file for this person. Type one in.</p>}
      </div>
      <div>
        <label htmlFor="fld-1028" className={labelCls}>CC</label>
        <input id="fld-1028" value={cc} onChange={(e) => setCc(e.target.value)} className={inputCls} />
      </div>
      <div>
        <label htmlFor="fld-1032" className={labelCls}>Subject</label>
        <input id="fld-1032" value={subject} onChange={(e) => setSubject(e.target.value)} className={inputCls} />
      </div>
      <div>
        <label htmlFor="fld-1036" className={labelCls}>Message</label>
        <textarea id="fld-1036" value={message} onChange={(e) => setMessage(e.target.value)} rows={8} className={inputCls} />
      </div>
      <label className="flex items-center gap-2 text-sm text-ink">
        <input type="checkbox" checked={attachPdf} onChange={(e) => setAttachPdf(e.target.checked)} /> Attach the letter as a PDF
      </label>
      {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5">{error}</p>}
      {sentTo && (
        <p className="flex items-center gap-1.5 text-sm text-jade-700"><CheckCircle2 size={15} /> Sent to {sentTo}</p>
      )}
      <button onClick={send} disabled={sending || !to.includes("@")} className={`${primaryBtn} w-full`}>
        <Send size={15} /> {sending ? (attachPdf ? "Preparing PDF and sending…" : "Sending…") : letter.emailed_at ? "Send again" : "Send email"}
      </button>
    </div>
  );
}

function formatStamp(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return `${formatOrdinalDate(iso)}, ${d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`;
}

const APPROVAL_LABELS = {
  awaiting_approval: "Waiting for the approver’s e-signature",
  awaiting_candidate: "Signed by the approver. Signature of the offered candidate is remaining",
  accepted: "Signed and accepted",
  signed: "Signed by approver and sent to the recipient",
  cancelled: "Cancelled. The signing links now show that this letter was withdrawn",
};

function OfferCheckpoints({ letter }) {
  const [data, setData] = useState(null);
  const [showMail, setShowMail] = useState(false);
  useEffect(() => {
    let live = true;
    api.get(`/api/offers/${letter.id}/checkpoints`).then(({ data: d }) => { if (live) setData(d); }).catch(() => { if (live) setData(null); });
    return () => { live = false; };
  }, [letter.id, letter.approval_status, letter.approved_at, letter.candidate_signed_at]);
  if (!data) return null;
  const when = (t) => (t ? new Date(t).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "");
  const dot = { done: "bg-jade-600 text-white", current: "bg-ochre-500 text-white", pending: "bg-ink/10 text-ink/50" };
  return (
    <div className="border border-ink/10 rounded-sm p-3 space-y-2">
      <p className="text-xs font-semibold text-ink/70">Checkpoints{data.withdrawn ? " — withdrawn by HR" : ""}</p>
      <ol className="space-y-2">
        {data.steps.map((s, i) => (
          <li key={s.key} className="flex items-start gap-2.5">
            <span className={`mt-0.5 flex-shrink-0 w-5 h-5 rounded-full text-[11px] font-semibold flex items-center justify-center ${data.withdrawn && !s.done ? "bg-ink/10 text-ink/40" : dot[s.state]}`}>{s.done ? "✓" : i + 1}</span>
            <div className="min-w-0">
              <p className={`text-sm ${s.state === "pending" || (data.withdrawn && !s.done) ? "text-ink/50" : "text-ink"}`}>
                {s.label}{s.state === "current" && <span className="ml-2 text-[11px] font-semibold text-ochre-700">Waiting here</span>}
              </p>
              {(s.at || s.detail) && <p className="text-[11px] text-ink/60 break-words">{[when(s.at), s.detail].filter(Boolean).join(" · ")}</p>}
            </div>
          </li>
        ))}
      </ol>
      {data.events.length > 0 && (
        <div className="border-t border-ink/10 pt-2 space-y-1">
          {data.events.map((e, i) => (
            <p key={i} className="text-[11px] text-ink/70">
              <span className="font-semibold">{{ cancel: "Cancelled", recall: "Recalled for changes", change_people: "People changed", resend: "Link re-sent" }[e.action] || e.action}</span> · {when(e.at)} · {e.by}{e.reason ? ` · ${e.action === "change_people" || e.action === "resend" ? e.reason : `"${e.reason}"`}` : ""}
            </p>
          ))}
        </div>
      )}
      {data.emails.length > 0 && (
        <div className="border-t border-ink/10 pt-2">
          <button type="button" onClick={() => setShowMail((v) => !v)} className="text-[11px] text-jade-700 hover:underline">
            {showMail ? "Hide" : "Show"} emails sent ({data.emails.length})
          </button>
          {showMail && data.emails.map((m, i) => (
            <p key={i} className="text-[11px] text-ink/70 mt-1 break-words">
              {when(m.at)} · {m.to} · {m.subject} · <span className={m.status === "failed" ? "text-rust-500 font-semibold" : ""}>{m.status}{m.event ? ` (${m.event})` : ""}</span>{m.error ? ` — ${m.error}` : ""}
            </p>
          ))}
        </div>
      )}
    </div>
  );
}

function ApprovalPanel({ letter, onChange }) {
  const confirm = useConfirm();
  const [reason, setReason] = useState("");
  const [approver, setApprover] = useState(letter.approver_email && letter.approver_email !== "nimit.b@jadecouture.com" ? letter.approver_email : ""); // blank = Nimit (default)
  const [warning, setWarning] = useState("");
  const [signLink, setSignLink] = useState("");
  const [candidate, setCandidate] = useState(letter.candidate_email || letter.employee_email || "");
  const [notify, setNotify] = useState((letter.notify_recipients || []).join(", "));
  const [includeAccounts, setIncludeAccounts] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const locked = ["awaiting_candidate", "accepted", "signed", "cancelled"].includes(letter.approval_status);
  const canWithdraw = ["awaiting_approval", "awaiting_candidate"].includes(letter.approval_status);
  const isOffer = letter.letter_type?.startsWith("offer");

  const send = async () => {
    setBusy(true);
    setError("");
    try {
      const { data } = await api.post(`/api/offers/${letter.id}/send-for-approval`, {
        approver_email: approver, candidate_email: candidate, include_accounts: includeAccounts,
        notify: notify.split(/[,;\s]+/).filter(Boolean),
      });
      onChange({ approval_status: data.approval_status, approver_email: data.approver_email, candidate_email: candidate });
      setWarning(data.warning || "");
      setSignLink(data.warning ? data.sign_link || "" : "");
      if (data.signatory_name) onChange({ approval_status: data.approval_status, approver_email: data.approver_email, candidate_email: candidate, signatory_name: data.signatory_name, refresh: true });
    } catch (err) {
      setError(err.response?.data?.detail || err.message || "Could not send for approval");
    } finally {
      setBusy(false);
    }
  };

  const downloadSigned = async () => {
    setError("");
    try {
      const res = await api.get(`/api/offers/${letter.id}/signed-pdf`, { responseType: "blob" });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement("a");
      a.href = url; a.download = `${(letter.title || "signed-letter").replace(/\s+/g, "-")}-${(letter.employee_name || "").replace(/\s+/g, "-")}.pdf`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setError("Could not download the signed PDF. Try again, or print the letter.");
    }
  };

  const withdraw = async (action) => {
    const recall = action === "recall";
    if (!reason.trim()) { setError("Write a reason first. It is kept on record and sent to the people involved."); return; }
    const ok = await confirm(
      recall
        ? "Recall this letter? The signing links stop working and the letter goes back to a draft you can edit and send again."
        : "Cancel this letter for good? The signing links stop working and the people involved are told it was withdrawn.",
      { danger: !recall, confirmLabel: recall ? "Recall to draft" : "Cancel letter" },
    );
    if (!ok) return;
    setBusy(true);
    setError("");
    try {
      const { data } = await api.post(`/api/offers/${letter.id}/${action}`, { reason });
      setReason("");
      onChange({ approval_status: data.approval_status, approver_initials: null, refresh: true });
    } catch (err) {
      setError(err.response?.data?.detail || err.message || `Could not ${action} the letter`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="bg-paper rounded-sm shadow-card p-5 space-y-4 mb-4">
      <div className="flex items-center gap-2">
        <FileSignature size={16} className="text-jade-600" />
        <p className="font-display text-lg text-ink">{isOffer ? "Approval and signature" : "E-signature"}</p>
      </div>
      {isOffer && <OfferCheckpoints letter={letter} />}
      {["accepted", "signed"].includes(letter.approval_status) && (
        <button type="button" onClick={downloadSigned} className="inline-flex items-center gap-1.5 rounded-sm border border-jade-600/40 px-3 py-2 text-sm font-semibold text-jade-700 hover:bg-jade-50"><Download size={15} /> Download signed PDF</button>
      )}
      {letter.approval_status && (
        <p className="text-sm text-jade-700 flex items-center gap-1.5"><CheckCircle2 size={14} /> {APPROVAL_LABELS[letter.approval_status]}
          {letter.approver_initials ? ` (initials ${letter.approver_initials})` : ""}</p>
      )}
      <p className="text-xs text-ink/60">{isOffer
        ? `The approver gets a link to e-sign with their full name. Then the candidate gets a link to sign. The signed copy goes to the candidate, ${HR_CONTACT} and the recipients below.`
        : `The approver gets a link to e-sign with their full name. The signed letter then goes to the recipient, ${HR_CONTACT} and the recipients below.`}</p>
      <div>
        <label htmlFor="fld-1111" className={labelCls}>First signee from Team JADE (employee ID or email)</label>
        <input id="fld-1111" value={approver} onChange={(e) => setApprover(e.target.value)} placeholder="nimit.b@jadecouture.com (default)" className={inputCls} disabled={locked} />
        <p className="text-[11px] text-ink/50 mt-1">Leave blank for Nimit. Name someone else by employee ID or work email; their name and designation then replace the signatory on the letter.</p>
      </div>
      <div>
        <label htmlFor="fld-1116" className={labelCls}>{isOffer ? "Candidate email" : "Recipient email"}</label>
        <input id="fld-1116" value={candidate} onChange={(e) => setCandidate(e.target.value)} className={inputCls} disabled={locked} />
      </div>
      <div>
        <label htmlFor="fld-1120" className={labelCls}>Also send signed copy to (emails or employee IDs)</label>
        <input id="fld-1120" value={notify} onChange={(e) => setNotify(e.target.value)} placeholder="accounts@…, 14456" className={inputCls} disabled={locked} />
        <p className="text-[11px] text-ink/50 mt-1">Employee IDs also see the accepted offer on their dashboard.</p>
      </div>
      <label className="flex items-center gap-2 text-sm text-ink">
        <input type="checkbox" checked={includeAccounts} onChange={(e) => setIncludeAccounts(e.target.checked)} disabled={locked} /> Include the accounts team
      </label>
      {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5">{error}</p>}
      {warning && (
        <p className="text-sm text-ochre-600 border-l-2 border-ochre-500 pl-2.5 py-0.5">
          {warning}{signLink && <> <button type="button" className="underline font-semibold" onClick={() => navigator.clipboard?.writeText(signLink)}>Copy link</button></>}
        </p>
      )}
      {canWithdraw && <PeopleEditor letter={letter} onSaved={() => onChange({ refresh: true })} />}
      {canWithdraw && (
        <div className="border-t border-ink/10 pt-3 space-y-2">
          <label htmlFor="fld-withdraw-reason" className={labelCls}>Change of plan? Recall or cancel before the candidate signs</label>
          <input id="fld-withdraw-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} placeholder="Reason (required, included in the email)" className={inputCls} />
          <div className="flex gap-2">
            <button type="button" onClick={() => withdraw("recall")} disabled={busy} className="flex-1 rounded-sm border border-ink/20 px-3 py-2 text-sm font-semibold text-ink hover:bg-ink/5 disabled:opacity-50">Recall to edit</button>
            <button type="button" onClick={() => withdraw("cancel")} disabled={busy} className="flex-1 rounded-sm border border-rust-500/50 px-3 py-2 text-sm font-semibold text-rust-500 hover:bg-rust-500/5 disabled:opacity-50">Cancel letter</button>
          </div>
        </div>
      )}
      {!locked && (
        <button onClick={send} disabled={busy || !candidate.includes("@")} className={`${primaryBtn} w-full`}>
          <Send size={15} /> {busy ? "Sending…" : letter.approval_status ? "Resend to approver" : isOffer ? "Send for approval" : "Send for e-signing"}
        </button>
      )}
    </div>
  );
}

function IssuedLetter({ letterId, onClose }) {
  const confirm = useConfirm();
  const sheetRef = useRef(null);
  const [letter, setLetter] = useState(null);
  const [error, setError] = useState("");
  const [downloading, setDownloading] = useState(false);
  const [draft, setDraft] = useState(null); // string while editing the letter text
  const [savingEdit, setSavingEdit] = useState(false);
  const [editError, setEditError] = useState("");

  useEffect(() => {
    api.get(`/api/letters/history/${letterId}`).then(({ data }) => setLetter(data)).catch(() => setError("Could not load this letter"));
  }, [letterId]);

  if (error) return <p className="text-sm text-rust-500">{error}</p>;
  if (!letter) return <p className="text-ink/70"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>;

  // A letter can be edited until it leaves HR (emailed, or sent for approval).
  const canEdit = (!letter.approval_status || letter.approval_status === "awaiting_approval") && !letter.emailed_at;
  const saveEdit = async () => {
    setSavingEdit(true); setEditError("");
    try {
      const { data } = await api.put(`/api/letters/history/${letter.id}`, { rendered_body: draft });
      setLetter((l) => ({ ...l, ...data }));
      setDraft(null);
    } catch (err) { setEditError(err.response?.data?.detail || "Could not save the letter"); }
    finally { setSavingEdit(false); }
  };

  const download = async () => {
    setDownloading(true);
    try {
      await sheetToPdf(sheetRef.current, pdfFilename(letter.title, letter.employee_name));
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div>
      <button onClick={onClose} className="inline-flex items-center gap-1.5 text-xs text-ink/70 hover:text-ink transition-colors mb-4">
        <ArrowLeft size={13} /> Back to letters
      </button>
      <div className="flex flex-wrap items-end justify-between gap-4 mb-5">
        <div>
          <p className="text-[11px] font-semibold text-jade-600 mb-1">Issued letter</p>
          <h2 className="font-display text-2xl text-ink">{letter.title}{letter.employee_name ? ` · ${letter.employee_name}` : ""}</h2>
          <p className="text-xs text-ink/60 mt-1">
            Issued {formatStamp(letter.created_at)}{letter.generated_by_name ? ` by ${letter.generated_by_name}` : ""}
            {letter.emailed_at ? ` · Emailed to ${letter.emailed_to} on ${formatStamp(letter.emailed_at)}` : " · Not emailed yet"}
          </p>
        </div>
        <div className="flex gap-2">
          {!letter.approval_status && draft === null && (
            <button
              onClick={async () => {
                if (!(await confirm("Re-fill this letter from the details saved with it? This replaces any manual edits.", { confirmLabel: "Re-fill" }))) return;
                try { const { data } = await api.post(`/api/letters/history/${letter.id}/refill`); setLetter((l) => ({ ...l, ...data })); }
                catch (err) { setError(err.response?.data?.detail || "Could not re-fill this letter"); }
              }}
              className={secondaryBtn}
            ><RotateCcw size={15} /> Re-fill details</button>
          )}
          {canEdit && draft === null && (
            <button onClick={() => setDraft(letter.rendered_body)} className={secondaryBtn}><Pencil size={15} /> Edit letter</button>
          )}
          <button onClick={() => printSheet(sheetRef.current, letter.title)} className={secondaryBtn}><Printer size={15} /> Print</button>
          <button onClick={download} disabled={downloading} className={secondaryBtn}><Download size={15} /> {downloading ? "Preparing…" : "Download PDF"}</button>
        </div>
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(320px,380px)_1fr] gap-6 items-start">
        <div className="xl:sticky xl:top-4">
          <ApprovalPanel letter={letter} onChange={(d) => { setLetter((l) => ({ ...l, ...d })); if (d.refresh) api.get(`/api/letters/history/${letter.id}`).then(({ data }) => setLetter(data)).catch(() => {}); }} />
          <EmailPanel letter={letter} sheetRef={sheetRef} onSent={(d) => setLetter((l) => ({ ...l, ...d }))} />
        </div>
        <div>
          {draft !== null && (
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <p className="text-xs text-jade-700 font-semibold">Editing this letter. It can be changed until it is emailed or sent for approval.</p>
              <div className="flex items-center gap-2">
                {editError && <span className="text-xs text-rust-500">{editError}</span>}
                <button onClick={() => { setDraft(null); setEditError(""); }} className={secondaryBtn}>Cancel</button>
                <button onClick={saveEdit} disabled={savingEdit} className={primaryBtn}><Save size={14} /> {savingEdit ? "Saving…" : "Save changes"}</button>
              </div>
            </div>
          )}
          <div className="bg-manila/60 rounded-sm p-3 sm:p-6 overflow-x-auto">
            {draft === null
              ? <LetterSheet html={letter.rendered_body} sheetRef={sheetRef} />
              : <EditableLetterSheet html={draft} onChange={setDraft} fields={FIELD_OPTIONS} />}
          </div>
        </div>
      </div>
    </div>
  );
}

// Change who is on a letter that is out for signature, without recalling it.
function PeopleEditor({ letter, onSaved }) {
  const [approver, setApprover] = useState(letter.approver_email || "");
  const [candidate, setCandidate] = useState(letter.candidate_email || "");
  const [notify, setNotify] = useState((letter.notify_recipients || []).join(", "));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const approverLocked = letter.status === "awaiting_candidate" || letter.approval_status === "awaiting_candidate";
  const save = async () => {
    setBusy(true); setError(""); setResult(null);
    try {
      const { data } = await api.post(`/api/offers/${letter.id}/people`, {
        approver_email: approverLocked ? null : approver, candidate_email: candidate,
        notify: notify.split(/[,;\s]+/).filter(Boolean), include_accounts: false,
      });
      setResult(data);
      onSaved && onSaved();
    } catch (err) {
      const d = err.response?.data?.detail;
      setError(typeof d === "string" ? d : "Could not save. Nothing was changed. Please try again.");
    } finally { setBusy(false); }
  };
  return (
    <div className="border border-ink/10 rounded-sm p-3 space-y-3">
      <p className="text-xs font-semibold text-ink/70">Change people</p>
      <div>
        <label className={labelCls}>Approver (employee ID or email)</label>
        <input value={approver} onChange={(e) => setApprover(e.target.value)} disabled={approverLocked} className={inputCls} />
        <p className="text-[11px] text-ink/50 mt-1">{approverLocked ? "The approver has already signed, so they cannot be changed. Recall the letter to start again." : "A new approver gets a fresh link and the old approver is told. The old link stops working."}</p>
      </div>
      <div>
        <label className={labelCls}>Candidate email</label>
        <input value={candidate} onChange={(e) => setCandidate(e.target.value)} className={inputCls} />
        <p className="text-[11px] text-ink/50 mt-1">{approverLocked ? "The candidate gets a fresh link at the new address. The link sent to the old address stops working." : "Used when the approver has signed and the letter goes to the candidate."}</p>
      </div>
      <div>
        <label className={labelCls}>Also send the signed copy to (emails or employee IDs)</label>
        <input value={notify} onChange={(e) => setNotify(e.target.value)} className={inputCls} />
      </div>
      {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5 py-0.5">{error}</p>}
      {result && (
        <div className="text-sm text-jade-700">
          {result.changed ? `Saved: ${(result.changes || []).join("; ")}.` : result.message}
          {Object.entries(result.links_to_send_by_hand || {}).map(([who, link]) => (
            <p key={who} className="text-ochre-700 mt-1">The {who}'s email could not be sent. Send them this link yourself:{" "}
              <button type="button" className="underline font-semibold" onClick={() => navigator.clipboard?.writeText(link)}>Copy link</button></p>
          ))}
        </div>
      )}
      <button type="button" onClick={save} disabled={busy} className="rounded-sm bg-ledger-800 text-manila px-4 py-2 text-sm font-semibold hover:bg-ledger-700 disabled:opacity-50">{busy ? "Saving…" : "Save changes"}</button>
    </div>
  );
}

const STAGE_FILTERS = [["action", "Needs action"], ["signed", "Signed"], ["withdrawn", "Archive"], ["all", "All"]];

// Every offer (and other e-signed letter) at a glance: where it is, who it is waiting on, and what HR can do about it.
function OfferTracker({ onOpen }) {
  const [rows, setRows] = useState(null);
  const [failed, setFailed] = useState(false);
  const [filter, setFilter] = useState("action");
  const [q, setQ] = useState("");
  const [openId, setOpenId] = useState(null);
  const [panel, setPanel] = useState("checkpoints");
  const [note, setNote] = useState({});
  const load = () => {
    setFailed(false);
    api.get("/api/offers/tracker").then(({ data }) => setRows(Array.isArray(data) ? data : [])).catch(() => { setRows([]); setFailed(true); });
  };
  useEffect(load, []);
  const shown = useMemo(() => {
    const t = q.trim().toLowerCase();
    return (rows || []).filter((r) => {
      const waiting = !!r.waiting_on;
      if (filter === "action" && !waiting && r.status !== "draft") return false;
      if (filter === "signed" && !["accepted", "signed"].includes(r.status)) return false;
      if (filter === "withdrawn" && !r.withdrawn) return false;
      return !t || `${r.name} ${r.title} ${r.candidate_email} ${r.approver_email}`.toLowerCase().includes(t);
    });
  }, [rows, filter, q]);
  const resend = async (r) => {
    setNote((n) => ({ ...n, [r.id]: "Sending…" }));
    try {
      const { data } = await api.post(`/api/offers/${r.id}/resend`);
      setNote((n) => ({ ...n, [r.id]: data.emailed ? `Reminder sent to ${data.to}` : "Email failed. Link copied: send it yourself." }));
      if (!data.emailed && data.sign_link) navigator.clipboard?.writeText(data.sign_link);
    } catch (err) {
      const d = err.response?.data?.detail;
      setNote((n) => ({ ...n, [r.id]: typeof d === "string" ? d : "Could not send. Try again." }));
    }
  };
  const label = (r) => r.withdrawn ? "Archived (withdrawn)" : r.status === "draft" ? "Not sent for signing yet" : ["accepted", "signed"].includes(r.status) ? "Signed" : r.waiting_on ? `Waiting for the ${r.waiting_on.role}` : r.status;
  return (
    <section className="mt-6">
      <div className="flex flex-wrap items-end justify-between gap-4 mb-3">
        <div>
          <h3 className="font-display text-xl text-ink">Offer tracker</h3>
          <p className="text-xs text-ink/60">Where every offer is right now. Open a row for its checkpoints, to remind someone, or to change the people on it.</p>
        </div>
        <input aria-label="Search the tracker" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name or email…" className={`${inputCls} sm:w-64`} />
      </div>
      <div className="flex flex-wrap gap-2 mb-3">
        {STAGE_FILTERS.map(([v, l]) => (
          <button key={v} type="button" onClick={() => setFilter(v)} className={`text-xs rounded-full border px-3 py-1.5 ${filter === v ? "bg-ledger-800 text-manila border-ledger-800" : "border-ink/20 text-ink/70 hover:bg-ink/5"}`}>{l}</button>
        ))}
        {rows && <span className="text-xs text-ink/60 self-center">{shown.length} shown</span>}
      </div>
      <div className="bg-paper rounded-sm shadow-card divide-y divide-ink/5">
        {rows === null ? (
          <p className="p-5 text-sm text-ink/70">Loading…</p>
        ) : failed ? (
          <div className="p-5 text-sm text-rust-500">Could not load the tracker. <button type="button" className="underline font-semibold" onClick={load}>Try again</button></div>
        ) : shown.length === 0 ? (
          <p className="p-5 text-sm text-ink/60">{rows.length ? "Nothing here with this filter." : "No offers yet."}</p>
        ) : shown.map((r) => (
          <div key={r.id}>
            <div className="px-4 py-3 flex flex-wrap items-center gap-x-4 gap-y-2">
              <div className="min-w-[10rem] flex-1">
                <p className="text-sm text-ink font-medium">{r.name || "—"}</p>
                <p className="text-[11px] text-ink/60">{r.title}</p>
              </div>
              <div className="flex gap-1" title={(r.labels || []).join(" › ")}>
                {(r.done || []).map((d, i) => (
                  <span key={i} className={`h-2 w-6 rounded-full ${r.withdrawn ? "bg-ink/15" : d ? "bg-jade-600" : r.current === (r.labels || [])[i] ? "bg-ochre-500" : "bg-ink/10"}`} />
                ))}
              </div>
              <div className="min-w-[11rem] text-xs">
                <p className={`font-semibold ${r.withdrawn ? "text-ink/50" : r.waiting_on ? "text-ochre-700" : "text-jade-700"}`}>{label(r)}</p>
                {r.waiting_on && <p className="text-ink/60 break-all">{r.waiting_on.email}{r.days_waiting != null ? ` · ${r.days_waiting}d` : ""}</p>}
                {r.email_failed && <p className="text-rust-500">An email failed</p>}
              </div>
              <div className="flex items-center gap-3 text-xs font-semibold">
                <button type="button" onClick={() => { setOpenId(openId === r.id ? null : r.id); setPanel("checkpoints"); }} className="text-jade-700 hover:underline">{openId === r.id ? "Close" : "Checkpoints"}</button>
                {r.waiting_on && <button type="button" onClick={() => resend(r)} className="text-jade-700 hover:underline">Remind</button>}
                {r.waiting_on && <button type="button" onClick={() => { setOpenId(r.id); setPanel("people"); }} className="text-jade-700 hover:underline">Change people</button>}
                <button type="button" onClick={() => onOpen(r.id)} className="text-ink/70 hover:underline">Open letter</button>
              </div>
              {note[r.id] && <p className="basis-full text-[11px] text-ink/70">{note[r.id]}</p>}
            </div>
            {openId === r.id && (
              <div className="px-4 pb-4 grid gap-3 md:grid-cols-2">
                <OfferCheckpoints letter={{ id: r.id, approval_status: r.status }} />
                {r.waiting_on && panel === "people" ? <PeopleEditor letter={r} onSaved={load} /> : r.waiting_on ? (
                  <button type="button" onClick={() => setPanel("people")} className="self-start text-xs font-semibold text-jade-700 hover:underline">Change who is on this letter…</button>
                ) : null}
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

function IssuedLettersTable({ onOpen }) {
  const [rows, setRows] = useState(null);
  const [q, setQ] = useState("");
  const [archive, setArchive] = useState(false);

  useEffect(() => {
    api.get("/api/letters/history", { params: { limit: 200 } }).then(({ data }) => setRows(data)).catch(() => setRows([]));
  }, []);

  const filtered = useMemo(() => {
    const term = q.trim().toLowerCase();
    const scoped = (rows || []).filter((r) => (r.approval_status === "cancelled") === archive);
    if (!term) return scoped;
    return scoped.filter((r) => `${r.title} ${r.employee_name} ${r.employee_code} ${r.emailed_to || ""}`.toLowerCase().includes(term));
  }, [rows, q, archive]);
  const archivedCount = (rows || []).filter((r) => r.approval_status === "cancelled").length;

  return (
    <section className="mt-6">
      <div className="flex flex-wrap items-end justify-between gap-4 mb-3">
        <div>
          <h3 className="font-display text-xl text-ink">Issued letters</h3>
          <p className="text-xs text-ink/60">{archive ? "Cancelled letters, kept for the record." : "Every letter generated here, with whether it has been emailed."}</p>
          <button type="button" onClick={() => setArchive((a) => !a)} className="text-xs font-semibold text-jade-700 underline mt-1">{archive ? "Back to issued letters" : `Archive (${archivedCount})`}</button>
        </div>
        <input aria-label="Search name, code or letter" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name, code or letter…" className={`${inputCls} sm:w-64`} />
      </div>
      <div className="bg-paper rounded-sm shadow-card overflow-x-auto">
        {rows === null ? (
          <p className="p-5 text-sm text-ink/70"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>
        ) : filtered.length === 0 ? (
          rows.length ? <EmptyState title="No letters match that search" action={{ label: "Clear search", onClick: () => setQ("") }}>Try a different name, code or letter.</EmptyState> : <EmptyState title="No letters issued yet" action={{ label: "Choose a template", onClick: () => window.scrollTo({ top: 0, behavior: "smooth" }) }}>Pick a template above to issue the first one.</EmptyState>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-[11px] text-ink/60 border-b border-ink/10">
                <th className="px-4 py-2.5 font-semibold">Issued</th>
                <th className="px-4 py-2.5 font-semibold">Letter</th>
                <th className="px-4 py-2.5 font-semibold">For</th>
                <th className="px-4 py-2.5 font-semibold">Email</th>
                <th className="px-4 py-2.5 font-semibold">Signature</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {filtered.map((r) => (
                <tr key={r.id} className="border-b border-ink/5 last:border-0 hover:bg-manila/40">
                  <td className="px-4 py-2.5 whitespace-nowrap text-ink/70">{formatOrdinalDate(r.created_at)}</td>
                  <td className="px-4 py-2.5 text-ink">{r.title}</td>
                  <td className="px-4 py-2.5 text-ink">
                    {r.employee_name || "—"}
                    {r.employee_code && <span className="text-ink/50 font-nums text-xs ml-1.5">{r.employee_code}</span>}
                  </td>
                  <td className="px-4 py-2.5">
                    {r.emailed_at ? (
                      <span className="inline-flex items-center gap-1 text-xs text-jade-700 bg-jade-50 px-2 py-0.5 rounded-sm" title={formatStamp(r.emailed_at)}>
                        <CheckCircle2 size={12} /> {r.emailed_to}
                      </span>
                    ) : (
                      <span className="text-xs text-ink/50">Not sent</span>
                    )}
                  </td>
                  <td className="px-4 py-2.5 text-xs">
                    {r.approval_status === "awaiting_approval" && <span className="text-ochre-600 font-semibold">Waiting for approver’s e-signature</span>}
                    {r.approval_status === "awaiting_candidate" && <span className="text-rust-500 font-semibold">Candidate’s signature remaining</span>}
                    {r.approval_status === "accepted" && <span className="text-jade-700 font-semibold">Signed by both</span>}
                    {r.approval_status === "signed" && <span className="text-jade-700 font-semibold">Signed</span>}
                    {r.approval_status === "cancelled" && <span className="text-ink/50 font-semibold">Cancelled</span>}
                    {!r.approval_status && <span className="text-ink/40">Not sent for signing</span>}
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <button onClick={() => onOpen(r.id)} className="text-xs font-semibold text-jade-700 hover:underline">Open</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

function ClauseLibrary({ templates }) {
  const [rows, setRows] = useState(null);
  const [draft, setDraft] = useState(null); // {id?, title, body, letter_type, default_on}
  const [error, setError] = useState("");
  const load = () => api.get("/api/letters/clauses").then(({ data }) => setRows(data)).catch(() => setRows([]));
  useEffect(() => { load(); }, []);
  const save = async () => {
    setError("");
    try {
      const payload = { title: draft.title, body: draft.body, letter_type: draft.letter_type || null, default_on: !!draft.default_on, conditions: (draft.conditions || []).filter((c) => c.field.trim()) };
      if (draft.id) await api.put(`/api/letters/clauses/${draft.id}`, payload);
      else await api.post("/api/letters/clauses", payload);
      setDraft(null);
      load();
    } catch (err) { setError(err.response?.data?.detail || "Could not save clause"); }
  };
  const remove = async (id) => { await api.delete(`/api/letters/clauses/${id}`); load(); };
  const titleOf = (type) => templates.find((t) => t.letter_type === type)?.title || "All letters";
  return (
    <section className="bg-paper rounded-sm shadow-card mt-4">
      <div className="flex items-center justify-between px-4 pt-3 pb-2 border-b border-ink/10">
        <div>
          <p className="text-[11px] font-semibold text-ink/55">Clause library</p>
          <p className="text-xs text-ink/60 mt-0.5">Reusable clauses. Drag to set the order they appear in. When issuing a letter, add the ones that apply to that person and edit the wording for them.</p>
        </div>
        <button onClick={() => setDraft({ title: "", body: "", letter_type: "", default_on: false, conditions: [] })} className="flex items-center gap-1.5 bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-ledger-700">
          <Plus size={13} /> New clause
        </button>
      </div>
      {draft && (
        <div className="p-4 space-y-4 border-b border-ink/10 bg-manila/30">
          <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Clause title</span><input value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} placeholder="Clause title, e.g. Non-compete" className={inputCls} /></label>
          <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Clause text</span><textarea value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} rows={4} placeholder="Clause text" className={inputCls} /></label>
          <div className="space-y-1.5">
            <p className="text-[11px] font-semibold text-ink/55">Apply automatically when (all must match)</p>
            {(draft.conditions || []).map((c, i) => {
              const setC = (patch) => setDraft({ ...draft, conditions: draft.conditions.map((x, j) => (j === i ? { ...x, ...patch } : x)) });
              return (
                <div key={i} className="flex flex-wrap items-center gap-2">
                  <input aria-label="Field key" value={c.field} onChange={(e) => setC({ field: e.target.value })} placeholder="field key, e.g. department" className={`${inputCls} py-1 max-w-[11rem]`} />
                  <select aria-label="Condition" value={c.op} onChange={(e) => setC({ op: e.target.value })} className={`${inputCls} py-1 max-w-[12rem]`}>
                    {COND_OPS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </select>
                  <input aria-label="Condition value" value={c.value} onChange={(e) => setC({ value: e.target.value })} placeholder="value" className={`${inputCls} py-1 max-w-[12rem]`} />
                  <button type="button" onClick={() => setDraft({ ...draft, conditions: draft.conditions.filter((_, j) => j !== i) })} className="text-xs text-rust-500">Remove</button>
                </div>
              );
            })}
            <button type="button" onClick={() => setDraft({ ...draft, conditions: [...(draft.conditions || []), { field: "", op: "eq", value: "" }] })} className="inline-flex items-center gap-1 text-xs font-semibold text-jade-700 hover:text-jade-600"><Plus size={13} /> Add condition</button>
            <p className="text-[11px] text-ink/50">Field key is the {"{{token}}"} name used in the letter (department, designation, location, ctc…). No conditions = HR ticks it by hand.</p>
          </div>
          <div className="flex flex-wrap items-center gap-4">
            <label className="block"><span className="block text-xs font-semibold text-ink/70 mb-1">Applies to</span><select value={draft.letter_type || ""} onChange={(e) => setDraft({ ...draft, letter_type: e.target.value })} className={`${inputCls} max-w-xs`}>
              <option value="">Available on all letters</option>
              {templates.map((t) => <option key={t.letter_type} value={t.letter_type}>{t.title} only</option>)}
            </select></label>
            <label className="flex items-center gap-1.5 text-xs text-ink/70"><input type="checkbox" checked={!!draft.default_on} onChange={(e) => setDraft({ ...draft, default_on: e.target.checked })} /> Pre-tick when issuing</label>
            <div className="ml-auto flex gap-2">
              <button onClick={() => setDraft(null)} className="text-xs text-ink/70 px-3 py-1.5">Cancel</button>
              <button onClick={save} className={`${primaryBtn} px-3 py-1.5`}><Save size={13} /> Save clause</button>
            </div>
          </div>
          {error && <p className="text-sm text-rust-500">{error}</p>}
        </div>
      )}
      {rows && rows.length === 0 && !draft && <EmptyState title="No clauses yet" action={{ label: "New clause", onClick: () => setDraft({ title: "", body: "", letter_type: "", default_on: false, conditions: [] }) }}>Clauses you add here can be ticked into any letter.</EmptyState>}
      <SortableList
        as="ul" className="divide-y divide-ink/[0.07]" items={rows || []} getKey={(c) => c.id}
        onReorder={async (next) => {
          setRows(next);
          try { await api.put("/api/letters/clauses/reorder", { ids: next.map((c) => c.id) }); } catch { load(); }
        }}
        renderItem={(c, _i, handle) => (
          <div className="flex items-start gap-4 px-4 py-3">
            <div className="pt-0.5">{handle}</div>
            <div className="min-w-0 flex-1">
              <p className="font-display text-[15px] text-ink leading-tight">{c.title} <span className="text-[11px] font-sans text-ink/50">· {titleOf(c.letter_type)}{c.default_on ? " · pre-ticked" : ""}{c.conditions?.length ? ` · when ${c.conditions.map((k) => `${k.field} ${k.op} ${k.value}`).join(" and ")}` : ""}</span></p>
              <p className="text-xs text-ink/65 mt-0.5 line-clamp-2">{c.body}</p>
            </div>
            <button onClick={() => setDraft({ ...c })} aria-label="Edit clause" className="border border-ink/15 px-2 py-1.5 rounded-sm hover:border-jade-500"><Pencil size={13} /></button>
            <button onClick={() => remove(c.id)} className="text-xs text-rust-500 px-1 py-1.5">Delete</button>
          </div>
        )}
      />
    </section>
  );
}

export default function Letters() {
  const { can } = useAuth();
  const [templates, setTemplates] = useState([]);
  const [loading, setLoading] = useState(true);
  const [view, setView] = useState("hub"); // hub | edit | new | generate | issued
  const [activeType, setActiveType] = useState(null);
  const [issuedId, setIssuedId] = useState(null);
  const [params] = useSearchParams();
  const wantType = params.get("type"), candidateId = params.get("candidate"), submissionId = params.get("submission");
  const employeeParam = params.get("employee");
  const [employeeUsed, setEmployeeUsed] = useState(false); // prefill only the first letter opened from the link
  const [autoOpened, setAutoOpened] = useState(false);

  const load = () => {
    setLoading(true);
    api.get("/api/letters/templates").then(({ data }) => setTemplates(data)).finally(() => setLoading(false));
  };

  useEffect(load, []);

  useEffect(() => {
    if (!autoOpened && wantType && templates.some((t) => t.letter_type === wantType)) { setActiveType(wantType); setView("generate"); setAutoOpened(true); }
  }, [templates, wantType, autoOpened]);

  const active = templates.find((t) => t.letter_type === activeType);

  const grouped = useMemo(() => {
    const byGroup = {};
    for (const t of templates) {
      const g = LETTER_META[t.letter_type]?.group || "Custom";
      (byGroup[g] ||= []).push(t);
    }
    return GROUP_ORDER.filter((g) => byGroup[g]).map((g) => [g, byGroup[g]]);
  }, [templates]);

  const openIssued = (id) => { setIssuedId(id); setView("issued"); };
  const wantOpen = params.get("open");
  useEffect(() => { if (wantOpen) { setIssuedId(wantOpen); setView("issued"); } }, [wantOpen]);

  if (view === "new") {
    return (
      <TemplateEditor
        template={null}
        templates={templates}
        onClose={() => setView("hub")}
        onSaved={(created) => {
          setTemplates((ts) => [...ts, created].sort((a, b) => a.title.localeCompare(b.title)));
          setView("hub");
        }}
      />
    );
  }

  if (view === "edit" && active) {
    return (
      <TemplateEditor
        template={active}
        onClose={() => setView("hub")}
        onSaved={(updated) => {
          setTemplates((ts) => ts.map((t) => (t.letter_type === updated.letter_type ? { ...t, ...updated } : t)));
          setView("hub");
        }}
        onDeleted={(letterType) => {
          setTemplates((ts) => ts.filter((t) => t.letter_type !== letterType));
          setView("hub");
        }}
      />
    );
  }

  if (view === "generate" && active) {
    return <LetterGenerator template={active} candidateId={candidateId} submissionId={submissionId} initialEmployeeId={employeeUsed ? null : employeeParam} onClose={() => { setEmployeeUsed(true); setView("hub"); }} onIssued={(id) => {
      setEmployeeUsed(true);
      if (candidateId) api.post(`/api/careers/applications/${candidateId}/notes`, { body: `Offer letter created in Letters (${active.title}). Review it there and send it for approval.` }).catch(() => {});
      openIssued(id);
    }} />;
  }

  if (view === "issued" && issuedId) {
    return <IssuedLetter letterId={issuedId} onClose={() => setView("hub")} />;
  }

  return (
    <div>
      <div className="flex flex-wrap items-end justify-between gap-4 mb-4">
        <div>
          <h2 className="font-display text-2xl text-ink">Letters</h2>
          <p className="text-sm text-ink/70 mt-1">Issue offer, confirmation, conduct and exit letters on JADE letterhead, then print, download or email them.</p>
        </div>
        {can("letters.manage") && (
          <button onClick={() => setView("new")} className="flex items-center gap-1.5 bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-ledger-700 transition-colors">
            <Plus size={14} /> Create a letter
          </button>
        )}
      </div>

      {loading ? (
        <p className="text-ink/70"><span className="t-shimmer" data-text="Loading…">Loading…</span></p>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {grouped.map(([group, items]) => (
            <section key={group} className="bg-paper rounded-sm shadow-card">
              <p className="px-4 pt-3 pb-2 text-[11px] font-semibold text-ink/55 border-b border-ink/10">{group}</p>
              <ul className="divide-y divide-ink/[0.07]">
                {items.map((t) => {
                  const meta = LETTER_META[t.letter_type] || { icon: FileText, blurb: "Custom letter template." };
                  const Icon = meta.icon;
                  return (
                    <li key={t.letter_type} className="flex items-center gap-4 px-4 py-3 hover:bg-manila/30 transition-colors">
                      <span className="w-8 h-8 rounded-sm bg-jade-50 text-jade-600 flex items-center justify-center flex-shrink-0"><Icon size={16} /></span>
                      <div className="min-w-0 flex-1">
                        <p className="font-display text-[15px] text-ink leading-tight">{t.title}</p>
                        <p className="text-xs text-ink/60 leading-snug mt-0.5 line-clamp-2">{meta.blurb}</p>
                      </div>
                      <div className="flex gap-1.5 flex-shrink-0">
                        {can("letters.generate") && (
                          <button
                            onClick={() => { setActiveType(t.letter_type); setView("generate"); }}
                            className="bg-ledger-800 text-manila px-[1.5em] py-[0.625em] leading-tight rounded-sm text-xs font-semibold hover:bg-ledger-700 transition-colors"
                          >
                            Generate
                          </button>
                        )}
                        {can("letters.manage") && (
                          <button
                            onClick={() => { setActiveType(t.letter_type); setView("edit"); }}
                            title="Edit template"
                            aria-label={`Edit ${t.title} template`}
                            className="flex items-center border border-ink/15 text-ink px-2 py-1.5 rounded-sm hover:border-jade-500 hover:text-jade-700 transition-colors"
                          >
                            <Pencil size={13} />
                          </button>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </div>
      )}

      {can("letters.manage") && <ClauseLibrary templates={templates} />}

      <OfferTracker onOpen={openIssued} />
      <IssuedLettersTable onOpen={openIssued} />
    </div>
  );
}
