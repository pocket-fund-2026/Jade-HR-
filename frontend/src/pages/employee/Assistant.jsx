import { MessageCircle, Send } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";

import api from "../../lib/api.js";
import { useAuth } from "../../lib/auth.jsx";
import { getChatSections } from "../Help.jsx";

const STOP = new Set("a an the is are am i my me to of for on in at and or how do does can what when where why who which it this that with about please tell show give want need get".split(" "));
const SYNONYMS = {
  paid: "payslip", holiday: "leave", vacation: "leave", off: "leave", pl: "paid leave", salary: "payslip", pay: "payslip", slip: "payslip",
  late: "late", lateness: "late", ot: "overtime", wfh: "work from home", forgot: "dispute", missed: "dispute",
  punch: "dispute", tax: "tax declaration", manager: "reporting manager", resign: "resignation", quit: "resignation",
};
const SUGGESTIONS = ["What is my leave balance?", "How do I apply for leave?", "I forgot to punch in", "How is overtime paid?", "What is a Red Card?", "Where is my payslip?"];

const words = (t) => t.toLowerCase().replace(/[^a-z0-9 ]/g, " ").split(/\s+/).filter((w) => w && !STOP.has(w))
  .flatMap((w) => (SYNONYMS[w] ? [w, ...SYNONYMS[w].split(" ")] : [w]));

function rank(question, sections) {
  const q = new Set(words(question));
  return sections
    .map((s) => {
      const title = new Set(words(s.title));
      const kw = new Set(words(s.keywords || ""));
      let score = 0;
      q.forEach((w) => { if (title.has(w)) score += 3; if (kw.has(w)) score += 2; });
      return { s, score };
    })
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score);
}

const isBalanceQuestion = (q) => /(leave|pl|paid leave|comp.?off).*(balance|left|remaining|available|how many)|(balance|how many|remaining).*(leave|pl|comp.?off)/i.test(q);

function Bubble({ from, children }) {
  const me = from === "me";
  return (
    <div className={`flex ${me ? "justify-end" : "justify-start"}`}>
      <div className={`max-w-[92%] sm:max-w-[80%] rounded-sm px-4 py-3 text-sm leading-relaxed ${me ? "bg-jade-600 text-white" : "bg-paper shadow-card text-ink"}`}>{children}</div>
    </div>
  );
}

export default function Assistant() {
  const { user } = useAuth();
  const base = useLocation().pathname.startsWith("/admin") ? "/admin" : "/employee"; // HR and Accounts staff are employees too
  const sections = useMemo(() => getChatSections(), []);
  const [msgs, setMsgs] = useState([{ from: "bot", node: <p>Hi{user?.first_name ? ` ${user.first_name}` : ""}. Ask me how something works in the HRMS, or ask for your leave balance. My answers come from the HR guide, so for anything personal or unusual please contact HR.</p> }]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs]);

  const reply = async (q) => {
    if (isBalanceQuestion(q)) {
      try {
        const { data } = await api.get("/api/me/leave-balance");
        const rows = Array.isArray(data) ? data : [];
        if (rows.length) {
          return (
            <div className="space-y-1">
              <p className="font-semibold">Your leave balance</p>
              {rows.map((r) => (
                <p key={r.leave_type} className="font-nums">
                  <span className="capitalize">{String(r.leave_type).replace(/_/g, " ")}</span>: <strong>{r.remaining}</strong> left
                  {r.allocated != null ? ` (of ${r.allocated}, ${r.used ?? 0} used)` : ""}
                </p>
              ))}
              <p className="text-xs text-ink/60">Live from your record. <Link to={base} className="underline">Open my dashboard</Link></p>
            </div>
          );
        }
      } catch { /* fall through to the guide */ }
    }
    const hits = rank(q, sections);
    if (!hits.length) {
      return (
        <div className="space-y-2">
          <p>I could not find that in the HR guide. Try different words, or ask HR directly.</p>
          <p className="text-xs text-ink/60">You can also browse the <Link to={`${base}/help`} className="underline">full Help guide</Link>.</p>
        </div>
      );
    }
    const top = hits[0].s;
    const more = hits.slice(1, 4);
    return (
      <div className="space-y-3">
        <p className="font-semibold">{top.title}</p>
        <div className="space-y-3 text-ink/80 max-h-72 overflow-y-auto pr-1">{top.body}</div>
        {more.length > 0 && <p className="text-xs text-ink/60">Related: {more.map((m) => m.s.title).join(" · ")}. Ask about any of them. <Link to={`${base}/help`} className="underline">Full guide</Link></p>}
        <p className="text-xs text-ink/60">Not what you needed? Please contact HR.</p>
      </div>
    );
  };

  const ask = async (q) => {
    const question = q.trim();
    if (!question || busy) return;
    setText("");
    setBusy(true);
    setMsgs((m) => [...m, { from: "me", node: question }]);
    const node = await reply(question);
    setMsgs((m) => [...m, { from: "bot", node }]);
    setBusy(false);
  };

  return (
    <div className="max-w-3xl mx-auto">
      <div className="flex items-center gap-2 mb-1">
        <MessageCircle size={20} className="text-jade-600" />
        <h2 className="font-display text-2xl text-ink">Ask HR</h2>
      </div>
      <p className="text-sm text-ink/70 mb-4">Quick answers about leave, attendance, payslips and how to use the HRMS.</p>
      <div className="space-y-3 mb-4 min-h-[16rem]" aria-live="polite">
        {msgs.map((m, i) => <Bubble key={i} from={m.from}>{m.node}</Bubble>)}
        {busy && <Bubble from="bot"><span className="t-shimmer" data-text="Looking…">Looking…</span></Bubble>}
        <div ref={end} />
      </div>
      {msgs.length < 3 && (
        <div className="flex flex-wrap gap-1.5 mb-3">
          {SUGGESTIONS.map((s) => <button key={s} type="button" onClick={() => ask(s)} className="px-2.5 py-1 rounded-sm text-xs border border-ink/15 text-ink/70 hover:border-jade-500">{s}</button>)}
        </div>
      )}
      <form onSubmit={(e) => { e.preventDefault(); ask(text); }} className="flex gap-2 sticky bottom-3">
        <input value={text} onChange={(e) => setText(e.target.value)} aria-label="Your question" placeholder="Type your question…" className="flex-1 rounded-sm border border-ink/15 bg-paper px-4 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-jade-500" />
        <button type="submit" disabled={busy || !text.trim()} className="flex items-center gap-1.5 bg-jade-600 text-white px-4 rounded-sm text-sm font-semibold hover:bg-jade-700 disabled:opacity-40"><Send size={14} /> Ask</button>
      </form>
    </div>
  );
}
