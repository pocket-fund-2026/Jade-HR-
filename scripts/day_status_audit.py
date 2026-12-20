#!/usr/bin/env python3
"""READ-ONLY audit of the day-status calculation on real data (owner 2026-12-20: "side by side first").

Pulls punches, overrides, approved leave, WFH and holidays with psql (SELECT only), runs the production day calculation
(payroll.compute_attendance_for_range) for every active employee and checks plain-language invariants, so a disagreement between
what was approved and what the sheet shows is listed instead of discovered by an employee:

  I1 approved leave (paid/comp-off/half day) on a day -> the sheet shows leave / half day (not absent / present)
  I2 an approved dispute correction that says present -> the sheet shows present (or leave if leave also covers it)
  I3 approved comp-off leave -> shows comp-off leave
  I4 a day with 2+ punches 4h+ apart and no leave/override/holiday -> not absent
  P1 the payslip calculation (compute_monthly_summary) gives every day the same status as the attendance sheet (--cycle YEAR MONTH)
Usage:  SUPA_DB_URL=postgres://... python3 scripts/day_status_audit.py [--from 2026-10-23] [--to 2026-12-20] [--csv out.csv]
Writes nothing to the database.
"""
import argparse, collections, csv, json, os, subprocess, sys
from datetime import date, datetime, time, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
os.environ.setdefault("SUPABASE_URL", "http://localhost/test"); os.environ.setdefault("SUPABASE_SERVICE_KEY", "x")
os.environ.setdefault("JWT_SECRET", "x"); os.environ.setdefault("HR_HA_ENABLED", "false")
import payroll as pr          # noqa: E402
import pl_engine as pe        # noqa: E402


def q(url, sql):
    r = subprocess.run(["psql", url, "-At", "-c", f"select coalesce(json_agg(t),'[]') from ({sql}) t"], capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise SystemExit(r.stderr)
    return json.loads(r.stdout)


def tm(v):
    return time.fromisoformat(v) if v else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default="2026-10-23"); ap.add_argument("--to", dest="end", default="2026-12-20")
    ap.add_argument("--csv"); ap.add_argument("--forfeited-csv", help="write every forfeited weekly off (employee, date, days attended)"); ap.add_argument("--cycle", nargs=2, type=int, help="also compare the payslip path for pay cycle YEAR MONTH (e.g. 2026 12 = 23 Nov-22 Dec)"); a = ap.parse_args()
    url = os.environ["SUPA_DB_URL"]; start, end = date.fromisoformat(a.start), date.fromisoformat(a.end)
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
    closed = {}
    forfeited = collections.Counter(); forfeited_rows = []
    out, counts, checked = [], collections.Counter(), collections.Counter()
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
                by_day[d] = pe.UNCOVERED_LEAVE
        for d in sim.get("half_covered", ()):
            if by_day.get(d) == "half_day":
                by_day[d] = "paid"
        emp = {**e, **(profs.get(eid) or {})}
        rows = pr.compute_attendance_for_range(emp, start, end, punches.get(e["employee_code"], []), ovr.get(eid, {}), by_day, holidays, wfh_days=wfh.get(eid, {}))
        if a.cycle:
            cs, ce = pr.pay_period_bounds(*a.cycle)
            if cs >= start:
                ms = pr.compute_monthly_summary(emp, a.cycle[0], a.cycle[1], punches.get(e["employee_code"], []), ovr.get(eid, {}), by_day, holidays, 0.0, wfh_days=wfh.get(eid, {}))
                mine = {r["date"]: r["status"] for r in rows}
                for mr in ms.get("daily", []) or []:
                    if mr["date"] in mine and date.fromisoformat(mr["date"]) <= end:
                        checked["P1"] += 1
                        if mine[mr["date"]] != mr["status"]:
                            counts["P1"] += 1; out.append(["P1", e["employee_code"], mr["date"], mine[mr["date"]], "", "", f"attendance sheet says {mine[mr['date']]}, payslip says {mr['status']}"])
        for row in rows:
            d = date.fromisoformat(row["date"]); st = row["status"]; lt = by_day.get(d); o = ovr.get(eid, {}).get(d)
            def flag(code, why):
                counts[code] += 1; out.append([code, e["employee_code"], row["date"], st, lt or "", (o or {}).get("status_override", ""), why])
            if lt in ("paid", "casual", "sick", "earned", "compassionate") and not o:
                checked["I1"] += 1
                if st not in ("leave", "holiday", "weekoff"):
                    flag("I1", "approved paid leave but sheet shows " + st)
            if lt == "comp_off":
                checked["I3"] += 1
                if not (st == "leave" and row.get("leave_type") == "comp_off") and st not in ("holiday",):
                    flag("I3", "approved comp-off leave but sheet shows " + st)
            if o and o["from_dispute"] and o["status_override"] == "present":
                checked["I2"] += 1
                if st not in ("present", "leave"):
                    flag("I2", "approved dispute says present but sheet shows " + st)
            # W1: a weekly off with nothing on it must not read absent. H1: a holiday that applies to this person, same.
            nothing = not lt and not o and not row.get("first_in")
            woff = e.get("weekly_off_day") if e.get("weekly_off_day") is not None else 6
            if nothing and d.weekday() == woff and d < date.today():
                checked["W1"] += 1
                if st == "absent" and row.get("weekoff_forfeited"):
                    forfeited[e["employee_code"]] += 1; forfeited_rows.append([e["employee_code"], row["date"], row.get("weekoff_days_attended")])          # policy: fewer than 3 days attended that week (listed, not a fault)
                elif st == "absent":
                    flag("W1", f"weekly off (day {woff}) with no punches shows absent and is NOT a forfeited off")
            hol = pr._holidays_for_employee(holidays, e.get("location")).get(d)
            if nothing and hol and hol.get("day_type") in ("closed", "day_off") and d < date.today():
                checked["H1"] += 1
                if st == "absent":
                    flag("H1", f"{hol.get('description')} ({hol.get('day_type')}, {e.get('employee_category')}) shows absent")
            ps = [p.astimezone(pr.IST) for p in punches.get(e["employee_code"], []) if p.astimezone(pr.IST).date() == d and p.astimezone(pr.IST).time() >= pr.MIDNIGHT_TAIL_CUTOFF]  # before 6 AM = last night's tail
            if len(ps) >= 2 and (max(ps) - min(ps)) >= timedelta(hours=4) and not lt and not o:
                checked["I4"] += 1
                if st == "absent":
                    flag("I4", "worked 4h+ by punches but sheet shows absent")
    print(f"employees {len(emps)}  window {start}..{end}")
    for k in ("I1", "I2", "I3", "I4", "W1", "H1", "P1"):
        print(f"{k}: checked {checked[k]:>5}   disagree {counts[k]}")
    if forfeited:
        no_punch = [c for c in forfeited if not punches.get(c)]
        print(f"forfeited weekly offs (policy: <3 days attended that week): {sum(forfeited.values())} across {len(forfeited)} people; "
              f"{len(no_punch)} of them have no biometric punches at all in the window: {' '.join(sorted(no_punch)[:30])}")
    if a.forfeited_csv:
        with open(a.forfeited_csv, "w", newline="") as f:
            w = csv.writer(f); w.writerow(["employee_code", "weekoff_date", "days_attended"]); w.writerows(sorted(forfeited_rows))
    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.writer(f); w.writerow(["check", "employee_code", "date", "sheet_status", "leave_type", "override", "why"]); w.writerows(out)
    for row in out[:25]:
        print(row)
    return 1 if out else 0


if __name__ == "__main__":
    sys.exit(main())
