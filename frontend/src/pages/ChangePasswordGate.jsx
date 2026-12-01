import { CheckCircle2, Circle, KeyRound } from "lucide-react";
import { useState } from "react";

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

// Mandatory, one-time gate: shown after policy acknowledgement and the
// personal-info gate, to anyone (new joiner or existing employee) who has
// never set their own password — hr_employees.password_changed_by_employee
// starts false for everyone and is set true only by POST
// /api/auth/change-password, so this keeps re-appearing on login until they
// actually do it. Same in-place-render / can't-skip contract as
// PolicyAcknowledgement.jsx and PersonalInfoGate.jsx.
//
// Password fields are deliberately plain text (not type="password") — asked
// for explicitly so employees typing on shared/factory-floor devices can see
// what they're entering instead of mistyping a masked field.
export default function ChangePasswordGate() {
  const { user, reloadUser } = useAuth();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const tooShort = newPassword.length > 0 && newPassword.length < 6;
  const mismatched = confirmPassword.length > 0 && newPassword !== confirmPassword;
  const viaLink = !!user?.via_magic_link;
  const canSubmit = (viaLink || currentPassword) && newPassword.length >= 6 && newPassword === confirmPassword;

  const submit = async (e) => {
    e.preventDefault();
    if (!canSubmit) return;
    setSubmitting(true);
    setError("");
    try {
      await api.post("/api/auth/change-password", {
        current_password: currentPassword,
        new_password: newPassword,
      });
      // Flips password_changed_by_employee on the /me payload, letting the
      // router through to whatever the user was originally headed for.
      await reloadUser();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not change your password — please try again.");
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-manila flex flex-col">
      <header className="bg-ledger-800 text-manila px-5 sm:px-8 py-5">
        <div className="max-w-md mx-auto">
          <div className="flex items-center gap-2">
            <KeyRound size={20} className="text-manila/80" />
            <h1 className="font-display text-xl sm:text-2xl">Set a new password</h1>
          </div>
          <p className="text-sm text-manila/70 mt-1.5">
            {user?.name ? `${user.name}, before` : "Before"} you continue, please change your password from the
            one you were given. This is required once.
          </p>
          <GateSteps current="password" />
        </div>
      </header>

      <div className="flex-1 max-w-md w-full mx-auto px-5 sm:px-8 py-6">
        <form onSubmit={submit} className="bg-paper rounded-sm shadow-card p-5 space-y-5">
          {!viaLink && <label className="block">
            <span className="text-sm font-medium text-ink">Current password</span>
            <span className="text-[11px] text-ink/60 block">The one you just signed in with.</span>
            <input
              autoFocus
              type="text"
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              required
              className="mt-1 w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 min-h-[44px] font-nums text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 focus:border-jade-500"
            />
          </label>}

          <label className="block">
            <span className="text-sm font-medium text-ink">New password</span>
            <input
              autoFocus={viaLink}
              type="text"
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              required
              className="mt-1 w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 min-h-[44px] font-nums text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 focus:border-jade-500"
            />
            {tooShort && <span className="text-[11px] text-rust-500 mt-0.5 block">Too short — needs at least 6 characters.</span>}
          </label>

          <label className="block">
            <span className="text-sm font-medium text-ink">Confirm new password</span>
            <input
              type="text"
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              required
              className="mt-1 w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-2.5 min-h-[44px] font-nums text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 focus:border-jade-500"
            />
            {mismatched && <span className="text-[11px] text-rust-500 mt-0.5 block">Doesn’t match the new password above.</span>}
          </label>

          {/* Live checklist: each rule ticks as it is met, so the button's
              disabled state is never a mystery. */}
          <ul className="space-y-1 text-xs" aria-live="polite">
            {[
              ...(viaLink ? [] : [["Current password entered", !!currentPassword]]),
              ["At least 6 characters", newPassword.length >= 6],
              ["Both new passwords match", newPassword.length > 0 && newPassword === confirmPassword],
            ].map(([label, ok]) => (
              <li key={label} className={`flex items-center gap-1.5 ${ok ? "text-jade-700" : "text-ink/55"}`}>
                {ok ? <CheckCircle2 size={13} /> : <Circle size={13} />} {label}
              </li>
            ))}
          </ul>

          {error && <p role="alert" className="text-sm text-rust-500">{error}</p>}

          <button
            type="submit"
            disabled={!canSubmit || submitting}
            className="w-full min-h-[44px] flex items-center justify-center gap-1.5 bg-jade-600 text-white px-[1.5em] py-[0.625em] leading-tight rounded-sm text-sm font-semibold hover:bg-jade-700 disabled:opacity-40 transition-colors"
          >
            <KeyRound size={15} />
            {submitting ? "Saving…" : "Set new password and continue"}
          </button>
        </form>
      </div>
    </div>
  );
}
