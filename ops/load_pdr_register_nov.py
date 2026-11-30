"""Load the Pedder Road (PDR) attendance sheet for 23 Oct - 22 Nov 2026 into hr_attendance_register,
so the sheet defines each person's days exactly as Accounts/HR calculated them (same mechanism as the Sept sheets, sql/074).

  python ops/load_pdr_register_nov.py              # DRY RUN: parse, match to employees, print per-person summary, write nothing
  python ops/load_pdr_register_nov.py --apply      # upsert the rows (employee_id,date) into hr_attendance_register

Needs xlrd (pip install xlrd). Employees are matched by employee_code; people not in jade-hr are reported and
SKIPPED (never auto-created). Credit = the numeric value in the sheet's last row of each block (1, 0.75, 0.5...);
a text note there (Com Off..., PL...) is kept as the remark with credit 0, as in the Sept load.
"""
import datetime as dt
import os
import re
import sys

import xlrd

HERE = os.path.dirname(os.path.abspath(__file__))
SHEET = os.path.join(HERE, "pdr_nov", "Nov_Attendence_PDR.xls")
START = dt.date(2026, 10, 23)
DIWALI_HOLIDAYS = {dt.date(2026, 11, 8), dt.date(2026, 11, 9), dt.date(2026, 11, 10)}
# Blank credit row in the sheet and no decision yet on how to pay them: left out until Accounts confirms.
HOLD = set()  # the four blank-credit people are loaded as the sheet has them (0 credit); their punches show


def hhmm(v):
    """Cell -> 'HH:MM' for clock times: Excel day fraction, 'HH:MM', 'HH;MM' typo, 'HH:MM:SS', next-day forms such as
    '25:15:00' (= 01:15) or '12/31/99 1:45'. Flags like 'Next Day' / 'C' / 'PDR' are not times -> None."""
    if isinstance(v, float) and 0 <= v < 1:
        m = round(v * 1440)
        return f"{m // 60:02d}:{m % 60:02d}"
    m = re.search(r"(?<![\d:])(\d{1,2})[:;](\d{2})(?::\d{2})?(?!\d)", str(v))
    if not m or int(m[1]) >= 48 or int(m[2]) > 59:
        return None
    return f"{int(m[1]) % 24:02d}:{m[2]}"


def hours(v):
    t = hhmm(v)
    return round(int(t[:2]) + int(t[3:]) / 60, 2) if t and v != "" else 0.0


