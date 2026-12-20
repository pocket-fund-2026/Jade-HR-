"""Third-party / service staff: code series, categories and input checks. Pure functions (unit-tested).
Service staff are NOT employees: separate table, separate SV code series, never auto-created as employees."""
import re

CODE_PREFIX = "SV"
CATEGORIES = ("housekeeping", "security", "support")
CATEGORY_LABELS = {"housekeeping": "Housekeeping", "security": "Security", "support": "Support staff"}
_CODE = re.compile(r"^SV(\d{4,})$", re.I)


def is_service_code(code: str | None) -> bool:
    """Reserved series: anything starting SV followed by digits. Never turned into an employee by biometric or roster sync."""
    return bool(_CODE.match((code or "").strip()))


def next_code(existing: list[str]) -> str:
    """SV0001, SV0002 ... one above the highest used (never reuses a number, even after someone is made inactive)."""
    top = 0
    for c in existing:
        m = _CODE.match((c or "").strip())
        if m:
            top = max(top, int(m.group(1)))
    return f"{CODE_PREFIX}{top + 1:04d}"


def clean_phone(raw: str | None) -> str:
    digits = re.sub(r"\D", "", raw or "")
    return digits[-10:] if len(digits) >= 10 else digits


def person_problem(full_name: str | None, category: str | None, phone: str | None = None) -> str | None:
    """None when fine, else a plain sentence."""
    if len((full_name or "").strip()) < 2:
        return "Enter the person's name."
    if category not in CATEGORIES:
        return "Choose a category: housekeeping, security or support staff."
    p = clean_phone(phone)
    if p and len(p) != 10:
        return "A phone number needs 10 digits (or leave it blank)."
    return None


def parse_lines(text: str) -> list[dict]:
    """Pasted lines like "Ramesh Kumar, 98200 12345" or "Sita Devi" -> [{"full_name", "phone"}]. Blank lines skipped."""
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in re.split(r"[,\t;]", line) if p.strip()]
        name = parts[0] if parts else ""
        phone = clean_phone(parts[1]) if len(parts) > 1 else ""
        out.append({"full_name": re.sub(r"\s+", " ", name), "phone": phone})
    return out
