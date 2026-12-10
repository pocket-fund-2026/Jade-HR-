"""A one-line hint for the person deciding an attendance dispute: what the punch trail and leave records say about the claim.
Advice for HR only. It never decides, never rejects, and is never shown to the employee. Pure functions (unit-tested)."""
from datetime import date, datetime, time, timedelta

from config import IST

LATE_MARK_AFTER = time(10, 20)   # Policy: reporting beyond 10:20 AM is a late marking
NIGHT_WINDOW_END = time(6, 0)    # punches before 6 AM next day belong to the previous working day


def _t(dt: datetime) -> str:
    return dt.astimezone(IST).strftime("%I:%M %p").lstrip("0")


def day_punches(punches: list[datetime], day: date) -> list[datetime]:
    out = []
    for p in punches:
        local = p.astimezone(IST)
        if local.date() == day or (local.date() == day + timedelta(days=1) and local.time() < NIGHT_WINDOW_END):
            out.append(local)
    return sorted(out)


def suggest(d: dict, punches: list[datetime], leave_covers_day: bool, other_disputes: list[dict], photos: int, cctv: int) -> dict:
    """verdict: supports | check | against. reasons: short plain sentences."""
    day = date.fromisoformat(str(d["date"])[:10])
    ps = day_punches(punches, day)
    kind = d.get("issue_type")
    reasons, supports, against, check = [], False, False, False

    claimed_in = str(d.get("claimed_in") or "")[:5]
    claimed_out = str(d.get("claimed_out") or "")[:5]

    if kind == "missed_clock_out":
        if not ps:
            reasons.append("No punches at all that day"); check = True
        elif len(ps) == 1:
            reasons.append(f"Only one punch ({_t(ps[0])}), consistent with a missed clock-out"); supports = True
        elif claimed_out and ps[-1].strftime("%H:%M") >= claimed_out:
            reasons.append(f"Last punch {_t(ps[-1])} is already at or after the claimed time"); check = True
        else:
            reasons.append(f"In {_t(ps[0])}, last punch {_t(ps[-1])}; claims out {claimed_out}"); supports = True
    elif kind == "missed_clock_in":
        if not ps:
            reasons.append("No punches at all that day"); check = True
        elif claimed_in and ps[0].strftime("%H:%M") <= claimed_in:
            reasons.append(f"First punch {_t(ps[0])} is already at or before the claimed time"); check = True
        else:
            reasons.append(f"First punch {_t(ps[0])}; claims in {claimed_in}"); supports = True
    elif kind == "both":
        if ps:
            reasons.append(f"Punches exist ({_t(ps[0])} to {_t(ps[-1])}) but the claim covers both ends"); supports = True
        else:
            reasons.append("No punches at all: both times rest on the claim alone"); check = True
    elif kind == "late_coming":
        if not ps:
            reasons.append("No punch recorded that day"); check = True
        elif ps[0].time() <= time(10, 0):
            reasons.append(f"First punch {_t(ps[0])} is on time, so this was not a late arrival"); supports = True
        elif ps[0].time() > LATE_MARK_AFTER:
            reasons.append(f"First punch {_t(ps[0])} is after {LATE_MARK_AFTER.strftime('%I:%M %p').lstrip('0')}, so the late mark matches the punch"); against = True
        else:
            reasons.append(f"First punch {_t(ps[0])} is inside the grace band"); check = True
    else:  # weekly_off, leave, other
        if leave_covers_day:
            reasons.append("An approved leave covers this day"); check = True
        if ps:
            reasons.append(f"Punches that day: {_t(ps[0])} to {_t(ps[-1])}"); supports = True
        else:
            reasons.append("No punches that day"); check = True

    if leave_covers_day and kind in ("missed_clock_out", "missed_clock_in", "both", "late_coming"):
        reasons.append("Note: an approved leave also covers this day"); check = True
    same_day = [o for o in other_disputes if o.get("id") != d.get("id") and str(o.get("date"))[:10] == str(d["date"])[:10] and o.get("status") in ("pending", "approved")]
    if same_day:
        reasons.append(f"Another dispute for this day is {same_day[0]['status']}"); check = True
    proof = []
    if photos:
        proof.append(f"{photos} photo{'s' if photos != 1 else ''}")
    if cctv:
        proof.append(f"{cctv} CCTV clip{'s' if cctv != 1 else ''}")
    reasons.append(("Proof attached: " + " and ".join(proof)) if proof else "No proof files attached")

    verdict = "against" if against else ("supports" if supports and not check else "check")
    return {"verdict": verdict, "reasons": reasons}
