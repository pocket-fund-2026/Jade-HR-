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
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline"))

STATE = os.environ.get("OPS_HEALER_STATE", "/var/lib/jade-hr-pipeline/ops_healer.json")
HA_ENV = "/etc/hr-ha-monitor.env"
SYNC_ENV = "/etc/jade-hr-sync.env"
SO_HOST, SO_PORT = "122.179.138.219", 92
BRIDGE_LOG = "/root/.hermes/whatsapp/bridge.log"
# While this file exists the office database is DELIBERATELY disconnected (HR runs on Supabase only, user decision 20 Dec 2026):
# the healer makes no call to the office, never alerts about failover or failback, and never suggests one. Delete the file only
# when the user says to reconnect.
OFFICE_DISCONNECTED_FLAG = os.environ.get("OPS_HEALER_OFFICE_FLAG", "/etc/jade-hr-office-disconnected")


def office_disconnected() -> bool:
    return os.path.exists(OFFICE_DISCONNECTED_FLAG)


STABLE_MIN = 60          # office DB must be continuously healthy this long before we call it ready for failback
ALERT_GAP_S = 15 * 60    # never more than one alert per 15 min
FAILBACK_CMD = ("cd /opt/jade-hr && sudo ./scripts/ha_activate.sh        # dry run\n"
                "cd /opt/jade-hr && sudo ./scripts/ha_activate.sh --go   # then type CUTOVER (HR is offline a few minutes; uploaded files are copied too)")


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


PUNCH_STALE_MIN = 180          # no new real punch for this long during staffed hours = the pull is silently failing
PUNCH_HOURS_IST = (10, 21)     # only judge between 10:00 and 21:00 IST (nobody punches overnight)


def probe_punches(env):
    """Minutes since the newest real (non-test) biometric punch. Never raises; {"age_min": None} when unknown."""
    try:
        r = subprocess.run(["psql", env["SUPA_DB_URL"], "-Atc",
                            "select floor(extract(epoch from now()-max(punch_time))/60) from hr_biometric_punches where serial_number is distinct from 'TEST-DUMMY'"],
                           capture_output=True, text=True, timeout=30)
        return {"age_min": int(r.stdout.strip())} if r.returncode == 0 and r.stdout.strip() else {"age_min": None}
    except Exception:
        return {"age_min": None}


def probe_office_db(env):
    if office_disconnected():
        return {"up": None, "disconnected": True}   # no network call at all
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


def probe_approvers(env):
    """Vendor bills need at least one department head on the Bill approvers list (hr_employees.invoice_hod), and the office database must
    carry the column too or a failback would break the vendor form. Counts what a vendor sees on the form, whichever database is
    writing. Never raises."""
    out = {"count": None, "office_has_column": None}
    try:
        out["count"] = len(json.loads(urllib.request.urlopen("https://jade-hr.vercel.app/api/invoices/hods", timeout=20).read()))
    except Exception:
        pass
    if office_disconnected():
        return out
    try:
        h = {"apikey": env["HR_DB_KEY"], "Authorization": "Bearer " + env["HR_DB_KEY"]}
        urllib.request.urlopen(urllib.request.Request(env["HR_DB_URL"] + "/rest/v1/hr_employees?select=invoice_hod&limit=1", headers=h), timeout=15).read()
        out["office_has_column"] = True
    except urllib.error.HTTPError as e:
        out["office_has_column"] = False if e.code in (400, 404) else None     # 400 = column does not exist; other codes say nothing
    except Exception:
        pass
    return out


def probe_bills():
    """HR bills API alive (401 without a login is healthy), bridge key accepted, photoshoot bills stuck unsent > 1 h."""
    out = {"api": True, "bridge": True, "stuck": 0}
    pr = read_env("/etc/jade-pr-dashboard.env")
    try:
        urllib.request.urlopen(urllib.request.Request("https://jade-hr.vercel.app/api/invoices/categories"), timeout=20).read()
    except urllib.error.HTTPError as e:
        out["api"] = e.code < 500
    except Exception:
        out["api"] = False
    if pr.get("INVOICE_BRIDGE_KEY"):
        try:
            urllib.request.urlopen(urllib.request.Request("https://jade-hr.vercel.app/api/invoices/bridge/status?refs=0", headers={"X-Bridge-Key": pr["INVOICE_BRIDGE_KEY"]}), timeout=20).read()
        except urllib.error.HTTPError as e:
            out["bridge"] = e.code < 500 and e.code != 404      # 404 = key not set / wrong on the HR side
        except Exception:
            out["bridge"] = False
    if pr.get("DATABASE_URL"):
        try:
            r = subprocess.run(["psql", pr["DATABASE_URL"], "-Atc", "select count(*) from pr_photoshoot_invoices where hr_ref is null and hr_pending "
                                "and created_at < now() - interval '1 hour' and created_at > now() - interval '14 days'"],
                               capture_output=True, text=True, timeout=30, env={**os.environ, "PGCONNECT_TIMEOUT": "10"})
            out["stuck"] = int(r.stdout.strip() or 0)
        except Exception:
            pass
    return out


