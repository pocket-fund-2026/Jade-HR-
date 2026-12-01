import { CheckCircle2, Circle, FileText, ShieldCheck } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { useAuth } from "../lib/auth.jsx";
import api from "../lib/api.js";

// First-login steps, in the order App.jsx shows the gates. Each gate only
// appears once the ones before it are done, so earlier steps are always ticked.
function GateSteps({ current }) {
  const { user, policyAck, personalInfo } = useAuth();
  const steps = [
    { key: "policy", label: "Read the policy", done: !policyAck || policyAck.acknowledged },
    { key: "info", label: "Your details", done: !!personalInfo?.complete },
    { key: "password", label: "New password", done: !!user?.password_changed_by_employee },
  ];
  const idx = steps.findIndex((s) => s.key === current);
  return (
    <ol className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-3 text-[11px]" aria-label="Setup steps">
      {steps.map((s, i) => {
        const state = s.key === current ? "current" : i < idx || s.done ? "done" : "todo";
        return (
          <li key={s.key} className={`flex items-center gap-1.5 ${state === "current" ? "text-manila font-semibold" : state === "done" ? "text-manila/70" : "text-manila/45"}`}
            aria-current={state === "current" ? "step" : undefined}>
            <span className={`w-4 h-4 rounded-full flex items-center justify-center text-[9px] font-nums ${state === "current" ? "bg-manila text-ledger-800" : state === "done" ? "bg-jade-500 text-white" : "border border-manila/40"}`}>
              {state === "done" ? "✓" : i + 1}
            </span>
            {s.label}
          </li>
        );
      })}
    </ol>
  );
}
import { drawQuizQuestions, QUIZ_PASS_RATIO, QUIZ_POLICY_VERSION } from "../lib/policyQuiz.js";
import { POLICY_TABS, PolicyNotice } from "./PolicyDocument.jsx";

