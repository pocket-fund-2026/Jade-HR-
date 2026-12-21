import html
import json
import os
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

import email_service
from auth import require_permission
from database import maybe_single_data, supabase
from letter_email import HR_CONTACT, build_letter_email_html
from models import (
    ReorderIn,
    LetterBodyEdit,
    LetterClauseIn,
    LetterEmailRequest,
    LetterGenerateRequest,
    LetterTemplateCreate,
    LetterTemplateUpdate,
)

router = APIRouter(prefix="/api/letters", tags=["letters"])

TOKEN_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
CLAUSES_TOKEN_RE = re.compile(r"\{\{\s*clauses\s*\}\}")
SLUG_RE = re.compile(r"[^a-z0-9]+")

DEFAULT_NEW_TEMPLATE_BODY = """\
<p class="lt-dateline"><span>Mumbai</span><span><strong>{{letter_date}}</strong></span></p>
<div class="lt-to"><span class="lt-label">To</span><strong>{{employee_name}}</strong><br>{{designation}}, {{department}}</div>
<p class="lt-subject">Subject of the letter</p>
<p>Dear {{employee_name}},</p>
<p>[Letter body goes here.]</p>
<div class="lt-sign"><p>Yours sincerely,<br>For <strong>{{company_name}}</strong></p><div class="lt-sign-space"></div><p><span class="lt-sign-name"><strong>{{signatory_name}}</strong></span><br><span class="lt-sign-meta">{{signatory_title}}</span></p></div>
"""


CLAUSES_TOKEN = "clauses"
SIGN_BLOCK_MARKER = '<div class="lt-sign"'
MAX_CLAUSES = 30


def render_clauses(clauses: list[dict]) -> str:
    """Per-person clauses as one numbered 'Additional Terms' block. Titles and
    bodies are plain text from HR, so they are escaped; blank clauses drop out."""
    items = []
    for c in clauses or []:
        title = html.escape((c.get("title") or "").strip())
        body = html.escape((c.get("body") or "").strip()).replace("\n", "<br>")
        if not body and not title:
            continue
        lead = f"<strong>{title}.</strong> " if title and body else (f"<strong>{title}</strong>" if title else "")
        items.append(f"<li>{lead}{body}</li>")
    if not items:
        return ""
    return '<div class="lt-clauses"><p class="lt-clauses-h">Additional Terms</p><ol>' + "".join(items) + "</ol></div>"


def place_clauses(body: str, clauses_html: str) -> str:
    """Put the clauses where the template says ({{clauses}}); templates without
    that token (all the stock ones) get them just above the signature block."""
    if CLAUSES_TOKEN_RE.search(body):
        return CLAUSES_TOKEN_RE.sub(lambda _m: clauses_html, body)
    if not clauses_html:
        return body
    idx = body.find(SIGN_BLOCK_MARKER)
    if idx == -1:
        return body + clauses_html
    return body[:idx] + clauses_html + body[idx:]


def _clean_clauses(clauses: list[LetterClauseIn]) -> list[dict]:
    out = [{"title": c.title.strip(), "body": c.body.strip()} for c in clauses if c.title.strip() or c.body.strip()]
    if len(out) > MAX_CLAUSES:
        raise HTTPException(status_code=400, detail=f"At most {MAX_CLAUSES} clauses per letter")
    return out


def _slugify(title: str) -> str:
    return SLUG_RE.sub("_", title.strip().lower()).strip("_") or "letter"


def _tokens_in(body: str) -> list[str]:
    """Unique {{token}} names in the order they first appear, so the
    generate form can be laid out in the same order as the letter reads."""
    seen: list[str] = []
    for match in TOKEN_RE.finditer(body):
        # "clauses" is filled from the clause picker, not a typed form field.
        if match.group(1) not in seen and match.group(1) != CLAUSES_TOKEN:
            seen.append(match.group(1))
    return seen


