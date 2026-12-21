"""What the AI read from a dispute photo, kept to a strict shape, and how it compares with what the employee claims.
Advice for the reviewer only: nothing here approves, rejects or changes attendance. Pure functions (unit-tested)."""
import re
from datetime import date, time

RECOMMENDATIONS = ("approve", "reject", "review")
KINDS = ("clock", "chat", "document", "other")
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
    kind = str(raw.get("kind") or "").strip().lower()
    approved = raw.get("approved")
    people = raw.get("people")
    return {"time": t if _HHMM.match(t) else None, "date": d, "source": src if src in SOURCES else "other",
            "confidence": round(conf, 2), "note": str(raw.get("note") or "").strip()[:300],
            # Chat / document screenshots (WhatsApp approvals, emails, medical papers): what they say, in plain words.
            "kind": kind if kind in KINDS else ("clock" if _HHMM.match(t) else "other"),
            "summary": str(raw.get("summary") or "").strip()[:600],
            "people": [str(x).strip()[:60] for x in people if str(x).strip()][:6] if isinstance(people, list) else [],
            "approved": approved if isinstance(approved, bool) else None,
            "recommendation": str(raw.get("recommendation") or "").strip().lower() if str(raw.get("recommendation") or "").strip().lower() in RECOMMENDATIONS else None,
            "recommendation_reason": str(raw.get("recommendation_reason") or "").strip()[:300]}


def _minutes(t) -> int | None:
    if isinstance(t, time):
        return t.hour * 60 + t.minute
    m = re.match(r"^(\d{1,2}):(\d{2})", str(t or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def compare(ai_read: dict | None, claimed_in, claimed_out, day: str) -> dict:
    """{"status": "matches" | "differs" | "unreadable" | "no_claim", "text": plain sentence for the reviewer}."""
    if ai_read and ai_read.get("kind") in ("chat", "document") and ai_read.get("summary"):
        return {"status": "chat", "text": chat_text(ai_read), "recommendation": chat_recommendation(ai_read), "recommendation_reason": ai_read.get("recommendation_reason") or ""}
    if not ai_read or not ai_read.get("time"):
        return {"status": "unreadable", "text": "No time could be read from this photo. Check it by eye.", "recommendation": "review", "recommendation_reason": "Nothing readable in the photo."}
    seen = _minutes(ai_read["time"])
    if ai_read.get("date") and ai_read["date"] != str(day)[:10]:
        return {"status": "differs", "text": f"The photo shows {ai_read['time']} on {ai_read['date']}, not on the disputed day {str(day)[:10]}.", "recommendation": "reject", "recommendation_reason": "The photo is from a different day."}
    claims = [(label, _minutes(v)) for label, v in (("in", claimed_in), ("out", claimed_out)) if _minutes(v) is not None]
    if not claims:
        return {"status": "no_claim", "text": f"The photo shows {ai_read['time']}.", "recommendation": "review", "recommendation_reason": "No claimed time to compare with."}
    label, best = min(claims, key=lambda c: abs(c[1] - seen))
    gap = abs(best - seen)
    if gap <= MATCH_MINUTES:
        return {"status": "matches", "text": f"The photo shows {ai_read['time']}, close to the claimed {label} time.", "recommendation": "approve", "recommendation_reason": "The photo supports the claimed time."}
    return {"status": "differs", "text": f"The photo shows {ai_read['time']}, {gap} minutes from the nearest claimed time.", "recommendation": "review", "recommendation_reason": "The photo does not match the claimed time."}


def chat_text(ai_read: dict) -> str:
    """One plain sentence for the reviewer about a chat / document screenshot."""
    who = f" ({', '.join(ai_read['people'])})" if ai_read.get("people") else ""
    verdict = {True: " It shows an approval.", False: " It does not show an approval."}.get(ai_read.get("approved"), "")
    kind = "Chat" if ai_read.get("kind") == "chat" else "Document"
    return f"{kind} screenshot{who}: {str(ai_read['summary']).rstrip('.')}.{verdict}"


def chat_recommendation(ai_read: dict) -> str:
    """approve / reject / review for a chat or document screenshot. The model's own call wins; otherwise it follows `approved`,
    and anything unsure or low-confidence goes to a person. Advice for HR only."""
    rec = ai_read.get("recommendation")
    if rec in RECOMMENDATIONS:
        return rec if (ai_read.get("confidence") or 0) >= 0.5 else "review"
    if (ai_read.get("confidence") or 0) < 0.5:
        return "review"
    return {True: "approve", False: "reject"}.get(ai_read.get("approved"), "review")
