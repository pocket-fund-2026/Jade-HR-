"""Automatic arrears for CLOSED pay cycles (pure functions, no DB access).

A cycle's "as paid" record (paid days + day rate per employee) is frozen once, when the cycle closes (hr_payroll_baseline). Later the
cycle is recalculated; when someone now has MORE paid days than were paid, the difference x the day rate is raised as a PENDING arrear
(reason attendance_correction) for Accounts to approve in the next open cycle. Nothing is ever paid automatically, and a reduction
(fewer paid days now) is only reported, never deducted.

Every arrear raised for a cycle carries a tag in its remarks, so a re-run raises only what has not been raised yet. Arrears that
Accounts cancelled still count as "already decided": they are never raised again.
"""

MIN_AMOUNT = 1.0      # rupees; smaller differences are rounding noise
MIN_DAYS = 0.01


def tag(year: int, month: int) -> str:
    return f"[AUTO-CYCLE {year}-{month:02d}]"


def plan(baseline: dict[str, dict], current: dict[str, float], already: dict[str, float]) -> dict:
    """baseline: employee_id -> {paid_days, day_rate}; current: employee_id -> paid days now;
    already: employee_id -> rupees already raised for this cycle (any status, cancelled included).
    Returns {"raise": [...], "reduced": [...], "unchanged": n, "no_baseline": n}."""
    raise_, reduced, unchanged = [], [], 0
    for eid, now_days in current.items():
        base = baseline.get(eid)
        if not base:
            continue
        delta = round(float(now_days) - float(base["paid_days"]), 2)
        rate = float(base["day_rate"] or 0)
        if delta < -MIN_DAYS:
            reduced.append({"employee_id": eid, "delta_days": delta})
            continue
        if delta <= MIN_DAYS or rate <= 0:
            unchanged += 1
            continue
        owed = round(delta * rate, 2)
        extra = round(owed - float(already.get(eid, 0) or 0), 2)
        if extra >= MIN_AMOUNT:
            raise_.append({"employee_id": eid, "delta_days": delta, "day_rate": round(rate, 2), "owed": owed,
                           "already": round(float(already.get(eid, 0) or 0), 2), "amount": extra})
        else:
            unchanged += 1
    return {"raise": raise_, "reduced": reduced, "unchanged": unchanged,
            "no_baseline": sum(1 for e in current if e not in baseline)}
