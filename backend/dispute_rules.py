"""Dispute filing rules decided 2026-12-20 (meeting 19 Dec). Pure functions, unit-tested; routers/disputes.py applies them.

- Every dispute needs a written reason of at least 50 characters.
- A missed-punch or late dispute needs proof of one of three kinds: CCTV (a clip, or a photo of the CCTV screen), a selfie showing location and time,
  or a geotag check-in recorded for that day. A photo of the attendance register is NOT accepted.
- Leave / weekly-off / other disputes need the reason only.
- Disputes already pending are never rejected by these rules; they are FLAGGED for HR (flags_for_pending).
"""

MIN_REASON_CHARS = 50
PROOF_ISSUE_TYPES = frozenset({"missed_clock_in", "missed_clock_out", "both", "late_coming"})
PROOF_KINDS = ("cctv", "selfie", "geotag")
PROOF_HELP = ("Attach one of: a CCTV clip, a selfie that shows your location and the time, or check in with geotag that day. "
              "A photo of the attendance register is not accepted.")


def reason_problem(reason: str | None) -> str | None:
    n = len((reason or "").strip())
    if n < MIN_REASON_CHARS:
        return f"Please explain in more detail: at least {MIN_REASON_CHARS} characters (you wrote {n})."
    return None


LEAVE_OUTCOMES = ("worked", "worked_half", "holiday", "manager_approved", "comp_off")


def leave_outcome_problem(issue_type: str, outcome: str | None) -> str | None:
    """A leave dispute must say what the employee is asking for; other types must not carry one."""
    if issue_type != "leave":
        return None
    if (outcome or "") not in LEAVE_OUTCOMES:
        return "Say what you are asking for: I worked that day, I worked half the day, it was a holiday, my manager approved the leave, or use my comp-off."
    return None


def needs_proof(issue_type: str, leave_outcome: str | None = None) -> bool:
    return issue_type in PROOF_ISSUE_TYPES or (issue_type == "leave" and leave_outcome in ("worked", "worked_half"))


def proof_problem(issue_type: str, proof_kind: str | None, *, has_image: bool, has_cctv: bool, has_geotag: bool,
                  leave_outcome: str | None = None) -> str | None:
    """None when fine. proof_kind is what the employee says they are giving; it must match what was actually attached/recorded."""
    if not needs_proof(issue_type, leave_outcome):
        return None
    kind = (proof_kind or "").strip().lower()
    if kind not in PROOF_KINDS:
        return "Choose what proof you are giving. " + PROOF_HELP
    if kind == "cctv" and not (has_cctv or has_image):
        return "You chose CCTV proof but attached no CCTV clip or screen photo. " + PROOF_HELP
    if kind == "selfie" and not has_image:
        return "You chose a selfie as proof but attached no photo. " + PROOF_HELP
    if kind == "geotag" and not has_geotag:
        return "There is no geotag check-in from you for that day, so it cannot be used as proof. " + PROOF_HELP
    return None


def flags_for_pending(dispute: dict, *, has_cctv: bool, has_geotag: bool) -> list[str]:
    """Why an already-filed pending dispute does not meet the new rules. Advice for HR only; nothing is rejected."""
    flags = []
    if reason_problem(dispute.get("reason")):
        flags.append(f"Reason is under {MIN_REASON_CHARS} characters")
    if dispute.get("issue_type") in PROOF_ISSUE_TYPES and not has_cctv and not has_geotag:
        flags.append("No CCTV clip or geotag on record; the photo cannot be checked automatically, so make sure it is not a register")
    return flags
