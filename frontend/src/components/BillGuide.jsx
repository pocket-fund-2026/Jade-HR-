import { ChevronLeft, ChevronRight, Receipt, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "../lib/auth.jsx";

// Step-by-step walkthrough of how to submit a bill / reimbursement. Shown once per person per
// browser after login (BillGuidePopup), and reopened any time from "How bill submission works".
const VERSION = "v1";
const seenKey = (uid) => `jade_bill_guide_${VERSION}_${uid}`;

export const BILL_STEPS = [
  { title: "Keep the bill", body: "Keep the original receipt or invoice. Take a clear photo with the whole bill in frame, or save the PDF. Blurry or cropped bills are sent back." },
  { title: "Open My reimbursements", body: "In the menu, open My reimbursements and press Submit a bill. You can do this from your phone or your computer." },
  { title: "Fill in the details", body: "Enter who the bill is from, the amount including tax, the category, the date and the bill number (leave it blank only if the receipt has none). Choose the Type of submission that fits: petty cash expense, advance, vendor bill for payment, approval only, or Happay card expense." },
  { title: "Say what it was for", body: "Write the purpose in a line or two: what it was for, which client or event, who travelled. HR cannot approve a bill without knowing this." },
  { title: "Attach the bill", body: "Attach the PDF or photo. The amount and bill number you typed are checked against the document, so they must match exactly." },
  { title: "Send to HR and follow it", body: "Press Send to HR. You get a bill number straight away. Follow the status under My reimbursements: with HR, then approved, then paid. You also get an email when HR decides." },
  { title: "If HR sends it back", body: "Read the HR note under the bill, fix the problem (usually a mismatched amount or an unreadable photo) and submit it again as a new bill." },
];

export function BillGuideModal({ onClose, onDone }) {
  const { user } = useAuth();
  const billsPath = user?.role === "employee" ? "/employee/my-bills" : "/admin/my-bills";
  const [i, setI] = useState(0);
  const last = i === BILL_STEPS.length - 1;
  const s = BILL_STEPS[i];
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 bg-ledger-900/60 flex items-center justify-center px-4 z-50" role="dialog" aria-modal="true" aria-label="How to submit a bill">
      <div className="bg-paper rounded-sm shadow-stamp w-full max-w-md p-6 border-t-4 border-jade-500">
        <div className="flex items-start justify-between gap-3 mb-4">
          <p className="flex items-center gap-2 font-display text-lg text-ink"><Receipt size={18} className="text-jade-600" /> How to submit a bill</p>
          <button type="button" aria-label="Close" onClick={onClose} className="text-ink/60 hover:text-ink"><X size={16} /></button>
        </div>
        <p className="text-xs font-semibold text-jade-700 mb-1">Step {i + 1} of {BILL_STEPS.length}</p>
        <h3 className="font-display text-base text-ink mb-2">{s.title}</h3>
        <p className="text-sm text-ink/80 leading-relaxed min-h-[7rem]">{s.body}</p>
        <div className="flex gap-1.5 my-4" aria-hidden="true">
          {BILL_STEPS.map((_, n) => <span key={n} className={`h-1 flex-1 rounded-full ${n <= i ? "bg-jade-500" : "bg-ink/10"}`} />)}
        </div>
        <div className="flex items-center justify-between gap-3">
          <button type="button" disabled={i === 0} onClick={() => setI(i - 1)} className="flex items-center gap-1 text-xs text-ink/70 hover:text-ink disabled:opacity-30"><ChevronLeft size={14} /> Back</button>
          {last ? (
            <div className="flex items-center gap-3">
              <Link to={billsPath} onClick={onDone} className="text-xs text-jade-700 underline">Go to My reimbursements</Link>
              <button type="button" onClick={onDone} className="bg-jade-600 text-white px-4 py-2 rounded-sm text-xs font-semibold hover:bg-jade-700">Got it</button>
            </div>
          ) : (
            <button type="button" onClick={() => setI(i + 1)} className="flex items-center gap-1 bg-jade-600 text-white px-4 py-2 rounded-sm text-xs font-semibold hover:bg-jade-700">Next <ChevronRight size={14} /></button>
          )}
        </div>
      </div>
    </div>
  );
}

export default function BillGuidePopup() {
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!user?.id) return;
    try { if (!localStorage.getItem(seenKey(user.id))) setOpen(true); } catch { setOpen(true); }
  }, [user?.id]);
  if (!open) return null;
  const done = () => { try { localStorage.setItem(seenKey(user.id), "1"); } catch { /* private mode: shows again next login */ } setOpen(false); };
  return <BillGuideModal onClose={done} onDone={done} />;
}
