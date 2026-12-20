"""Shift length from an offer letter's "hours of work" text (19 Dec 2026 meeting: shift hours are 8, 8.5 or 9 per the offer letter,
not a flat 8). Pure, tested. Returns None when the text does not clearly give a start and an end time."""
import re

ALLOWED_SHIFT_HOURS = (8.0, 8.5, 9.0)
_TIME = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)", re.I)


def _minutes(m: re.Match) -> int:
    h, mi, ap = int(m.group(1)) % 12, int(m.group(2) or 0), m.group(3).lower()[0]
    return (h + (12 if ap == "p" else 0)) * 60 + mi


def hours_from_work_hours(text: str | None) -> float | None:
    """"10:00am to 07:00pm Monday to Saturday" -> 9.0; "10:00 am to 6:30 pm" -> 8.5; "9am - 5pm" -> 8.0.
    Takes the first two clock times in the text. A length that is not within 15 minutes of 8, 8.5 or 9 hours gives None
    (HR then picks the hours by hand)."""
    times = [_minutes(m) for m in _TIME.finditer(text or "")]
    if len(times) < 2:
        return None
    span = (times[1] - times[0]) / 60.0
    best = min(ALLOWED_SHIFT_HOURS, key=lambda h: abs(h - span))
    return best if abs(best - span) <= 0.25 else None
