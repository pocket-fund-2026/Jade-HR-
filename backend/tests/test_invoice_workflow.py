"""Drives the real invoice router end to end (submit -> verify -> approve ->
pay) against an in-memory stand-in for Supabase, capturing emails."""
import base64
import itertools

import pytest
from fastapi import HTTPException

import email_service
from models import FinalSignoff, InvoiceDecision, InvoicePay, InvoiceSubmit, OnboardingUpload
from routers import invoices

DOC = "ACME Textiles Pvt Ltd\nInvoice No: INV_2026_0042\nGrand Total Rs. 11,800.00"


class Q:
    def __init__(self, db, name):
        self.db, self.name, self.rows, self.f, self.op, self.payload, self.single = db, name, None, [], "select", None, False

    def select(self, *_a): return self
    def insert(self, row): self.op, self.payload = "insert", row; return self
    def update(self, row): self.op, self.payload = "update", row; return self
    def eq(self, k, v):
        def get(r):
            if "->" not in k:
                return r.get(k)
            cur = r
            for part in k.replace("->>", "->").split("->"):
                cur = cur.get(part) if isinstance(cur, dict) else None
            return cur
        self.f.append(lambda r: get(r) == v)
        return self
    def order(self, *_a, **_k): return self
    def limit(self, *_a): return self
    def maybe_single(self): self.single = True; return self

    @property
    def not_(self): self.neg = True; return self

    def in_(self, k, vals):
        if getattr(self, "neg", False):
            self.f.append(lambda r: r.get(k) not in vals)
        else:
            self.f.append(lambda r: r.get(k) in vals)
        return self

    def execute(self):
        table = self.db.tables.setdefault(self.name, [])
        match = [r for r in table if all(f(r) for f in self.f)]
        if self.op == "insert":
            row = {"id": f"id{next(self.db.ids)}", "reference_no": 5000 + next(self.db.ids), "submitted_at": "2026-11-07T00:00:00+00:00", "status": "pending_verification", **self.payload}
            table.append(row)
            return type("R", (), {"data": [dict(row)]})
        if self.op == "update":
            for r in match: r.update(self.payload)
            return type("R", (), {"data": [dict(r) for r in match]})
        data = [dict(r) for r in match]
        return type("R", (), {"data": (data[0] if data else None) if self.single else data})


class Bucket:
    def __init__(self, db): self.db = db
    def upload(self, path, data, _o): self.db.files[path] = data
    def download(self, path):
        if path not in self.db.files: raise KeyError(path)
        return self.db.files[path]
    def create_signed_url(self, path, _t): return {"signedURL": f"https://signed/{path}"}


class DB:
    def __init__(self):
        self.tables, self.files, self.ids = {}, {}, itertools.count(1)
        self.storage = type("S", (), {"from_": lambda _s, _b: Bucket(self)})()

    def table(self, name): return Q(self, name)


@pytest.fixture
def env(monkeypatch):
    db, sent = DB(), []
    monkeypatch.setattr(invoices, "supabase", db)
    monkeypatch.setattr(invoices, "maybe_single_data", lambda r: r.data)
    monkeypatch.setattr(invoices, "extract_text", lambda data, ct: data.decode() if ct == "application/pdf" else "")
    monkeypatch.setattr(email_service, "send_email_detailed", lambda to, subject, body, **k: sent.append((to, subject, body)) or (True, None))
    monkeypatch.setattr(invoices, "ACCOUNTING_EMAIL", "accounts@example.com")
    monkeypatch.setattr(invoices, "FINAL_APPROVER_EMAIL", "nehal@example.com")
    db.tables["hr_employees"] = [{"id": "h1", "first_name": "Hema", "last_name": "Desai", "email": "hema@example.com", "is_active": True, "department": "Design", "invoice_hod": True},
                                 {"id": "x1", "first_name": "Not", "last_name": "Head", "email": "x@example.com", "is_active": True, "department": "Design"}]
    db.tables["hr_employee_profile"] = [{"employee_id": "h1", "head_of_department": True}, {"employee_id": "x1", "head_of_department": False}]
    return db, sent


MAGIC = {"application/pdf": b"%PDF-1.4\n", "image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff\xe0", "image/webp": b"RIFF\0\0\0\0WEBP"}


def _blob(text, ct):
    return MAGIC.get(ct, b"") + text.encode()


def upload(text=DOC, ct="application/pdf"):
    return invoices.upload_attachment(OnboardingUpload(filename="x", content_type=ct, content_base64=base64.b64encode(_blob(text, ct)).decode()))["path"]


def submit(path, number="INV_2026_0042", amount=11800, email="v@acme.com", hod="h1"):
    return invoices.submit_invoice(InvoiceSubmit(vendor_name="ACME", vendor_email=email, vendor_phone="999", invoice_number=number, amount=amount, attachment_path=path, hod_id=hod))