def parse():
    s = xlrd.open_workbook(SHEET).sheet_by_index(0)
    hdr_row = next(r for r in range(s.nrows) if str(s.cell_value(r, 0)).strip() == "Days")
    hcols = [c for c in range(s.ncols) if str(s.cell_value(hdr_row, c)).strip() and c >= 2]
    assert len(hcols) == 31, f"expected 31 day columns, found {len(hcols)}"
    dates = {c: START + dt.timedelta(days=i) for i, c in enumerate(hcols)}

    def day_of(c):  # data sometimes sits one column right of its header (merged cells): use the nearest header at/left of it
        left = [h for h in hcols if h <= c]
        return left[-1] if left else None

    def rowvals(r):
        """day-header column -> list of non-empty cell values that belong to that day (header col first, then spacer-col spill-over)."""
        out = {}
        for c in range(2, s.ncols):
            v = s.cell_value(r, c)
            if v == "" or (isinstance(v, str) and not v.strip()):
                continue
            h = day_of(c)
            if h is not None:
                out.setdefault(h, []).append(v)
        return out, []

    people, problems = [], []
    for r0 in range(s.nrows):
        label = [str(x).strip() for x in s.row_values(r0)]
        if "Employee:" not in label:
            continue
        m = next(re.match(r"(\d+)\s*:\s*(.+)", x) for x in label if re.match(r"\d+\s*:", x))
        code, name = m[1], m[2].strip()
        R = {k: rowvals(r0 + i) for k, i in dict(st=1, in1=2, out1=3, in2=4, out2=5, dur=6, ot=9, cr=11).items()}
        rows = []
        for h, d in dates.items():
            g = lambda k: (R[k][0].get(h) or [""])[0]
            status = str(g("st")).strip() or "A"
            cands = R["cr"][0].get(h, [])
            nums = [x for x in cands if isinstance(x, float) and 0 <= x <= 1]  # 11.0 etc. are typos for 1.0
            texts = [str(x).strip() for x in cands if not isinstance(x, float)]
            note = " ".join(texts)
            if nums:
                credit = max(nums)
            elif status in ("P", "WOP", "WO"):
                credit = 1.0  # a worked / weekly-off day whose credit cell carries only a note (comp-off earned, etc.)
            elif status == "½P":
                credit = 0.5
            elif re.search(r"com\s*off|comm\s*of|\bPL\b|sett?e?led", note, re.I):
                credit = 1.0  # absent day the sheet says is covered by comp-off / PL ('Com Off Taken Of..', 'PL Need To Use', 'Setteled With PL')
            else:
                credit = 0.0  # 'A', 'PDR', blank
            if any(isinstance(x, float) and x > 1 for x in cands):
                problems.append((code, "credit typo", d.isoformat(), cands))
            intime = g("in1")
            # four-punch report: In1, Out1, In2, Out2 in that order; the day runs from the first punch to the last one
            punches = [t for t in (hhmm(g("in1")), hhmm(g("out1")), hhmm(g("in2")), hhmm(g("out2"))) if t]
            fin = punches[0] if punches else None
            lout = punches[-1] if len(punches) > 1 else None
            if credit == 0.0 and status == "A" and str(intime).strip() in ("D", "L"):
                credit = 1.0  # 'D' = Diwali holiday, 'L' = leave, written in the day's first-punch cell
            if not punches and str(intime).strip():
                note = (note + " " + str(intime).strip()).strip()  # e.g. 'C Off', 'PL', 'PDR'
            if status not in ("P", "A", "WO", "WOP", "½P", "H"):
                status = "A"  # stray cell in the status row (e.g. '1'): the report's own totals count these as absent
            code_sc = "P" if status == "½P" else status
            # Comp-off cannot sit on a weekly off (policy, even for retail). Khushnum's Saturday 7 Nov is a temporary exception.
            co_on_weekly_off = status == "WO" and not (code == "14484" and d == dt.date(2026, 11, 7))
            if credit > 0 and re.search(r"com\s*off|comm\s*of|\bC( Off)?$", note.strip(), re.I) and not (fin and lout and fin != lout) and not co_on_weekly_off:
                # A comp-off note on a day with no worked time: the day is comp-off leave, whatever the machine label
                # says (an 'A', or a 'WO' such as Khushnum's Saturday 7 Nov), so it shows as Comp-off, not a weekly off.
                code_sc = "CO"
            elif status == "A" and credit > 0:
                # The machine's 'A' on a day the sheet pays. Show what the day really was, so the payslip counts agree
                # with the paid days: worked (times in and out), PL, comp-off, or the Diwali holiday.
                if fin and lout and fin != lout:
                    code_sc = "P"
                elif re.search(r"\bPL\b|sett?e?led", note, re.I) and not re.search(r"com\s*off|comm\s*of", note, re.I):
                    code_sc = "PL"
                elif re.search(r"com\s*off|comm\s*of|\bC( Off)?$", note.strip(), re.I):
                    code_sc = "CO"
                elif str(intime).strip() == "L":
                    code_sc = "PL"
                elif d in DIWALI_HOLIDAYS:
                    code_sc = "H"
            rows.append(dict(date=d.isoformat(), shift_code=code_sc, first_in=fin, last_out=lout, work_hours=hours(g("dur")),
                             ot_hours=hours(g("ot")), credit=credit, remark=note, sheet_status=status))
        has_nums = any(isinstance(x, float) for vals in R["cr"][0].values() for x in vals)
        # Payroll rule for EVERY person: a weekly off is paid only if they were present on at least 3 of the 6 days before
        # it (or on PL for all 6). A sheet's own credit does not override it. For the first days of the cycle the 6 days
        # before are outside the sheet, so there the rule is applied only when the credits came from labels (no numbers).
        by = {r["date"]: r for r in rows}
        for r in rows:
            if r["shift_code"] != "WO" or r["credit"] <= 0:
                continue
            d0 = dt.date.fromisoformat(r["date"])
            if (d0 - dt.timedelta(days=6) < START) and has_nums:
                continue
            prev = [by.get((d0 - dt.timedelta(days=i)).isoformat()) for i in range(1, 7)]
            worked = sum(1 for x in prev if x and (x["shift_code"] in ("P", "WOP", "H")))
            if worked < 3 and not all(x and x["shift_code"] == "PL" for x in prev):
                r["credit"] = 0.0
                r["shift_code"] = "A"   # an unearned weekly off is an unpaid day: the payslip must count it as absent, not as a week off
                r["remark"] = (r["remark"] + " Weekly off not earned: under 3 present days in the 6 days before").strip()
        people.append(dict(code=code, name=name, rows=rows))
    return people, problems


def main():
    apply = "--apply" in sys.argv
    people, problems = parse()
    sys.path.insert(0, os.path.join(HERE, "..", "backend"))
    from database import supabase  # same client (and HA routing) the app uses

    emps = {}
    page = 0
    while True:
        r = supabase.table("hr_employees").select("id,employee_code,first_name,last_name,is_active,location").range(page * 1000, page * 1000 + 999).execute().data
        for e in r:
            emps[str(e["employee_code"])] = e
        if len(r) < 1000:
            break
        page += 1

    batch, skipped = [], []
    print(f"{'code':6} {'name':14} {'paid days':>9} {'P':>3} {'1/2':>4} {'WO':>3} {'A':>3}  note")
    for p in people:
        e = emps.get(p["code"])
        paid = sum(x["credit"] for x in p["rows"])
        c = lambda t: sum(1 for x in p["rows"] if x["sheet_status"] == t)
        flag = "" if e else "NOT IN JADE-HR - skipped"
        if e and not e["is_active"]:
            flag = "inactive in jade-hr (loaded anyway)"
        print(f"{p['code']:6} {p['name'][:14]:14} {paid:9.2f} {c('P'):3} {c('½P'):4} {c('WO') + c('WOP'):3} {c('A'):3}  {flag}")
        if p["code"] in HOLD:
            print(f"       -> {p['code']} held back (blank credit in sheet); not loaded")
            continue
        if not e:
            skipped.append(p["code"])
            continue
        for x in p["rows"]:
            batch.append({"employee_id": e["id"], "date": x["date"], "shift_code": x["shift_code"], "first_in": x["first_in"], "last_out": x["last_out"],
                          "work_hours": x["work_hours"], "ot_hours": x["ot_hours"], "credit": x["credit"], "late_count": None,
                          "remark": x["remark"], "source": "sheet"})
    if problems:
        print("\nCells to double-check (sheet typos resolved automatically):")
        for x in problems: print("  ", x)
    print(f"\n{len(batch)} rows for {len(batch) // 31} employees; skipped: {skipped or 'none'}")
    if not apply:
        print("DRY RUN - nothing written. Re-run with --apply to load.")
        return
    for i in range(0, len(batch), 200):
        supabase.table("hr_attendance_register").upsert(batch[i:i + 200], on_conflict="employee_id,date").execute()
    print("APPLIED", len(batch), "rows")


if __name__ == "__main__":
    main()
