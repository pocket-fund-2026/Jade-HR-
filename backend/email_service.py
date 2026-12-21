"""
JADE HR outbound email — leave-request notifications.

Sends via the Resend HTTP API (https://resend.com) as tina@jadecouture.com.
The jadecouture.com domain is already verified in Resend (DKIM + SPF both
verified as of 2026-07-13) — Google Workspace's admin policy blocks SMTP
App Passwords for this mailbox, so we go through Resend's API instead of
raw SMTP against smtp.gmail.com.

Configured via env vars:
  RESEND_API_KEY   — required; Resend API key (starts with "re_")
  EMAIL_FROM       — optional; defaults to tina@jadecouture.com
  HR_NOTIFY_EMAIL  — optional; defaults to nimit.b@jadecouture.com

Not configured -> is_configured() is False -> every send function no-ops
(logs and returns) rather than raising, so the leave workflow itself never
breaks because email isn't set up.

Uses stdlib urllib only (no new dependency on requests/httpx) — a plain
HTTPS POST to https://api.resend.com/emails.
"""

import base64
import html as html_lib
import json
import mimetypes
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage

logger = logging.getLogger("jade_hr.email")

RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
RESEND_API_URL = "https://api.resend.com/emails"
EMAIL_FROM = os.environ.get("EMAIL_FROM", "tina@jadecouture.com")
# HR notify recipient — nimit.b@jadecouture.com (Head-HR) by default, since
# no one currently holds the hr console role in production; override via env
# once/if that changes.
HR_NOTIFY_EMAIL = os.environ.get("HR_NOTIFY_EMAIL", "nimit.b@jadecouture.com")
# Routine mail to the HR inbox is HELD and rolled into one daily summary (user request 16 Dec 2026: Nimit was getting
# ~190 emails a fortnight). Only kinds listed here are held, and only when addressed to HR_NOTIFY_EMAIL; anything that
# needs his action (exit sign-off, e-signature, access revocation, bills to review, sign-in links, salary holds, letters)
# and every kind not listed still goes out immediately. Set HR_SUMMARY_ENABLED=0 to send everything straight away again.
HR_SUMMARY_ENABLED = os.environ.get("HR_SUMMARY_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off")
# kind -> (heading, "list" = one line per event | "latest" = a rolling snapshot, only the newest is worth reading)
HELD_FOR_SUMMARY: dict[str, tuple[str, str]] = {
    "leave_submitted": ("Leave requests submitted", "list"),
    "absence_submitted": ("Work absence requests", "list"),
    "loan_submitted": ("Loan requests", "list"),
    "onboarding_submitted": ("Onboarding forms submitted", "list"),
    "new_joiner": ("New joiners to set up", "list"),
    "exit_initiated": ("Exits started", "list"),
    "dept_head_change": ("Department head changes", "list"),
    "dispute_for_approval": ("Attendance disputes sent for approval", "list"),
    "aip_notice_hr": ("Attendance improvement plans started", "list"),
    "aip_notice_manager": ("Attendance improvement plans started", "list"),
    "aip_notice": ("Attendance improvement plans started", "list"),
    "leave_approval_notice": ("Leave approvals", "list"),
    "leave_escalation": ("Leave waiting on an approver", "latest"),
    "leave_reminder": ("Leave reminders", "latest"),
    "leave_reminder_hr": ("Pending leave", "latest"),
    "hr_actions": ("HR action list", "latest"),
    "clocks_digest": ("Probation / notice / AIP clocks", "latest"),
    "aip": ("Attendance improvement plans", "latest"),
    "late_digest": ("Late arrivals", "latest"),
}
# Optional: outsourced IT contact copied on leaver emails. Unset = HR only.
IT_NOTIFY_EMAIL = os.environ.get("IT_NOTIFY_EMAIL", "")
# Accounts-side recipient for salary-hold alerts — Rushikesh Chande
# (rushikesh@jadecouture.com, Accounts Executive), named directly by HR as
# the person who acts on a hold alongside the HR team.
SALARY_HOLD_NOTIFY_EMAIL = os.environ.get("SALARY_HOLD_NOTIFY_EMAIL", "rushikesh@jadecouture.com")


# --- Gmail API transport (OAuth refresh token, scope gmail.send only) -------
# EMAIL_TRANSPORT = "resend" (default) | "gmail" (Gmail first, Resend as fallback
# if both are configured). HR_MAIL_TEST_ONLY redirects EVERY message to one inbox
# (subject tagged "[Test for <real recipient>]") for rollout testing.
GMAIL_CLIENT_ID = os.environ.get("GMAIL_CLIENT_ID", "")
GMAIL_CLIENT_SECRET = os.environ.get("GMAIL_CLIENT_SECRET", "")
GMAIL_REFRESH_TOKEN = os.environ.get("GMAIL_REFRESH_TOKEN", "")
EMAIL_TRANSPORT = os.environ.get("EMAIL_TRANSPORT", "resend").strip().lower()
HR_MAIL_TEST_ONLY = os.environ.get("HR_MAIL_TEST_ONLY", "").strip().lower()
_GMAIL_TOKEN = {"value": None, "exp": 0.0}


def gmail_configured() -> bool:
    return bool(GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET and GMAIL_REFRESH_TOKEN)


def is_configured() -> bool:
    if EMAIL_TRANSPORT == "gmail" and gmail_configured():
        return True
    return bool(RESEND_API_KEY)


