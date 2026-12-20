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
