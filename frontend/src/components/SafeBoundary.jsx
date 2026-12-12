import React from "react";

// Wraps optional extras (pop-ups, banners, side widgets) so a bug in one of them hides just that piece
// instead of replacing the whole screen with "Something went wrong". Reports the error to the server.
export default class SafeBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { failed: false };
  }

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error, info) {
    console.error(`Widget crash (${this.props.name || "unnamed"}):`, error);
    try {
      fetch("/api/client-crash", {
        method: "POST", headers: { "Content-Type": "application/json" }, keepalive: true,
        body: JSON.stringify({
          message: `[${this.props.name || "widget"}] ${String(error?.message || error)}`,
          page: window.location.pathname,
          stack: String(info?.componentStack || error?.stack || ""),
        }),
      }).catch(() => {});
    } catch { /* reporting must never throw */ }
  }

  render() {
    return this.state.failed ? null : this.props.children;
  }
}
