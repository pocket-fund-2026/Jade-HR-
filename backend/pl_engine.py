"""Ledger-driven Paid Leave (PL) engine.

HR keeps the authoritative PL ledger (opening balance, monthly auto credits,
credits/adjustments/encashments, "Adjusted in Payslip" debits) and it is
imported into hr_leave_ledger (leave_type='paid'). From the import's cut-off
the system continues the ledger itself:

  * +2 PL on the 10th of every month, starting at the confirmation date (nothing
    before HR enters it, nothing back-dated to joining; 2 in the first month if
    confirmed on or before the 15th, otherwise 1).
  * Every approved Paid Leave day after the cut-off is charged one day, in
    date order, against the running balance. A day the balance cannot cover
    (or any day before confirmation) is NOT paid leave: the payslip counts it
    as absent. Absent days are never converted into PL.
  * From 1 Jan 2027 the unused balance above the location cap (HQ 15, others 7)
    expires at year end.

The engine is dormant until the import's READY marker row exists in
hr_leave_ledger, so the data can be loaded first and switched on atomically.
Deleting the marker row switches back to the previous formula engine.
"""
from __future__ import annotations

import time
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from database import supabase
from paging import fetch_all_paged

LEDGER_IMPORT_TAG = "[LEDGER-IMPORT-2026]"
LEDGER_READY_TAG = "[LEDGER-IMPORT-2026-READY]"

# The imported ledger already contains HR's "Adjusted in Payslip" debits up to
# the payslip dated 22-Oct-2026, so approved leave on or before this day is
# never charged again. Charging by this system starts the next day.
ADJUSTED_THROUGH = date(2026, 10, 22)
# Last auto credit in the import is 10-Nov-2026; this system credits from Dec.
VIRTUAL_CREDITS_FROM = date(2026, 12, 1)
# Staff who are confirmed but were not in HR's 2026 ledger sheet (e.g. Hardik Chheda / makenmayang, confirmed
# 27 Nov 2026) earn the policy's 2 days/month from their confirmation like everyone else. Their credits start no
# earlier than the first cycle this engine runs (23 Nov 2026 - 22 Dec 2026), so paid cycles never change.
# Before 2026-12-09 they got nothing at all unless confirmed on/after 1 Dec, which left them on 0 forever.
NON_LEDGER_CREDITS_FROM = date(2026, 11, 23)
# People who joined from this date and are not in HR's ledger sheet are credited from their JOINING date (HR,
# 16 Dec 2026), so their ledger shows every month since joining. Earlier joiners who are missing from the sheet keep
# the NON_LEDGER_CREDITS_FROM start until HR supplies a real opening balance (crediting years back gave 94 days).
JOINING_BACKCREDIT_FROM = date(2026, 1, 1)
LEFT_STATUSES = {"exited", "inactive", "resigned", "terminated", "absconded"}
CREDIT_DAY = 10
MONTHLY_CREDIT = 2.0
FIRST_MONTH_CUTOFF_DAY = 15
FIRST_MONTH_SHORT_CREDIT = 1.0
EXPIRY_FROM_YEAR = 2027
CAP_HQ = 15.0
CAP_RETAIL = 7.0
HQ_LOCATION = "Madhu Estate, Mumbai"
# Compassionate leave draws on the same PL balance (2026-12-08, HR): no balance / on probation = absent, pay deducted.
MERGED_TYPES = ("paid", "casual", "sick", "earned", "compassionate")
UNCOVERED_LEAVE = "uncovered_paid"   # marker: approved Paid Leave the ledger could not cover

_EPS = 1e-9
_marker_cache: dict = {"at": 0.0, "value": False, "known": False}
_MARKER_TTL = 30.0


# ───────────────────────── activation ─────────────────────────

