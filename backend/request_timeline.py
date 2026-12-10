"""Plain step list for an employee's own leave request / attendance dispute: Sent, then Waiting or Decided. Pure."""

ROLE_LABEL = {"manager": "your reporting manager", "hr": "HR", "policy": "the attendance policy", "employee": "you"}


def build(row: dict, kind: str, resolver: str | None = None, waiting_on: str | None = None) -> list[dict]:
    steps = [{"step": "Sent", "at": row.get("created_at"), "done": True}]
    status = row.get("status")
    if status == "pending":
        steps.append({"step": f"Waiting for {waiting_on or 'a decision'}", "at": None, "done": False})
        return steps
    verb = {"approved": "Approved", "rejected": "Not approved"}.get(status, str(status).capitalize())
    who = resolver or ROLE_LABEL.get(row.get("resolved_by_role") or "", None)
    steps.append({"step": f"{verb}" + (f" by {who}" if who else ""), "at": row.get("resolved_at"), "done": True})
    if row.get("admin_note"):
        steps[-1]["note"] = row["admin_note"]
    return steps
