"""Monthly lock on staff requests (user request 24 Dec 2026): from 12:00 noon IST on the 25th until midnight at the end of the 26th,
staff cannot file or change leave, work-absence, dispute/appeal, WFH or loan requests. Approvers keep approving, and HR,
Accounts and admin logins keep approving and editing."""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
LOCK_DAY, LOCK_HOUR, REOPEN_DAY = 25, 12, 27  # reopens 00:00 on the 27th


def window(now: datetime | None = None) -> dict:
    """This month's lock, or next month's once this one is over."""
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if now >= month.replace(day=REOPEN_DAY):
        month = (month + timedelta(days=32)).replace(day=1)
    closes = month.replace(day=LOCK_DAY, hour=LOCK_HOUR)
    return {"locked": now >= closes, "closes_at": closes.isoformat(), "reopens_at": month.replace(day=REOPEN_DAY).isoformat()}


def closed_message(w: dict) -> str:
    d = datetime.fromisoformat(w["reopens_at"])
    return f"Requests are closed for salary processing from the 25th at 12 noon until the night of the 26th. They reopen on {d.day} {d:%B}. For anything urgent, contact HR."