def engine_active() -> bool:
    """True once the ledger import has been completed (READY marker exists)."""
    now = time.monotonic()
    # Only trust the cache once something was actually read: on a freshly booted machine monotonic() is below
    # the TTL, so "at=0" looked fresh and returned the default "off" without reading (the real cause of the
    # wrong payslips seen on new Vercel instances, 2026-12-09).
    if _marker_cache.get("known") and now - _marker_cache["at"] < _MARKER_TTL:
        return _marker_cache["value"]
    last_error = None
    for attempt in range(3):
        try:
            rows = (
                supabase.table("hr_leave_ledger").select("id")
                .eq("leave_type", "paid").ilike("remarks", f"%{LEDGER_READY_TAG}%").limit(1).execute().data
            )
            value = bool(rows)
            _marker_cache.update(at=now, value=value, known=True)
            return value
        except Exception as e:  # transient DB/tunnel error
            last_error = e
            time.sleep(0.3 * (attempt + 1))
    if _marker_cache.get("known"):
        return _marker_cache["value"]  # the last answer this instance actually read
    # A fresh instance that cannot read the switch must not guess: guessing "off" silently moved payslips and
    # payroll to the old PL formula (2026-12-09: Hardik's already-paid Nov cycle showed 30.75 paid days, not 22.75).
    raise RuntimeError(f"Could not read the Paid Leave engine switch, try again: {last_error}")


def reset_marker_cache() -> None:
    _marker_cache.update(at=0.0, value=False, known=False)


# ───────────────────────── pure simulation ─────────────────────────

def clean_desc(remarks: str | None) -> str:
    return (remarks or "").replace(LEDGER_IMPORT_TAG, "").replace(LEDGER_READY_TAG, "").strip()


def classify(row: dict) -> str:
    r = clean_desc(row.get("remarks")).lower()
    if r.startswith("opening balance"):
        return "opening"
    if r.startswith("adjusted in payslip"):
        return "payslip_adj"
    if r.startswith("encashment"):
        return "encashment"
    if r.startswith("auto credit"):
        return "auto_credit"
    if r.startswith("adjustment"):
        return "adjustment"
    return "credit" if float(row.get("amount") or 0) >= 0 else "debit"


def carry_cap(location: str | None) -> float:
    return CAP_HQ if location == HQ_LOCATION else CAP_RETAIL


