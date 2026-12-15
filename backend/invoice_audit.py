"""Bills integrity audit (pure functions, no DB, no writes).

audit() reads a snapshot of invoices, bank payments, audit-trail events and the employee/HOD state, and returns findings:
things that are wrong or need a person. It is the brain of the bills_reconciler agent and also powers GET /api/invoices/reconcile/audit.

Every finding is {key, code, severity, ref, text}. `key` is stable (code + invoice id), so the agent can alert once per CHANGE.
severity: "error" = money or approval integrity is broken; "warn" = a person should look soon.
"""
import re
from datetime import datetime, timezone

BANK_LINE_GRACE_DAYS = 7      # paid this long ago and still not on a bank line -> ask Accounts to reconcile
UNMATCHED_PAYMENT_DAYS = 7    # a bank payment with no invoice this old -> follow up
MAKER_ACTIONS = {"verified_manually", "approved", "rejected", "paid", "verification_rejected", "hod_approved", "hod_rejected", "final_signoff"}


def _ts(v):
    if not v:
        return None
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)   # bank dates are plain dates


def _days(now, v):
    t = _ts(v)
    return (now - t).days if t else 0


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _sub(inv):
    return (inv.get("extracted") or {}).get("submitter") or {}


def _label(inv):
    sub = _sub(inv)
    who = sub.get("name") if sub.get("kind") in ("employee_bill", "photoshoot_bill") else None
    return f"#{inv.get('reference_no')} {who or inv.get('vendor_name')} ({float(inv.get('amount') or 0):,.2f})"


