"""What the AI read from a dispute photo, kept to a strict shape, and how it compares with what the employee claims.
Advice for the reviewer only: nothing here approves, rejects or changes attendance. Pure functions (unit-tested)."""
import re
from datetime import date, time

SOURCES = ("phone clock", "cctv overlay", "wall clock", "app screen", "other", "none")
MATCH_MINUTES = 15
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def clean_read(raw: dict) -> dict:
    """Whatever the model returned -> the stored shape. Unusable fields become None; never raises."""
    raw = raw if isinstance(raw, dict) else {}
    t = str(raw.get("time") or "").strip()
    d = str(raw.get("date") or "").strip()
    try:
        d = date.fromisoformat(d).isoformat()
    except ValueError:
        d = None
    try:
        conf = max(0.0, min(1.0, float(raw.get("confidence"))))
    except (TypeError, ValueError):
        conf = 0.0
    src = str(raw.get("source") or "").strip().lower()
    return {"time": t if _HHMM.match(t) else None, "date": d, "source": src if src in SOURCES else "other",
            "confidence": round(conf, 2), "note": str(raw.get("note") or "").strip()[:300]}


def _minutes(t) -> int | None:
    if isinstance(t, time):
        return t.hour * 60 + t.minute
    m = re.match(r"^(\d{1,2}):(\d{2})", str(t or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def compare(ai_read: dict | None, claimed_in, claimed_out, day: str) -> dict:
    """{"status": "matches" | "differs" | "unreadable" | "no_claim", "text": plain sentence for the reviewer}."""
    if not ai_read or not ai_read.get("time"):
        return {"status": "unreadable", "text": "No time could be read from this photo. Check it by eye."}
    seen = _minutes(ai_read["time"])
    if ai_read.get("date") and ai_read["date"] != str(day)[:10]:
        return {"status": "differs", "text": f"The photo shows {ai_read['time']} on {ai_read['date']}, not on the disputed day {str(day)[:10]}."}
    claims = [(label, _minutes(v)) for label, v in (("in", claimed_in), ("out", claimed_out)) if _minutes(v) is not None]
    if not claims:
        return {"status": "no_claim", "text": f"The photo shows {ai_read['time']}."}
    label, best = min(claims, key=lambda c: abs(c[1] - seen))
    gap = abs(best - seen)
    if gap <= MATCH_MINUTES:
        return {"status": "matches", "text": f"The photo shows {ai_read['time']}, close to the claimed {label} time."}
    return {"status": "differs", "text": f"The photo shows {ai_read['time']}, {gap} minutes from the nearest claimed time."}
