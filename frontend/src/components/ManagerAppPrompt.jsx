import { Smartphone, X } from "lucide-react";
import { useEffect, useState } from "react";

import { useAuth } from "../lib/auth.jsx";

// Offers managers (reporting managers, HR, Accounts) a way to put JADE HR on their home screen.
// The installed icon then shows the number of things waiting for them (see useAppBadge).
const KEY = "jade_install_prompt_dismissed_at";
const SNOOZE_MS = 14 * 24 * 3600 * 1000;
const isStandalone = () => window.matchMedia?.("(display-mode: standalone)").matches || window.navigator.standalone === true;
const isIos = () => /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

export default function ManagerAppPrompt() {
  const { user } = useAuth();
  const isManager = !!user && (user.is_leave_approver || ["hr", "accounts"].includes(user.role));
  const [evt, setEvt] = useState(null);
  const [show, setShow] = useState(false);
  const [perm, setPerm] = useState(typeof Notification !== "undefined" ? Notification.permission : "denied");

  useEffect(() => {
    if (!isManager || isStandalone()) return undefined;
    let snoozed = false;
    try { snoozed = Date.now() - Number(localStorage.getItem(KEY) || 0) < SNOOZE_MS; } catch { /* ignore */ }
    if (snoozed) return undefined;
    const onPrompt = (e) => { e.preventDefault(); setEvt(e); setShow(true); };
    window.addEventListener("beforeinstallprompt", onPrompt);
    window.addEventListener("appinstalled", () => setShow(false));
    if (isIos()) setShow(true);
    return () => window.removeEventListener("beforeinstallprompt", onPrompt);
  }, [isManager]);

  const dismiss = () => { try { localStorage.setItem(KEY, String(Date.now())); } catch { /* ignore */ } setShow(false); };
  const install = async () => {
    if (!evt) return;
    evt.prompt();
    await evt.userChoice.catch(() => {});
    setEvt(null); setShow(false);
  };
  const allowBadge = async () => { setPerm(await Notification.requestPermission().catch(() => "denied")); };

  // Installed app on a phone that still needs permission for the icon number (iOS needs this).
  if (isManager && isStandalone() && perm === "default") {
    return (
      <div className="fixed bottom-4 inset-x-4 sm:left-auto sm:right-4 sm:w-96 z-40 bg-paper shadow-stamp rounded-sm border-t-4 border-jade-500 p-4">
        <p className="text-sm text-ink mb-3">Allow notifications so the JADE HR icon can show how many things are waiting for you.</p>
        <button type="button" onClick={allowBadge} className="bg-jade-600 text-white px-4 py-2 rounded-sm text-xs font-semibold hover:bg-jade-700">Allow</button>
      </div>
    );
  }
  if (!show) return null;
  return (
    <div className="fixed bottom-4 inset-x-4 sm:left-auto sm:right-4 sm:w-96 z-40 bg-paper shadow-stamp rounded-sm border-t-4 border-jade-500 p-4" role="dialog" aria-label="Add JADE HR to your home screen">
      <div className="flex items-start justify-between gap-3 mb-2">
        <p className="flex items-center gap-2 font-display text-base text-ink"><Smartphone size={16} className="text-jade-600" /> Add JADE HR to your home screen</p>
        <button type="button" aria-label="Not now" onClick={dismiss} className="text-ink/60 hover:text-ink"><X size={16} /></button>
      </div>
      {evt ? (
        <>
          <p className="text-sm text-ink/80 mb-3">Open approvals in one tap. The app icon shows how many requests are waiting for you.</p>
          <button type="button" onClick={install} className="bg-jade-600 text-white px-4 py-2 rounded-sm text-xs font-semibold hover:bg-jade-700">Add to home screen</button>
        </>
      ) : (
        <p className="text-sm text-ink/80">In Safari, tap the Share button, then <strong>Add to Home Screen</strong>. Open the app from the new icon and allow notifications, and the icon will show how many requests are waiting for you.</p>
      )}
    </div>
  );
}
