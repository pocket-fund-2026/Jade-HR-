"""Server-side PDF of a signed letter (reportlab, pure Python).

The signed copy is built from the exact HTML that was signed (rendered_body), so the PDF can never differ from
what both parties saw. Handles what the letter templates use: headings, paragraphs, lists, tables, bold/italic,
line breaks and the PNG signatures. Anything unknown is flattened to text. build_letter_pdf never raises: it
returns None on any failure so a PDF problem can never block a signature or an email."""

import base64
import html as html_lib
import io
import logging
import re
from html.parser import HTMLParser

from letter_email import COMPANY_NAME, HR_CONTACT, OFFICE_ADDRESS

logger = logging.getLogger(__name__)

INK = "#1B1B18"
GREEN = "#16302A"
BLOCK_TAGS = {"p", "div", "h1", "h2", "h3", "h4", "li", "tr", "table", "ul", "ol"}
HEADING_CLASSES = {"lt-heading", "lt-title", "lt-subject", "lt-clauses-h"}


class _Blocks(HTMLParser):
    """Flattens letter HTML to a list of blocks: ("p", markup, kind) | ("table", rows) | ("img", bytes)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple] = []
        self.buf: list[str] = []
        self.kind = "body"
        self.kind_stack: list[str] = []
        self.list_stack: list[list] = []   # [ordered?, counter]
        self.table: list[list[tuple[str, bool]]] | None = None
        self.cell: list[str] | None = None
        self.cell_head = False
        self.skip = 0

    # -- helpers
    def _flush(self):
        text = "".join(self.buf).strip()
        self.buf = []
        if text:
            self.blocks.append(("p", text, self.kind))

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag in ("script", "style"):
            self.skip += 1
            return
        if tag == "img":
            src = a.get("src") or ""
            m = re.fullmatch(r"data:image/png;base64,([A-Za-z0-9+/=]+)", src)
            if m and self.table is None:
                self._flush()
                try:
                    self.blocks.append(("img", base64.b64decode(m.group(1))))
                except Exception:
                    pass
            return
        if self.table is not None:
            if tag == "tr":
                self.table.append([])
            elif tag in ("td", "th"):
                self.cell, self.cell_head = [], tag == "th"
            elif tag == "br" and self.cell is not None:
                self.cell.append("<br/>")
            elif tag in ("b", "strong") and self.cell is not None:
                self.cell.append("<b>")
            elif tag in ("i", "em") and self.cell is not None:
                self.cell.append("<i>")
            return
        if tag == "table":
            self._flush()
            self.table = []
            return
        if tag in ("ul", "ol"):
            self._flush()
            self.list_stack.append([tag == "ol", 0])
            return
        if tag == "li":
            self._flush()
            if self.list_stack:
                self.list_stack[-1][1] += 1
                ordered, n = self.list_stack[-1]
                self.buf.append(f"{n}. " if ordered else "\u2022 ")
            self.kind_stack.append(self.kind)
            self.kind = "li"
            return
        if tag in BLOCK_TAGS:
            self._flush()
            kind = "body"
            if tag in ("h1", "h2", "h3", "h4") or set(cls) & HEADING_CLASSES:
                kind = "title" if "lt-title" in cls or tag == "h1" else "heading"
            elif "lt-label" in cls:
                kind = "label"
            elif "lt-note" in cls or "lt-sign-meta" in cls:
                kind = "note"
            self.kind_stack.append(self.kind)
            self.kind = kind
            return
        if tag == "br":
            self.buf.append("<br/>")
        elif tag in ("b", "strong"):
            self.buf.append("<b>")
        elif tag in ("i", "em"):
            self.buf.append("<i>")
        elif tag == "span" and "lt-label" in cls:
            self._flush()
            self.kind_stack.append(self.kind)
            self.kind = "label"

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
            return
        if self.table is not None:
            if tag in ("td", "th") and self.cell is not None:
                if self.table:
                    self.table[-1].append(("".join(self.cell).strip(), self.cell_head))
                self.cell = None
            elif tag in ("b", "strong") and self.cell is not None:
                self.cell.append("</b>")
            elif tag in ("i", "em") and self.cell is not None:
                self.cell.append("</i>")
            elif tag == "table":
                rows = [r for r in self.table if r]
                self.table = None
                if rows:
                    self.blocks.append(("table", rows))
            return
        if tag in ("ul", "ol"):
            self._flush()
            if self.list_stack:
                self.list_stack.pop()
        elif tag in BLOCK_TAGS or tag == "li":
            self._flush()
            if self.kind_stack:
                self.kind = self.kind_stack.pop()
        elif tag in ("b", "strong"):
            self.buf.append("</b>")
        elif tag in ("i", "em"):
            self.buf.append("</i>")
        elif tag == "span" and self.kind == "label":
            self._flush()
            if self.kind_stack:
                self.kind = self.kind_stack.pop()

    def handle_data(self, data):
        if self.skip:
            return
        text = html_lib.escape(re.sub(r"\s+", " ", data))
        if self.table is not None:
            if self.cell is not None:
                self.cell.append(text)
            return
        self.buf.append(text)

    def close(self):
        super().close()
        self._flush()


def _balanced(markup: str) -> str:
    """reportlab's paragraph parser is strict: close any <b>/<i> left open and drop stray closers."""
    out, stack = [], []
    for tok in re.split(r"(</?[bi]>)", markup):
        if tok in ("<b>", "<i>"):
            stack.append(tok[1])
            out.append(tok)
        elif tok in ("</b>", "</i>"):
            if stack and stack[-1] == tok[2]:
                stack.pop()
                out.append(tok)
        else:
            out.append(tok)
    out.extend(f"</{t}>" for t in reversed(stack))
    return "".join(out)


