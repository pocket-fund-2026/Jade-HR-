"""Employee bills: any employee submits, HR reviews/approves/pays; employees only see their own."""
import base64

import pytest

from models import EmployeeBillSubmit, InvoiceDecision, InvoicePay, OnboardingUpload
from routers import invoices
from tests.test_invoice_workflow import _blob, APPROVER, env  # noqa: F401  (fixture)

EMP = {"id": "e1", "first_name": "Meera", "last_name": "Shah", "email": "meera@jade.com", "phone": "98", "employee_code": "14001"}
OTHER = {"id": "e2", "first_name": "Ravi", "last_name": "Iyer", "email": "ravi@jade.com", "phone": "97", "employee_code": "14002"}
DOC = "Cab Co\nBill No: CB-77\nGrand Total Rs. 450.00"


def up(text=DOC, ct="application/pdf"):
    return invoices.upload_attachment(OnboardingUpload(filename="x", content_type=ct, content_base64=base64.b64encode(_blob(text, ct)).decode()))["path"]


def bill(path, user=EMP, number="CB-77", amount=450, merchant="Cab Co", date=None):
    return invoices.submit_employee_bill(EmployeeBillSubmit(merchant=merchant, amount=amount, bill_number=number, bill_date=date,
                                                           category="Travel", attachment_path=path), user)


def test_clean_bill_goes_straight_to_awaiting_approval(env):
    db, sent = env
    out = bill(up())
    assert out["status"] == "verified"
    row = db.tables["hr_invoices"][0]
    assert row["extracted"]["submitter"]["employee_id"] == "e1" and row["vendor_email"] == "meera@jade.com"
    assert any(to == "meera@jade.com" for to, *_ in sent)          # employee told it was received
    assert any(to == "accounts@example.com" for to, *_ in sent)    # HR told there is something to review


def test_photo_without_number_is_held_for_hr_never_rejected(env):
    db, _ = env
    out = bill(up("x", "image/png"), number="", amount=120)
    assert out["status"] == "pending_verification"
    assert db.tables["hr_invoices"][0]["invoice_number"].startswith("EMP-")


def test_duplicate_is_flagged_for_hr_not_blocked(env):
    db, _ = env
    bill(up())
    out = bill(up())
    assert out["status"] == "pending_verification" and "duplicate" in out["flagged"].lower()
    assert db.tables["hr_invoices"][1]["extracted"]["submitter"]["possible_duplicate"] is True


def test_employees_only_see_their_own_bills(env):
    bill(up())
    bill(up("Taxi\nBill No: T9\nTotal Rs. 90.00"), user=OTHER, number="T9", amount=90, merchant="Taxi")
    assert [b["vendor_name"] for b in invoices.my_bills(EMP)] == ["Cab Co"]
    assert [b["vendor_name"] for b in invoices.my_bills(OTHER)] == ["Taxi"]


def test_hr_approves_and_pays_and_employee_sees_it(env):
    db, sent = env
    bill(up())
    inv_id = db.tables["hr_invoices"][0]["id"]
    invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), APPROVER)
    invoices.mark_paid(inv_id, InvoicePay(payment_ref="UTR9"), APPROVER)
    mine = invoices.my_bills(EMP)[0]
    assert mine["status"] == "paid" and mine["payment_ref"] == "UTR9" and mine["category"] == "Travel"
    assert any(to == "meera@jade.com" and "approved" in subj.lower() for to, subj, _ in sent)


def test_bad_inputs(env):
    with pytest.raises(Exception):
        bill(up(), amount=0)
    with pytest.raises(Exception):
        invoices.submit_employee_bill(EmployeeBillSubmit(merchant=" ", amount=5, attachment_path=up()), EMP)


def test_chaser_only_mails_when_something_is_stuck(env):
    db, sent = env
    invoices.chase_bills(False, APPROVER)
    assert not sent
    bill(up())
    db.tables["hr_invoices"][0]["submitted_at"] = "2020-01-01T00:00:00+00:00"
    db.tables["hr_invoices"][0]["status"] = "verified"
    sent.clear()
    out = invoices.chase_bills(False, APPROVER)
    assert out["awaiting_review"] == 1 and any("waiting for HR" in subj for _, subj, _ in sent)