APPROVER = {"id": "u1", "first_name": "Asha", "last_name": "Rao"}
HOD = {"id": "h1", "first_name": "Hema", "last_name": "Desai"}


def hod_ok(inv_id):
    invoices.hod_approve(inv_id, InvoiceDecision(note="fine"), HOD)




def test_happy_path_hod_accounts_final_signoff_then_pay_with_utr(env):
    db, sent = env
    out = submit(upload())
    assert out["status"] == "verified" and out["reference_no"]
    inv_id = db.tables["hr_invoices"][0]["id"]
    assert any(to == "hema@example.com" and "approval" in subj.lower() for to, subj, _ in sent)  # routed HOD is told

    with pytest.raises(HTTPException) as e:  # Accounts cannot go before the HOD
        invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), APPROVER)
    assert e.value.status_code == 409
    hod_ok(inv_id)
    assert db.tables["hr_invoices"][0]["status"] == "hod_approved" and db.tables["hr_invoices"][0]["hod_approved_at"]

    invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), APPROVER)
    row = db.tables["hr_invoices"][0]
    assert row["status"] == "approved" and row["approved_by"] == "u1" and row["final_token"]
    link = [b for to, _s, b in sent if to == "nehal@example.com"][-1]
    assert f"/invoices/signoff/{row['final_token']}" in link

    with pytest.raises(HTTPException) as e:  # no payment before the final sign-off
        invoices.mark_paid(inv_id, InvoicePay(payment_ref="UTR1"), APPROVER)
    assert e.value.status_code == 409
    invoices.signoff_decide(row["final_token"], FinalSignoff(approve=True, name="Nehal"))
    assert db.tables["hr_invoices"][0]["final_signoff_at"]
    with pytest.raises(HTTPException) as e:  # the sign-off link works once
        invoices.signoff_decide(row["final_token"], FinalSignoff(approve=True))
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:  # UTR is required
        invoices.mark_paid(inv_id, InvoicePay(payment_ref=" "), APPROVER)
    assert e.value.status_code == 400

    invoices.mark_paid(inv_id, InvoicePay(payment_ref="UTR1"), APPROVER)
    assert db.tables["hr_invoices"][0]["status"] == "paid"
    actions = [e["action"] for e in db.tables["hr_invoice_events"]]
    assert actions == ["submitted", "hod_approved", "approved", "final_signoff", "paid"]
    assert any(to == "v@acme.com" and "UTR1" in body for to, _s, body in sent)  # vendor gets the UTR


def test_vendor_must_pick_a_real_hod(env):
    for bad in (None, "", "x1", "nobody"):
        with pytest.raises(HTTPException) as e:
            submit(upload(), hod=bad)
        assert e.value.status_code == 400


def test_only_the_routed_hod_sees_and_decides(env):
    db, _ = env
    submit(upload())
    inv_id = db.tables["hr_invoices"][0]["id"]
    other = {"id": "x1", "first_name": "Not", "last_name": "Head"}
    with pytest.raises(HTTPException) as e:
        invoices.hod_approve(inv_id, InvoiceDecision(), other)
    assert e.value.status_code == 404
    assert invoices.hod_queue(other) == []
    assert len(invoices.hod_queue(HOD)) == 1


def test_hod_and_final_rejections_need_a_reason_and_tell_the_vendor(env):
    db, sent = env
    submit(upload())
    inv_id = db.tables["hr_invoices"][0]["id"]
    with pytest.raises(HTTPException) as e:
        invoices.hod_reject(inv_id, InvoiceDecision(note=" "), HOD)
    assert e.value.status_code == 400
    invoices.hod_reject(inv_id, InvoiceDecision(note="not ours"), HOD)
    assert db.tables["hr_invoices"][0]["status"] == "rejected"
    assert any(to == "v@acme.com" and "not approved" in subj for to, subj, _ in sent)


def test_track_shows_dates_and_utr_to_the_vendor_once_paid(env):
    db, _ = env
    ref = submit(upload())["reference_no"]
    row = db.tables["hr_invoices"][0]
    row.update({"reference_no": ref, "status": "paid", "payment_ref": "UTR99", "paid_at": "2026-11-09T00:00:00+00:00", "final_signoff_at": "2026-11-09T00:00:00+00:00"})
    out = invoices.track_invoice(ref, "v@acme.com")
    assert out["utr"] == "UTR99" and out["days_to_approval"] == 2 and out["approved_on"]


def test_mismatch_rejected_and_vendor_told_why(env):
    db, sent = env
    out = submit(upload(), amount=9999)
    assert out["status"] == "verification_rejected" and "not found" in out["reason"]
    assert sent[-1][0] == "v@acme.com" and "could not be verified" in sent[-1][1]
    with pytest.raises(HTTPException) as e:  # a rejected invoice can't be approved
        invoices.approve_invoice(db.tables["hr_invoices"][0]["id"], InvoiceDecision(), APPROVER)
    assert e.value.status_code == 409


