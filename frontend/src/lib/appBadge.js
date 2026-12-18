import { useEffect } from "react";

// Number on the home-screen / dock icon of the installed app. Only works once the app is installed
// (Chrome/Edge/Android, and iOS 16.4+ home-screen apps with notifications allowed). No-op elsewhere.
export function setAppBadge(n) {
  try {
    if (n > 0 && navigator.setAppBadge) return navigator.setAppBadge(n).catch(() => {});
    if (navigator.clearAppBadge) return navigator.clearAppBadge().catch(() => {});
  } catch { /* unsupported */ }
  return undefined;
}

export function useAppBadge(count) {
  useEffect(() => { setAppBadge(Number(count) || 0); }, [count]);
  useEffect(() => () => { setAppBadge(0); }, []);
}