def audit(invoices: list[dict], payments: list[dict], events: list[dict], employees: dict[str, dict], now: datetime | None = None) -> list[dict]:
    """employees: {employee_id: {"is_active": bool, "hod": bool}}. Never raises on odd rows: a bad row is skipped, never the whole audit."""
    now = now or datetime.now(timezone.utc)
    out: list[dict] = []

    def add(code, sev, inv, text):
        out.append({"key": f"{code}:{inv['id'] if inv else text[:40]}", "code": code, "severity": sev,
                    "ref": inv.get("reference_no") if inv else None, "text": text})

    by_id = {i["id"]: i for i in invoices}
    paid_by_inv: dict[str, list[dict]] = {}
    for p in payments:
        if p.get("invoice_id"):
            paid_by_inv.setdefault(p["invoice_id"], []).append(p)

    for inv in invoices:
        try:
            st, chain = inv.get("status"), bool(inv.get("hod_id"))
            lab = _label(inv)
            if st == "paid":
                if not inv.get("paid_at") or not inv.get("paid_by"):
                    add("PAID_INCOMPLETE", "error", inv, f"{lab} is Paid but has no payer or payment date recorded.")
                if chain and not (inv.get("payment_ref") or "").strip():
                    add("PAID_NO_UTR", "error", inv, f"{lab} is Paid with no UTR (vendor bills must record one).")
                if not paid_by_inv.get(inv["id"]) and _days(now, inv.get("paid_at")) >= BANK_LINE_GRACE_DAYS:
                    add("PAID_NOT_IN_BANK", "warn", inv, f"{lab} was marked Paid {_days(now, inv.get('paid_at'))} days ago and is not matched to a bank line yet.")
            if chain and st in ("approved", "paid"):
                if not inv.get("hod_approved_at"):
                    add("CHAIN_SKIPPED_HOD", "error", inv, f"{lab} reached '{st}' without the HOD's approval.")
                if st == "paid" and not inv.get("final_signoff_at"):
                    add("CHAIN_SKIPPED_SIGNOFF", "error", inv, f"{lab} was paid without the final sign-off.")
                if st == "approved" and not inv.get("final_signoff_at") and not inv.get("final_token"):
                    add("SIGNOFF_LINK_MISSING", "error", inv, f"{lab} waits for final sign-off but has no sign-off link, so nobody can give it.")
            if chain and st == "verified":
                hod = employees.get(inv["hod_id"])
                if hod is None or not hod.get("is_active") or not hod.get("hod"):
                    add("HOD_GONE", "error", inv, f"{lab} is waiting on a HOD who is inactive or no longer a department head. Reroute needed.")
            if st == "paid" and inv.get("approved_at") and inv.get("paid_at") and _ts(inv["paid_at"]) and _ts(inv["approved_at"]) and _ts(inv["paid_at"]) < _ts(inv["approved_at"]):
                add("PAID_BEFORE_APPROVED", "warn", inv, f"{lab} has a payment date earlier than its approval date.")
        except Exception:
            continue

    # Payment reference used on more than one paid bill
    refs: dict[str, list[dict]] = {}
    for inv in invoices:
        r = _norm(inv.get("payment_ref"))
        if inv.get("status") == "paid" and len(r) >= 6:
            refs.setdefault(r, []).append(inv)
    for group in refs.values():
        if len(group) > 1:
            for inv in group:
                add("DUPLICATE_UTR", "error", inv, f"{_label(inv)} shares its payment reference with {', '.join('#' + str(g['reference_no']) for g in group if g['id'] != inv['id'])}.")

    # Same vendor + amount + date submitted twice (excluding rejected)
    seen: dict[tuple, dict] = {}
    for inv in invoices:
        if inv.get("status") in ("rejected", "verification_rejected") or not inv.get("invoice_date"):
            continue
        k = (_norm(inv.get("vendor_name")), round(float(inv.get("amount") or 0), 2), str(inv["invoice_date"])[:10], _sub(inv).get("employee_id") or inv.get("vendor_email"))
        if k in seen:
            add("POSSIBLE_DUPLICATE_BILL", "warn", inv, f"{_label(inv)} looks like a duplicate of #{seen[k].get('reference_no')} (same payee, amount and date).")
        else:
            seen[k] = inv

    # Maker-checker: nobody acts on their own employee bill
    for ev in events:
        inv = by_id.get(ev.get("invoice_id"))
        if not inv or ev.get("action") not in MAKER_ACTIONS or not ev.get("actor_id"):
            continue
        if _sub(inv).get("employee_id") == ev["actor_id"]:
            add("MAKER_CHECKER", "error", inv, f"{_label(inv)}: '{ev['action']}' was done by the person who submitted the bill.")

    # Bank payments
    for p in payments:
        try:
            _bank_payment(p, by_id, out, now)
        except Exception:
            continue

    out.sort(key=lambda f: (f["severity"] != "error", f["code"], str(f["ref"])))
    return out


def _bank_payment(p, by_id, out, now):
    def add(code, sev, inv, text):
        out.append({"key": f"{code}:{inv['id']}", "code": code, "severity": sev, "ref": inv.get("reference_no"), "text": text})

    if True:
        iid = p.get("invoice_id")
        if iid:
            inv = by_id.get(iid)
            if inv is not None and inv.get("status") != "paid":
                add("PAYMENT_ON_UNPAID", "error", inv, f"{_label(inv)} has a bank payment linked but its status is '{inv.get('status')}'.")
            if abs(float(p.get("difference") or 0)) >= 0.01 and inv is not None:
                add("AMOUNT_DIFFERS", "warn", inv, f"{_label(inv)}: bank paid {float(p['amount']):,.2f}, bill says {float(inv['amount']):,.2f} (difference {float(p['difference']):+,.2f}).")
        elif _days(now, p.get("bank_date")) >= UNMATCHED_PAYMENT_DAYS:
            out.append({"key": f"UNMATCHED_BANK_PAYMENT:{p.get('line_hash')}", "code": "UNMATCHED_BANK_PAYMENT", "severity": "warn", "ref": None,
                        "text": f"Bank payment of {float(p['amount']):,.2f} on {str(p['bank_date'])[:10]} ({(p.get('description') or '')[:60]}) has no bill. Match it or note why."})
