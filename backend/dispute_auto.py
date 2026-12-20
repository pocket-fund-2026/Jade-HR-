"""SHADOW auto-decision for "leave marked wrongly" disputes (owner decision 2026-12-20: only this type, suggest-only first).

Nothing here approves anything. `shadow_decision` says what the system WOULD do, so HR sees it beside the dispute and, over a
shadow period, can compare it with what people actually decided before it is ever allowed to act. Pure function (unit-tested).
"""
from datetime import date

# Same all-staff Diwali holidays payroll uses (payroll.DIWALI_ALL_STAFF_HOLIDAYS), duplicated to keep this module dependency-free.
ALL_STAFF_HOLIDAYS = {date(2026, 11, 9): "Diwali (Govardhan Puja)", date(2026, 11, 10): "Diwali"}
FULL_DAY_HOURS = 8.0


def shadow_decision(dispute: dict, day: dict | None, leave_charged: bool) -> dict | None:
    """None unless this is a leave dispute. Otherwise {would, reason}: would = "approve" | "needs_person".
    `day` is the dispute's `day` facts (worked_hours etc); `leave_charged` = an approved leave covers the day."""
    if dispute.get("issue_type") != "leave" or dispute.get("status") != "pending":
        return None
    d = date.fromisoformat(str(dispute["date"])[:10])
    if d in ALL_STAFF_HOLIDAYS and leave_charged:
        return {"would": "approve", "reason": f"{ALL_STAFF_HOLIDAYS[d]} was a paid all-staff holiday, so no leave should be charged"}
    hours = (day or {}).get("worked_hours")
    if leave_charged and hours is not None and hours >= FULL_DAY_HOURS:
        return {"would": "approve", "reason": f"Punches show a full working day ({hours:.1f} h), so the leave should not have been charged"}
    if not leave_charged:
        return {"would": "needs_person", "reason": "No approved leave covers this day, so there is nothing to give back; a person should check what is being asked"}
    return {"would": "needs_person", "reason": "Leave is charged and the punches do not clearly show a full day"}


MIN_TRIAL_CASES = 20     # "could approve" suggestions that must have been decided by a person before anyone considers automating


def trial_summary(rows: list[dict]) -> dict:
    """Compares what the system would have suggested with what a person decided, over settled leave disputes that carry a
    suggestion (rows: status, shadow_would). Pure function.
    suggested_approve: it said "approve"; matched = a person approved too; wrong = a person rejected.
    approved_not_suggested: a person approved something it would have left for a person (its blind spot, not a risk)."""
    decided = [r for r in rows if r.get("status") in ("approved", "rejected") and r.get("shadow_would")]
    sug = [r for r in decided if r["shadow_would"] == "approve"]
    matched = [r for r in sug if r["status"] == "approved"]
    wrong = [r for r in sug if r["status"] == "rejected"]
    missed = [r for r in decided if r["shadow_would"] != "approve" and r["status"] == "approved"]
    approved = sum(1 for r in decided if r["status"] == "approved")
    ready = len(sug) >= MIN_TRIAL_CASES and not wrong
    if wrong:
        verdict = f"Not ready: it suggested approving {len(wrong)} dispute(s) that a person rejected."
    elif len(sug) < MIN_TRIAL_CASES:
        verdict = f"Too early: {len(sug)} of {MIN_TRIAL_CASES} \"could approve\" suggestions have been decided by a person so far."
    else:
        verdict = f"Every one of its {len(sug)} \"could approve\" suggestions matched what a person decided. Safe to consider, never switched on automatically."
    return {"decided": len(decided), "suggested_approve": len(sug), "matched": len(matched), "wrong": len(wrong),
            "approved_not_suggested": len(missed), "approved_total": approved, "ready_to_consider": ready, "verdict": verdict,
            "min_cases": MIN_TRIAL_CASES}