# Form fields HR types one item per line; each line is escaped and wrapped
# into list/paragraph markup here (mirrors MULTILINE_TOKENS in Letters.jsx,
# which does the same for the live preview). Previously the browser sent
# these pre-wrapped and _substitute escaped the markup, so the SAVED copy of
# every offer/termination/warning letter showed literal "<ol><li>" text.
MULTILINE_TOKENS = {"kras": "numbered", "termination_reasons": "bullets", "warning_body": "paragraphs"}


def _wrap_multiline(text: str, mode: str) -> str:
    lines = [html.escape(line.strip()) for line in (text or "").split("\n") if line.strip()]
    if not lines:
        return ""
    if mode == "numbered":
        return "<ol>" + "".join(f"<li>{line}</li>" for line in lines) + "</ol>"
    if mode == "bullets":
        return "<ul>" + "".join(f"<li>{line}</li>" for line in lines) + "</ul>"
    return "".join(f"<p>{line}</p>" for line in lines)


def _substitute(body: str, field_values: dict[str, str], trusted_html_keys: frozenset[str] = frozenset()) -> str:
    # field_values come from the generate form (any letters.generate user) and are
    # spliced into template HTML that's later rendered with dangerouslySetInnerHTML,
    # so they must be escaped — the template body itself is trusted (letters.manage only).
    # trusted_html_keys is for server-built values only (e.g. late_policy's month list).
    def value(m: re.Match) -> str:
        key = m.group(1)
        raw = field_values.get(key, "") or ""
        if key in trusted_html_keys:
            return raw
        if key in MULTILINE_TOKENS:
            return _wrap_multiline(raw, MULTILINE_TOKENS[key])
        return html.escape(raw)

    return TOKEN_RE.sub(value, body)


@router.get("/templates")
def list_templates(user: dict = Depends(require_permission("letters.generate", "letters.manage"))):
    resp = supabase.table("hr_letter_templates").select("*").order("letter_type").execute()
    return [{**row, "tokens": _tokens_in(row["body"])} for row in resp.data]


@router.get("/templates/{letter_type}")
def get_template(letter_type: str, user: dict = Depends(require_permission("letters.generate", "letters.manage"))):
    resp = supabase.table("hr_letter_templates").select("*").eq("letter_type", letter_type).maybe_single().execute()
    data = maybe_single_data(resp)
    if not data:
        raise HTTPException(status_code=404, detail="Unknown letter type")
    return {**data, "tokens": _tokens_in(data["body"])}


@router.post("/templates")
def create_template(body: LetterTemplateCreate, user: dict = Depends(require_permission("letters.manage"))):
    letter_type = body.letter_type.strip() if body.letter_type else _slugify(body.title)
    letter_type = _slugify(letter_type)  # normalize even an explicitly-given key
    row = {
        "letter_type": letter_type,
        "title": body.title,
        "body": body.body.strip() or DEFAULT_NEW_TEMPLATE_BODY,
        "updated_by": user["id"],
    }
    existing = supabase.table("hr_letter_templates").select("letter_type").eq("letter_type", letter_type).execute()
    if existing.data:
        raise HTTPException(status_code=409, detail=f"A template with key '{letter_type}' already exists")
    inserted = supabase.table("hr_letter_templates").insert(row).execute()
    return {**inserted.data[0], "tokens": _tokens_in(inserted.data[0]["body"])}