def _d(value) -> date | None:
    if value in (None, ""):
        return None
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def virtual_credits(info: dict, has_ledger: bool, horizon: date) -> list[dict]:
    """Monthly credits this system adds after the import (see module doc)."""
    conf = _d(info.get("confirmation_date"))
    # PL credits start at the CONFIRMATION date for everyone (owner, 22 Dec 2026): nothing until HR enters it, and
    # nothing back-dated to joining. The joining date only decides the pre-engine cut-off below.
    if conf is None:
        return []
    doj = _d(info.get("date_of_joining"))
    if doj is not None and doj.year < 2000:
        doj = None
    anchor = conf
    exit_date = _d(info.get("exit_date"))
    if exit_date is None and (info.get("employee_status") or "").strip().lower() in LEFT_STATUSES:
        # Marked as left but HR never entered the exit date (Shafiqe Shaikh, Nuha Dhorajiwala, Dec 2026): without
        # this they kept earning 2 days a month. No new credits; whatever is already on the ledger stays.
        return []
    out: list[dict] = []
    if has_ledger:
        first_eligible = max(VIRTUAL_CREDITS_FROM, anchor)
        first_amount = (MONTHLY_CREDIT if first_eligible == VIRTUAL_CREDITS_FROM or first_eligible.day <= FIRST_MONTH_CUTOFF_DAY
                        else FIRST_MONTH_SHORT_CREDIT)
    else:
        first_eligible = anchor
        first_amount = MONTHLY_CREDIT if first_eligible.day <= FIRST_MONTH_CUTOFF_DAY else FIRST_MONTH_SHORT_CREDIT
    y, m = first_eligible.year, first_eligible.month
    first = True
    while date(y, m, 1) <= horizon:
        cd = date(y, m, CREDIT_DAY)
        if first:
            cd = max(cd, first_eligible)
        amount = first_amount if first else MONTHLY_CREDIT
        first = False
        # Not in HR's imported sheet: accrue per policy from confirmation, but never into a cycle that was
        # already paid before this engine ran (HR's sheet was the authority up to then).
        back_dated = (not has_ledger and cd < NON_LEDGER_CREDITS_FROM
                      and not (doj is not None and doj >= JOINING_BACKCREDIT_FROM))
        if not back_dated and cd <= horizon and (exit_date is None or cd <= exit_date):
            out.append({"date": cd, "order": 0, "kind": "auto_credit", "amount": amount, "desc": "Auto Credit"})
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def simulate(info: dict, ledger_rows: list[dict], leave_ranges: list[tuple[str, str]], horizon: date,
             half_days: list[str] | None = None, exempt_days: set[date] | frozenset = frozenset(),
             waived_days: set[date] | frozenset = frozenset()) -> dict:
    """Walk the whole ledger in date order up to `horizon`.

    info: confirmation_date, date_of_joining, exit_date, location.
    ledger_rows: hr_leave_ledger rows (paid) — signed `amount`, `remarks`, `entry_date`.
    leave_ranges: approved Paid Leave (start_date, end_date) of any merged type.
    half_days: dates of approved Half Day leave; each draws 0.5 PL when the balance covers it (12 Dec 2026, HR).
    exempt_days: closed holidays for this employee: leave booked on one is a paid holiday, not Paid Leave (14 Dec 2026, HR).
    Returns events (each with running `balance`), covered/uncovered leave days
    and the closing balance at the end of `horizon`.
    """
    rows = [r for r in ledger_rows if LEDGER_READY_TAG not in (r.get("remarks") or "")]
    has_ledger = any(LEDGER_IMPORT_TAG in (r.get("remarks") or "") for r in rows)
    pending: list[dict] = []
    for r in rows:
        d = _d(r["entry_date"])
        if d > horizon:
            continue
        pending.append({"date": d, "order": 0, "kind": classify(r), "amount": float(r["amount"]), "desc": clean_desc(r.get("remarks"))})
    # Once a month's credit has been written to the ledger as a real row (Leave Ledger list shows it), the
    # calculated credit for that same date is dropped so nobody is credited twice.
    stored_credit_dates = {p["date"] for p in pending if p["kind"] == "auto_credit" and p["date"] >= VIRTUAL_CREDITS_FROM}
    pending += [c for c in virtual_credits(info, has_ledger, horizon) if c["date"] not in stored_credit_dates]
    for year in range(EXPIRY_FROM_YEAR, horizon.year + 1):
        if date(year, 1, 1) <= horizon:
            pending.append({"date": date(year, 1, 1), "order": -1, "kind": "expiry_check", "amount": 0.0, "desc": ""})

    leave_days: set[date] = set()
    for start, end in leave_ranges:
        s, e = _d(start), min(_d(end), horizon)
        d = max(s, ADJUSTED_THROUGH + timedelta(days=1))
        while d <= e:
            leave_days.add(d)
            d += timedelta(days=1)
    from payroll import DIWALI_ALL_STAFF_HOLIDAYS  # a paid holiday for everyone: leave booked on it costs no PL
    for d in leave_days:
 
        if d in waived_days and d not in DIWALI_ALL_STAFF_HOLIDAYS:
            # Own ledger line (owner 2026-12-20): the leave existed but an approved leave dispute ruled it was not leave.
            pending.append({"date": d, "order": 2, "kind": "dispute_waiver", "amount": 0.0,
                            "desc": f"Leave dispute approved: {d.isoformat()} not charged (1.0 Paid Leave kept)"})
            continue
        if d in DIWALI_ALL_STAFF_HOLIDAYS or d in exempt_days:
            continue
        pending.append({"date": d, "order": 2, "kind": "leave", "amount": -1.0, "desc": "Paid Leave"})
    for hd in half_days or []:
        d = _d(hd)
        if d is None or d > horizon or d <= ADJUSTED_THROUGH or d in leave_days or d in DIWALI_ALL_STAFF_HOLIDAYS or d in exempt_days:
            continue
        pending.append({"date": d, "order": 2, "kind": "leave_half", "amount": -0.5, "desc": "Half Day (0.5 Paid Leave)"})
    pending.sort(key=lambda e: (e["date"], e["order"]))

    conf = _d(info.get("confirmation_date"))
    cap = carry_cap(info.get("location"))
    balance = 0.0
    events: list[dict] = []
    covered: set[date] = set()
    uncovered: set[date] = set()
    half_covered: set[date] = set()
    for ev in pending:
        kind = ev["kind"]
        if kind == "expiry_check":
            excess = round(balance - cap, 2)
            if excess > _EPS:
                balance -= excess
                events.append({**ev, "kind": "expiry", "amount": -excess, "balance": round(balance, 2),
                               "desc": f"Expired (carry-forward cap {cap:g})"})
            continue
        if kind == "leave":
            if conf is not None and conf <= ev["date"] and balance >= 1 - _EPS:
                balance -= 1
                covered.add(ev["date"])
                events.append({**ev, "balance": round(balance, 2)})
            else:
                uncovered.add(ev["date"])
                events.append({**ev, "kind": "leave_uncovered", "amount": 0.0, "balance": round(balance, 2),
                               "desc": "Paid Leave not covered (no balance / on probation) - counted absent"})
            continue
        if kind == "leave_half":
            if conf is not None and conf <= ev["date"] and balance >= 0.5 - _EPS:
                balance -= 0.5
                half_covered.add(ev["date"])
                events.append({**ev, "balance": round(balance, 2)})
            # not covered: stays a plain half-pay day, nothing drawn from the ledger
            continue
        balance += ev["amount"]
        events.append({**ev, "balance": round(balance, 2)})
    return {"events": events, "covered": covered, "uncovered": uncovered, "half_covered": half_covered, "balance": round(balance, 2), "has_ledger": has_ledger}