ALIGN_SQL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ops_align_sequences.sql")


def align_sequences(env, dry=False):
    """While Supabase is the live writer its sequences can lag the rows replicated from the office (replication copies rows, not
    counters), so a new invoice or onboarding form would collide on its reference number. Raises any lagging counter; returns how many."""
    if dry:
        return 0
    try:
        r = subprocess.run(["psql", env["SUPA_DB_URL"], "-At", "-f", ALIGN_SQL_FILE], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "PGCONNECT_TIMEOUT": "15"})
        m = re.search(r"aligned=(\d+)", r.stderr + r.stdout)
        return int(m.group(1)) if m else 0
    except Exception:
        return 0


def probe_mail(env):
    """HR emails that failed in the last hour (employee bill/leave notices depend on it). Never raises."""
    try:
        r = subprocess.run(["psql", env["SUPA_DB_URL"], "-At", "-F", "|", "-c",
                            "select count(*), coalesce(max(left(error, 80)), '') from hr_email_log where created_at > now() - interval '1 hour' "
                            "and status not in ('sent', 'delivered', 'queued')"],
                           capture_output=True, text=True, timeout=30, env={**os.environ, "PGCONNECT_TIMEOUT": "10"})
        n, err = r.stdout.strip().split("|", 1)
        return {"failed": int(n), "error": err}
    except Exception:
        return {"failed": 0, "error": ""}


INTEGRITY_STATE = os.environ.get("INTEGRITY_STATE", "/var/lib/jade-hr-pipeline/dispute_integrity.json")
INTEGRITY_STALE_S = 2 * 3600  # the agent runs every 30 min; 2 h of silence means it is not running