def build_letter_pdf(rendered_body: str, title: str = "Letter") -> bytes | None:
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.lib.utils import ImageReader
        from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        parser = _Blocks()
        parser.feed(rendered_body or "")
        parser.close()

        base = ParagraphStyle("b", fontName="Helvetica", fontSize=10, leading=14.5, textColor=colors.HexColor(INK), spaceAfter=6)
        styles = {
            "body": base,
            "li": ParagraphStyle("li", parent=base, leftIndent=14, firstLineIndent=-10, spaceAfter=3),
            "heading": ParagraphStyle("h", parent=base, fontName="Times-Bold", fontSize=12, leading=15, textColor=colors.HexColor(GREEN), spaceBefore=8, spaceAfter=4),
            "title": ParagraphStyle("t", parent=base, fontName="Times-Bold", fontSize=15, leading=19, alignment=TA_CENTER, textColor=colors.HexColor(GREEN), spaceAfter=8),
            "label": ParagraphStyle("l", parent=base, fontSize=7.5, leading=10, textColor=colors.HexColor("#888888"), spaceAfter=1),
            "note": ParagraphStyle("n", parent=base, fontSize=8.5, leading=12, textColor=colors.HexColor("#666666")),
        }
        cell_style = ParagraphStyle("c", parent=base, fontSize=9, leading=12, spaceAfter=0)
        cell_head = ParagraphStyle("ch", parent=cell_style, fontName="Helvetica-Bold", textColor=colors.HexColor(GREEN))

        width = A4[0] - 40 * mm
        story = []
        for blk in parser.blocks:
            if blk[0] == "p":
                story.append(Paragraph(_balanced(blk[1]), styles.get(blk[2], base)))
            elif blk[0] == "img":
                try:
                    iw, ih = ImageReader(io.BytesIO(blk[1])).getSize()
                    h = 16 * mm
                    story.append(Image(io.BytesIO(blk[1]), width=min(h * iw / ih, 70 * mm), height=h, hAlign="LEFT"))
                except Exception:
                    pass
            else:
                rows = blk[1]
                cols = max(len(r) for r in rows)
                data = [[Paragraph(_balanced(t), cell_head if head else cell_style) for t, head in r] + [""] * (cols - len(r)) for r in rows]
                t = Table(data, colWidths=[width / cols] * cols, repeatRows=0)
                t.setStyle(TableStyle([
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d3dbd8")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]))
                story += [t, Spacer(1, 6)]
        if not story:
            return None

        def page(canvas, doc):
            canvas.saveState()
            canvas.setFont("Times-Bold", 20)
            canvas.setFillColor(colors.HexColor(GREEN))
            canvas.drawCentredString(A4[0] / 2, A4[1] - 16 * mm, "JADE")
            canvas.setStrokeColor(colors.HexColor("#444444"))
            canvas.setLineWidth(0.8)
            canvas.line(20 * mm, A4[1] - 20 * mm, A4[0] - 20 * mm, A4[1] - 20 * mm)
            canvas.setLineWidth(0.3)
            canvas.line(20 * mm, A4[1] - 21 * mm, A4[0] - 20 * mm, A4[1] - 21 * mm)
            canvas.setFont("Helvetica", 7.5)
            canvas.setFillColor(colors.HexColor("#888888"))
            canvas.drawCentredString(A4[0] / 2, 11 * mm, f"{COMPANY_NAME} · {OFFICE_ADDRESS}")
            canvas.drawCentredString(A4[0] / 2, 7.5 * mm, f"{HR_CONTACT} · Page {doc.page}")
            canvas.restoreState()

        buf = io.BytesIO()
        SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=28 * mm, bottomMargin=20 * mm, title=title, author=COMPANY_NAME).build(story, onFirstPage=page, onLaterPages=page)
        data = buf.getvalue()
        return data if data.startswith(b"%PDF") else None
    except Exception:
        logger.exception("could not build the letter PDF")
        return None
