"""Change people / resend / tracker on offer letters: every check runs before any write, a failed email never blocks, a signature is never overwritten."""
import pytest
from fastapi import HTTPException

from routers import offers as of


class Res:
    def __init__(self, data): self.data = data


class Q:
    def __init__(self, db, table): self.db, self.table, self.f, self.upd = db, table, {}, None
    def select(self, *_): return self
    def eq(self, k, v): self.f[k] = v; return self
    def is_(self, k, v): self.f[k] = None; return self
    def in_(self, *_): return self
    def like(self, *_): return self
    def neq(self, *_): return self
    def order(self, *_, **__): return self
    def limit(self, *_): return self
    def maybe_single(self): return self
    def update(self, row): self.upd = row; return self
    def execute(self):
        rows = self.db.tables.get(self.table, [])
        hit = [r for r in rows if all(r.get(k) == v for k, v in self.f.items())]
        if self.upd is not None:
            for r in hit: r.update(self.upd)
            return Res(hit)
        return Res(hit[0] if hit and self.f.get("id") else rows)


class DB:
    def __init__(self, letter): self.tables = {"hr_generated_letters": [letter], "hr_email_log": [], "hr_employees": []}
    def table(self, n): return Q(self, n)


def letter(**kw):
    base = {"id": "L1", "letter_type": "offer_employment", "title": "Offer", "approval_status": "awaiting_approval", "approver_email": "old.approver@x.com",
            "candidate_email": "cand@x.com", "approver_token": "AT", "candidate_token": None, "notify_recipients": [], "rendered_body": "<p>x</p>",
            "field_values": {"employee_name": "Asha"}, "created_at": "2026-12-20T00:00:00+00:00"}
    base.update(kw); return base


USER = {"id": "u", "email": "hr@x.com"}


@pytest.fixture
def setup(monkeypatch):
    sent = []
    def fake_send(to, subject, text, **kw): sent.append((to, kw.get("kind"))); return (True, None)
    monkeypatch.setattr(of.email_service, "send_email_detailed", fake_send)
    monkeypatch.setattr(of, "resolve_signatory", lambda sb, v, d, explicit=False: (v.strip().lower(), None))
    def install(l):
        db = DB(l); monkeypatch.setattr(of, "supabase", db); return db
    return install, sent


def test_changing_the_approver_gives_a_fresh_link_and_tells_both_people(setup):
    install, sent = setup; db = install(letter())
    out = of.change_people("L1", of.PeopleBody(approver_email="new.approver@x.com"), USER)
    row = db.tables["hr_generated_letters"][0]
    assert row["approver_email"] == "new.approver@x.com" and row["approver_token"] not in ("AT", None)
    assert ("new.approver@x.com", "offer_approval") in sent and ("old.approver@x.com", "offer_people_changed") in sent
    assert out["changed"] and row["field_values"]["_history"][-1]["action"] == "change_people"


def test_candidate_email_change_while_awaiting_candidate_kills_the_old_link(setup):
    install, sent = setup; db = install(letter(approval_status="awaiting_candidate", candidate_token="CT"))
    of.change_people("L1", of.PeopleBody(candidate_email="new.cand@x.com"), USER)
    row = db.tables["hr_generated_letters"][0]
    assert row["candidate_email"] == "new.cand@x.com" and row["candidate_token"] != "CT"
    assert ("new.cand@x.com", "offer_candidate") in sent


def test_approver_cannot_be_swapped_after_they_signed(setup):
    install, _ = setup; db = install(letter(approval_status="awaiting_candidate", candidate_token="CT"))
    with pytest.raises(HTTPException) as e:
        of.change_people("L1", of.PeopleBody(approver_email="other@x.com"), USER)
    assert e.value.status_code == 409 and db.tables["hr_generated_letters"][0]["approver_email"] == "old.approver@x.com"


@pytest.mark.parametrize("status", ["accepted", "signed", "cancelled", None])
def test_nothing_changes_on_a_finished_or_unsent_letter(setup, status):
    install, _ = setup; db = install(letter(approval_status=status))
    with pytest.raises(HTTPException) as e:
        of.change_people("L1", of.PeopleBody(candidate_email="z@x.com"), USER)
    assert e.value.status_code == 409 and db.tables["hr_generated_letters"][0]["candidate_email"] == "cand@x.com"


def test_bad_email_is_refused_before_anything_is_saved(setup):
    install, sent = setup; db = install(letter())
    with pytest.raises(HTTPException) as e:
        of.change_people("L1", of.PeopleBody(candidate_email="not-an-email"), USER)
    assert e.value.status_code == 400 and db.tables["hr_generated_letters"][0]["candidate_email"] == "cand@x.com" and sent == []


def test_a_signature_that_lands_mid_edit_is_not_overwritten(setup, monkeypatch):
    install, _ = setup; db = install(letter())
    real = of._guarded_update
    def racy(letter_id, expected, update):
        db.tables["hr_generated_letters"][0]["approval_status"] = "awaiting_candidate"   # approver signs just now
        return real(letter_id, expected, update)
    monkeypatch.setattr(of, "_guarded_update", racy)
    with pytest.raises(HTTPException) as e:
        of.change_people("L1", of.PeopleBody(approver_email="new@x.com"), USER)
    assert e.value.status_code == 409
    assert db.tables["hr_generated_letters"][0]["approver_email"] == "old.approver@x.com"


def test_failed_email_still_saves_and_hands_hr_the_link(setup, monkeypatch):
    install, _ = setup; db = install(letter())
    monkeypatch.setattr(of.email_service, "send_email_detailed", lambda *a, **k: (False, "smtp down"))
    out = of.change_people("L1", of.PeopleBody(approver_email="new@x.com"), USER)
    assert db.tables["hr_generated_letters"][0]["approver_email"] == "new@x.com"
    assert out["links_to_send_by_hand"]["approver"].endswith(db.tables["hr_generated_letters"][0]["approver_token"])


def test_mail_that_raises_never_breaks_the_change(setup, monkeypatch):
    install, _ = setup; db = install(letter())
    def boom(*a, **k): raise RuntimeError("down")
    monkeypatch.setattr(of.email_service, "send_email_detailed", boom)
    assert of.change_people("L1", of.PeopleBody(candidate_email="n@x.com"), USER)["changed"]


def test_no_difference_changes_nothing(setup):
    install, sent = setup; install(letter())
    assert of.change_people("L1", of.PeopleBody(candidate_email="cand@x.com"), USER)["changed"] is False and sent == []


def test_resend_emails_whoever_the_letter_waits_on_with_the_same_link(setup):
    install, sent = setup; db = install(letter())
    out = of.resend_link("L1", USER)
    assert out["emailed"] and sent == [("old.approver@x.com", "offer_approval")] and db.tables["hr_generated_letters"][0]["approver_token"] == "AT"
    with pytest.raises(HTTPException):
        db.tables["hr_generated_letters"][0]["approval_status"] = "accepted"; of.resend_link("L1", USER)