def period_ledger(result: dict, period_start: date, period_end: date) -> dict:
    """Opening/Debit/Credit/Closing for one pay period from a simulate() result."""
    opening = credit = debit = 0.0
    for ev in result["events"]:
        if ev["kind"] == "leave_uncovered":
            continue
        d, amt = ev["date"], ev["amount"]
        if d < period_start or (ev["kind"] == "opening" and d <= period_end):
            opening += amt
        elif d <= period_end:
            if amt >= 0:
                credit += amt
            else:
                debit += -amt
    closing = opening + credit - debit
    return {"opening": round(opening, 2), "debit": round(debit, 2), "credit": round(credit, 2), "closing": round(closing, 2)}


# ───────────────────────── data loading ─────────────────────────

def _info_from(emp: dict | None, prof: dict | None) -> dict:
    emp, prof = emp or {}, prof or {}
    return {
        "employee_code": emp.get("employee_code"),
        "date_of_joining": emp.get("date_of_joining"),
        "location": emp.get("location"),
        "confirmation_date": prof.get("confirmation_date"),
        "exit_date": prof.get("exit_date"),
        "employee_status": prof.get("employee_status"),
    }


def _closed_holidays_for(emp: dict | None, holidays: list[dict]) -> frozenset:
    """Dates this employee's location is closed on (corporate roster: the same rule payroll uses to
    show a no-punch day as Holiday). Leave booked on one costs no Paid Leave."""
    from payroll import _holidays_for_employee, holiday_applies_to_all_staff
    if not emp or not (emp.get("employee_category") == "corporate" or holiday_applies_to_all_staff(emp.get("location"))):
        return frozenset()
    rows = [h for h in holidays if h.get("day_type") != "anniversary"]
    return frozenset(d for d, h in _holidays_for_employee(rows, emp.get("location")).items()
                     if h.get("day_type") in ("closed", "day_off"))


def waived_leave_days(employee_ids: set[str] | None, horizon: date) -> dict[str, set[date]]:
    """Leave days a reviewer has ruled were NOT leave. When a "Leave marked wrongly" dispute is approved as present
    (or weekly off) attendance shows that day as worked, so the day must not draw Paid Leave either: without this
    the employee lost the leave AND was marked present. A day is waived only when BOTH hold: an approved `leave`
    dispute exists for it AND the attendance correction it wrote is still there saying present/weekoff. Tying it to
    the correction keeps balance and attendance in step: a dispute settled late (paid as an arrear, no correction
    written) waives nothing, and removing the correction brings the leave day back. Best effort: if the lookup
    fails the balance is simply unchanged."""
    out: dict[str, set[date]] = defaultdict(set)
    try:
        disputes = fetch_all_paged(
            "hr_attendance_disputes", "employee_id,date", ("id",),
            lambda q: q.eq("issue_type", "leave").eq("status", "approved")
            .gt("date", ADJUSTED_THROUGH.isoformat()).lte("date", horizon.isoformat()),
        )
        if employee_ids is not None:
            disputes = [d for d in disputes if d["employee_id"] in employee_ids]
        if not disputes:
            return out
        ruled = {(d["employee_id"], str(d["date"])[:10]) for d in disputes}
        for o in fetch_all_paged(
            "hr_attendance_overrides", "employee_id,date,status_override", ("employee_id", "date"),
            lambda q: q.in_("status_override", ["present", "weekoff"])
            .gt("date", ADJUSTED_THROUGH.isoformat()).lte("date", horizon.isoformat()),
        ):
            key = (o["employee_id"], str(o["date"])[:10])
            if key in ruled:
                out[o["employee_id"]].add(_d(o["date"]))
    except Exception:
        logging.getLogger("jade_hr.pl_engine").exception("could not read approved leave disputes; balances unchanged")
    return out


