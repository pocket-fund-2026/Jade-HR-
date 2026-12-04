"""The employee's OWN live figures for the Ask HR assistant: this and last month's payslip, leave balance and
recent leave requests. Built only from the signed-in user's id (never a name or code the question supplies),
reusing the same self-service functions the My payslip and My leave pages call, so the assistant can never show
more than the employee can already see. Bank, PAN, Aadhaar and PF/ESIC numbers are never included."""

import re
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import date

from database import supabase

# Questions that need the employee's own data. Anything else is answered from the policy text alone, which is faster.
PERSONAL_RE = re.compile(
    r"\b(my|mine|mera|meri|mere|mujhe|mujhko|i\b|i'm|i've|me\b|payslip|pay slip|salary|deduct\w*|lop|ot\b|overtime|"
    r"balance|net pay|take.?home|kitn\w+|kyun|why was|last month|this month|previous month|"
    r"pichle|is mahine|leaves? (left|remaining|taken|used|balance))",
    re.I,
)
MAX_EXCEPTION_DAYS = 12
FETCH_TIMEOUT_S = 20

MONTHS = ["", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def wants_personal(question: str) -> bool:
    return bool(PERSONAL_RE.search(question or ""))


def current_period(today: date | None = None) -> tuple[int, int]:
    """(year, month) of the pay period running today: periods run 23rd to 22nd and are labelled by the month they end in."""
    t = today or date.today()
    y, m = t.year, t.month
    if t.day >= 23:
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return y, m


def previous_period(y: int, m: int) -> tuple[int, int]:
    return (y - 1, 12) if m == 1 else (y, m - 1)


def _rs(v) -> str:
    try:
        return f"Rs {float(v or 0):,.2f}"
    except (TypeError, ValueError):
        return "Rs 0.00"


def format_payslip(s: dict, today: date | None = None) -> str:
    t = today or date.today()
    y, m = s.get("year"), s.get("month")
    in_progress = date.fromisoformat(s["period_end"]) >= t
    lines = [
        f"PAYSLIP, pay period {MONTHS[m]} {y} ({s['period_start']} to {s['period_end']})"
        + (" - STILL IN PROGRESS, figures are provisional and change as days are worked" if in_progress else " - closed"),
        f"Attendance: present {s.get('present_days')}, WFH {s.get('wfh_days')}, leave {s.get('leave_days')}, weekly offs {s.get('weekoff_days')}, "
        f"holidays {s.get('holiday_days')}, absent {s.get('absent_days')}, paid days {s.get('paid_days')} of {s.get('days_in_month')}, "
        f"without-pay days {s.get('without_pay_days')}.",
        f"Late: {s.get('late_days')} late arrival(s), {s.get('late_mark_count')} late mark(s), card status {s.get('late_card')}"
        + (", RED CARD" if s.get("red_card") else "") + f"; late-coming deduction {s.get('lop_days')} day(s) = {_rs(s.get('lop_amount'))}.",
        f"Hours worked {s.get('total_hours_worked')}, overtime {s.get('total_ot_hours')} h = {_rs(s.get('ot_amount'))}.",
        "Earnings (after proration for paid days): " + ", ".join(
            f"{label} {_rs(s.get(k))}" for label, k in [
                ("Basic", "basic"), ("HRA", "hra"), ("Conveyance", "conveyance"), ("Other allowance", "other_allowance"),
                ("Bonus", "monthly_bonus"), ("Retention", "retention"), ("Incentive", "incentive"), ("Overtime", "ot_amount")
            ] if float(s.get(k) or 0)
        ) + f". Gross salary {_rs(s.get('gross_salary'))}.",
        "Deductions: " + ", ".join(
            f"{label} {_rs(s.get(k))}" for label, k in [
                ("PF", "ded_pf"), ("ESIC", "ded_esic"), ("Professional tax", "ded_pt"), ("LWF", "ded_lwf"), ("TDS", "ded_tds"), ("Loan/advance", "ded_standing_loan")
            ] if float(s.get(k) or 0)
        ) + f". TOTAL PAYABLE (take-home) {_rs(s.get('total_payable'))}.",
    ]
    if s.get("arrears"):
        lines.append(f"Arrears included: {s.get('arrears')}")
    odd = [r for r in (s.get("daily") or []) if r.get("late") or r.get("status") in ("absent", "half_day") or r.get("lop_days")]
    if odd:
        shown = "; ".join(
            f"{r['date']} {r.get('status')}" + (f" (in {str(r.get('first_in') or '')[11:16]})" if r.get("first_in") else "")
            + (", late" if r.get("late") else "") + (f", deduction {r['lop_days']} day" if r.get("lop_days") else "")
            for r in odd[:MAX_EXCEPTION_DAYS]
        )
        lines.append(f"Days that affected pay or cards: {shown}" + (f" (+{len(odd) - MAX_EXCEPTION_DAYS} more)" if len(odd) > MAX_EXCEPTION_DAYS else "") + ".")
    return "\n".join(lines)


def format_leave(balances: list[dict], requests: list[dict]) -> str:
    out = ["LEAVE BALANCE (this calendar year):"]
    for b in balances or []:
        name = str(b.get("leave_type", "")).replace("_", " ")
        rem = "no cap" if b.get("remaining") is None else b.get("remaining")
        out.append(f"- {name}: remaining {rem}, used {b.get('used', 0)}" + (f", allocated {b['allocated']}" if b.get("allocated") is not None else "")
                   + (f", carried forward {b['carried_forward']}" if b.get("carried_forward") else ""))
    if requests:
        out.append("RECENT LEAVE REQUESTS (newest first):")
        for r in requests:
            out.append(f"- {r.get('leave_type')} {r.get('start_date')} to {r.get('end_date')}: {r.get('status')}"
                       + (f" (manager note: {r['reviewer_note']})" if r.get("reviewer_note") else ""))
    return "\n".join(out)


def personal_block(user: dict, today: date | None = None) -> str:
    """Text block of the employee's own data, or '' if nothing could be loaded."""
    # Imported here: these routers import a lot, and the assistant module must stay importable on its own in tests.
    from routers.leave import my_leave_balance
    from routers.payroll import my_payroll

    t = today or date.today()
    cy, cm = current_period(t)
    py, pm = previous_period(cy, cm)

    def recent_requests():
        rows = (supabase.table("hr_leave_requests").select("leave_type,start_date,end_date,status,reviewer_note")
                .eq("employee_id", user["id"]).order("created_at", desc=True).limit(8).execute().data) or []
        return rows

    jobs = {
        "cur": lambda: my_payroll(cy, cm, user),
        "prev": lambda: my_payroll(py, pm, user),
        "bal": lambda: my_leave_balance(user),
        "req": recent_requests,
    }
    results: dict = {}
    pool = ThreadPoolExecutor(max_workers=4)
    futures = {k: pool.submit(fn) for k, fn in jobs.items()}
    for k, f in futures.items():
        try:
            results[k] = f.result(timeout=FETCH_TIMEOUT_S)
        except (FutureTimeout, Exception):
            results[k] = None
    pool.shutdown(wait=False, cancel_futures=True)

    parts = []
    if results["cur"]:
        parts.append(format_payslip(results["cur"], t))
    if results["prev"]:
        parts.append(format_payslip(results["prev"], t))
    if results["bal"] is not None:
        parts.append(format_leave(results["bal"], results["req"] or []))
    return "\n\n".join(parts)
