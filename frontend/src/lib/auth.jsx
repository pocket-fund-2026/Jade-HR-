import { createContext, useContext, useEffect, useState } from "react";

import api from "./api";

const AuthContext = createContext(null);
const CONSOLE_ROLES = ["accounts", "hr"];

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [permissions, setPermissions] = useState({});
  const [loading, setLoading] = useState(true);
  // Starts true so RequirePermission (App.jsx) can tell "hr role, permission
  // not loaded yet" apart from "hr role, permission checked and denied" —
  // without this, a direct nav/hard-refresh onto a gated route reads the
  // still-empty `permissions` object as denied and bounces to /admin before
  // the fetch below resolves, even for a permission the caller actually has.
  const [permissionsLoading, setPermissionsLoading] = useState(true);
  // Policy read & acknowledge gate. null = not determined yet, which must be
  // treated as "don't decide" — deciding early would either flash the console
  // to someone who hasn't signed off or bounce someone who has.
  const [policyAck, setPolicyAck] = useState(null);
  // Mandatory personal-information gate (medical + emergency contacts),
  // shown right after policy acknowledgement. Same null-means-"don't decide
  // yet" contract as policyAck above.
  const [personalInfo, setPersonalInfo] = useState(null);

  const loadPolicyAck = async () => {
    try {
      const { data } = await api.get("/api/policy/acknowledgement/me");
      setPolicyAck(data);
      return data;
    } catch {
      // Never hard-block the console on a failed status read — an outage on
      // this one endpoint shouldn't lock the whole company out of payroll.
      setPolicyAck({ acknowledged: true, unavailable: true });
      return null;
    }
  };

  const loadPersonalInfo = async () => {
    try {
      const { data } = await api.get("/api/me/personal-info");
      setPersonalInfo(data);
      return data;
    } catch {
      // Same fail-open reasoning as policyAck — an outage here shouldn't
      // lock the whole company out of the console.
      setPersonalInfo({ complete: true, unavailable: true });
      return null;
    }
  };

  const loadPermissions = async () => {
    setPermissionsLoading(true);
    try {
      const { data } = await api.get("/api/permissions/me");
      setPermissions(data);
    } catch {
      setPermissions({});
    } finally {
      setPermissionsLoading(false);
    }
  };

  // No token in localStorage to check anymore — the session lives in an
  // httpOnly cookie the browser attaches automatically, so we just ask the
  // backend "who am I" and treat a 401 as "not logged in".
  const loadMe = async () => {
    try {
      // A 401 here just means "not logged in", which is the normal state on
      // a public page (e.g. /onboarding/new) — must not force-navigate away.
      const { data } = await api.get("/api/auth/me", { skipAuthRedirect: true });
      setUser(data);
      // Don't block first render on this — nav items gated by a permission
      // just default to hidden for the instant it takes to arrive, then
      // pop in. Saves a full extra network round-trip before anything paints.
      if (CONSOLE_ROLES.includes(data.role)) loadPermissions();
      else setPermissionsLoading(false);
      loadPolicyAck();
      loadPersonalInfo();
    } catch {
      setPermissionsLoading(false);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadMe();
  }, []);

  const login = async (employee_code, password) => {
    const { data } = await api.post("/api/auth/login", { employee_code, password });
    await loadMe();
    return data.role;
  };

  const logout = async () => {
    try {
      await api.post("/api/auth/logout");
    } catch {
      // best-effort — clearing local state below is what actually matters for the UI
    }
    setUser(null);
    setPermissions({});
    setPermissionsLoading(true);
    setPolicyAck(null);
    setPersonalInfo(null);
  };

  // accounts always has full access; hr is gated per-key by what accounts has granted.
  const can = (...keys) => {
    if (!user) return false;
    // Nehal sir's login is for vendor bills only (backend refuses everything else): only the invoices keys pass.
    if (user.bills_only) return keys.some((k) => String(k).startsWith("invoices."));
    if (user.role === "accounts") return true;
    if (user.role !== "hr") return false;
    return keys.some((k) => permissions[k]);
  };

  return (
    <AuthContext.Provider value={{
      user, loading, permissionsLoading, login, logout, permissions, can,
      reloadPermissions: loadPermissions, policyAck, reloadPolicyAck: loadPolicyAck,
      personalInfo, reloadPersonalInfo: loadPersonalInfo,
      reloadUser: loadMe,
    }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
