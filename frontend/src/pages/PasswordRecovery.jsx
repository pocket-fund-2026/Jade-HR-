import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import api from "../lib/api.js";

const inputCls = "w-full rounded-sm border border-ink/15 bg-manila/40 px-4 py-3 min-h-[44px] text-base text-ink focus:outline-none focus:ring-2 focus:ring-jade-500 focus:border-jade-500";
const labelCls = "block text-xs font-semibold text-ink/70 mb-1.5";
const buttonCls = "w-full rounded-sm bg-ledger-800 text-manila py-3 min-h-[44px] font-semibold tracking-wide hover:bg-ledger-700 disabled:opacity-50 transition-colors";

function Shell({ title, children }) {
  return (
    <div className="min-h-screen flex items-center justify-center bg-ledger-900 px-4 py-12">
      <div className="w-full max-w-sm">
        <div className="text-center mb-8">
          <img src="/jade-logo.png" alt="JADE" className="w-20 h-20 mx-auto mb-3" />
          <p className="font-display text-manila text-lg"><abbr className="acr">HR</abbr></p>
        </div>
        <div className="bg-paper rounded-sm shadow-stamp px-6 sm:px-8 pt-8 pb-7 border-t-4 border-jade-500">
          <p className="font-display text-ink text-lg mb-5">{title}</p>
          {children}
        </div>
        <p className="text-center text-xs text-manila/75 mt-6">
          <Link to="/login" className="underline underline-offset-2 hover:text-manila">Back to sign in</Link>
        </p>
      </div>
    </div>
  );
}

// Same key Login.jsx writes after a successful sign-in on this device.
function lastCode() {
  try { return localStorage.getItem("jade_hr_last_employee_code") || ""; } catch { return ""; }
}

export function ForgotPassword() {
  const [code, setCode] = useState(lastCode);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const { data } = await api.post("/api/auth/forgot-password", { employee_code: code.trim() });
      setMessage(data.message);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not send the link. Try again in a minute, or ask HR to reset your password.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Shell title="Forgot your password?">
      {message ? (
        <div className="space-y-3" role="status">
          <p className="text-sm text-ink/80">{message}</p>
          <p className="text-xs text-ink/65">Nothing after a few minutes? Check spam, or ask <abbr className="acr">HR</abbr> to reset your password.</p>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-5">
          <div>
            <label htmlFor="employee_code" className={labelCls}>Employee code</label>
            <input id="employee_code" className={`${inputCls} font-nums`} value={code} onChange={(e) => setCode(e.target.value)} autoFocus required
              autoComplete="username" autoCapitalize="off" spellCheck={false} />
            <p className="text-[11px] text-ink/60 mt-1">We email a reset link to the address <abbr className="acr">HR</abbr> has on file for this code.</p>
          </div>
          {error && <p className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5">{error}</p>}
          <button type="submit" disabled={busy} className={buttonCls}>{busy ? "Sending…" : "Email me a reset link"}</button>
        </form>
      )}
    </Shell>
  );
}

export function ResetPassword() {
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (password.length < 6) return setError("Password must be at least 6 characters");
    if (password !== confirm) return setError("The two passwords don’t match");
    setBusy(true);
    try {
      await api.post("/api/auth/reset-password", { token, password });
      setDone(true);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not reset the password. Request a new link.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Shell title="Choose a new password">
      {done ? (
        <div className="space-y-4" role="status">
          <p className="text-sm text-ink/80">Done, your password has been changed. Sign in with the new one.</p>
          <Link to="/login" className={`${buttonCls} flex items-center justify-center`}>Sign in</Link>
        </div>
      ) : !token ? (
        <p className="text-sm text-ink/80">This link is incomplete. <Link to="/forgot-password" className="text-jade-600 underline">Request a new one.</Link></p>
      ) : (
        <form onSubmit={submit} className="space-y-5">
          <div>
            <label htmlFor="new_password" className={labelCls}>New password</label>
            <input id="new_password" type="password" autoComplete="new-password" className={inputCls} value={password} onChange={(e) => setPassword(e.target.value)} autoFocus required />
            <p className="text-[11px] text-ink/60 mt-1">At least 6 characters.</p>
          </div>
          <div>
            <label htmlFor="confirm_password" className={labelCls}>Confirm password</label>
            <input id="confirm_password" type="password" autoComplete="new-password" className={inputCls} value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
          </div>
          {error && <p role="alert" className="text-sm text-rust-500 border-l-2 border-rust-500 pl-2.5">{error}</p>}
          <button type="submit" disabled={busy} className={buttonCls}>{busy ? "Saving…" : "Save new password"}</button>
        </form>
      )}
    </Shell>
  );
}
