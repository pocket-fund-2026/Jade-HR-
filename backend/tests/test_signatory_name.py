"""The printed signatory ("For JADE Lifestyles India" block) always comes from
the employee record of the person who signs, never from free text."""
import pytest
from fastapi import HTTPException

import email_service
from routers import letters, offers
from tests.test_signing_flows import DB, _letter, mails  # noqa: F401

NIMIT = {"id": "E1", "employee_code": "100", "first_name": "Nimit", "last_name": "Bavishi",
         "email": "nimit.b@jadecouture.com", "designation": "Head - HR", "is_active": True}
JUNK_BODY = ('<p>Dear Asha,</p><div class="lt-sign-space"></div><p><span class="lt-sign-name"><strong>srgdfg</strong></span>'
             '<br><span class="lt-sign-meta">dfgsdfgs</span></p>')


def _db(monkeypatch, letters_rows, employees):
    db = DB({"hr_generated_letters": letters_rows, "hr_employees": list(employees), "hr_offer_notices": []})
    monkeypatch.setattr(offers, "supabase", db)
    monkeypatch.setattr(letters, "supabase", db)
    return db


def _send(approver=""):
    return offers.send_for_approval("L1", offers.SendForApproval(approver_email=approver, candidate_email="asha@x.com"), {"id": "u"})


def test_default_approver_prints_real_name_and_title(monkeypatch, mails):
    db = _db(monkeypatch, [_letter(rendered_body=JUNK_BODY, field_values={"signatory_name": "srgdfg", "signatory_title": "dfgsdfgs"})], [NIMIT])
    out = _send("")
    row = db.tables["hr_generated_letters"][0]
    assert out["signatory_name"] == "Nimit Bavishi"
    assert "Nimit Bavishi" in row["rendered_body"] and "Head - HR" in row["rendered_body"]
    assert "srgdfg" not in row["rendered_body"] and "dfgsdfgs" not in row["rendered_body"]


def test_junk_in_field_values_is_overwritten(monkeypatch, mails):
    db = _db(monkeypatch, [_letter(rendered_body=JUNK_BODY, field_values={"signatory_name": "srgdfg", "signatory_title": "dfgsdfgs"})], [NIMIT])
    _send("100")  # by employee code
    fv = db.tables["hr_generated_letters"][0]["field_values"]
    assert fv["signatory_name"] == "Nimit Bavishi" and fv["signatory_title"] == "Head - HR"
    assert fv["signatory_email"] == "nimit.b@jadecouture.com"


def test_inactive_duplicate_email_row_is_not_preferred(monkeypatch, mails):
    old = {**NIMIT, "id": "E0", "employee_code": "9", "first_name": "Test", "last_name": "Record", "designation": "Tester", "is_active": False}
    db = _db(monkeypatch, [_letter(rendered_body=JUNK_BODY)], [old, NIMIT])
    _send("")
    body = db.tables["hr_generated_letters"][0]["rendered_body"]
    assert "Nimit Bavishi" in body and "Test Record" not in body and "Tester" not in body


def test_explicit_inactive_signee_is_rejected_by_code_and_email(monkeypatch, mails):
    gone = {**NIMIT, "employee_code": "9", "email": "gone@jadecouture.com", "first_name": "Gone", "is_active": False}
    _db(monkeypatch, [_letter()], [gone, NIMIT])
    for ref in ("9", "gone@jadecouture.com"):
        with pytest.raises(HTTPException) as e:
            _send(ref)
        assert e.value.status_code == 400


def test_inactive_default_approver_row_is_ignored_not_printed(monkeypatch, mails):
    db = _db(monkeypatch, [_letter(rendered_body=JUNK_BODY)], [{**NIMIT, "is_active": False}])
    _send("")
    assert "Nimit" not in db.tables["hr_generated_letters"][0]["rendered_body"]


def test_missing_designation_keeps_template_title(monkeypatch, mails):
    body = JUNK_BODY.replace("dfgsdfgs", "Head - HR").replace("srgdfg", "x")
    db = _db(monkeypatch, [_letter(rendered_body=body, field_values={"signatory_title": "Head - HR"})], [{**NIMIT, "designation": None}])
    _send("")
    row = db.tables["hr_generated_letters"][0]
    assert "Nimit Bavishi" in row["rendered_body"] and "Head - HR" in row["rendered_body"]
    assert row["field_values"]["signatory_title"] == "Head - HR"


def test_generate_letter_ignores_typed_signatory(monkeypatch):
    tpl = {"body": '<span class="lt-sign-name"><strong>{{signatory_name}}</strong></span><br><span class="lt-sign-meta">{{signatory_title}}</span>', "title": "T"}
    db = _db(monkeypatch, [], [NIMIT])
    db.tables["hr_letter_templates"] = [{"letter_type": "x", **tpl}]
    db.tables["hr_generated_letters"] = []
    req = letters.LetterGenerateRequest(letter_type="x", field_values={"signatory_name": "srgdfg", "signatory_title": "dfgsdfgs"})
    out = letters.generate_letter(req, {"id": "u"})
    assert "Nimit Bavishi" in out["rendered_body"] and "Head - HR" in out["rendered_body"] and "srgdfg" not in out["rendered_body"]
    assert out["field_values"]["signatory_name"] == "Nimit Bavishi"