def test_photoshoot_bridge_requires_key_creates_once_and_reports_status(env, monkeypatch):
    from fastapi import HTTPException
    from models import PhotoshootBill
    db, sent = env
    monkeypatch.setenv("INVOICE_BRIDGE_KEY", "k" * 32)
    body = PhotoshootBill(pr_invoice_id="pr-123456789", shoot_id="s1", shoot_name="Winter shoot", vendor="Cab Co", invoice_number="CB-77",
                          amount=450, submitted_by="rashi@jade.com", attachment_path=up())
    with pytest.raises(HTTPException):
        invoices.bridge_photoshoot(body, None)
    with pytest.raises(HTTPException):
        invoices.bridge_photoshoot(body, "wrong")
    out = invoices.bridge_photoshoot(body, "k" * 32)
    assert out["status"] == "verified" and not out["existing"]
    again = invoices.bridge_photoshoot(body, "k" * 32)
    assert again["existing"] and again["reference_no"] == out["reference_no"] and len(db.tables["hr_invoices"]) == 1
    assert any(to == "accounts@example.com" and "Photoshoot" in subj for to, subj, _ in sent)
    inv_id = db.tables["hr_invoices"][0]["id"]
    invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), APPROVER)
    invoices.mark_paid(inv_id, InvoicePay(payment_ref="UTR5"), APPROVER)
    st = invoices.bridge_status(str(out["reference_no"]), "k" * 32)
    assert st[0]["status"] == "paid" and st[0]["payment_ref"] == "UTR5"
    monkeypatch.delenv("INVOICE_BRIDGE_KEY")
    with pytest.raises(HTTPException):
        invoices.bridge_status("1", "k" * 32)   # bridge off when no key is configured


def test_nobody_reviews_or_pays_their_own_bill(env):
    from fastapi import HTTPException
    db, _ = env
    bill(up(), user={**EMP, "id": "e1"})
    inv_id = db.tables["hr_invoices"][0]["id"]
    me = {"id": "e1", "first_name": "Meera", "email": "meera@jade.com"}
    for call in (lambda: invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), me),
                 lambda: invoices.reject_invoice(inv_id, InvoiceDecision(note="no"), me),
                 lambda: invoices.manual_verify(inv_id, InvoiceDecision(note="ok"), True, me)):
        with pytest.raises(HTTPException) as e:
            call()
        assert e.value.status_code == 403
    invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), APPROVER)          # someone else can
    with pytest.raises(HTTPException):
        invoices.mark_paid(inv_id, InvoicePay(payment_ref="X"), me)                 # and the submitter cannot pay it either


def test_blank_number_with_readable_document_is_not_flagged_for_the_generated_number(env):
    db, _ = env
    out = bill(up("Cab Co\nGrand Total Rs. 450.00"), number="")
    assert out["status"] == "verified" and out["flagged"] == ""


def test_future_bill_date_refused(env):
    from datetime import date, timedelta
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        bill(up(), date=date.today() + timedelta(days=30))


def test_my_bills_survive_an_email_change(env):
    bill(up())
    changed = {**EMP, "email": "meera.new@jade.com"}
    assert len(invoices.my_bills(changed)) == 1


def test_rejected_photoshoot_bill_can_be_resent_as_a_new_hr_bill(env, monkeypatch):
    from models import PhotoshootBill
    db, _ = env
    monkeypatch.setenv("INVOICE_BRIDGE_KEY", "k" * 32)
    body = PhotoshootBill(pr_invoice_id="pr-aaaaaaaa", shoot_name="S", vendor="Cab Co", invoice_number="CB-77", amount=450, submitted_by="r@jade.com", attachment_path=up())
    first = invoices.bridge_photoshoot(body, "k" * 32)
    invoices.reject_invoice(db.tables["hr_invoices"][0]["id"], InvoiceDecision(note="wrong amount"), APPROVER)
    body2 = body.model_copy(update={"attachment_path": up()})
    second = invoices.bridge_photoshoot(body2, "k" * 32)
    assert not second["existing"] and second["reference_no"] != first["reference_no"] and len(db.tables["hr_invoices"]) == 2


def test_duplicate_is_caught_even_for_an_employee_with_no_email(env):
    noemail = {**EMP, "email": ""}
    bill(up(), user=noemail)
    out = bill(up(), user=noemail)
    assert out["status"] == "pending_verification" and "duplicate" in out["flagged"].lower()
