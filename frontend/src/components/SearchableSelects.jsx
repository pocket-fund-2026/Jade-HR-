import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import api from "../lib/api.js";

// One enhancer for the whole console (HR meeting, 16 Dec 2026: "dropdowns can't be searched by name, fix it everywhere").
//
// 1. Any ordinary <select> with MIN_OPTIONS or more options opens a small search box instead of the browser's plain list, so
//    you can type "nalam" and pick Nalamuthu. The real <select> stays the source of truth: choosing sets its value and fires
//    the same change event, so every page's own state, validation and onChange keep working untouched.
//    Opt a select out with data-no-search.
// 2. Email fields suggest active employees' emails as you type (a <datalist>, so the browser matches on the first letter).
//    Only mounted where emails are allowed (the admin console). A field that already has its own list is left alone.
const MIN_OPTIONS = 8;
const EMAIL_LIST_ID = "jade-employee-emails";
const EMAIL_FIELD = /e-?mail/i;

function searchable(el) {
  return el instanceof HTMLSelectElement && !el.multiple && !el.disabled && el.size <= 1 && !el.hasAttribute("data-no-search") && el.options.length >= MIN_OPTIONS;
}

function setNativeValue(select, value) {
  Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(select, value);
  select.dispatchEvent(new Event("change", { bubbles: true }));
}

function readOptions(select) {
  return Array.from(select.options).map((o) => ({
    value: o.value, label: (o.textContent || "").trim(), disabled: o.disabled,
    group: o.parentElement?.tagName === "OPTGROUP" ? o.parentElement.label : "",
  }));
}

function Popup({ select, onClose }) {
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const options = useMemo(() => readOptions(select), [select]);
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const shown = useMemo(
    () => options.filter((o) => words.every((w) => `${o.label} ${o.group}`.toLowerCase().includes(w))).slice(0, 300),
    [options, q], // eslint-disable-line react-hooks/exhaustive-deps
  );
  useEffect(() => { inputRef.current?.focus(); }, []);
  useEffect(() => {
    const at = shown.findIndex((o) => o.value === select.value && !q);
    setActive(at >= 0 ? at : 0);
  }, [q]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { listRef.current?.querySelector('[data-active="true"]')?.scrollIntoView({ block: "nearest" }); }, [active, shown]);

  const pick = (o) => {
    if (!o || o.disabled) return;
    if (o.value !== select.value) setNativeValue(select, o.value);
    onClose();
  };
  const onKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); setActive((i) => Math.min(i + 1, shown.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
    else if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); pick(shown[active]); }
    else if (e.key === "Tab") onClose();
  };

  const rect = select.getBoundingClientRect();
  const below = window.innerHeight - rect.bottom;
  const flip = below < 300 && rect.top > below;
  const style = {
    position: "fixed", left: Math.max(8, Math.min(rect.left, window.innerWidth - 8 - Math.max(rect.width, 280))), width: Math.max(rect.width, 280),
    ...(flip ? { bottom: window.innerHeight - rect.top + 4 } : { top: rect.bottom + 4 }), zIndex: 100000,
  };
  const host = select.closest('[role="dialog"], dialog') || document.body;
  return createPortal(
    <div data-select-popup style={style} className="bg-paper border border-ink/20 rounded-sm shadow-stamp" onKeyDown={onKey}>
      <input ref={inputRef} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type to search…" aria-label="Search the list"
        className="w-full border-b border-ink/15 bg-manila/40 px-3 py-2 text-sm text-ink focus:outline-none" />
      <ul ref={listRef} role="listbox" className="overflow-y-auto" style={{ maxHeight: Math.min(280, Math.max(120, (flip ? rect.top : below) - 70)) }}>
        {shown.length === 0 && <li className="px-3 py-2 text-xs text-ink/60">Nothing matches “{q}”.</li>}
        {shown.map((o, i) => (
          <li key={`${o.value}-${i}`} role="option" aria-selected={o.value === select.value} data-active={i === active}
            onMouseEnter={() => setActive(i)} onMouseDown={(e) => { e.preventDefault(); pick(o); }}
            className={`px-3 py-1.5 text-sm cursor-pointer ${o.disabled ? "text-ink/35" : "text-ink"} ${i === active ? "bg-jade-600/10" : ""} ${o.value === select.value ? "font-semibold" : ""}`}>
            {o.label || "—"}{o.group ? <span className="text-ink/45 text-xs"> · {o.group}</span> : null}
          </li>
        ))}
      </ul>
    </div>,
    host,
  );
}

export default function SearchableSelects({ emails = false }) {
  const [open, setOpen] = useState(null);
  const [people, setPeople] = useState([]);

  useEffect(() => {
    const onDown = (e) => {
      if (e.target.closest?.("[data-select-popup]")) return;
      const sel = e.target.closest?.("select");
      if (sel && searchable(sel) && e.button === 0) { e.preventDefault(); sel.focus(); setOpen(sel); return; }
      setOpen(null);
    };
    const onKey = (e) => {
      const sel = e.target;
      if (!searchable(sel) || e.target.closest?.("[data-select-popup]")) return;
      if (e.key === " " || e.key === "Enter" || (e.altKey && e.key === "ArrowDown")) { e.preventDefault(); setOpen(sel); }
    };
    document.addEventListener("mousedown", onDown, true);
    document.addEventListener("keydown", onKey, true);
    return () => { document.removeEventListener("mousedown", onDown, true); document.removeEventListener("keydown", onKey, true); };
  }, []);

  useEffect(() => {
    if (!emails) return undefined;
    let live = true;
    api.get("/api/employees/email-suggestions").then((r) => { if (live) setPeople(r.data || []); }).catch(() => {});
    return () => { live = false; };
  }, [emails]);

  useEffect(() => {
    if (!emails) return undefined;
    const attach = () => {
      document.querySelectorAll("input").forEach((el) => {
        if (el.getAttribute("list") || el.readOnly || el.disabled) return;
        const t = (el.getAttribute("type") || "text").toLowerCase();
        if (t !== "email" && !(t === "text" && EMAIL_FIELD.test(`${el.id} ${el.name} ${el.placeholder} ${el.getAttribute("aria-label") || ""}`))) return;
        if (el.hasAttribute("data-no-suggest")) return;
        el.setAttribute("list", EMAIL_LIST_ID);
      });
    };
    attach();
    let timer = null;
    const mo = new MutationObserver(() => { clearTimeout(timer); timer = setTimeout(attach, 150); });
    mo.observe(document.body, { childList: true, subtree: true });
    return () => { mo.disconnect(); clearTimeout(timer); };
  }, [emails]);

  return (
    <>
      {open && <Popup key={open.id || "select"} select={open} onClose={() => { const el = open; setOpen(null); el?.focus?.(); }} />}
      {emails && people.length > 0 && (
        <datalist id={EMAIL_LIST_ID}>
          {people.map((p) => <option key={p.email} value={p.email}>{p.name}{p.code ? ` · ${p.code}` : ""}</option>)}
        </datalist>
      )}
    </>
  );
}
