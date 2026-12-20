#!/usr/bin/env python3
"""Works out paid days + day rate per employee for one pay cycle with a GIVEN copy of the backend code, from SELECT-only data.

NOTE: this script does NOT apply the attendance register layer the live payroll uses for closed cycles, so its absolute paid days differ from production (found 2026-12-20); use only the DIFFERENCE between two backends, never as a baseline itself.
Used to build the "as paid" baseline for a cycle that closed before the baseline existed: point --backend at a checkout of the code
that was live when the cycle was paid (e.g. a git worktree of that commit). Reads with psql, writes nothing unless --write, and --write
never overwrites a row that already exists.

  SUPA_DB_URL=postgres://... python3 scripts/arrears_baseline_seed.py --backend /path/to/backend --cycle 2026 11 --csv out.csv [--write --source seed_19dec_code]
"""
import argparse, collections, csv, json, os, subprocess, sys
from datetime import date, datetime, time, timedelta, timezone


def q(url, sql):
    r = subprocess.run(["psql", url, "-At", "-c", f"select coalesce(json_agg(t),'[]') from ({sql}) t"], capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise SystemExit(r.stderr)
    return json.loads(r.stdout)


def tm(v):
    return time.fromisoformat(v) if v else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", required=True); ap.add_argument("--cycle", nargs=2, type=int, required=True)
    ap.add_argument("--csv", required=True); ap.add_argument("--write", action="store_true"); ap.add_argument("--source", default="seed")
    a = ap.parse_args()
    sys.path.insert(0, a.backend)
    os.environ.setdefault("SUPABASE_URL", "http://localhost/test"); os.environ.setdefault("SUPABASE_SERVICE_KEY", "x")
    os.environ.setdefault("JWT_SECRET", "x"); os.environ.setdefault("HR_HA_ENABLED", "false")
    import payroll as pr
    import pl_engine as pe
    url = os.environ["SUPA_DB_URL"]
    year, month = a.cycle
    start, end = pr.pay_period_bounds(year, month)
    lo = (start - timedelta(days=8)).isoformat()
    emps = q(url, "select * from hr_employees where is_active and employee_code not like '99%'")
    profs = {p["employee_id"]: p for p in q(url, "select employee_id,confirmation_date,exit_date,employee_status from hr_employee_profile")}
    punches = collections.defaultdict(list)
    for r in q(url, f"select employee_code, punch_time from hr_biometric_punches where punch_time >= '{lo}' and serial_number is distinct from 'TEST-DUMMY'"):
        punches[r["employee_code"]].append(datetime.fromisoformat(r["punch_time"].replace("Z", "+00:00")).astimezone(timezone.utc))
    ovr = collections.defaultdict(dict)
    for r in q(url, f"select * from hr_attendance_overrides where date >= '{lo}'"):
        ovr[r["employee_id"]][date.fromisoformat(r["date"])] = {
            "status_override": r["status_override"], "first_in": tm(r["first_in"]), "last_out": tm(r["last_out"]), "last_out_date": r.get("last_out_date"),
            "from_dispute": str(r.get("note") or "").startswith("Approved dispute"), "created_at": r.get("created_at"), "note": r.get("note") or ""}
    leaves_raw = collections.defaultdict(list)
    for r in q(url, f"select employee_id, leave_type, start_date, end_date from hr_leave_requests where status='approved' and end_date >= '{lo}'"):
        leaves_raw[r["employee_id"]].append(r)
    wfh = collections.defaultdict(dict)
    for r in q(url, f"select id,employee_id,start_date,end_date,pay_treatment_percent from hr_wfh_requests where status='approved' and work_completed and end_date >= '{lo}'"):
        d = date.fromisoformat(r["start_date"])
        while d <= date.fromisoformat(r["end_date"]):
            wfh[r["employee_id"]][d] = r; d += timedelta(days=1)
    holidays = q(url, "select holiday_date,day_type,location,description from hr_holidays")
    ledger = collections.defaultdict(list)
    for r in q(url, "select employee_id,amount,transaction_type,remarks,entry_date from hr_leave_ledger where leave_type='paid'"):
        ledger[r["employee_id"]].append(r)
    marker = getattr(pe, "UNCOVERED_LEAVE", None)      # newer code keeps a marker; older code deleted the day
    out = []
    for e in emps:
        eid = e["id"]
        by_day = {}
        for r in leaves_raw[eid]:
            d = max(date.fromisoformat(r["start_date"]), start - timedelta(days=6))
            while d <= min(date.fromisoformat(r["end_date"]), end):
                by_day[d] = r["leave_type"]; d += timedelta(days=1)
        info = pe._info_from(e, profs.get(eid))
        ranges = [(r["start_date"], r["end_date"]) for r in leaves_raw[eid] if r["leave_type"] in pe.MERGED_TYPES]
        halves = [r["start_date"] for r in leaves_raw[eid] if r["leave_type"] == "half_day"]
        sim = pe.simulate(info, ledger[eid], ranges, end, halves, pe._closed_holidays_for(e, holidays))
        for d in sim["uncovered"]:
            if by_day.get(d) in pe.MERGED_TYPES:
                if marker is not None:
                    by_day[d] = marker
                else:
                    del by_day[d]
        for d in sim.get("half_covered", ()):
            if by_day.get(d) == "half_day":
                by_day[d] = "paid"
        emp = {**e, **(profs.get(eid) or {})}
        ms = pr.compute_monthly_summary(emp, year, month, punches.get(e["employee_code"], []), ovr.get(eid, {}), by_day, holidays, 0.0, wfh_days=wfh.get(eid, {}))
        gross = sum(float(e.get(k) or 0) for k in ("basic", "hra", "conveyance", "other_allowance", "monthly_bonus", "retention", "incentive"))
        divisor = float(e.get("standard_working_days_per_month") or 0) or pr.days_in_month(year, month)
        out.append({"employee_id": eid, "employee_code": e["employee_code"], "paid_days": round(float(ms["paid_days"]), 2),
                    "day_rate": round(gross / divisor, 4) if divisor else 0.0})
    with open(a.csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["employee_id", "employee_code", "paid_days", "day_rate"]); w.writeheader(); w.writerows(out)
    print(f"{len(out)} employees, cycle {year}-{month:02d}, backend {a.backend}")
    if a.write:
        payload = json.dumps([{**o, "pay_year": year, "pay_month": month, "source": a.source} for o in out]).replace("'", "''")
        sql = (f"insert into hr_payroll_baseline (employee_id,pay_year,pay_month,paid_days,day_rate,source) "
               f"select employee_id::uuid,pay_year,pay_month,paid_days,day_rate,source from json_to_recordset('{payload}'::json) "
               f"as t(employee_id text,pay_year int,pay_month int,paid_days numeric,day_rate numeric,source text) on conflict do nothing;")
        r = subprocess.run(["psql", url, "-v", "ON_ERROR_STOP=1", "-f", "-"], input=sql, capture_output=True, text=True, timeout=300)
        print(r.stdout.strip(), r.stderr.strip())


if __name__ == "__main__":
    main()