function PolicyQuiz({ employeeCategory, onPassed, onFailed }) {
  const [questions, setQuestions] = useState(() => drawQuizQuestions(employeeCategory));
  const [selected, setSelected] = useState({}); // question id -> option index
  const [result, setResult] = useState(null); // { score, total, passed }
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const allAnswered = questions.every((q) => selected[q.id] !== undefined);
  const answeredCount = questions.filter((q) => selected[q.id] !== undefined).length;

  const submit = async () => {
    setSubmitting(true);
    setError("");
    const answers = questions.map((q) => ({
      question_id: q.id,
      selected_index: selected[q.id],
      correct: selected[q.id] === q.correctIndex,
    }));
    const score = answers.filter((a) => a.correct).length;
    const total = questions.length;
    try {
      const { data } = await api.post("/api/policy/quiz/submit", {
        policy_version: QUIZ_POLICY_VERSION, score, total, answers,
      });
      // Grading (result set below) is shown on the questions themselves —
      // onPassed()/onFailed() only fire once the user clicks through, so a
      // score is never skipped past unseen.
      setResult({ score, total, passed: data.passed });
    } catch (err) {
      setError(err.response?.data?.detail || "Could not submit the quiz — please try again.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex-1 max-w-4xl w-full mx-auto px-5 sm:px-8 py-6">
      <div className="bg-paper rounded-sm shadow-card p-5 sm:p-6 mb-5">
        <p className="text-xs font-semibold text-jade-600 mb-1">Quick check</p>
        <h2 className="font-display text-xl text-ink mb-1">Policy comprehension quiz</h2>
        <p className="text-sm text-ink/70">
          A few questions from what you just read, to confirm it landed — not a trick quiz, just the actual numbers
          from the document above. You need {Math.ceil(questions.length * QUIZ_PASS_RATIO)} of {questions.length}{" "}
          correct to continue; failing sends you back to re-read the policy before trying again.
        </p>
      </div>

      {result && (
        <div
          className={`rounded-sm px-4 py-3 mb-5 text-sm text-ink border-l-2 ${
            result.passed ? "bg-jade-500/10 border-jade-600" : "bg-manila border-l-2 border-rust-500"
          }`}
        >
          {result.passed
            ? `You scored ${result.score} of ${result.total} — that’s a pass. Correct/incorrect answers are marked below; click Continue when you’re ready.`
            : `You scored ${result.score} of ${result.total} — not quite enough this time. Correct answers are marked below. You’ll need to re-read the policy before trying the quiz again.`}
        </div>
      )}

      <div className="space-y-4">
        {questions.map((q, i) => (
          <div key={q.id} className="bg-paper rounded-sm shadow-card p-5">
            <p className="text-sm font-medium text-ink mb-3">
              {i + 1}. {q.question}
              {result && (
                <span className={`ml-2 text-xs font-semibold ${selected[q.id] === q.correctIndex ? "text-jade-600" : "text-rust-500"}`}>
                  {selected[q.id] === q.correctIndex ? "Correct" : "Incorrect"}
                </span>
              )}
            </p>
            <div className="space-y-2">
              {q.options.map((opt, idx) => {
                const isSelected = selected[q.id] === idx;
                const isCorrectOption = idx === q.correctIndex;
                let cls = "border-ink/15 text-ink/80 hover:border-ink/30";
                if (result) {
                  if (isCorrectOption) cls = "border-jade-500 bg-jade-500/10 text-ink";
                  else if (isSelected) cls = "border-rust-500 bg-rust-500/10 text-ink";
                  else cls = "border-ink/10 text-ink/50";
                } else if (isSelected) {
                  cls = "border-jade-500 bg-jade-500/5 text-ink";
                }
                return (
                  <label
                    key={idx}
                    className={`flex items-center gap-2.5 min-h-[44px] text-sm rounded-sm border px-3 py-2 transition-colors ${result ? "cursor-default" : "cursor-pointer"} ${cls}`}
                  >
                    <input
                      type="radio"
                      name={q.id}
                      checked={isSelected}
                      disabled={!!result}
                      onChange={() => setSelected((s) => ({ ...s, [q.id]: idx }))}
                      className="h-4 w-4 text-jade-600 focus:ring-jade-500"
                    />
                    {opt}
                    {result && isCorrectOption && (
                      <CheckCircle2 size={14} className="text-jade-600 ml-auto" />
                    )}
                  </label>
                );
              })}
            </div>
          </div>
        ))}
      </div>

      {error && <p role="alert" className="text-sm text-rust-500 mt-4">{error}</p>}

      <div className="mt-5 flex flex-col sm:flex-row sm:items-center gap-3">
        {!result && (
          <p className={`text-xs font-nums sm:order-2 ${allAnswered ? "text-jade-700" : "text-ink/60"}`} aria-live="polite">
            {allAnswered ? "All answered. Submit when ready." : `${answeredCount} of ${questions.length} answered`}
          </p>
        )}
        {result ? (
          result.passed ? (
            <button
              type="button"
              onClick={() => {
                // Already just saw the score on this screen — mark the
                // popup seen server-side so it doesn't immediately show
                // again via the post-login popup too.
                api.post("/api/policy/acknowledgement/popup-seen").catch(() => {}).then(onPassed);
              }}
              className="min-h-[44px] flex items-center justify-center gap-1.5 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-jade-700 transition-colors"
            >
              <ShieldCheck size={15} /> Continue to the console
            </button>
          ) : (
            <button
              type="button"
              onClick={onFailed}
              className="min-h-[44px] flex items-center justify-center gap-1.5 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-jade-700 transition-colors"
            >
              Re-read the policy
            </button>
          )
        ) : (
          <button
            type="button"
            onClick={submit}
            disabled={!allAnswered || submitting}
            className="min-h-[44px] flex items-center justify-center gap-1.5 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-jade-700 disabled:opacity-40 transition-colors"
          >
            <ShieldCheck size={15} />
            {submitting ? "Checking…" : "Submit quiz answers"}
          </button>
        )}
      </div>
    </div>
  );
}

// A document counts as read once its own scroll container has been scrolled to
// the bottom. Tolerance covers sub-pixel/zoom rounding, and a document shorter
// than its container (which can never scroll) is marked read as soon as it's
// opened — otherwise the button could never unlock on a large screen.
const SCROLL_TOLERANCE_PX = 24;

// Only the document that actually governs this person: corporate staff read
// the Corporate Policy, everyone else (employee_category 'factory_retail')
// reads the Retail Policy — the same 2-value split PolicyDocument.jsx uses
// for its own section gating. An unrecognised/missing category falls back to
// every tab rather than guessing, so nobody can end up with nothing to read.
function tabsForCategory(employeeCategory) {
  if (!employeeCategory) return POLICY_TABS;
  const ownKey = employeeCategory === "corporate" ? "2025" : "2026";
  const own = POLICY_TABS.filter((t) => t.key === ownKey);
  return own.length ? own : POLICY_TABS;
}

export default function PolicyAcknowledgement() {
  const { user, policyAck, reloadPolicyAck } = useAuth();
  const employeeCategory = user?.employee_category;
  const tabs = useMemo(() => tabsForCategory(employeeCategory), [employeeCategory]);
  // If the read-and-acknowledge row is already on file but the quiz hasn't
  // been passed yet (e.g. they closed the tab mid-quiz), skip straight back
  // to the quiz on return instead of making them re-read and re-confirm.
  const [stage, setStage] = useState(policyAck?.documents_read_recorded ? "quiz" : "read");
  const [activeKey, setActiveKey] = useState(tabs[0].key);
  const [readKeys, setReadKeys] = useState([]);
  const [confirmed, setConfirmed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const scrollRef = useRef(null);

  const markRead = (key) =>
    setReadKeys((prev) => (prev.includes(key) ? prev : [...prev, key]));

  // Re-checked on open and on every scroll: a document that fits entirely
  // inside the pane has nothing to scroll, so it's read on sight.
  const checkScrolled = () => {
    const el = scrollRef.current;
    if (!el) return;
    const atBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - SCROLL_TOLERANCE_PX;
    if (atBottom) markRead(activeKey);
  };

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = 0;
    // Let the newly-switched document paint before measuring its height.
    const id = requestAnimationFrame(checkScrolled);
    return () => cancelAnimationFrame(id);
  }, [activeKey]);

  // Failing the quiz sends them back to re-read the documents from scratch
  // (scroll + checkbox reset) rather than straight back to another quiz
  // attempt — a wrong answer means it didn't land the first time.
  const restartFromReading = () => {
    setReadKeys([]);
    setConfirmed(false);
    setActiveKey(tabs[0].key);
    setStage("read");
  };

  const allRead = tabs.every((t) => readKeys.includes(t.key));
  const Active = useMemo(
    () => tabs.find((t) => t.key === activeKey)?.render ?? tabs[0].render,
    [tabs, activeKey],
  );

  const submit = async () => {
    setSubmitting(true);
    setError("");
    try {
      await api.post("/api/policy/acknowledgement", { documents_read: readKeys });
      // Not done yet — the comprehension quiz still has to be passed before
      // AuthProvider's gate actually opens (see routers/policy_ack.py's
      // my_acknowledgement, which now requires both).
      setStage("quiz");
    } catch (err) {
      setError(err.response?.data?.detail || "Could not record your acknowledgement — please try again.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-manila flex flex-col">
      <header className="bg-ledger-800 text-manila px-5 sm:px-8 py-5">
        <div className="max-w-4xl mx-auto">
          <div className="flex items-center gap-2">
            <ShieldCheck size={20} className="text-manila/80" />
            <h1 className="font-display text-xl sm:text-2xl">
              {stage === "quiz" ? "Policy comprehension quiz" : "Company policy acknowledgement"}
            </h1>
          </div>
          <p className="text-sm text-manila/70 mt-1.5">
            {stage === "quiz"
              ? "One last step before the console unlocks."
              : `${user?.name ? `${user.name}, before` : "Before"} you use the HR Console, please read the policy document below and confirm that you’ve read and understood it. This is recorded against your employee record.`}
          </p>
          <GateSteps current="policy" />
        </div>
      </header>

      {stage === "quiz" ? (
        <PolicyQuiz employeeCategory={employeeCategory} onPassed={reloadPolicyAck} onFailed={restartFromReading} />
      ) : (
      <div className="flex-1 max-w-4xl w-full mx-auto px-5 sm:px-8 py-6 flex flex-col min-h-0">
        <div className="flex flex-wrap gap-2 mb-4">
          {tabs.map((t) => {
            const isRead = readKeys.includes(t.key);
            return (
              <button
                key={t.key}
                onClick={() => setActiveKey(t.key)}
                className={`flex items-center gap-1.5 px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-medium border transition-colors ${
                  activeKey === t.key
                    ? "bg-ledger-800 text-manila border-ledger-800"
                    : "bg-paper text-ink/70 border-ink/15 hover:border-ink/30"
                }`}
              >
                {isRead
                  ? <CheckCircle2 size={14} className={activeKey === t.key ? "text-manila" : "text-jade-600"} />
                  : <Circle size={14} className="opacity-50" />}
                {t.label}
              </button>
            );
          })}
        </div>

        <p className="text-xs text-ink/70 mb-3 flex items-center gap-1.5">
          <FileText size={13} />
          {allRead
            ? `${tabs.length === 1 ? "Document" : "All documents"} read. Confirm below to continue.`
            : tabs.length === 1
              ? "Scroll to the end of the document to mark it read."
              : `Scroll to the end of each document to mark it read — ${readKeys.length} of ${tabs.length} done.`}
        </p>

        <div className="mb-3">
          <PolicyNotice tabKey={activeKey} />
        </div>

        <div
          ref={scrollRef}
          onScroll={checkScrolled}
          className="flex-1 min-h-0 overflow-y-auto bg-manila/40 border border-ink/10 rounded-sm p-4 sm:p-5"
          style={{ maxHeight: "58vh" }}
        >
          <Active />
          <div className="mt-6 pt-4 border-t border-ink/10 text-xs text-ink/70 text-center">
            End of this document.
          </div>
        </div>

        <div className="bg-paper rounded-sm shadow-card p-5 mt-5">
          <label className={`flex items-start gap-4 text-sm text-ink ${allRead ? "cursor-pointer" : "cursor-not-allowed"}`}>
            <input
              type="checkbox"
              checked={confirmed}
              disabled={!allRead}
              onChange={(e) => setConfirmed(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded-sm border-ink/30 text-jade-600 focus:ring-jade-500 disabled:opacity-40"
            />
            <span className={allRead ? "" : "text-ink/70"}>
              {tabs.length === 1
                ? `I confirm that I have read and understood the ${tabs[0].label} above, including the Attendance, Punctuality, Leave & WFH Policy effective from the 23 Aug 2026 pay cycle, and I accept it.`
                : `I confirm that I have read and understood all ${tabs.length} policy documents above, including the Attendance, Punctuality, Leave & WFH Policy effective from the 23 Aug 2026 pay cycle, and I accept them.`}
            </span>
          </label>
          {!allRead && <p className="text-[11px] text-ink/60 mt-2 ml-8">Unlocks once you reach the end of the document above.</p>}
          {error && <p role="alert" className="text-sm text-rust-500 mt-3">{error}</p>}
          <button
            type="button"
            onClick={submit}
            disabled={!allRead || !confirmed || submitting}
            className="mt-4 w-full sm:w-auto min-h-[44px] flex items-center justify-center gap-1.5 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-jade-700 disabled:opacity-40 transition-colors"
          >
            <ShieldCheck size={15} />
            {submitting ? "Recording…" : "Acknowledge and continue"}
          </button>
        </div>
      </div>
      )}
    </div>
  );
}
