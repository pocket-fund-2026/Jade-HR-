"""Comp-off can only replace a full day OFF (owner decision 2026-12-20). A day on which the person actually worked
(punches at least MIN_WORKED_HOURS apart) cannot be covered by a comp-off request: that used to turn a half day of work into
a full paid day (approved leave wins over punches in the day calculation). Pure functions, unit-tested."""
from datetime import date, datetime, timedelta

from config import IST

MIN_WORKED_HOURS = 1.0     # a lone stray punch is not "worked"; one hour between first and last punch is
NIGHT_WINDOW_END_HOUR = 6  # punches before 6 AM belong to the previous working day's late finish


def worked_days(punches: list[datetime], start: date, end: date) -> dict[date, float]:
    """{day: hours between first and last punch} for each day in [start, end] with at least MIN_WORKED_HOURS."""
    by_day: dict[date, list[datetime]] = {}
    for p in punches:
        local = p.astimezone(IST)
        day = local.date() - timedelta(days=1) if local.hour < NIGHT_WINDOW_END_HOUR else local.date()
        by_day.setdefault(day, []).append(local)
    out = {}
    for day, ps in by_day.items():
        if start <= day <= end and len(ps) > 1:
            hours = (max(ps) - min(ps)).total_seconds() / 3600
            if hours >= MIN_WORKED_HOURS:
                out[day] = round(hours, 1)
    return dict(sorted(out.items()))


def worked_day_problem(worked: dict[date, float]) -> str | None:
    if not worked:
        return None
    parts = ", ".join(f"{d.strftime('%d %b')} ({h:g} h)" for d, h in worked.items())
    return (f"You worked on {parts}. Comp-Off covers a full day off only, so it cannot be used on a day you came to work. "
            "Choose a day you will be away, or apply for half-day leave instead.")
