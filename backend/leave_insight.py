"""What an approver wants to know before deciding a leave request: how many days, what the balance is afterwards, who else in
the same store and department is off on those dates, and whether the request is 'clean' enough to approve in bulk.
Pure functions (unit-tested); routers/leave.py does the loading."""
from datetime import date

CLASH_LIMIT = 2   # this many (or more) colleagues already off in the same store+department = needs a person's look


def request_days(r: dict) -> float:
    if r.get("leave_type") == "half_day":
        return 0.5
    return float((date.fromisoformat(r["end_date"]) - date.fromisoformat(r["start_date"])).days + 1)


def overlaps(a_start: str, a_end: str, b_start: str, b_end: str) -> bool:
    return a_start <= b_end and b_start <= a_end


def clash_names(req: dict, others: list[dict]) -> list[str]:
    """Colleagues (same store, and same department when known) with approved or pending leave overlapping this request."""
    me = req.get("hr_employees") or {}
    names = []
    for o in others:
        if o["id"] == req["id"] or o["employee_id"] == req["employee_id"] or o.get("status") == "rejected":
            continue
        e = o.get("hr_employees") or {}
        if not e.get("is_active", True):
            continue
        if (e.get("location") or "") != (me.get("location") or ""):
            continue
        if me.get("department") and (e.get("department") or "") != me["department"]:
            continue
        if overlaps(req["start_date"], req["end_date"], o["start_date"], o["end_date"]):
            names.append(f"{e.get('first_name', '')} {e.get('last_name') or ''}".strip() + (" (pending)" if o.get("status") == "pending" else ""))
    return names


def build(req: dict, others: list[dict], paid_balance: float | None, comp_off_balance: float | None, paid_types: tuple[str, ...]) -> dict:
    days = request_days(req)
    kind, balance = None, None
    if req["leave_type"] in paid_types or req["leave_type"] == "half_day":
        kind, balance = "paid", paid_balance
    elif req["leave_type"] == "comp_off":
        kind, balance = "comp_off", comp_off_balance
    after = round(balance - days, 2) if balance is not None else None
    enough = None if after is None else after >= 0
    clashes = clash_names(req, others)
    flags = []
    if enough is False:
        flags.append(f"Not enough {'Paid Leave' if kind == 'paid' else 'Comp-Off'}: balance {balance:g}, asks {days:g}")
    if len(clashes) >= CLASH_LIMIT:
        flags.append(f"{len(clashes)} colleagues in the same team are off too")
    return {
        "days": days, "balance_kind": kind, "balance_before": balance, "balance_after": after, "enough": enough,
        "clash_count": len(clashes), "clashes": clashes[:6], "clean": not flags, "flags": flags,
    }