def test_underscore_invoice_numbers_are_not_wildcard_duplicates(env):
    db, _ = env
    submit(upload("Invoice No: INV_1\nTotal 500.00"), number="INV_1", amount=500)
    out = submit(upload("Invoice No: INVX1\nTotal 500.00"), number="INVX1", amount=500)
    assert out["status"] == "verified"  # not flagged as a duplicate of INV_1
    dup = submit(upload("Invoice No: INV_1\nTotal 500.00"), number="inv_1", amount=500)
    assert dup["status"] == "verification_rejected" and "already submitted" in dup["reason"]


def test_unreadable_image_waits_for_manual_check_then_flows(env):
    db, _ = env
    out = submit(upload("img", "image/png"))
    assert out["status"] == "pending_verification"
    inv_id = db.tables["hr_invoices"][0]["id"]
    with pytest.raises(HTTPException):  # can't approve before verification
        invoices.approve_invoice(inv_id, InvoiceDecision(), APPROVER)
    invoices.manual_verify(inv_id, InvoiceDecision(note="checked"), True, APPROVER)
    assert db.tables["hr_invoices"][0]["status"] == "verified"
    hod_ok(inv_id)
    invoices.approve_invoice(inv_id, InvoiceDecision(), APPROVER)


def test_reasons_required_and_order_enforced(env):
    db, _ = env
    submit(upload())
    inv_id = db.tables["hr_invoices"][0]["id"]
    with pytest.raises(HTTPException) as e:
        invoices.reject_invoice(inv_id, InvoiceDecision(note=" "), APPROVER)
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:  # can't pay before approval
        invoices.mark_paid(inv_id, InvoicePay(), APPROVER)
    assert e.value.status_code == 409
    hod_ok(inv_id)
    invoices.approve_invoice(inv_id, InvoiceDecision(), APPROVER)
    with pytest.raises(HTTPException) as e:  # no second approval
        invoices.approve_invoice(inv_id, InvoiceDecision(), APPROVER)
    assert e.value.status_code == 409


def test_vendor_tracking_needs_matching_email(env):
    db, _ = env
    ref = submit(upload())["reference_no"]
    db.tables["hr_invoices"][0]["reference_no"] = ref
    # the stand-in can't filter by reference_no via .eq on the selected row; check the guard directly
    ok = invoices.track_invoice(ref, "V@acme.com")
    assert ok["status_label"] and "vendor_email" not in ok
    with pytest.raises(HTTPException) as e:
        invoices.track_invoice(ref, "stranger@x.com")
    assert e.value.status_code == 404


def test_bad_uploads_and_submissions_refused(env):
    with pytest.raises(HTTPException):
        invoices.upload_attachment(OnboardingUpload(filename="x.exe", content_type="application/x-msdownload", content_base64="AAAA"))
    with pytest.raises(HTTPException):
        submit("../../etc/passwd")
    with pytest.raises(HTTPException):
        submit(upload(), email="not-an-email")
    with pytest.raises(HTTPException):
        submit(upload(), amount=0)


def test_chaser_nudges_whoever_holds_each_bill(env):
    db, sent = env
    old = "2026-01-01T00:00:00+00:00"
    base = {"vendor_email": "v@x.com", "invoice_number": "N", "amount": 100, "extracted": {}, "submitted_at": old, "approved_at": old, "hod_approved_at": old}
    db.tables["hr_invoices"] = [
        {**base, "id": "1", "reference_no": 1, "vendor_name": "A", "status": "verified", "hod_id": "h1"},
        {**base, "id": "2", "reference_no": 2, "vendor_name": "B", "status": "hod_approved", "hod_id": "h1"},
        {**base, "id": "3", "reference_no": 3, "vendor_name": "C", "status": "approved", "hod_id": "h1", "final_token": "t" * 30},
        {**base, "id": "4", "reference_no": 4, "vendor_name": "D", "status": "approved", "hod_id": "h1", "final_token": "u" * 30, "final_signoff_at": old},
    ]
    out = invoices.chase_bills(dry_run=False, user=APPROVER)
    assert (out["awaiting_review"], out["awaiting_hod"], out["awaiting_accounts"], out["awaiting_signoff"], out["approved_unpaid"]) == (0, 1, 1, 1, 1)
    to = {t for t, _s, _b in sent}
    assert to == {"hema@example.com", "accounts@example.com", "nehal@example.com"}   # HR is not nagged about HOD-held bills
    assert any("/invoices/signoff/" + "t" * 30 in b for t, _s, b in sent if t == "nehal@example.com")
