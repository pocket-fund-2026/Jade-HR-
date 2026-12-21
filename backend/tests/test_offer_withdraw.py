"""Offer letter cancel / recall before the candidate signs (2026-12-20)."""
import pytest
from fastapi import HTTPException

from routers import offers


class _Resp:
    def __init__(self, data): self.data = data


class _Q:
    def __init__(self, db): self.db, self._upd = db, None
    def select(self, *_): return self
    def eq(self, *_): return self
    def maybe_single(self): return self
    def update(self, row): self._upd = row; return self
    def execute(self):
        if self._upd is not None:
            self.db.row.update(self._upd)
            self.db.updates.append(self._upd)
            return _Resp([self.db.row])
        return _Resp(dict(self.db.row))


class _DB:
    def __init__(self, row): self.row, self.updates = row, []
    def table(self, _): return _Q(self)


def _row(status, **extra):
    row = {
        "id": "L1", "letter_type": "offer_letter", "title": "Offer Letter", "approval_status": status,
        "approver_email": "nimit.b@jadecouture.com", "candidate_email": "cand@example.com",
        "rendered_body": "<p>signed body</p>", "approver_token": "AT", "candidate_token": "CT", "approver_initials": "NB",
        "approved_at": "2026-12-20T00:00:00Z", "field_values": {"employee_name": "Asha", offers.DRAFT_BODY_KEY: "<p>draft body</p>"},
    }
    row.update(extra)
    return row


@pytest.fixture
def setup(monkeypatch):
    mails = []
    monkeypatch.setattr(offers.email_service, "send_email_detailed", lambda to, subject, text, **kw: mails.append((to, subject, kw.get("kind"))) or (True, None))
    def make(row):
        db = _DB(row)
        monkeypatch.setattr(offers, "supabase", db)
        return db
    return make, mails


USER = {"email": "hr@jadecouture.com"}


def test_recall_after_approver_signed_restores_unsigned_draft_and_kills_links(setup):
    make, mails = setup
    db = make(_row("awaiting_candidate"))
    out = offers._withdraw("L1", "recall", "wrong CTC", USER)
    assert out["approval_status"] is None
    assert db.row["approval_status"] is None
    assert db.row["rendered_body"] == "<p>draft body</p>"
    assert db.row["approver_token"] is None and db.row["candidate_token"] is None
    assert offers.DRAFT_BODY_KEY not in db.row["field_values"]
    hist = db.row["field_values"][offers.HISTORY_KEY]
    assert hist[0]["action"] == "recall" and hist[0]["reason"] == "wrong CTC" and hist[0]["by"] == "hr@jadecouture.com"
    assert {m[0] for m in mails} == {"cand@example.com", offers.HR_CONTACT}  # candidate had a live link, so they are told


def test_recall_while_awaiting_approval_keeps_body_and_tells_the_approver(setup):
    make, mails = setup
    db = make(_row("awaiting_approval", field_values={"employee_name": "Asha"}))
    offers._withdraw("L1", "recall", "typo", USER)
    assert db.row["rendered_body"] == "<p>signed body</p>"  # nothing to restore: it was never stamped
    assert "nimit.b@jadecouture.com" in {m[0] for m in mails}


def test_cancel_keeps_tokens_so_old_link_says_withdrawn(setup):
    make, mails = setup
    db = make(_row("awaiting_candidate"))
    offers._withdraw("L1", "cancel", "role changed", USER)
    assert db.row["approval_status"] == "cancelled"
    assert db.row["candidate_token"] == "CT"
    with pytest.raises(HTTPException) as e:
        offers.sign("CT", offers.SignBody(signature="Asha Rao", confirm=True))
    assert e.value.status_code == 409 and "withdrawn" in e.value.detail


@pytest.mark.parametrize("status", ["accepted", "signed"])
def test_signed_letters_can_never_be_withdrawn(setup, status):
    make, mails = setup
    db = make(_row(status))
    for action in ("cancel", "recall"):
        with pytest.raises(HTTPException) as e:
            offers._withdraw("L1", action, "r", USER)
        assert e.value.status_code == 409
    assert db.updates == [] and mails == []


@pytest.mark.parametrize("status", [None, "cancelled"])
def test_nothing_to_withdraw(setup, status):
    make, _ = setup
    make(_row(status))
    with pytest.raises(HTTPException) as e:
        offers._withdraw("L1", "cancel", "r", USER)
    assert e.value.status_code == 409


def test_mail_failure_does_not_undo_the_withdrawal(setup, monkeypatch):
    make, _ = setup
    db = make(_row("awaiting_candidate"))
    def boom(*a, **k): raise RuntimeError("smtp down")
    monkeypatch.setattr(offers.email_service, "send_email_detailed", boom)
    assert offers._withdraw("L1", "cancel", "r", USER)["ok"] is True
    assert db.row["approval_status"] == "cancelled"


def test_unknown_letter_is_404(setup, monkeypatch):
    make, _ = setup
    monkeypatch.setattr(offers, "maybe_single_data", lambda r: None)
    make(_row("awaiting_candidate"))
    with pytest.raises(HTTPException) as e:
        offers._withdraw("nope", "cancel", "r", USER)
    assert e.value.status_code == 404


def test_refill_ignores_bookkeeping_keys():
    import inspect
    from routers import letters
    assert 'not k.startswith("_")' in inspect.getsource(letters.refill_generated_letter)


@pytest.mark.parametrize("action", ["cancel", "recall"])
def test_reason_is_required(setup, action):
    make, mails = setup
    db = make(_row("awaiting_candidate"))
    with pytest.raises(HTTPException) as e:
        offers._withdraw("L1", action, "   ", USER)
    assert e.value.status_code == 400 and db.updates == [] and mails == []
