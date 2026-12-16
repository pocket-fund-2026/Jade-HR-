"""Nehal's logged-in sign-off and the vendor's progress tracking."""
import pytest
from fastapi import HTTPException

from models import FinalSignoff, InvoiceDecision, InvoicePay
from routers import invoices
from tests.test_invoice_workflow import APPROVER, HOD, env, submit, upload  # noqa: F401

NEHAL = {"id": "n1", "first_name": "Nehal", "last_name": "Shah", "email": "Nehal@Example.com"}   # env fixture: final approver = nehal@example.com


def to_accounts_approved(db):
    submit(upload())
    inv_id = db.tables["hr_invoices"][0]["id"]
    invoices.hod_approve(inv_id, InvoiceDecision(note="ok"), HOD)
    invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), APPROVER)
    return inv_id


def test_queue_is_empty_for_everyone_but_the_final_approver(env):
    db, _ = env
    to_accounts_approved(db)
    assert invoices.signoff_queue(APPROVER) == {"is_final_approver": False, "rows": []}
    assert invoices.signoff_queue(HOD)["is_final_approver"] is False
    q = invoices.signoff_queue(NEHAL)
    assert q["is_final_approver"] and len(q["rows"]) == 1 and q["rows"][0]["can_decide"] and q["rows"][0]["hod_name"] == "Hema Desai"
    assert "final_token" not in q["rows"][0]


def test_final_approver_signs_off_while_logged_in_then_accounts_pays(env):
    db, sent = env
    inv_id = to_accounts_approved(db)
    assert invoices.signoff_queue_decide(inv_id, FinalSignoff(approve=True, note="good"), NEHAL) == {"status": "signed_off"}
    row = db.tables["hr_invoices"][0]
    assert row["final_signoff_at"] and row["final_signoff_by"] == "Nehal Shah"
    assert any(e["action"] == "final_signoff" and e["actor_id"] == "n1" for e in db.tables["hr_invoice_events"])   # the audit trail names him
    assert any(to == "accounts@example.com" and "ready to pay" in s for to, s, _ in sent)
    assert any(to == "v@acme.com" and "fully approved" in s for to, s, _ in sent)                                  # vendor told
    from models import InvoicePay
    invoices.mark_paid(inv_id, InvoicePay(payment_ref="UTR1"), APPROVER)
    assert db.tables["hr_invoices"][0]["status"] == "paid"
    with pytest.raises(HTTPException) as e:                                                                          # cannot be decided twice, by link or by login
        invoices.signoff_queue_decide(inv_id, FinalSignoff(approve=True), NEHAL)
    assert e.value.status_code == 409


def test_final_approver_can_reject_with_a_reason(env):
    db, sent = env
    inv_id = to_accounts_approved(db)
    with pytest.raises(HTTPException) as e:
        invoices.signoff_queue_decide(inv_id, FinalSignoff(approve=False, note=" "), NEHAL)
    assert e.value.status_code == 400
    invoices.signoff_queue_decide(inv_id, FinalSignoff(approve=False, note="Wrong rate"), NEHAL)
    assert db.tables["hr_invoices"][0]["status"] == "rejected"
    assert any(to == "v@acme.com" and "Wrong rate" in b for to, _s, b in sent)


def test_nobody_else_can_use_the_login_sign_off(env):
    db, _ = env
    inv_id = to_accounts_approved(db)
    for who in (APPROVER, HOD, {"id": "z", "first_name": "No", "email": ""}):
        with pytest.raises(HTTPException) as e:
            invoices.signoff_queue_decide(inv_id, FinalSignoff(approve=True), who)
        assert e.value.status_code == 403
    assert not db.tables["hr_invoices"][0].get("final_signoff_at")


def test_final_approver_cannot_also_give_the_accounts_approval_or_sign_off_what_he_approved(env):
    db, _ = env
    submit(upload())
    inv_id = db.tables["hr_invoices"][0]["id"]
    invoices.hod_approve(inv_id, InvoiceDecision(note="ok"), HOD)
    with pytest.raises(HTTPException) as e:                                  # Nehal has the accounts role, but not both steps
        invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), NEHAL)
    assert e.value.status_code == 403
    invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), APPROVER)
    db.tables["hr_invoices"][0]["approved_by"] = "n1"                         # if the record somehow says he approved it, he cannot sign it off
    assert invoices.signoff_queue(NEHAL)["rows"][0]["can_decide"] is False
    with pytest.raises(HTTPException) as e:
        invoices.signoff_queue_decide(inv_id, FinalSignoff(approve=True), NEHAL)
    assert e.value.status_code == 403


def test_the_emailed_link_still_works(env):
    db, _ = env
    inv_id = to_accounts_approved(db)
    token = db.tables["hr_invoices"][0]["final_token"]
    assert invoices.signoff_decide(token, FinalSignoff(approve=True, name="Nehal")) == {"status": "signed_off"}
    assert db.tables["hr_invoices"][0]["final_signoff_by"] == "Nehal"