def load_context(employee_ids: list[str] | None, horizon: date) -> dict:
    """Everything simulate() needs. employee_ids=None loads the whole roster in
    bulk (a handful of paged queries); a short list is fetched per employee."""
    ctx = {"ledger": defaultdict(list), "info": {}, "leaves": defaultdict(list), "halves": defaultdict(list), "exempt": {}}
    bulk = employee_ids is None or len(employee_ids) > 5
    wanted = set(employee_ids) if employee_ids is not None else None
    holidays = fetch_all_paged("hr_holidays", "holiday_date,day_type,location", ("id",), lambda q: q)
    if bulk:
        for r in fetch_all_paged("hr_leave_ledger", "employee_id,amount,transaction_type,remarks,entry_date", ("id",),
                                 lambda q: q.eq("leave_type", "paid")):
            if wanted is None or r["employee_id"] in wanted:
                ctx["ledger"][r["employee_id"]].append(r)
        emps = {e["id"]: e for e in fetch_all_paged("hr_employees", "id,employee_code,date_of_joining,location,employee_category", ("id",), lambda q: q)}
        profs = {p["employee_id"]: p for p in fetch_all_paged(
            "hr_employee_profile", "employee_id,confirmation_date,exit_date,employee_status", ("employee_id",), lambda q: q)}
        for r in fetch_all_paged(
            "hr_leave_requests", "employee_id,start_date,end_date", ("id",),
            lambda q: q.in_("leave_type", list(MERGED_TYPES)).eq("status", "approved")
            .gt("end_date", ADJUSTED_THROUGH.isoformat()).lte("start_date", horizon.isoformat()),
        ):
            if wanted is None or r["employee_id"] in wanted:
                ctx["leaves"][r["employee_id"]].append((r["start_date"], r["end_date"]))
        for r in fetch_all_paged(
            "hr_leave_requests", "employee_id,start_date", ("id",),
            lambda q: q.eq("leave_type", "half_day").eq("status", "approved")
            .gt("start_date", ADJUSTED_THROUGH.isoformat()).lte("start_date", horizon.isoformat()),
        ):
            if wanted is None or r["employee_id"] in wanted:
                ctx["halves"][r["employee_id"]].append(r["start_date"])
        for eid in (wanted if wanted is not None else emps.keys()):
            ctx["info"][eid] = _info_from(emps.get(eid), profs.get(eid))
            ctx["exempt"][eid] = _closed_holidays_for(emps.get(eid), holidays)
    else:
        for eid in employee_ids:
            for r in supabase.table("hr_leave_ledger").select("employee_id,amount,transaction_type,remarks,entry_date") \
                    .eq("employee_id", eid).eq("leave_type", "paid").execute().data or []:
                ctx["ledger"][eid].append(r)
            emp = (supabase.table("hr_employees").select("id,employee_code,date_of_joining,location,employee_category").eq("id", eid).execute().data or [None])[0]
            prof = (supabase.table("hr_employee_profile").select("employee_id,confirmation_date,exit_date,employee_status")
                    .eq("employee_id", eid).execute().data or [None])[0]
            ctx["info"][eid] = _info_from(emp, prof)
            ctx["exempt"][eid] = _closed_holidays_for(emp, holidays)
            for r in supabase.table("hr_leave_requests").select("start_date,end_date").eq("employee_id", eid) \
                    .in_("leave_type", list(MERGED_TYPES)).eq("status", "approved") \
                    .gt("end_date", ADJUSTED_THROUGH.isoformat()).lte("start_date", horizon.isoformat()).execute().data or []:
                ctx["leaves"][eid].append((r["start_date"], r["end_date"]))
            for r in supabase.table("hr_leave_requests").select("start_date").eq("employee_id", eid) \
                    .eq("leave_type", "half_day").eq("status", "approved") \
                    .gt("start_date", ADJUSTED_THROUGH.isoformat()).lte("start_date", horizon.isoformat()).execute().data or []:
                ctx["halves"][eid].append(r["start_date"])
    waived = waived_leave_days(wanted, horizon)
    ctx["waived"] = {}
    for eid, days in waived.items():
        ctx["exempt"][eid] = frozenset(ctx["exempt"].get(eid, frozenset())) | days
        ctx["waived"][eid] = frozenset(days)
    return ctx


