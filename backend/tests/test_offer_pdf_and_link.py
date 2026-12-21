"""Signed-offer PDF, final emails with the PDF attached, and the HR "email the joining form link" endpoint."""
import base64

import pytest
from fastapi import HTTPException

import letter_pdf
from routers import offers, onboarding

BODY = '<h2 class="lt-title">Offer</h2><p>Dear <b>Asha</b></p><table><tr><td>CTC</td><td>5,00,000</td></tr></table><ol><li>One</li></ol>'


def test_pdf_is_built_from_the_letter_html():
    pdf = letter_pdf.build_letter_pdf(BODY, "Offer")
    assert pdf and pdf.startswith(b"%PDF")


def test_pdf_never_raises_and_empty_gives_none():
    assert letter_pdf.build_letter_pdf("") is None
    assert letter_pdf.build_letter_pdf("<p><b>unclosed <i>tags</p><table><tr><td>x") is not None


class _DB:
    class _T:
        def __init__(self, fail=False): self.fail = fail
        def update(self, row): return self
        def eq(self, *_): return self
        def execute(self): return None
    class _B:
        def __init__(self, fail): self.fail, self.up = fail, []
        def upload(self, path, data, opts):
            if self.fail: raise RuntimeError("storage down")
            self.up.append(path)
    def __init__(self, fail=False):
        self.bucket = self._B(fail)
        self.storage = self
    def from_(self, _): return self.bucket
    def table(self, _): return self._T()


@pytest.mark.parametrize("storage_fails", [False, True])
def test_signed_pdf_is_attached_even_if_storage_fails(monkeypatch, storage_fails):
    db = _DB(storage_fails)
    monkeypatch.setattr(offers, "supabase", db)
    att = offers._store_signed_pdf({"id": "L1", "rendered_body": BODY, "field_values": {}}, "Offer Letter", "Asha Rao")
    assert len(att) == 1 and att[0]["filename"].endswith(".pdf")
    assert base64.b64decode(att[0]["content"]).startswith(b"%PDF")
    assert (db.bucket.up == ["signed-letters/L1.pdf"]) is (not storage_fails)


def test_pdf_failure_never_blocks_the_emails(monkeypatch):
    monkeypatch.setattr(offers, "build_letter_pdf", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert offers._store_signed_pdf({"id": "L1", "rendered_body": BODY, "field_values": {}}, "t", "n") == []


def test_send_link_validates_and_mails(monkeypatch):
    sent = []
    monkeypatch.setattr(onboarding.email_service, "send_email_detailed", lambda to, subj, text, **kw: sent.append((to, text)) or (True, None))
    with pytest.raises(HTTPException) as e:
        onboarding.send_onboarding_link(onboarding.SendLinkBody(email="nope"), {"id": "u"})
    assert e.value.status_code == 400 and not sent
    r = onboarding.send_onboarding_link(onboarding.SendLinkBody(name="Asha Rao", email=" Asha@Example.com ", intern=True), {"id": "u"})
    assert r["ok"] and sent[0][0] == "asha@example.com" and "?for=intern" in sent[0][1] and sent[0][1].startswith("Dear Asha,")


def test_send_link_failure_returns_the_link(monkeypatch):
    monkeypatch.setattr(onboarding.email_service, "send_email_detailed", lambda *a, **k: (False, "http_500"))
    r = onboarding.send_onboarding_link(onboarding.SendLinkBody(email="a@b.co"), {"id": "u"})
    assert r["ok"] is False and r["link"].endswith("/onboarding/new")