def probe_integrity():
    """Age in seconds of the approved-request integrity agent's last finished run (its state file is rewritten every run)."""
    try:
        return {"age_s": int(time.time() - os.path.getmtime(INTEGRITY_STATE))}
    except OSError:
        return {"age_s": None}  # never ran / file gone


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

    # 1b. Punches silently stopped arriving even though the server answers (sync failing, licence limit, wrong window):
    #     re-run the pull once and say so; one alert per episode.
    pu = (p.get("punches") or {}).get("age_min")
    hour = datetime.fromtimestamp(now, IST).hour
    staffed = PUNCH_HOURS_IST[0] <= hour < PUNCH_HOURS_IST[1]
    if pu is not None and staffed and pu > PUNCH_STALE_MIN:
        if not s.get("punch_stale_alerted"):
            res = backfill(dry) if so_up else "skipped (server unreachable)"
            acts.append("stale punches: backfill " + res)
            msgs.append(f"No new biometric punch for {pu // 60}h {pu % 60}m during working hours although staff are in. Re-ran the attendance pull: {res}. "
                        "If this stays quiet, check SmartOffice (licence limit / device offline).")
            s["punch_stale_alerted"] = True
    elif pu is not None and pu <= PUNCH_STALE_MIN and s.get("punch_stale_alerted"):
        s["punch_stale_alerted"] = False
        msgs.append("Biometric punches are arriving again.")

    # 2/3. office DB + failover -> failback readiness (skipped entirely while the office is deliberately disconnected)
    up = p["office"]["up"]
    if p["office"].get("disconnected"):
        s["office_ok_since"] = None
        s["failback_alerted"] = False
    elif up:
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

    # 6. Bills (employee bills + photoshoot bridge): alert once per problem, clear when fixed
    b = p.get("bills") or {"api": True, "bridge": True, "stuck": 0}
    bills_problem = (None if b["api"] and b["bridge"] and not b["stuck"] else
                     ("The HR bills API is returning errors, so employees cannot submit bills right now." if not b["api"] else
                      "The PR dashboard to HR bills link is rejected (key missing or wrong on the HR side): photoshoot bills are not reaching HR." if not b["bridge"] else
                      f"{b['stuck']} photoshoot bill(s) have been waiting over an hour to reach HR. They retry every 10 min; if this persists, open the invoice in the PR dashboard and press Send to HR."))
    if bills_problem and s.get("bills_alerted") != bills_problem:
        msgs.append(bills_problem)
        s["bills_alerted"] = bills_problem
    elif not bills_problem and s.get("bills_alerted"):
        msgs.append("Bills are working again (API, PR link and send queue all healthy).")
        s["bills_alerted"] = None

    # 9. The integrity agent itself must keep running (it is the safety net for approved disputes/leave not showing in attendance)
    ig = p.get("integrity") or {"age_s": 0}
    stale = ig["age_s"] is None or ig["age_s"] > INTEGRITY_STALE_S
    if stale and not s.get("integrity_alerted"):
        when = "has never run" if ig["age_s"] is None else f"last ran {ig['age_s'] // 60} minutes ago"
        msgs.append(f"The approved-request integrity agent {when} (it should run every 30 min). Until it runs, nobody is checking that approved disputes and leave reach attendance. "
                    "Look at `hr-pipeline status` and /var/log/jade-hr-dispute-integrity.log.")
        s["integrity_alerted"] = True
    elif not stale and s.get("integrity_alerted"):
        msgs.append("The approved-request integrity agent is running again.")
        s["integrity_alerted"] = False

    # 8. HR email sending: alert once when 3+ emails failed in the last hour, once when it clears
    mail = p.get("mail") or {"failed": 0, "error": ""}
    if mail["failed"] >= 3 and not s.get("mail_alerted"):
        msgs.append(f"HR email sending is failing: {mail['failed']} emails failed in the last hour ({mail['error'] or 'no error text'}). "
                    "Bill, leave and payslip notices may not be reaching people; statuses in the console are still correct.")
        s["mail_alerted"] = True
    elif mail["failed"] == 0 and s.get("mail_alerted"):
        msgs.append("HR email sending is working again.")
        s["mail_alerted"] = False

    # 9. Bill approvers: vendors must always have a department head to pick, and the office DB must carry the column for a failback
    ap = p.get("approvers") or {}
    if ap.get("count") == 0 and not s.get("approvers_empty_alerted"):
        msgs.append("There are NO bill approvers: the vendor invoice form has no department head to pick, so vendors cannot submit bills. "
                    "Add at least one under Invoices > Bill approvers (Nehal, Nimit or jadehr can).")
        s["approvers_empty_alerted"] = True
    elif (ap.get("count") or 0) > 0 and s.get("approvers_empty_alerted"):
        msgs.append("Bill approvers are back: vendors can pick a department head again.")
        s["approvers_empty_alerted"] = False
    if ap.get("office_has_column") is False and not s.get("approvers_office_alerted"):
        msgs.append("The office database is missing the column hr_employees.invoice_hod (sql/112_invoice_hod_access.sql). Run it on the office server before any failback. "
                    "Until then the app falls back to the head-office HOD rule, so the Bill approvers list is ignored there.")
        s["approvers_office_alerted"] = True
    elif ap.get("office_has_column") is True and s.get("approvers_office_alerted"):
        msgs.append("The office database now has hr_employees.invoice_hod.")
        s["approvers_office_alerted"] = False

    # 7. Supabase is the writer and a counter had lagged: say so once (the fix itself already ran)
    if p.get("seqs"):
        msgs.append(f"Fixed {p['seqs']} stale reference counter(s) on Supabase (invoices / onboarding forms would have failed with a duplicate reference).")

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
    auth = probe_authority(env)
    seqs = align_sequences(env, dry) if auth.get("active") == "supabase" else 0
    p = {"seqs": seqs, "so": probe_smartoffice(), "office": probe_office_db(env), "auth": auth,
         "nginx": probe_nginx(), "bridge": probe_bridge(), "bills": probe_bills(), "mail": probe_mail(env), "integrity": probe_integrity(),
         "approvers": probe_approvers(env), "punches": probe_punches(env)}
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
                                       "nginx": p["nginx"]["active"], "wa_logged_out": p["bridge"]["logged_out"], "bills": p["bills"], "mail_failed": p["mail"]["failed"],
                                       "alerts": len(alerts_out), "actions": acts}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
