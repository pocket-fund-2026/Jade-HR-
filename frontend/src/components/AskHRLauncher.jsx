import { MessageCircle, X } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { useLocation } from "react-router-dom";

// The chat itself (and the Help guide it searches) loads the first time the button is pressed, and then
// stays mounted while closed so the conversation is not lost.
const AskHRChat = lazy(() => import("./AskHRChat.jsx"));

export default function AskHRLauncher() {
  const [open, setOpen] = useState(false);
  const [everOpened, setEverOpened] = useState(false);
  const { pathname } = useLocation();
  const onFullPage = /\/ask$/.test(pathname);
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  if (onFullPage) return null;
  const toggle = () => { setOpen((o) => !o); setEverOpened(true); };
  return (
    <div className="print:hidden">
      {everOpened && (
        <section
          role="dialog" aria-label="Ask HR" aria-hidden={!open}
          className={`${open ? "flex" : "hidden"} fixed z-50 bottom-20 right-3 sm:right-5 w-[calc(100vw-1.5rem)] sm:w-[400px] h-[min(560px,calc(100vh-7rem))] flex-col rounded-sm bg-paper shadow-card border border-ink/10 overflow-hidden`}
        >
          <header className="flex items-center justify-between gap-2 px-4 py-3 bg-ledger-800 text-manila">
            <div>
              <p className="font-display text-base leading-tight">Ask HR</p>
              <p className="text-[11px] opacity-75">Policy answers in simple words</p>
            </div>
            <button type="button" onClick={() => setOpen(false)} aria-label="Close chat" className="p-1 rounded-sm hover:bg-white/10"><X size={16} /></button>
          </header>
          <div className="flex-1 min-h-0">
            <Suspense fallback={<p className="p-4 text-sm text-ink/60">Loading…</p>}>
              <AskHRChat compact />
            </Suspense>
          </div>
        </section>
      )}
      <button
        type="button" onClick={toggle} aria-label={open ? "Close Ask HR chat" : "Open Ask HR chat"} aria-expanded={open}
        className="fixed z-50 bottom-4 right-3 sm:right-5 flex items-center gap-2 rounded-full bg-jade-600 text-white shadow-card hover:bg-jade-700 transition-colors px-4 py-3 text-sm font-semibold"
      >
        {open ? <X size={18} /> : <MessageCircle size={18} />}
        <span className="hidden sm:inline">{open ? "Close" : "Ask HR"}</span>
      </button>
    </div>
  );
}