@router.put("/templates/{letter_type}")
def update_template(
    letter_type: str, body: LetterTemplateUpdate, user: dict = Depends(require_permission("letters.manage"))
):
    fields = {
        "title": body.title,
        "body": body.body,
        "updated_by": user["id"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if body.field_order is not None:
        # Keep only real keys, once each, so a stale or hand-made list can't store junk.
        fields["field_order"] = [k for i, k in enumerate(body.field_order) if k in _tokens_in(body.body) and k not in body.field_order[:i]]
    resp = supabase.table("hr_letter_templates").update(fields).eq("letter_type", letter_type).execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Unknown letter type")
    return {**resp.data[0], "tokens": _tokens_in(resp.data[0]["body"])}


@router.delete("/templates/{letter_type}")
def delete_template(letter_type: str, user: dict = Depends(require_permission("letters.manage"))):
    resp = supabase.table("hr_letter_templates").delete().eq("letter_type", letter_type).execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Unknown letter type")
    return {"ok": True}


# ── Clause library ──────────────────────────────────────────────────────────
# Reusable clauses HR can attach to a letter per person. letter_type NULL = offered
# on every letter. Stored in hr_letter_clauses (sql/079); if that table has not
# been applied yet the library is simply empty and one-off clauses still work.


CONDITION_OPS = {"eq", "neq", "in", "contains", "gt", "gte", "lt", "lte"}


def _num(text):
    try:
        return float(str(text).replace(",", "").strip())
    except ValueError:
        return None


def condition_matches(cond: dict, values: dict) -> bool:
    """One rule against the letter's form values. Text is compared trimmed and
    case-insensitive; gt/gte/lt/lte compare numbers (commas ignored). A blank
    or missing field never matches, so nothing is attached by accident."""
    actual = str(values.get(cond.get("field", ""), "") or "").strip()
    if not actual:
        return False
    op, want = cond.get("op"), str(cond.get("value", "") or "").strip()
    a, w = actual.lower(), want.lower()
    if op == "eq":
        return a == w
    if op == "neq":
        return a != w
    if op == "in":
        return a in {x.strip().lower() for x in want.split(",") if x.strip()}
    if op == "contains":
        return w in a
    if op in ("gt", "gte", "lt", "lte"):
        x, y = _num(actual), _num(want)
        if x is None or y is None:
            return False
        return {"gt": x > y, "gte": x >= y, "lt": x < y, "lte": x <= y}[op]
    return False


def clause_applies(conditions: list[dict] | None, values: dict) -> bool:
    """True when the clause has rules and every one matches. No rules = not conditional."""
    return bool(conditions) and all(condition_matches(c, values) for c in conditions)


def _clean_conditions(conditions) -> list[dict]:
    out = []
    for c in conditions or []:
        field, op = c.field.strip(), c.op.strip()
        if not field:
            continue
        if op not in CONDITION_OPS:
            raise HTTPException(status_code=400, detail=f"Unknown condition '{op}'")
        out.append({"field": field, "op": op, "value": c.value.strip()})
    return out


def _clause_table():
    return supabase.table("hr_letter_clauses")


@router.get("/clauses")
def list_clauses(
    letter_type: str | None = Query(default=None),
    user: dict = Depends(require_permission("letters.generate", "letters.manage")),
):
    try:
        rows = _clause_table().select("*").eq("is_active", True).order("sort_order").order("title").execute().data or []
    except Exception:
        return []
    if letter_type:
        rows = [r for r in rows if r.get("letter_type") in (None, letter_type)]
    return rows


@router.post("/clauses")
def create_clause(body: LetterClauseIn, user: dict = Depends(require_permission("letters.manage"))):
    if not body.title.strip() or not body.body.strip():
        raise HTTPException(status_code=400, detail="A clause needs a title and text")
    row = {
        "letter_type": body.letter_type or None,
        "title": body.title.strip(),
        "body": body.body.strip(),
        "default_on": body.default_on,
        "sort_order": body.sort_order,
        "updated_by": user["id"],
    }
    # Only sent when used, so plain clauses keep saving before sql/083 is applied.
    if body.conditions:
        row["conditions"] = _clean_conditions(body.conditions)
    try:
        return _clause_table().insert(row).execute().data[0]
    except Exception:
        raise HTTPException(status_code=503, detail="The clause library is not set up yet (run sql/079_letter_clauses.sql)")


@router.put("/clauses/reorder")
def reorder_clauses(body: ReorderIn, user: dict = Depends(require_permission("letters.manage"))):
    """Drag-and-drop order of the clause library: position in `ids` becomes sort_order."""
    for position, clause_id in enumerate(body.ids):
        _clause_table().update({"sort_order": position}).eq("id", clause_id).execute()
    return {"ok": True, "count": len(body.ids)}


@router.put("/clauses/{clause_id}")
def update_clause(clause_id: str, body: LetterClauseIn, user: dict = Depends(require_permission("letters.manage"))):
    fields = {
            "letter_type": body.letter_type or None,
            "title": body.title.strip(),
            "body": body.body.strip(),
            "default_on": body.default_on,
            "sort_order": body.sort_order,
            "updated_by": user["id"],
            "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    conditions = _clean_conditions(body.conditions)
    try:
        resp = _clause_table().update({**fields, "conditions": conditions}).eq("id", clause_id).execute()
    except Exception:
        if conditions:
            raise HTTPException(status_code=503, detail="Conditions need sql/083_letter_clause_conditions.sql applied first")
        # sql/083 not applied yet and nothing to store: save the rest as before.
        resp = _clause_table().update(fields).eq("id", clause_id).execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Clause not found")
    return resp.data[0]


@router.delete("/clauses/{clause_id}")
def delete_clause(clause_id: str, user: dict = Depends(require_permission("letters.manage"))):
    # Soft delete: issued letters keep their own copy of the text either way.
    resp = _clause_table().update({"is_active": False}).eq("id", clause_id).execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Clause not found")
    return {"ok": True}


# Letters are HR-authored HTML that is later shown to candidates (sign page, email, PDF) via dangerouslySetInnerHTML.
# An allowlist parser (linear time, no regex): only known formatting tags/attributes survive, every value is re-escaped,
# links and images are limited to safe schemes. The previous regex blacklist was bypassable (<img/onerror=...>, entity-
# encoded javascript:) and could take 10-40 s on crafted input (ReDoS).
from html import escape as _esc
from html.parser import HTMLParser

MAX_LETTER_HTML = 400_000
_ALLOWED_TAGS = {
    "p", "br", "div", "span", "b", "strong", "i", "em", "u", "s", "sub", "sup", "small", "h1", "h2", "h3", "h4", "h5", "h6",
    "ul", "ol", "li", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "colgroup", "col", "caption", "blockquote", "hr",
    "a", "img", "font", "pre", "code",
}
_VOID = {"br", "hr", "img", "col"}
_DROP_WITH_CONTENT = {"script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "math", "textarea", "title"}
_ALLOWED_ATTRS = {"class", "style", "href", "src", "alt", "title", "colspan", "rowspan", "width", "height", "align", "valign",
                  "target", "rel", "color", "size", "face", "border", "cellpadding", "cellspacing"}
_SAFE_URL_PREFIX = ("http://", "https://", "mailto:", "tel:", "#", "/")
_DANGEROUS_STYLE = ("url(", "expression", "javascript:", "@import", "behavior", "-moz-binding")


def _safe_url(value: str, *, image: bool) -> bool:
    v = "".join(ch for ch in value.strip().lower() if ch not in "\t\r\n\x00")
    return v.startswith(_SAFE_URL_PREFIX) or (image and v.startswith("data:image/") and "svg" not in v.split(",", 1)[0])


class _Sanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _DROP_WITH_CONTENT:
            self._skip += 1
            return
        if self._skip or tag not in _ALLOWED_TAGS:
            return
        kept = []
        for name, value in attrs:
            name, value = (name or "").lower(), value or ""
            if name not in _ALLOWED_ATTRS:
                continue
            if name == "href" and not _safe_url(value, image=False):
                continue
            if name == "src" and not _safe_url(value, image=True):
                continue
            if name == "style" and any(bad in "".join(value.lower().split()) for bad in _DANGEROUS_STYLE):
                continue
            kept.append(f' {name}="{_esc(value, quote=True)}"')
        if tag == "a":
            kept.append(' rel="noopener noreferrer"')
        self.out.append(f"<{tag}{''.join(kept)}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in _DROP_WITH_CONTENT:
            self._skip = max(0, self._skip - 1)
            return
        if not self._skip and tag in _ALLOWED_TAGS and tag not in _VOID:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self._skip:
            self.out.append(_esc(data, quote=False))


def sanitize_letter_html(markup: str) -> str:
    if len(markup) > MAX_LETTER_HTML:
        raise HTTPException(status_code=413, detail="That letter is too long")
    parser = _Sanitizer()
    parser.feed(markup)
    parser.close()
    return "".join(parser.out)


DEFAULT_APPROVER = os.environ.get("OFFER_APPROVER_EMAIL") or "nimit.b@jadecouture.com"  # Head-HR; first signee unless HR picks someone else


def apply_signatory(body_html: str, name: str, title: str) -> str:
    """Rewrite the printed signatory block. An empty title keeps the existing one."""
    body_html = re.sub(r'(<span class="lt-sign-name"><strong>).*?(</strong></span>)', lambda m: m.group(1) + html.escape(name) + m.group(2), body_html, count=1, flags=re.S)
    if title:
        body_html = re.sub(r'(<span class="lt-sign-meta">).*?(</span>)', lambda m: m.group(1) + html.escape(title) + m.group(2), body_html, count=1, flags=re.S)
    return body_html


def _person_name(p: dict) -> str:
    return f"{p.get('first_name') or ''} {p.get('last_name') or ''}".strip()


def resolve_signatory(client, ref: str, default_email: str, *, explicit: bool = True) -> tuple[str, dict | None]:
    """Resolve the first signee from Team JADE to (email, employee row).

    `ref` is blank (default approver), a work email or an employee code. The
    employee row is the source of the printed name and title, never anything
    typed into the letter form. Inactive employees are never chosen: an
    explicit pick that is inactive is rejected; for the default approver the
    row is simply ignored. An email with no employee row at all (an external
    signee) returns (email, None)."""
    ref = (ref or "").strip()
    cols = "id,first_name,last_name,email,designation,is_active,employee_code"
    if ref and "@" not in ref:
        person = maybe_single_data(client.table("hr_employees").select(cols).eq("employee_code", ref).maybe_single().execute())
        if not person or not (person.get("email") or "").strip():
            raise HTTPException(status_code=400, detail=f"No employee with a work email found for ID {ref}")
        if person.get("is_active") is False:
            raise HTTPException(status_code=400, detail=f"{_person_name(person) or ref} is no longer an active employee and cannot sign")
        return person["email"].strip().lower(), person
    email = (ref or default_email).strip().lower()
    rows = client.table("hr_employees").select(cols).ilike("email", email.replace("%", "").replace("_", "\\_")).execute().data or []
    active = [r for r in rows if r.get("is_active") is not False]
    if active:
        return email, active[0]
    if rows and explicit and ref:
        raise HTTPException(status_code=400, detail=f"{_person_name(rows[0]) or email} is no longer an active employee and cannot sign")
    return email, None


@router.post("/generate")
def generate_letter(body: LetterGenerateRequest, user: dict = Depends(require_permission("letters.generate"))):
    resp = (
        supabase.table("hr_letter_templates")
        .select("body,title")
        .eq("letter_type", body.letter_type)
        .maybe_single()
        .execute()
    )
    template = maybe_single_data(resp)
    if not template:
        raise HTTPException(status_code=404, detail="Unknown letter type")

    clauses = _clean_clauses(body.clauses)
    if body.rendered_body is not None:
        if not body.rendered_body.strip():
            raise HTTPException(status_code=400, detail="The letter is empty")
        rendered = sanitize_letter_html(body.rendered_body)  # HR edited the whole letter
        # Guard against a stale hand-edit snapshot (taken before the employee's
        # details loaded): if most of the filled-in values are missing from the
        # text, the details would vanish from the issued letter, so render from
        # the template and the form instead.
        filled = [html.escape(v.strip()) for k, v in body.field_values.items()
                  if isinstance(v, str) and v.strip() and k not in MULTILINE_TOKENS and k != "reporting_manager" and len(v.strip()) > 2]
        missing = [v for v in filled if v not in rendered]
        if filled and len(missing) >= max(2, (len(filled) + 1) // 2):
            rendered = _substitute(place_clauses(template["body"], render_clauses(clauses)), body.field_values)
    else:
        rendered = _substitute(place_clauses(template["body"], render_clauses(clauses)), body.field_values)

    field_values = dict(body.field_values)
    # The printed signatory comes from the employee record (default: the Head-HR
    # approver), never from free text typed into the form.
    sig_email, sig = resolve_signatory(supabase, field_values.get("signatory_email", ""), DEFAULT_APPROVER)
    if sig and _person_name(sig):
        field_values["signatory_name"] = _person_name(sig)
        if (sig.get("designation") or "").strip():
            field_values["signatory_title"] = sig["designation"].strip()
        field_values["signatory_email"] = sig_email
        rendered = apply_signatory(rendered, field_values["signatory_name"], (sig.get("designation") or "").strip())
    if clauses:
        # Kept with the letter (no schema change) so an issued letter shows
        # exactly which clauses were attached for this person.
        field_values["_clauses"] = json.dumps(clauses)
    row = {
        "letter_type": body.letter_type,
        "employee_id": body.employee_id,
        "rendered_body": rendered,
        "field_values": field_values,
        "generated_by": user["id"],
        "title": template.get("title"),
    }
    inserted = supabase.table("hr_generated_letters").insert(row).execute()
    return inserted.data[0]


def _with_people(rows: list[dict]) -> list[dict]:
    """Attach employee + generated-by names, template title and the latest
    email attempt to history rows (two FKs to hr_employees make an embedded
    select ambiguous, so this is two plain lookups instead)."""
    ids = {r["employee_id"] for r in rows if r.get("employee_id")} | {r["generated_by"] for r in rows if r.get("generated_by")}
    people = {}
    if ids:
        resp = (
            supabase.table("hr_employees").select("id,first_name,last_name,employee_code,email").in_("id", list(ids)).execute()
        )
        people = {p["id"]: p for p in resp.data or []}
    titles = {t["letter_type"]: t["title"] for t in supabase.table("hr_letter_templates").select("letter_type,title").execute().data or []}
    out = []
    for r in rows:
        emp = people.get(r.get("employee_id")) or {}
        gen = people.get(r.get("generated_by")) or {}
        fv = r.get("field_values") or {}
        out.append({
            **{k: v for k, v in r.items() if k not in ("approver_token", "candidate_token")},
            "title": r.get("title") or titles.get(r["letter_type"], r["letter_type"]),
            "employee_name": f"{emp.get('first_name', '')} {emp.get('last_name') or ''}".strip() or fv.get("employee_name", ""),
            "employee_code": emp.get("employee_code") or fv.get("employee_code", ""),
            "employee_email": emp.get("email") or fv.get("email", ""),
            "generated_by_name": f"{gen.get('first_name', '')} {gen.get('last_name') or ''}".strip(),
        })
    return out


@router.get("/history")
def letter_history(
    employee_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    user: dict = Depends(require_permission("letters.generate", "letters.manage")),
):
    query = supabase.table("hr_generated_letters").select("*").order("created_at", desc=True).limit(limit)
    if employee_id:
        query = query.eq("employee_id", employee_id)
    return _with_people(query.execute().data or [])


@router.get("/internships")
def internship_mail(
    limit: int = Query(default=300, ge=1, le=1000),
    user: dict = Depends(require_permission("letters.generate", "letters.manage")),
):
    """Every internship letter and every email that went out about it (the
    letter itself, the e-sign links, the signed copy), newest first, with the
    delivery status Resend reported. Feeds the Internships section."""
    letters = (
        supabase.table("hr_generated_letters").select("*").ilike("letter_type", "%intern%")
        .order("created_at", desc=True).limit(limit).execute().data or []
    )
    ids = [r["id"] for r in letters]
    attempts: dict[str, list[dict]] = {}
    if ids:
        try:
            logs = (
                supabase.table("hr_email_log").select("letter_id,kind,to_email,status,error,last_event,created_at")
                .in_("letter_id", ids).order("created_at", desc=True).execute().data or []
            )
        except Exception:
            logs = []  # the log is an audit aid; the section must still load without it
        for l in logs:
            attempts.setdefault(l["letter_id"], []).append({
                "kind": l.get("kind"), "to": l.get("to_email"), "status": l.get("status"),
                "error": l.get("error"), "delivery": l.get("last_event"), "at": l.get("created_at"),
            })
    out = []
    for r in letters:
        fv = r.get("field_values") or {}
        mails = attempts.get(r["id"], [])
        out.append({
            "id": r["id"],
            "intern_name": fv.get("employee_name") or "",
            "intern_email": r.get("candidate_email") or r.get("emailed_to") or fv.get("email") or "",
            "role": fv.get("internship_role") or fv.get("designation") or "",
            "department": fv.get("department") or "",
            "duration": fv.get("duration") or "",
            "stipend": fv.get("stipend") or "",
            "start_date": fv.get("start_date") or fv.get("joining_date") or "",
            "created_at": r.get("created_at"),
            "emailed_to": r.get("emailed_to"), "emailed_at": r.get("emailed_at"),
            "approval_status": r.get("approval_status"), "approver_email": r.get("approver_email"),
            "candidate_signed_at": r.get("candidate_signed_at"),
            "mails": mails,
            "mails_sent": sum(1 for m in mails if m["status"] == "sent"),
            "mails_failed": sum(1 for m in mails if m["status"] == "failed"),
        })
    return out


@router.get("/history/{letter_id}")
def get_generated_letter(letter_id: str, user: dict = Depends(require_permission("letters.generate", "letters.manage"))):
    row = maybe_single_data(supabase.table("hr_generated_letters").select("*").eq("id", letter_id).maybe_single().execute())
    if not row:
        raise HTTPException(status_code=404, detail="Letter not found")
    return _with_people([row])[0]


@router.put("/history/{letter_id}")
def edit_generated_letter(letter_id: str, body: LetterBodyEdit, user: dict = Depends(require_permission("letters.generate"))):
    """Change the text of an issued letter. Allowed only until it leaves HR: once it has been
    emailed or sent for approval, what the other side received must not silently change."""
    row = maybe_single_data(supabase.table("hr_generated_letters").select("id,approval_status,emailed_at").eq("id", letter_id).maybe_single().execute())
    if not row:
        raise HTTPException(status_code=404, detail="Letter not found")
    # Editable until the company representative signs: once the approver's signature is on it the text is locked.
    if row.get("approval_status") not in (None, "awaiting_approval") or row.get("emailed_at"):
        raise HTTPException(status_code=409, detail="This letter has already been signed or sent, so it can no longer be edited. Recall it first, or issue a new one.")
    if not body.rendered_body.strip():
        raise HTTPException(status_code=400, detail="The letter is empty")
    updated = supabase.table("hr_generated_letters").update({"rendered_body": sanitize_letter_html(body.rendered_body)}).eq("id", letter_id).execute()
    return _with_people(updated.data)[0]


@router.post("/history/{letter_id}/refill")
def refill_generated_letter(letter_id: str, user: dict = Depends(require_permission("letters.generate"))):
    """Re-render an issued letter from its template and the details saved with
    it. Repairs letters saved with blank fields (a hand-edit snapshot taken
    before the employee's details loaded). Replaces any manual edits, and is
    refused once the letter is out for signature or signed."""
    row = maybe_single_data(supabase.table("hr_generated_letters").select("*").eq("id", letter_id).maybe_single().execute())
    if not row:
        raise HTTPException(status_code=404, detail="Letter not found")
    if row.get("approval_status"):
        raise HTTPException(status_code=409, detail="This letter is already out for signature, so it cannot be re-filled.")
    template = maybe_single_data(
        supabase.table("hr_letter_templates").select("body").eq("letter_type", row["letter_type"]).maybe_single().execute()
    )
    if not template:
        raise HTTPException(status_code=404, detail="The template for this letter no longer exists")
    fv = dict(row.get("field_values") or {})
    try:
        clauses = _clean_clauses(json.loads(fv.get("_clauses") or "[]"))
    except Exception:
        clauses = []
    values = {k: v for k, v in fv.items() if not k.startswith("_")}  # _clauses/_draft_body/_history are bookkeeping, not template fields
    rendered = _substitute(place_clauses(template["body"], render_clauses(clauses)), values)
    updated = supabase.table("hr_generated_letters").update({"rendered_body": rendered}).eq("id", letter_id).execute()
    return _with_people(updated.data)[0]


MAX_PDF_B64 = 3_500_000  # Vercel caps a request body at 4.5 MB


@router.post("/history/{letter_id}/email")
def email_letter(letter_id: str, body: LetterEmailRequest, user: dict = Depends(require_permission("letters.generate"))):
    """Email a generated letter to the employee (or a candidate, for offers)
    as Tina at JADE HR: HR's cover note, the letter inline on its
    letterhead, and the previewed PDF attached when the browser supplied one.
    Replies go to the HR team inbox, not the no-reply sender."""
    row = maybe_single_data(supabase.table("hr_generated_letters").select("*").eq("id", letter_id).maybe_single().execute())
    if not row:
        raise HTTPException(status_code=404, detail="Letter not found")
    to = body.to.strip().lower()
    if "@" not in to:
        raise HTTPException(status_code=400, detail="Enter a valid recipient email address")
    cc = [c.strip().lower() for c in body.cc if c and "@" in c]
    if body.pdf_base64 and len(body.pdf_base64) > MAX_PDF_B64:
        raise HTTPException(status_code=413, detail="The PDF is too large to attach — send without it")

    title = _with_people([row])[0]["title"]
    subject = body.subject.strip() or title
    message = body.message.strip()
    html_doc = build_letter_email_html(row["rendered_body"], message, title)
    text = (message + "\n\n" if message else "") + (
        f"Your {title} from JADE Lifestyles India is included in this email"
        + (" and attached as a PDF." if body.pdf_base64 else ".")
        + f"\n\nFor any questions, reply to this email or write to {HR_CONTACT}.\n"
    )
    attachments = None
    if body.pdf_base64:
        filename = (body.pdf_filename or f"{_slugify(title)}.pdf").strip()
        if not filename.lower().endswith(".pdf"):
            filename += ".pdf"
        attachments = [{"filename": filename, "content": body.pdf_base64}]

    ok, err = email_service.send_email_detailed(
        to, subject, text, kind="letter", html=html_doc, cc=cc, reply_to=HR_CONTACT,
        letter_id=letter_id, attachments=attachments,
    )
    if not ok:
        raise HTTPException(status_code=502, detail=f"Email could not be sent: {err}")
    now = datetime.now(timezone.utc).isoformat()
    supabase.table("hr_generated_letters").update({"emailed_to": to, "emailed_at": now}).eq("id", letter_id).execute()
    return {"ok": True, "emailed_to": to, "emailed_at": now}