def test_vendor_tracking_shows_each_stage_as_it_happens(env):
    db, sent = env
    ref = submit(upload())["reference_no"]
    db.tables["hr_invoices"][0]["reference_no"] = ref
    inv_id = db.tables["hr_invoices"][0]["id"]

    def stages():
        return [(s["label"], s["state"]) for s in invoices.track_invoice(ref, "v@acme.com")["stages"]]

    assert stages() == [("Submitted", "done"), ("Verified", "done"), ("Approved by the department head", "current"), ("Approved by Accounts", "pending"),
                        ("Final sign-off", "pending"), ("Paid", "pending")]
    invoices.hod_approve(inv_id, InvoiceDecision(note="ok"), HOD)
    assert stages()[2] == ("Approved by the department head", "done") and stages()[3] == ("Approved by Accounts", "current")
    invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), APPROVER)
    invoices.signoff_queue_decide(inv_id, FinalSignoff(approve=True), NEHAL)
    assert stages()[4] == ("Final sign-off", "done") and stages()[5] == ("Paid", "current")
    vendor_mails = [s for to, s, _ in sent if to == "v@acme.com"]
    assert any("department head" in s for s in vendor_mails) and any("approved by Accounts" in s for s in vendor_mails) and any("fully approved" in s for s in vendor_mails)
    assert all(f"-{ref})" in s and "JADE-INV-" in s or "received" in s.lower() for s in vendor_mails)


def test_rejected_bill_shows_where_it_stopped(env):
    db, _ = env
    ref = submit(upload())["reference_no"]
    db.tables["hr_invoices"][0]["reference_no"] = ref
    invoices.hod_reject(db.tables["hr_invoices"][0]["id"], InvoiceDecision(note="not ours"), HOD)
    st = invoices.track_invoice(ref, "v@acme.com")["stages"]
    assert ("Not approved", "stopped") in [(s["label"], s["state"]) for s in st]


def test_received_email_carries_a_prefilled_tracking_link(env):
    _, sent = env
    ref = submit(upload(), email="v+x@acme.com")["reference_no"]
    body = [b for to, s, b in sent if to == "v+x@acme.com" and "received" in s][0]
    assert f"/invoices/submit?ref={ref}&email=v%2Bx%40acme.com" in body


def test_stage_emails_are_never_sent_for_employee_bills(env):
    from tests.test_employee_bills import EMP, bill, up
    db, sent = env
    bill(up(), user=EMP)
    inv = db.tables["hr_invoices"][0]
    before = len(sent)
    invoices._vendor_update(inv, "x", "y")
    assert len(sent) == before


JADEHR = {"id": "j1", "employee_code": "jadehr", "first_name": "Jade", "last_name": "HR", "email": "jadehr@example.com"}
NEHAL_ALL = {**NEHAL, "employee_code": "nehal"}
NIMIT = {"id": "m1", "employee_code": "14456", "first_name": "Nimit", "last_name": "", "email": "nimit@example.com"}


@pytest.mark.parametrize("who", [JADEHR, NEHAL_ALL, NIMIT], ids=["jadehr", "nehal", "nimit"])
def test_jadehr_and_nehal_logins_can_do_every_stage_of_one_bill(env, who):
    """Owner decision 2026-12-16: only these two logins may do several stages of the same bill, and anyone's HOD stage."""
    db, _ = env
    submit(upload())
    inv_id = db.tables["hr_invoices"][0]["id"]
    assert len(invoices.hod_queue(who)) == 1                      # sees bills routed to any HOD
    invoices.hod_approve(inv_id, InvoiceDecision(note="ok"), who)  # HOD stage of a bill routed to Hema
    invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), who)   # Accounts approval by the same person
    q = invoices.signoff_queue(who)
    assert q["is_final_approver"] and q["rows"][0]["can_decide"]
    assert invoices.signoff_queue_decide(inv_id, FinalSignoff(approve=True), who) == {"status": "signed_off"}
    invoices.mark_paid(inv_id, InvoicePay(payment_ref="UTR1"), who)
    assert db.tables["hr_invoices"][0]["status"] == "paid"


def test_all_stage_logins_may_also_approve_a_bill_they_submitted(env):
    db, _ = env
    submit(upload())
    row = db.tables["hr_invoices"][0]
    row["extracted"] = {**(row.get("extracted") or {}), "submitter": {"kind": "employee_bill", "employee_id": JADEHR["id"]}}
    invoices._not_own(row, JADEHR)                                   # no error for jadehr
    with pytest.raises(HTTPException):
        invoices._not_own(row, {"id": "j1", "employee_code": "14999"})   # anyone else is still blocked


def test_everyone_else_keeps_the_separation_of_duties(env):
    db, _ = env
    submit(upload())
    inv_id = db.tables["hr_invoices"][0]["id"]
    other = {"id": "x1", "employee_code": "14999", "first_name": "Not", "last_name": "Head", "email": "x@example.com"}
    with pytest.raises(HTTPException) as e:
        invoices.hod_approve(inv_id, InvoiceDecision(), other)
    assert e.value.status_code == 404 and invoices.hod_queue(other) == []
    assert not invoices._is_final_approver(other)
    invoices.hod_approve(inv_id, InvoiceDecision(), HOD)
    with pytest.raises(HTTPException) as e:                          # a HOD who decided cannot also give the Accounts approval
        invoices.approve_invoice(inv_id, InvoiceDecision(), {**HOD, "employee_code": "14998"})
    assert e.value.status_code == 403


def test_bills_get_a_proper_number_and_tracking_accepts_every_form_of_it(env):
    db, _ = env
    out = submit(upload())
    row = db.tables["hr_invoices"][0]
    ref = out["reference_no"]
    year = str(row["submitted_at"])[:4]
    assert out["bill_no"] == f"JADE-INV-{year}-{ref}" == invoices._bill_no(row)
    for form in (str(ref), f"#{ref}", out["bill_no"], f" {out['bill_no'].lower()} "):
        got = invoices.track_invoice(form, "v@acme.com")
        assert got["bill_no"] == out["bill_no"] and got["reference_no"] == ref
    with pytest.raises(HTTPException) as e:
        invoices.track_invoice("not a number", "v@acme.com")
    assert e.value.status_code == 404