def simulate_for(employee_ids: list[str] | None, horizon: date, ctx: dict | None = None) -> dict[str, dict]:
    ctx = ctx or load_context(employee_ids, horizon)
    ids = employee_ids if employee_ids is not None else list(ctx["info"].keys())
    return {eid: simulate(ctx["info"].get(eid, {}), ctx["ledger"].get(eid, []), ctx["leaves"].get(eid, []), horizon,
                         ctx["halves"].get(eid, []), ctx.get("exempt", {}).get(eid, frozenset()),
                         ctx.get("waived", {}).get(eid, frozenset())) for eid in ids}


# ───────────────────────── public helpers used by leave.py ─────────────────────────

def balance_as_of(employee_id: str, as_of: date) -> float:
    return max(0.0, simulate_for([employee_id], as_of)[employee_id]["balance"])


def is_confirmed(employee_id: str, as_of: date | None = None) -> bool:
    prof = (supabase.table("hr_employee_profile").select("confirmation_date").eq("employee_id", employee_id).execute().data or [{}])[0]
    c = _d(prof.get("confirmation_date"))
    return c is not None and c <= (as_of or date.today())


def _shown_until(period_end: date) -> date:
    """The payslip box shows the ledger as it stands today: a cycle still running must not show a credit
    that has not been given yet (14805, 24 Dec 2026: the 10-Jan credit showed as balance on 24 Dec)."""
    return min(period_end, datetime.now(timezone(timedelta(hours=5, minutes=30))).date())


def ledger_for_period(employee_id: str, period_start: date, period_end: date) -> dict:
    until = _shown_until(period_end)
    return period_ledger(simulate_for([employee_id], until)[employee_id], period_start, until)


def ledger_for_period_bulk(employee_ids: list[str], period_start: date, period_end: date) -> dict[str, dict]:
    until = _shown_until(period_end)
    sims = simulate_for(None, until)
    return {eid: period_ledger(sims[eid], period_start, until) if eid in sims
            else {"opening": 0.0, "debit": 0.0, "credit": 0.0, "closing": 0.0} for eid in employee_ids}


def strip_uncovered_leave(by_employee: dict[str, dict[date, str]], horizon: date, employee_ids: list[str] | None) -> None:
    """Remove from payroll's per-day leave maps every Paid Leave day the ledger
    cannot cover, so the payslip counts those days as absent."""
    if not by_employee:
        return
    ids = [e for e in (employee_ids if employee_ids is not None else by_employee.keys()) if e in by_employee]
    if not ids:
        return
    sims = simulate_for(None if len(ids) > 5 else ids, horizon)
    for eid in ids:
        sim = sims.get(eid)
        if not sim:
            continue
        days = by_employee[eid]
        # Half Day leave the PL balance covers is paid as a full day (0.5 worked + 0.5 Paid Leave).
        for d in sim.get("half_covered", ()):
            if days.get(d) == "half_day":
                days[d] = "paid"
        for d in sim["uncovered"]:
            if days.get(d) in MERGED_TYPES:
                # Not deleted any more (owner 2026-12-20): kept as a marker so the day reads "approved leave, no balance (unpaid)"
                # instead of "absent". compute_daily_attendance turns it into unpaid leave when the person did not work that day
                # and ignores it (day paid from the punches, as before) when they did.
                days[d] = UNCOVERED_LEAVE
