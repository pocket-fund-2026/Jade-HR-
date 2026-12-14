"""ops_healer: code-only self-healing agent for the HR stack (no model, no tokens).

Every 5 minutes (pipeline job `ops_healer`) it probes the four things that have been breaking, heals what is
fixable from this VPS, resumes work the moment an outage ends, and sends ONE consolidated alert per state change
(never more than one per 15 min) saying exactly what a person must do.

  1. SmartOffice biometric server (TCP :92)   down -> up : runs the attendance backfill immediately (instead of waiting for a slot).
  2. Office database through the tunnel        tracks how long it has been continuously healthy.
  3. HA authority (Supabase hr_ha.control)     failed over + office healthy >= STABLE_MIN -> one "ready for failback" alert with the
                                               exact commands. It NEVER runs failback itself (takes HR offline, needs the office server).
  4. Tunnel front door (nginx on this VPS)     inactive -> restarted.
  5. Tina WhatsApp bridge                      logged out -> one alert with the re-pair command (needs a person with a terminal).

    python3 ops_healer.py [--dry-run] [--print]
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline"))

STATE = os.environ.get("OPS_HEALER_STATE", "/var/lib/jade-hr-pipeline/ops_healer.json")
HA_ENV = "/etc/hr-ha-monitor.env"
SYNC_ENV = "/etc/jade-hr-sync.env"
SO_HOST, SO_PORT = "122.179.138.219", 92
BRIDGE_LOG = "/root/.hermes/whatsapp/bridge.log"
STABLE_MIN = 60          # office DB must be continuously healthy this long before we call it ready for failback
ALERT_GAP_S = 15 * 60    # never more than one alert per 15 min
FAILBACK_CMD = ("cd /opt/jade-hr && sudo env HA_SKIP_FILES=1 ./scripts/ha_activate.sh        # dry run\n"
                "cd /opt/jade-hr && sudo env HA_SKIP_FILES=1 ./scripts/ha_activate.sh --go   # then type CUTOVER (HR is offline a few minutes)")


def read_env(path):
    env = {}
    try:
        for line in open(path):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k] = v.strip().strip("'\"")
    except OSError:
        pass
    return env


# ---- probes (each returns a small dict; never raises) ----------------------------------------------------------
def probe_smartoffice():
    for _ in range(2):
        try:
            socket.create_connection((SO_HOST, SO_PORT), timeout=6).close()
            return {"up": True}
        except OSError:
            time.sleep(1)
    return {"up": False}


def probe_office_db(env):
    try:
        h = {"apikey": env["HR_DB_KEY"], "Authorization": "Bearer " + env["HR_DB_KEY"], "Content-Type": "application/json"}
        req = urllib.request.Request(env["HR_DB_URL"] + "/rest/v1/rpc/hr_ha_pending", json.dumps({"p_after": 0, "p_limit": 1}).encode(), h, method="POST")
        urllib.request.urlopen(req, timeout=15).read()
        return {"up": True}
    except Exception as e:
        return {"up": False, "why": f"{type(e).__name__} {str(e)[:80]}"}


def probe_authority(env):
    try:
        out = subprocess.run(["psql", env["SUPA_DB_URL"], "-Atc", "select active||'|'||epoch from hr_ha.control"],
                             capture_output=True, text=True, timeout=30, env={**os.environ, "PGCONNECT_TIMEOUT": "15"})
        active, epoch = out.stdout.strip().split("|")
        return {"active": active, "epoch": epoch}
    except Exception as e:
        return {"active": None, "why": f"{type(e).__name__}"}


def probe_nginx():
    r = subprocess.run(["systemctl", "is-active", "nginx"], capture_output=True, text=True)
    return {"active": r.stdout.strip() == "active"}


def probe_bridge():
    try:
        lines = [x for x in open(BRIDGE_LOG, errors="replace").read()[-20000:].splitlines() if x.strip()]
    except OSError:
        return {"logged_out": False}
    last = next((x for x in reversed(lines) if "Logged out" in x or "connected" in x.lower() or "listening" in x.lower()), "")
    return {"logged_out": "Logged out" in last}


# ---- actions ----------------------------------------------------------------------------------------------
def backfill_attendance(dry):
    if dry:
        return "dry-run: would run biometric_sync.py"
    env = {**os.environ, **read_env(SYNC_ENV)}
    try:
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "biometric_sync.py")],
                           capture_output=True, text=True, timeout=600, env=env)
        tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
        return ("ok: " if r.returncode == 0 else "FAILED: ") + " | ".join(tail)[:200]
    except Exception as e:
        return f"FAILED: {type(e).__name__}"


def heal_nginx(dry):
    if dry:
        return "dry-run: would restart nginx"
    r = subprocess.run(["systemctl", "restart", "nginx"], capture_output=True, text=True)
    return "restarted" if r.returncode == 0 else "restart FAILED"


# ---- decision logic (pure: easy to test) -----------------------------------------------------------------
def decide(state, p, now, dry=False, backfill=backfill_attendance, heal=heal_nginx):
    """Returns (new_state, [alert lines], [actions taken])."""
    s = dict(state)
    msgs, acts = [], []
    first = "seen" not in s
    s["seen"] = True

    # 1. SmartOffice
    so_up = p["so"]["up"]
    was = s.get("so_up")
    if so_up and was is False:
        res = backfill(dry)
        acts.append("attendance backfill " + res)
        msgs.append(f"SmartOffice is reachable again. Attendance backfill {res}. Roster sync resumes on its own schedule (if it still says licence limit, that is SmartOffice's side).")
    elif not so_up and (was is not False):
        msgs.append(f"SmartOffice biometric server {SO_HOST}:{SO_PORT} is unreachable from the VPS (attendance sync, late marks, roster blocked). "
                    "Check the machine is on and port 92 is open on the office router. I retry every 5 min and backfill automatically when it returns.")
    s["so_up"] = so_up

    # 2/3. office DB + failover -> failback readiness
    up = p["office"]["up"]
    if up:
        s.setdefault("office_ok_since", now)
    else:
        s["office_ok_since"] = None
        s["failback_alerted"] = False
    failed_over = p["auth"].get("active") not in (None, "local")
    if failed_over:
        stable_min = (now - s["office_ok_since"]) / 60 if s.get("office_ok_since") else 0
        if stable_min >= STABLE_MIN and not s.get("failback_alerted"):
            msgs.append(f"Office database has been healthy for {int(stable_min)} min but HR is still running from Supabase (epoch {p['auth'].get('epoch')}). "
                        f"Ready to fail back. On the office server (omsserver), outside working hours:\n{FAILBACK_CMD}")
            s["failback_alerted"] = True
    else:
        s["failback_alerted"] = False

    # 4. nginx
    if not p["nginx"]["active"]:
        res = heal(dry)
        acts.append("nginx " + res)
        msgs.append(f"nginx (the HR database tunnel front door) was down; {res}.")

    # 5. WhatsApp bridge
    lo = p["bridge"]["logged_out"]
    if lo and not s.get("bridge_alerted"):
        msgs.append("Tina's WhatsApp is logged out, so alerts only reach you by email. Re-pair from your own SSH terminal: `hermes whatsapp` and scan the QR.")
        s["bridge_alerted"] = True
    elif not lo:
        s["bridge_alerted"] = False

    # rate limit: batch everything into one message, at most one per ALERT_GAP_S; hold (don't drop) otherwise
    pending = s.get("held", []) + msgs
    if pending and now - s.get("alert_ts", 0) >= ALERT_GAP_S:
        s["held"], s["alert_ts"] = [], now
        return s, pending, acts
    s["held"] = pending
    return s, [], acts


def main():
    dry = "--dry-run" in sys.argv
    env = read_env(HA_ENV)
    p = {"so": probe_smartoffice(), "office": probe_office_db(env), "auth": probe_authority(env),
         "nginx": probe_nginx(), "bridge": probe_bridge()}
    try:
        state = json.load(open(STATE))
    except (OSError, ValueError):
        state = {}
    state, alerts_out, acts = decide(state, p, time.time(), dry)
    if alerts_out:
        from hrpipe import alerts
        alerts.send("HR ops healer", "\n\n".join(alerts_out), dry_run=dry)
    if not dry:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        json.dump(state, open(STATE, "w"))
    print("ops_healer: " + json.dumps({"so": p["so"]["up"], "office": p["office"]["up"], "authority": p["auth"].get("active"),
                                       "nginx": p["nginx"]["active"], "wa_logged_out": p["bridge"]["logged_out"],
                                       "alerts": len(alerts_out), "actions": acts}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