def _gmail_access_token() -> str:
    if _GMAIL_TOKEN["value"] and time.time() < _GMAIL_TOKEN["exp"] - 60:
        return _GMAIL_TOKEN["value"]
    data = urllib.parse.urlencode({
        "client_id": GMAIL_CLIENT_ID, "client_secret": GMAIL_CLIENT_SECRET,
        "refresh_token": GMAIL_REFRESH_TOKEN, "grant_type": "refresh_token",
    }).encode()
    req = urllib.request.Request("https://oauth2.googleapis.com/token", data=data, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        j = json.loads(resp.read() or b"{}")
    if not j.get("access_token"):
        raise RuntimeError(f"Google token: {j.get('error_description') or j.get('error') or 'failed'}")
    _GMAIL_TOKEN.update(value=j["access_token"], exp=time.time() + int(j.get("expires_in", 3600)))
    return _GMAIL_TOKEN["value"]


def prewarm_gmail_token() -> None:
    """Fetch (and cache) the Gmail access token ahead of a send, so a caller can overlap that round trip with
    its own database lookups. Never raises: if it fails, the real send fetches the token itself and reports the error."""
    try:
        if EMAIL_TRANSPORT == "gmail" and gmail_configured():
            _gmail_access_token()
    except Exception:
        logger.warning("Gmail token prewarm failed; the send will retry it", exc_info=True)


def _gmail_send(payload: dict) -> str:
    """Send one message through the Gmail API; returns "gmail:<message id>".
    payload uses the same keys as the Resend payload (from/to/cc/reply_to/subject/text/html/attachments)."""
    msg = EmailMessage()
    msg["From"] = payload["from"]
    msg["To"] = ", ".join(payload["to"])
    if payload.get("cc"):
        msg["Cc"] = ", ".join(payload["cc"])
    if payload.get("reply_to"):
        msg["Reply-To"] = payload["reply_to"]
    msg["Subject"] = payload["subject"]
    msg.set_content(payload.get("text") or "")
    if payload.get("html"):
        msg.add_alternative(payload["html"], subtype="html")
    for a in payload.get("attachments") or []:
        ctype, _ = mimetypes.guess_type(a["filename"])
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        raw = a["content"]
        raw = base64.b64decode(raw) if isinstance(raw, str) else bytes(raw)
        msg.add_attachment(raw, maintype=maintype, subtype=subtype, filename=a["filename"])
    body = json.dumps({"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode().rstrip("=")}).encode()
    req = urllib.request.Request(
        "https://gmail.googleapis.com/gmail/v1/users/me/messages/send", data=body, method="POST",
        headers={"Authorization": f"Bearer {_gmail_access_token()}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return "gmail:" + (json.loads(resp.read() or b"{}").get("id") or "")


def _resend_send(payload: dict) -> str | None:
    req = urllib.request.Request(RESEND_API_URL, data=json.dumps(payload).encode(), headers=_resend_headers(), method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    try:
        return json.loads(raw or b"{}").get("id")
    except ValueError:
        return None


def _http_err(e: urllib.error.HTTPError) -> str:
    return f"http_{e.code}:{e.read().decode(errors='replace')[:200]}"


def log_attempt(
    kind: str, to: str, subject: str, status: str, error: str | None = None,
    provider_id: str | None = None, cc: list[str] | None = None, letter_id: str | None = None,
) -> None:
    """Best-effort row in hr_email_log (sql/069). Never raises — an audit
    write failing must not take the leave/letter workflow down with it."""
    try:
        from database import supabase  # lazy: email_service is imported by ops scripts too

        supabase.table("hr_email_log").insert({
            "kind": kind,
            "to_email": to or "",
            "cc": cc or [],
            "subject": subject[:500],
            "status": status,
            "error": (error or None) and error[:1000],
            "provider_id": provider_id,
            "letter_id": letter_id,
        }).execute()
    except Exception:
        logger.exception("Could not write hr_email_log row for %s", to)


def send_email(to: str, subject: str, body: str, kind: str = "general") -> bool:
    ok, _ = send_email_detailed(to, subject, body, kind=kind)
    return ok


_ADDR_RE = re.compile(r"^[A-Za-z0-9._%+'\-]+@([A-Za-z0-9\-]+\.)+[A-Za-z]{2,}$")
# Domains that can never receive mail (placeholders) plus the usual typos of big providers.
_DEAD_DOMAINS = re.compile(r"@(example\.(com|org|net)|[^@]*\.(invalid|test|localhost|local)|"
                           r"gmial\.com|gmai\.com|gamil\.com|gmail\.co|gmail\.con|gmail\.in|gnail\.com|"
                           r"hotmial\.com|hotmal\.com|yahooo\.com|yaho\.com|yahoo\.con|outlok\.com|outlook\.con)$", re.I)


def bad_address_reason(addr: str) -> str | None:
    """Why this address would bounce, or None if it looks deliverable. Catches blanks,
    spaces, several addresses in one field, placeholder domains and common typos."""
    a = (addr or "").strip()
    if not a or not _ADDR_RE.match(a) or ".." in a:
        return "invalid_address"
    if _DEAD_DOMAINS.search(a):
        return "undeliverable_domain"
    return None


# Mail kinds a bills-only login (auth.BILLS_ONLY_CODES) may still receive.
BILLS_ONLY_MAIL_KINDS = ("invoice", "employee_bill", "leave_weekly_summary")
_bills_only_addrs_cache: tuple[float, set[str]] = (0.0, set())


def _bills_only_addrs() -> set[str]:
    """Mail addresses (work and personal) of the bills-only logins, cached for 10 minutes. Empty on any failure."""
    global _bills_only_addrs_cache
    now = time.time()
    if now - _bills_only_addrs_cache[0] < 600:
        return _bills_only_addrs_cache[1]
    found: set[str] = set()
    try:
        from auth import BILLS_ONLY_CODES
        from database import supabase
        for r in (supabase.table("hr_employees").select("id,email").in_("employee_code", sorted(BILLS_ONLY_CODES)).execute().data or []):
            if r.get("email"):
                found.add(r["email"].strip().lower())
            prof = (supabase.table("hr_employee_profile").select("personal_email").eq("employee_id", r["id"]).limit(1).execute().data or [{}])[0]
            if prof.get("personal_email"):
                found.add(str(prof["personal_email"]).strip().lower())
    except Exception:
        logger.exception("could not load bills-only mail addresses")
    _bills_only_addrs_cache = (now, found)
    return found


def _bills_only_blocked(to: str, kind: str) -> bool:
    if kind in BILLS_ONLY_MAIL_KINDS or kind.startswith("magic_link") or kind.startswith("password_reset"):
        return False
    return (to or "").strip().lower() in _bills_only_addrs()


def _held_for_summary(to: str, kind: str) -> bool:
    return (HR_SUMMARY_ENABLED and kind in HELD_FOR_SUMMARY and not HR_MAIL_TEST_ONLY
            and to.strip().lower() == HR_NOTIFY_EMAIL.strip().lower())


def render_held_summary(rows: list[dict], date_label: str, link: str = "https://jade-hr.vercel.app/admin/email-log",
                        name: str = "Nimit") -> tuple[str, str]:
    """(subject, body) for the daily HR summary built from hr_email_log rows with status "held".
    Event kinds (a leave request, a new joiner...) are listed one line each, identical lines folded into "x3".
    Snapshot kinds (digests, reminders) each replace the last, so they appear once under "Where things stand",
    newest only. Each list is capped so the email stays a two-minute read."""
    events: dict[str, dict] = {}
    snapshots: dict[str, str] = {}
    for r in sorted(rows, key=lambda x: x.get("created_at") or ""):
        heading, mode = HELD_FOR_SUMMARY.get(r["kind"], (r["kind"], "list"))
        if mode == "latest":
            snapshots[heading] = r["subject"]
            continue
        g = events.setdefault(heading, {"n": 0, "subjects": {}})
        g["n"] += 1
        g["subjects"][r["subject"]] = g["subjects"].get(r["subject"], 0) + 1

    n_events = sum(g["n"] for g in events.values())
    lines = [
        f"Hi {name},",
        "",
        "Here is everything routine from JADE HR today, in one place. Nothing below is urgent. "
        "Anything that does (a sign-off, an e-signature, an access revocation, a bill to review) still reaches you "
        "as its own email, straight away.",
        "",
    ]
    for heading, g in events.items():
        lines.append(f"{heading} ({g['n']})")
        items = list(g["subjects"].items())
        for subj, n in items[:10]:
            lines.append(f"  • {subj}" + (f"  (x{n})" if n > 1 else ""))
        if len(items) > 10:
            lines.append(f"  • and {len(items) - 10} more, all in the Email Log")
        lines.append("")
    if snapshots:
        lines.append("Where things stand")
        for heading, subj in snapshots.items():
            lines.append(f"  • {heading}: {subj}")
        lines.append("")
    lines += [f"Full list of messages: {link}", "", "Tina, JADE HR"]

    total = n_events + len(snapshots)
    subject = f"HR summary, {date_label}: {total} routine update{'s' if total != 1 else ''}"
    return subject, "\n".join(lines)


def send_email_detailed(
    to: str, subject: str, body: str, *, kind: str = "general", html: str | None = None,
    cc: list[str] | None = None, reply_to: str | None = None, letter_id: str | None = None,
    attachments: list[dict] | None = None,
) -> tuple[bool, str | None]:
    """Same as send_email, but also returns a short failure reason
    ("no_recipient" | "not_configured" | "http_<code>" | "exception:<msg>" |
    None on success) — callers that need to surface *why* a send didn't go
    through (e.g. the late-digest endpoint, which was silently returning
    emailed=False in production for weeks with `logger.error`/`.info` never
    showing up anywhere reachable) should use this instead of send_email.
    Every attempt, including skipped ones, lands in hr_email_log."""
    cc = [c for c in dict.fromkeys(cc or []) if c and c != to]
    if not to:
        log_attempt(kind, "", subject, "skipped", "no_recipient", cc=cc, letter_id=letter_id)
        return False, "no_recipient"
    to = to.strip()
    bad = bad_address_reason(to)
    if bad:  # never send to an address that will bounce; HR sees it in the Email Log
        logger.warning("Not sending to %r: %s", to, bad)
        log_attempt(kind, to, subject, "skipped", bad, cc=cc, letter_id=letter_id)
        return False, bad
    cc = [c.strip() for c in cc if not bad_address_reason(c)]
    if _bills_only_blocked(to, kind):
        # Nehal sir's login is for vendor bills only (owner decision 2026-12-21): no leave / WFH / dispute / absence / exit
        # mail reaches him. Bill mail, sign-in mail and his Friday leave summary still do. Counts as handled.
        log_attempt(kind, to, subject, "skipped", "bills_only_login", cc=cc, letter_id=letter_id)
        return True, None
    cc = [c for c in cc if not _bills_only_blocked(c, kind)]
    if _held_for_summary(to, kind):
        # Not sent now: it appears in the next daily HR summary. Counts as handled so callers do not retry or alert.
        log_attempt(kind, to, subject, "held", cc=cc, letter_id=letter_id)
        return True, None
    if not is_configured():
        logger.info("Email not configured — skipping send to %s: %s", to, subject)
        log_attempt(kind, to, subject, "skipped", "not_configured", cc=cc, letter_id=letter_id)
        return False, "not_configured"

    payload = {
        "from": f"Tina at JADE HR <{EMAIL_FROM}>",
        "to": [to],
        "subject": subject,
        "text": body,
    }
    payload["html"] = html or _text_to_html(subject, body)
    if cc:
        payload["cc"] = cc
    if reply_to:
        payload["reply_to"] = reply_to
    if attachments:
        payload["attachments"] = attachments  # [{"filename": ..., "content": <base64>}]
    real_to = to
    if HR_MAIL_TEST_ONLY:  # rollout safety: everything goes to one inbox, nothing reaches staff
        payload["to"] = [HR_MAIL_TEST_ONLY]
        payload.pop("cc", None)
        if HR_MAIL_TEST_ONLY != to.strip().lower():
            payload["subject"] = f"[Test for {real_to}] {subject}"
        cc = []

    order = ["gmail", "resend"] if (EMAIL_TRANSPORT == "gmail" and gmail_configured()) else ["resend"]
    if "resend" in order and not RESEND_API_KEY:
        order.remove("resend")
    errors: list[str] = []
    for transport in order:
        try:
            provider_id = _gmail_send(payload) if transport == "gmail" else _resend_send(payload)
            log_attempt(kind, to, subject, "sent", provider_id=provider_id, cc=cc, letter_id=letter_id)
            return True, None
        except urllib.error.HTTPError as e:
            err = _http_err(e)
            logger.error("%s send to %s failed: %s", transport, to, err)
            errors.append(f"{transport}:{err}")
        except Exception as e:
            logger.exception("%s send to %s failed", transport, to)
            errors.append(f"{transport}:exception:{e}")
    err = " | ".join(errors)[:1000] or "no_transport"
    log_attempt(kind, to, subject, "failed", err, cc=cc, letter_id=letter_id)
    return False, err


_URL_RE = re.compile(r"https?://[^\s<]+")
_CONSOLE_LINK_RE = re.compile(r"^(.*?):?\s*(https://jade-hr\.vercel\.app\S*)\s*$")


def _text_to_html(subject: str, body: str) -> str:
    """Branded HTML version of a plain-text notification, so every Tina
    email reads as JADE HR rather than a raw text dump. The text stays the
    source of truth (sent alongside as the plain part): blank lines become
    paragraph breaks, "  • " lines become a list, and a line that is just
    "Label: https://jade-hr.vercel.app/..." becomes a button."""
    blocks: list[str] = []
    bullets: list[str] = []

    def flush_bullets():
        if bullets:
            items = "".join(f'<li style="margin:0 0 6px;">{b}</li>' for b in bullets)
            blocks.append(f'<ul style="margin:0 0 14px;padding-left:20px;">{items}</ul>')
            bullets.clear()

    def linkify(text: str) -> str:
        return _URL_RE.sub(lambda m: f'<a href="{m.group(0)}" style="color:#256349;">{m.group(0)}</a>', text)

    for raw in body.split("\n"):
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            flush_bullets()
            continue
        if stripped.startswith("•"):
            bullets.append(linkify(html_lib.escape(stripped.lstrip("• ").strip())))
            continue
        flush_bullets()
        button = _CONSOLE_LINK_RE.match(stripped)
        if button:
            label = "Open in JADE HR"
            blocks.append(
                f'<p style="margin:18px 0;"><a href="{html_lib.escape(button.group(2))}" '
                'style="display:inline-block;background:#16302A;color:#EFE9DA;text-decoration:none;'
                f'padding:10px 18px;border-radius:2px;font-weight:600;font-size:14px;">{html_lib.escape(label)}</a></p>'
            )
            continue
        indent = ' style="margin:0 0 4px;padding-left:14px;color:#444;"' if raw.startswith("  ") else ' style="margin:0 0 10px;"'
        blocks.append(f"<p{indent}>{linkify(html_lib.escape(stripped))}</p>")
    flush_bullets()

    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#EFE9DA;">
<div style="max-width:600px;margin:0 auto;padding:24px 12px;font-family:Arial,Helvetica,sans-serif;">
  <div style="background:#16302A;padding:16px 24px;">
    <span style="font-family:Georgia,serif;font-size:20px;color:#EFE9DA;letter-spacing:0.03em;">JADE HR</span>
    <span style="font-size:10px;color:rgba(239,233,218,0.65);letter-spacing:0.18em;text-transform:uppercase;margin-left:10px;">JADE Lifestyles India</span>
  </div>
  <div style="background:#ffffff;padding:24px;border:1px solid #e2dccb;border-top:0;font-size:14px;line-height:1.6;color:#1B1B18;">
    <p style="margin:0 0 16px;font-family:Georgia,serif;font-size:17px;color:#16302A;">{html_lib.escape(subject)}</p>
    {"".join(blocks)}
  </div>
  <p style="font-size:11px;color:#777;text-align:center;margin:14px 0 0;">Sent automatically by the JADE HR console. For questions, write to team.hr@jadecouture.com.</p>
</div></body></html>"""


def _resend_headers() -> dict:
    return {
        "Authorization": f"Bearer {RESEND_API_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        # Resend's edge sits behind Cloudflare, which blocks the default
        # "Python-urllib/x.y" User-Agent as a bot signature (Cloudflare
        # error 1010) — every send silently 403'd until this was added.
        "User-Agent": "JADE-HR/1.0 (+https://jade-hr.vercel.app)",
    }


def fetch_delivery_status(provider_id: str) -> tuple[str | None, str | None]:
    """Resend's own view of a sent email: (last_event, error). last_event is
    e.g. "delivered", "bounced", "complained", "delivery_delayed", "sent"."""
    if provider_id.startswith("gmail:"):
        return "sent", None  # Gmail accepted it; the Gmail API reports no delivered/bounced events
    if not RESEND_API_KEY:
        return None, "not_configured"
    req = urllib.request.Request(f"{RESEND_API_URL}/{provider_id}", headers=_resend_headers(), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read() or b"{}")
        return data.get("last_event"), None
    except urllib.error.HTTPError as e:
        return None, f"http_{e.code}:{e.read().decode(errors='replace')[:200]}"
    except Exception as e:
        return None, f"exception:{e}"


def notify_leave_submitted(
    employee_name: str, leave_type: str, start_date: str, end_date: str, reason: str,
    approver_emails: set[str], hr_email: str,
) -> None:
    """approver_emails holds the employee's Leave Approver plus every manager
    up their reporting chain — all get notified."""
    subject = f"Leave request from {employee_name} ({start_date} to {end_date})"
    body = (
        f"{employee_name} has submitted a {leave_type} leave request for {start_date} to {end_date}.\n\n"
        f"Reason: {reason}\n\n"
        f"Review it in the JADE HR console: https://jade-hr.vercel.app/employee\n"
    )
    for recipient in {*approver_emails, hr_email}:
        if recipient:
            send_email(recipient, subject, body, kind="leave_submitted")


def notify_leave_approved(employee_email: str, employee_name: str, leave_type: str, start_date: str, end_date: str) -> None:
    if not employee_email:
        log_attempt("leave_resolved", "", f"Leave approved for {employee_name}", "skipped", "employee_has_no_email")
        return
    subject = "Your leave request has been approved"
    body = (
        f"Hi {employee_name},\n\n"
        f"Your {leave_type} leave request for {start_date} to {end_date} has been approved.\n"
    )
    send_email(employee_email, subject, body, kind="leave_resolved")


def notify_leave_rejected(
    employee_email: str, employee_name: str, leave_type: str, start_date: str, end_date: str, admin_note: str,
) -> None:
    if not employee_email:
        log_attempt("leave_resolved", "", f"Leave rejected for {employee_name}", "skipped", "employee_has_no_email")
        return
    subject = "Your leave request was not approved"
    body = (
        f"Hi {employee_name},\n\n"
        f"Your {leave_type} leave request for {start_date} to {end_date} was not approved.\n"
        + (f"\nNote from your approver: {admin_note}\n" if admin_note else "")
        + "\nYou can view it in the JADE HR console: https://jade-hr.vercel.app/employee\n"
    )
    send_email(employee_email, subject, body, kind="leave_resolved")


def notify_new_joiner(employee: dict, recipients: list[str]) -> None:
    """HR meeting 25 Sept 2026: fires when a joining date is first set (or
    changed) on an employee, to whichever recipients HR has picked on the
    New Joiner Email tab (Policy console) — so credential setup (OMS login,
    HRMS) starts without HR having to remember to ask for it by hand."""
    # The HR-picked list (Leave Policy → New Joiner Email) was never filled
    # in, so this email went to nobody at all. Fall back to the HR inbox
    # until HR picks recipients, rather than silently dropping it.
    recipients = [r for r in recipients if r] or [HR_NOTIFY_EMAIL]
    name = f"{employee.get('first_name', '')} {employee.get('last_name') or ''}".strip()
    subject = f"New joiner — set up credentials for {name}"
    body = (
        f"{name} ({employee.get('employee_code', '')}) is joining on {employee.get('date_of_joining', '')}.\n\n"
        f"Department: {employee.get('department', '') or '—'}\n"
        f"Location: {employee.get('location', '') or '—'}\n\n"
        f"Please set up their OMS login and HRMS access ahead of the joining date.\n"
    )
    for recipient in recipients:
        if recipient:
            send_email(recipient, subject, body, kind="new_joiner")


def notify_late_digest(
    date_iso: str, late_employees: list[dict], hr_email: str, extra_recipients: list[str] | None = None,
    include_report_link: bool = True,
) -> tuple[bool, str | None]:
    """One daily digest email listing everyone who clocked in late on
    date_iso. Called once per recipient group by routers/payroll.py's
    late_digest endpoint: once for HR with the full company-wide list
    (`hr_email`), and once per reporting manager with only their own
    reportees' entries (see _reporting_manager_emails) — managers get
    include_report_link=False since the linked report is an HR-admin page
    they may not have (or need) access to. `late_employees` is a list of
    {name, employee_code, location, time} dicts (time already IST-formatted
    by the caller). Sends nothing — and returns (False, "empty_list"/
    "no_recipient") — when the list is empty or there's no recipient at all,
    so nobody gets an empty "0 late today" email. Duplicate recipients (e.g.
    a manager who is also the HR contact) are only emailed once."""
    recipients = list(dict.fromkeys(r for r in [hr_email, *(extra_recipients or [])] if r))
    if not recipients:
        return False, "no_recipient"
    if not late_employees:
        return False, "empty_list"
    n = len(late_employees)
    lines = [
        f"{n} employee{'s' if n != 1 else ''} clocked in late on {date_iso}:",
        "",
    ]
    for e in late_employees:
        location = f" — {e['location']}" if e.get("location") else ""
        lines.append(f"  • {e.get('name', '')} ({e.get('employee_code', '')}){location}: in at {e.get('time', '—')}")
    lines += [
        "",
        "On-time cutoff is 10:00 AM for the standard shift (later for a later time slot), with the Daily "
        "Tolerance/Extended Buffer bands through 10:20 AM carrying no deduction — extended further to 11 AM / "
        "noon if they stayed back late the previous evening.",
    ]
    if include_report_link:
        lines.append("Full attendance sheet: https://jade-hr.vercel.app/admin/reports/attendance")
    subject = f"Late arrivals — {date_iso} ({n})"
    body = "\n".join(lines)
    sent_ok = False
    last_error: str | None = None
    for recipient in recipients:
        ok, err = send_email_detailed(recipient, subject, body, kind="late_digest")
        sent_ok = sent_ok or ok
        if err:
            last_error = err
    return sent_ok, (None if sent_ok else last_error)


_CLOCK_SECTION_LABELS = {
    "aip": ("Active AIPs", lambda r: f"AIP ends {r['end_date']}"),
    "probation": ("Probation Ending", lambda r: f"probation completes {r['probation_completion_date']}"),
    "notice": ("On Notice", lambda r: f"exits {r['scheduled_exit_date']}"),
}


def _days_label(days: int) -> str:
    if days < 0:
        return f"{abs(days)}d overdue"
    if days == 0:
        return "today"
    if days == 1:
        return "tomorrow"
    return f"in {days}d"


def notify_clocks_digest(
    date_iso: str, sections: dict[str, list[dict]], recipient: str, include_report_link: bool = True,
) -> tuple[bool, str | None]:
    """Digest email for AIP/Probation/Notice clocks that have entered the
    red/amber urgency zone (see routers.clocks.clocks_digest) — the same
    HR-plus-per-manager split as notify_late_digest above. `sections` is
    {"aip": [...], "probation": [...], "notice": [...]}, each row carrying
    name/employee_code/location/days_remaining plus its own date field.
    Sends nothing — (False, "empty_list"/"no_recipient") — when every section
    is empty or there's no recipient, so nobody gets a "nothing due" email."""
    if not recipient:
        return False, "no_recipient"
    total = sum(len(rows) for rows in sections.values())
    if total == 0:
        return False, "empty_list"
    lines = [f"{total} HR clock{'s' if total != 1 else ''} due soon or overdue as of {date_iso}:", ""]
    for key, (title, detail) in _CLOCK_SECTION_LABELS.items():
        rows = sections.get(key) or []
        if not rows:
            continue
        lines.append(f"{title} ({len(rows)}):")
        for r in rows:
            location = f" — {r['location']}" if r.get("location") else ""
            lines.append(
                f"  • {r.get('name', '')} ({r.get('employee_code', '')}){location}: "
                f"{detail(r)} ({_days_label(r['days_remaining'])})"
            )
        lines.append("")
    if include_report_link:
        lines.append("Full view: https://jade-hr.vercel.app/admin/dashboard")
    subject = f"HR clocks due — {date_iso} ({total})"
    return send_email_detailed(recipient, subject, "\n".join(lines).rstrip(), kind="clocks_digest")


def notify_absence_submitted(
    employee_name: str, department: str, start_date: str, end_date: str,
    number_of_days: float, details: str, approver_email: str, hr_email: str,
) -> None:
    subject = f"Work absence request from {employee_name} ({start_date} to {end_date})"
    body = (
        f"{employee_name} ({department}) has submitted a work-related absence request for "
        f"{start_date} to {end_date} ({number_of_days} day{'s' if number_of_days != 1 else ''}).\n\n"
        f"Details: {details}\n\n"
        f"Review it in the JADE HR console: https://jade-hr.vercel.app/admin/work-absence\n"
    )
    for recipient in {approver_email, hr_email}:
        if recipient:
            send_email(recipient, subject, body, kind="absence_submitted")


def notify_onboarding_submitted(submission: dict, hr_email: str) -> None:
    if not hr_email:
        return
    full_name = submission.get("full_name") or "Someone"
    subject = f"New onboarding submission — {full_name}"

    docs = []
    if submission.get("aadhar_front_path"):
        docs.append("Aadhar (front)")
    if submission.get("aadhar_back_path"):
        docs.append("Aadhar (back)")
    if submission.get("pan_card_path"):
        docs.append("PAN card")
    if submission.get("photo_path"):
        docs.append("Photo")
    if submission.get("resume_path"):
        docs.append("Resume")
    slip_count = len(submission.get("salary_slip_paths") or [])
    if slip_count:
        docs.append(f"{slip_count} salary slip{'s' if slip_count != 1 else ''}")

    lines = [
        f"{full_name} has submitted the new-joinee details form. Full details below:",
        "",
        "Personal Details",
        f"  Full Name: {submission.get('full_name', '')}",
        f"  Date of Birth: {submission.get('date_of_birth') or ''}",
        f"  Mobile: {submission.get('mobile', '')}",
        f"  Emergency Contact No: {submission.get('emergency_contact_no', '')}",
        f"  Email: {submission.get('email', '')}",
        "",
        "Permanent Address",
        f"  {submission.get('address_line1', '')}",
        f"  {submission.get('address_line2', '')}",
        f"  {submission.get('address_line3', '')}",
        f"  {submission.get('address_line4', '')}",
        "",
        "Employment Details",
        f"  Date of Joining: {submission.get('date_of_joining') or ''}",
        f"  Fresher: {'Yes' if submission.get('is_fresher') else 'No'}",
        "",
        "Bank Account Information",
        f"  Bank Name and Branch: {submission.get('bank_name', '')}",
        f"  Bank Account No: {submission.get('bank_account_no', '')}",
        f"  Bank IFSC Code: {submission.get('bank_ifsc', '')}",
        "",
        "Document Upload",
        f"  Aadhar Card No: {submission.get('aadhar_no', '')}",
        f"  PAN Card No: {submission.get('pan_no', '')}",
        f"  Documents attached: {', '.join(docs) if docs else 'None'}",
        f"  Date of Offer Letter: {submission.get('date_of_offer_letter') or ''}",
        "",
        "Job Designation",
        f"  Designation: {submission.get('designation', '')}",
        f"  Department: {submission.get('department', '')}",
        f"  KRA in Detail: {submission.get('kra', '')}",
        f"  Requires Personal Email: {'Yes' if submission.get('requires_personal_email') else 'No'}",
        f"  Requires Independent OMS Login: {'Yes' if submission.get('requires_oms_login') else 'No'}",
        "",
        "Workplace & Schedule",
        f"  Place of Work: {submission.get('place_of_work', '')}",
        f"  Timings + Days: {submission.get('timings_and_days', '')}",
        "",
        "Review it in the JADE HR console: https://jade-hr.vercel.app/admin/onboarding",
    ]
    send_email(hr_email, subject, "\n".join(lines), kind="onboarding_submitted")


def notify_absence_resolved(
    employee_email: str, employee_name: str, status: str, start_date: str, end_date: str, admin_note: str,
) -> None:
    if not employee_email:
        return
    subject = f"Your work absence request has been {status}"
    body = (
        f"Hi {employee_name},\n\n"
        f"Your work-related absence request for {start_date} to {end_date} has been {status}.\n"
        + (f"\nNote: {admin_note}\n" if admin_note else "")
    )
    send_email(employee_email, subject, body, kind="absence_resolved")


def notify_loan_submitted(employee_name: str, department: str, amount: float, reason: str, hr_email: str) -> None:
    if not hr_email:
        return
    subject = f"Loan request from {employee_name} (₹{amount:,.0f})"
    body = (
        f"{employee_name} ({department}) has requested a loan/salary advance of ₹{amount:,.0f}.\n\n"
        f"Reason: {reason}\n\n"
        f"Review it in the JADE HR console: https://jade-hr.vercel.app/admin/loans\n"
    )
    send_email(hr_email, subject, body, kind="loan_submitted")


def notify_loan_resolved(
    employee_email: str, employee_name: str, status: str, amount: float, admin_note: str,
) -> None:
    if not employee_email:
        return
    subject = f"Your loan request has been {status}"
    body = (
        f"Hi {employee_name},\n\n"
        f"Your loan/salary advance request for ₹{amount:,.0f} has been {status}.\n"
        + (f"\nNote: {admin_note}\n" if admin_note else "")
    )
    send_email(employee_email, subject, body, kind="loan_resolved")


def notify_salary_hold(holds: list[dict], recipients: list[str]) -> tuple[bool, str | None]:
    """One alert listing everyone newly put on salary hold for a run of more
    than 5 consecutive unapproved absent days (see routers/payroll.py's
    absence_hold_scan). Goes to Accounts (Rushikesh) and the HR team
    together, since both act on it. Sends nothing when nobody is newly held,
    so there's no daily "0 today" noise."""
    recipients = list(dict.fromkeys(r for r in recipients if r))
    if not recipients:
        return False, "no_recipient"
    if not holds:
        return False, "empty_list"
    n = len(holds)
    lines = [
        f"{n} employee{'s' if n != 1 else ''} placed on SALARY HOLD for unapproved absence:",
        "",
    ]
    for h in holds:
        lines.append(
            f"  • {h['name']} ({h['employee_code']}) — {h['days']} consecutive unapproved days, "
            f"{h['start']} to {h['end']}"
        )
    lines += [
        "",
        "Company policy: more than 5 continuous days of absence without approved leave puts salary on hold.",
        "The hold stays until HR/Accounts clears it on the employee's record — it does not lift automatically "
        "when they return to work.",
        "",
        "Employee records: https://jade-hr.vercel.app/admin/employees",
    ]
    subject = f"Salary hold — unapproved absence ({n})"
    body = "\n".join(lines)
    sent_ok, last_error = False, None
    for recipient in recipients:
        ok, err = send_email_detailed(recipient, subject, body, kind="salary_hold")
        sent_ok = sent_ok or ok
        if err:
            last_error = err
    return sent_ok, (None if sent_ok else last_error)


# Systems a leaver may still have a login to. HR works through this list and
# ticks the "Email / OMS / TDS Login Deactivation" item on the exit checklist.
# Edit here when a system is added or retired.
ACCESS_SYSTEMS = [
    "Company email and shared Drive folders",
    "JADE HR console (employee and admin logins)",
    "OMS and TDS",
    "TTS (time tracking)",
    "PR & Marketing dashboard (Team and Accounts, Remove account)",
    "JADE Intelligence dashboard",
    "Careers console",
    "Zoho (CRM and Analytics)",
    "SmartOffice biometric enrolment",
    "Shopify staff account",
    "Social and ad accounts (Instagram, Meta Ads, Pinterest)",
]


def access_revocation_text(stage: str, employee_name: str, employee_code: str, last_working_day: str) -> tuple[str, str]:
    """Subject and body for the leaver access-revocation notice. stage is
    "notice" (exit started, access ends on the last working day) or "left"
    (marked as exited, revoke now). Pure function so it is easy to test."""
    systems = "\n".join(f"  [ ] {x}" for x in ACCESS_SYSTEMS)
    who = f"{employee_name} ({employee_code})"
    if stage == "left":
        subject = f"Action needed: revoke system access for {who}, who has left JADE"
        lead = f"{who} has left JADE (last working day {last_working_day}). Their access to other systems must be revoked now."
    else:
        subject = f"Action needed: revoke system access for {who} on {last_working_day}"
        lead = f"{who} is leaving JADE. Their last working day is {last_working_day}. Access to other systems must be revoked by then."
    body = (
        f"{lead}\n\n"
        f"Check each system and remove or disable their login where they have one:\n{systems}\n\n"
        f"When done, tick \"Email / OMS / TDS Login Deactivation\" and the IT sign-off on their exit checklist: "
        f"https://jade-hr.vercel.app/admin/exit\n"
    )
    return subject, body


def access_revocation_already_sent(employee_code: str, stage: str) -> bool:
    """True if a leaver access email for this person and stage is already in
    hr_email_log (sent or skipped), so repeat edits do not re-send it."""
    try:
        from database import supabase  # lazy, same reason as log_attempt

        marker = "has left JADE" if stage == "left" else "revoke system access"
        rows = (
            supabase.table("hr_email_log").select("id").eq("kind", f"access_revocation_{stage}")
            .ilike("subject", f"%({employee_code})%").ilike("subject", f"%{marker}%").limit(1).execute().data
        )
        return bool(rows)
    except Exception:
        return False


def notify_roster_leavers(people: list[tuple[str, str]], hr_email: str) -> bool:
    """One email listing everyone the biometric roster just marked as no
    longer working (or removed), with the systems to revoke. One email per
    sync run, however many people, so a clean-up night cannot flood HR."""
    if not hr_email or not people:
        return False
    n = len(people)
    names = "\n".join(f"  - {name} ({code})" for name, code in people)
    systems = "\n".join(f"  [ ] {x}" for x in ACCESS_SYSTEMS)
    subject = f"Action needed: revoke system access for {n} {'person' if n == 1 else 'people'} no longer on the roster"
    body = (
        f"The biometric roster sync found {n} {'person' if n == 1 else 'people'} no longer working at JADE:\n\n{names}\n\n"
        f"Check each system and remove or disable their login where they have one:\n{systems}\n\n"
        f"If someone here has not actually left, tell HR so the roster can be corrected.\n"
    )
    ok, _ = send_email_detailed(
        hr_email, subject, body, kind="access_revocation_roster",
        cc=[IT_NOTIFY_EMAIL] if IT_NOTIFY_EMAIL else None,
    )
    return ok


def notify_access_revocation(
    employee_name: str, employee_code: str, last_working_day: str, stage: str, hr_email: str,
) -> bool:
    if not hr_email:
        return False
    subject, body = access_revocation_text(stage, employee_name, employee_code, last_working_day)
    ok, _ = send_email_detailed(
        hr_email, subject, body, kind=f"access_revocation_{stage}",
        cc=[IT_NOTIFY_EMAIL] if IT_NOTIFY_EMAIL else None,
    )
    return ok


def notify_exit_signoff_request(
    signer_email: str, signer_name: str, employee_name: str, employee_code: str,
    last_working_day: str, rows: list[str], link: str = "",
) -> bool:
    """Same-day request to one sign-off owner: the clearance rows on a new exit
    that are theirs to sign. They also pop up on the owner's JADE HR dashboard."""
    if not signer_email:
        return False
    listed = "\n".join(f"  - {r}" for r in rows)
    subject = f"Exit clearance sign-off needed — {employee_name} ({employee_code})"
    body = (
        f"Dear {signer_name or 'colleague'},\n\n"
        f"An exit has been initiated for {employee_name} ({employee_code}); last working day {last_working_day}.\n\n"
        f"Your sign-off is needed on:\n{listed}\n\n"
        f"Open this link, tick the box and press Sign off. No login or typing needed:\n{link or 'https://jade-hr.vercel.app/admin'}\n\n"
        f"(It also appears as a pop-up on your JADE HR dashboard.)\n"
    )
    return bool(send_email(signer_email, subject, body, kind="exit_signoff_request"))


def notify_exit_initiated(
    employee_name: str, employee_code: str, resignation_date: str, last_working_day: str, hr_email: str,
) -> None:
    if not hr_email:
        return
    subject = f"Exit process started — {employee_name} ({employee_code})"
    body = (
        f"An exit has been initiated for {employee_name} ({employee_code}).\n\n"
        f"Resignation date: {resignation_date}\n"
        f"Last working day: {last_working_day}\n\n"
        f"Track departmental clearance and the exit interview in the JADE HR console: "
        f"https://jade-hr.vercel.app/admin/exit\n\n"
        f"Access to other systems (email, OMS, TDS, PR dashboard and others) must be revoked by the last working day. "
        f"A separate action email lists each system.\n"
    )
    send_email(hr_email, subject, body, kind="exit_initiated")


def notify_manager_disputes_filed(manager_email: str, manager_name: str, employee_name: str, employee_code: str, lines: list[str]) -> tuple[bool, str | None]:
    """One mail to a reporting manager listing attendance disputes HR filed for someone on their team, with the sign-in link."""
    first = (manager_name or "").split(" ")[0] or "there"
    body = (
        f"Hi {first},\n\n"
        f"HR has filed {len(lines)} attendance dispute{'s' if len(lines) != 1 else ''} for {employee_name} ({employee_code}), "
        "from the manual register, for your approval:\n\n"
        + "\n".join(f"  • {l}" for l in lines)
        + "\n\nPlease review and approve or reject each one:\n"
        "Review disputes: https://jade-hr.vercel.app/employee/team-disputes\n\n"
        "Days from a pay cycle that has already closed are paid as an arrear in the next payroll, not added to the closed month.\n"
    )
    return send_email_detailed(manager_email, f"Attendance disputes to approve: {employee_name}", body, kind="dispute_for_approval")

