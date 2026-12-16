"""Security regressions for vendor billing and employee reimbursements."""
import base64
import re

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from models import EmployeeBillSubmit, FinalSignoff, InvoiceDecision, InvoiceSubmit, OnboardingUpload
from routers import invoices
from tests.test_invoice_workflow import APPROVER, DOC, HOD, _blob, env, submit, upload  # noqa: F401
from tests.test_employee_bills import EMP, OTHER, bill, up  # noqa: F401


def raw_upload(data: bytes, ct: str):
    return invoices.upload_attachment(OnboardingUpload(filename="x", content_type=ct, content_base64=base64.b64encode(data).decode()))


def test_upload_rejects_files_whose_bytes_do_not_match_the_declared_type(env):
    for data, ct in [(b"<html><script>alert(1)</script></html>", "application/pdf"), (b"MZ\x90\x00 exe", "image/png"),
                     (b"<svg onload=alert(1)>", "image/png"), (b"", "application/pdf")]:
        with pytest.raises(HTTPException) as e:
            raw_upload(data, ct)
        assert e.value.status_code == 400
    assert raw_upload(b"%PDF-1.4 ok", "application/pdf")["path"].endswith(".pdf")
    assert raw_upload(b"\xff\xd8\xff\xe0 jpg", "image/jpeg")["path"].endswith(".jpg")
    assert raw_upload(b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp")["path"].endswith(".webp")


def test_upload_trusts_the_bytes_not_the_label(env):
    db, _ = env
    out = raw_upload(b"\x89PNG\r\n\x1a\n data", "image/jpeg")        # a PNG sent as .jpg (the PR bridge labels by extension)
    assert out["content_type"] == "image/png" and out["path"].endswith(".png")
    assert db.files[out["path"]].startswith(b"\x89PNG")


def test_upload_names_are_unguessable_and_still_match_the_path_format(env):
    paths = {raw_upload(b"%PDF-1.4 a", "application/pdf")["path"] for _ in range(20)}
    assert len(paths) == 20
    assert all(re.fullmatch(r"[0-9]{8}_[0-9]{6}_[0-9]{16}\.pdf", p) for p in paths)


def test_a_file_cannot_be_attached_to_two_bills(env):
    db, _ = env
    path = upload()
    submit(path)
    with pytest.raises(HTTPException) as e:                       # another vendor re-using the same uploaded file
        submit(path, number="OTHER-1", email="other@x.com")
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:                       # an employee re-using the vendor's file
        bill(path)
    assert e.value.status_code == 400
    mine = up()
    bill(mine)
    with pytest.raises(HTTPException):                            # a second employee re-using the first employee's file
        bill(mine, user=OTHER, number="X-2")


def test_track_never_reveals_employee_or_photoshoot_bills(env):
    db, _ = env
    bill(up())
    row = db.tables["hr_invoices"][0]
    with pytest.raises(HTTPException) as e:
        invoices.track_invoice(row["reference_no"], EMP["email"])   # right reference AND right email: still refused
    assert e.value.status_code == 404
    row["extracted"]["submitter"]["kind"] = "photoshoot_bill"
    with pytest.raises(HTTPException):
        invoices.track_invoice(row["reference_no"], EMP["email"])


def test_track_for_vendors_still_works_and_hides_internals(env):
    ref = submit(upload())["reference_no"]
    out = invoices.track_invoice(ref, "v@acme.com")
    assert out["status_label"] and not ({"extracted", "vendor_email", "hod_id", "final_signoff_at", "payment_ref"} & set(out))


def test_hod_cannot_also_be_the_accounts_approver(env):
    db, _ = env
    submit(upload())
    inv_id = db.tables["hr_invoices"][0]["id"]
    invoices.hod_approve(inv_id, InvoiceDecision(note="ok"), HOD)
    with pytest.raises(HTTPException) as e:
        invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), {**APPROVER, "id": HOD["id"]})
    assert e.value.status_code == 403
    invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), APPROVER)   # a different person can


def test_only_the_routed_hod_can_see_or_decide_a_bill(env):
    db, _ = env
    submit(upload())
    inv_id = db.tables["hr_invoices"][0]["id"]
    stranger = {"id": "x1", "first_name": "Not", "last_name": "Head"}
    with pytest.raises(HTTPException) as e:
        invoices.hod_approve(inv_id, InvoiceDecision(note="ok"), stranger)
    assert e.value.status_code == 404
    with pytest.raises(HTTPException):
        invoices.hod_reject(inv_id, InvoiceDecision(note="no"), stranger)


def test_sign_off_token_is_long_unguessable_and_short_ones_are_refused(env):
    db, _ = env
    submit(upload())
    inv_id = db.tables["hr_invoices"][0]["id"]
    invoices.hod_approve(inv_id, InvoiceDecision(note="ok"), HOD)
    invoices.approve_invoice(inv_id, InvoiceDecision(note="ok"), APPROVER)
    token = db.tables["hr_invoices"][0]["final_token"]
    assert len(token) >= 40
    for bad in ("", "a", "x" * 19, "../../etc/passwd"):
        with pytest.raises(HTTPException) as e:
            invoices.signoff_view(bad)
        assert e.value.status_code == 404
    assert "final_token" not in invoices.get_invoice(inv_id, APPROVER)


def test_text_fields_are_length_capped():
    with pytest.raises(ValidationError):
        InvoiceSubmit(vendor_name="x" * 201, vendor_email="a@b.co", vendor_phone="1", invoice_number="1", amount=1, attachment_path="p")
    with pytest.raises(ValidationError):
        InvoiceSubmit(vendor_name="x", vendor_email="a@b.co", vendor_phone="1", invoice_number="1", amount=1, attachment_path="p", bill_details="y" * 2001)
    with pytest.raises(ValidationError):
        EmployeeBillSubmit(merchant="m", amount=1, attachment_path="p", bill_details="y" * 2001)
    with pytest.raises(ValidationError):
        FinalSignoff(note="n" * 1001)
    with pytest.raises(ValidationError):
        InvoiceDecision(note="n" * 1001)


def test_html_in_vendor_fields_is_escaped_in_emails(env, monkeypatch):
    import email_service
    bodies = []
    monkeypatch.setattr(email_service, "send_email_detailed", lambda to, subject, body, **k: bodies.append(k.get("html") or "") or (True, None))
    submit(upload(), email="v@acme.com")
    invoices._mail("a@b.co", "s", ["<script>alert(1)</script>", "x"])
    assert "<script>" not in bodies[-1] and "&lt;script&gt;" in bodies[-1]


# ── HOD visibility: a HOD only ever sees the bills routed to them ───────────────────────────────

def _two_departments(db):
    db.tables["hr_employees"] += [
        {"id": "p1", "first_name": "Pia", "last_name": "Rao", "email": "p@example.com", "is_active": True, "department": "Production", "invoice_hod": True},
        {"id": "d2", "first_name": "Dev", "last_name": "Sen", "email": "d@example.com", "is_active": True, "department": "Design", "invoice_hod": True}]   # a 2nd HOD in the SAME department as Hema
    db.tables["hr_employee_profile"] += [{"employee_id": "p1", "head_of_department": True}, {"employee_id": "d2", "head_of_department": True}]


def test_a_hod_sees_and_decides_only_bills_routed_to_them(env):
    from routers import invoices as inv_router
    db, _ = env
    _two_departments(db)
    submit(upload("Design Co\nInvoice No: D-1\nGrand Total Rs. 100.00"), number="D-1", amount=100, email="d@vendor.com", hod="h1")          # Design HOD Hema
    submit(upload("Prod Co\nInvoice No: P-1\nGrand Total Rs. 200.00"), number="P-1", amount=200, email="p@vendor.com", hod="p1")            # Production HOD Pia
    ids = {r["invoice_number"]: r["id"] for r in db.tables["hr_invoices"]}
    hema, pia = {"id": "h1", "first_name": "Hema"}, {"id": "p1", "first_name": "Pia"}
    dev = {"id": "d2", "first_name": "Dev"}                                                                                                      # another HOD, same department as Hema

    assert [r["invoice_number"] for r in inv_router.hod_queue(hema)] == ["D-1"]
    assert [r["invoice_number"] for r in inv_router.hod_queue(pia)] == ["P-1"]
    assert inv_router.hod_queue(dev) == []                                                                                                       # same department, not routed to them: nothing
    for outsider, bill in ((pia, "D-1"), (hema, "P-1"), (dev, "D-1")):
        for act in (inv_router.hod_approve, inv_router.hod_reject):
            with pytest.raises(HTTPException) as e:
                act(ids[bill], InvoiceDecision(note="x"), outsider)
            assert e.value.status_code == 404                                                                                                    # the bill does not exist for them
    assert {r["status"] for r in db.tables["hr_invoices"]} == {"verified"}                                                                      # nothing moved


def test_a_hod_cannot_open_the_accounts_screens(env):
    """Invoices list / detail / pay / reconcile all need invoices.* permissions, which an ordinary employee-HOD does not have."""
    import inspect
    from routers import invoice_reconciliation as rec
    src = inspect.getsource(invoices)
    for route in ("def list_invoices", "def get_invoice", "def manual_verify", "def approve_invoice", "def reject_invoice", "def mark_paid", "def chase_bills"):
        block = src[src.index(route) - 120: src.index(route) + 300]
        assert "require_permission(\"invoices." in block, route
    assert "require_permission(\"invoices.reconcile\"" in inspect.getsource(rec) and "require_permission(\"invoices.view\"" in inspect.getsource(rec)


# ── reroute to the right HOD ────────────────────────────────────────────────────────────────────

def test_hr_can_send_a_bill_to_the_right_hod_until_a_hod_has_decided(env):
    from models import RerouteHod
    db, sent = env
    _two_departments(db)
    submit(upload())                                    # vendor picked Hema (h1) by mistake
    inv_id = db.tables["hr_invoices"][0]["id"]
    out = invoices.reroute_hod(inv_id, RerouteHod(hod_id="p1", note="wrong department"), APPROVER)
    assert out["hod_name"] == "Pia Rao" and db.tables["hr_invoices"][0]["hod_id"] == "p1"
    assert invoices.hod_queue({"id": "h1"}) == [] and len(invoices.hod_queue({"id": "p1"})) == 1                    # moved, not copied
    assert any(to == "p@example.com" and "approval" in s.lower() for to, s, _ in sent)                                # the new HOD is told
    ev = [e for e in db.tables["hr_invoice_events"] if e["action"] == "rerouted"]
    assert len(ev) == 1 and "Hema Desai" in ev[0]["note"] and "Pia Rao" in ev[0]["note"] and ev[0]["actor_id"] == "u1"  # audit trail names who moved it
    invoices.hod_approve(inv_id, InvoiceDecision(note="ok"), {"id": "p1", "first_name": "Pia"})                        # the new HOD can act
    with pytest.raises(HTTPException) as e:                                                                          # once a HOD has decided it is locked
        invoices.reroute_hod(inv_id, RerouteHod(hod_id="h1"), APPROVER)
    assert e.value.status_code == 409


def test_reroute_refuses_bad_targets(env):
    from models import RerouteHod
    db, _ = env
    _two_departments(db)
    submit(upload())
    inv_id = db.tables["hr_invoices"][0]["id"]
    for target, code in (("h1", 400), ("x1", 400), ("nobody", 400), ("", 400)):                                       # same HOD / not a HOD / unknown / blank
        with pytest.raises(HTTPException) as e:
            invoices.reroute_hod(inv_id, RerouteHod(hod_id=target), APPROVER)
        assert e.value.status_code == code
    assert db.tables["hr_invoices"][0]["hod_id"] == "h1"


def test_reroute_is_for_hr_and_accounts_only():
    import inspect
    src = inspect.getsource(invoices.reroute_hod)
    assert 'Depends(require_permission("invoices.approve"))' in src      # an ordinary employee (or a HOD) cannot call it
    assert "_load(invoice_id" in src and "pending_verification" in src and "verified" in src


def test_hod_dropdown_tells_same_department_hods_apart(env):
    db, _ = env
    db.tables["hr_employees"][0]["location"] = "Pedder Road, Mumbai"
    db.tables["hr_employees"][1]["location"] = "Ahmedabad"
    db.tables["hr_employees"][1]["invoice_hod"] = True
    out = invoices.list_hods()
    assert {h["location"] for h in out} == {"Pedder Road, Mumbai", "Ahmedabad"}
    assert all({"id", "name", "department", "location"} == set(h) for h in out)


# ── HODs are the named bill approvers (Invoices > Bill approvers) ──────────────────────────────────

def test_hods_are_the_named_bill_approvers_never_the_final_approver_or_inactive_people(env, monkeypatch):
    db, _ = env
    db.tables["hr_employees"] += [
        {"id": "r1", "first_name": "Rita", "last_name": "Mgr", "email": "rita@example.com", "is_active": True, "department": "Sampling"},  # a reporting manager is NOT enough any more
        {"id": "n1", "first_name": "Nehal", "last_name": "Shah", "email": "nehal@example.com", "is_active": True, "department": "", "invoice_hod": True},
        {"id": "g1", "first_name": "Gone", "last_name": "Boss", "email": "gone@example.com", "is_active": False, "department": "Sampling", "invoice_hod": True}]
    db.tables["hr_employee_profile"] += [{"employee_id": "x2", "reporting_to_id": "r1"}]
    monkeypatch.setattr(invoices, "_final_approver_email", lambda: "nehal@example.com")
    ids = invoices._hod_ids()
    assert ids == {"h1"}                                 # only the flagged, active, non-final-approver person
    assert {h["id"] for h in invoices.list_hods()} == ids
    with pytest.raises(HTTPException):
        invoices._find_hod("r1")


def test_only_the_all_stage_logins_manage_approvers_and_changes_take_effect(env, monkeypatch):
    db, _ = env
    monkeypatch.setattr(invoices, "record_step", lambda *a, **k: None)
    db.tables["hr_employees"] += [{"id": "k1", "first_name": "Karishma", "last_name": "Mehta", "email": "karishma@example.com", "is_active": True, "department": "Retail", "location": "Pedder Road, Mumbai", "employee_code": "14111"},
                                  {"id": "noem", "first_name": "No", "last_name": "Email", "email": "", "is_active": True}]
    boss = {"id": "b1", "employee_code": "nehal"}
    with pytest.raises(HTTPException) as e:
        invoices._manage_approvers({"id": "u1", "employee_code": "14999"})
    assert e.value.status_code == 403
    assert invoices._manage_approvers(boss) is boss
    assert invoices.search_approvers("karish", boss)[0]["already"] is False
    assert invoices.search_approvers("k", boss) == []                       # too short to search
    assert "k1" not in invoices._hod_ids()
    invoices.add_approver("k1", boss)
    assert "k1" in invoices._hod_ids() and {a["id"] for a in invoices.list_approvers(boss)} == {"h1", "k1"}
    assert invoices.search_approvers("karishma@example", boss)[0]["already"] is True      # search by email works
    with pytest.raises(HTTPException) as e:
        invoices.add_approver("noem", boss)
    assert e.value.status_code == 400
    invoices.remove_approver("k1", boss)
    assert "k1" not in invoices._hod_ids()
    with pytest.raises(HTTPException) as e:                                 # Hema is the last one left: she cannot be removed
        invoices.remove_approver("h1", boss)
    assert e.value.status_code == 409 and "h1" in invoices._hod_ids()


def test_vendor_form_survives_a_database_without_the_invoice_hod_column(env, monkeypatch):
    """After a failback the office DB may not have sql/112 yet: fall back to the head-office HOD rule instead of breaking the form."""
    db, _ = env
    db.tables["hr_employees"][0]["location"] = "Madhu Estate, Mumbai"
    db.tables["hr_employees"][1]["location"] = "Madhu Estate, Mumbai"
    db.tables["hr_employee_profile"][0]["head_of_department"] = True      # Hema is a flagged head, Not Head is not
    real_table = db.table

    class NoColumn:
        def __init__(self, q): self.q = q
        def select(self, cols, *a, **k):
            if "invoice_hod" in cols:
                raise RuntimeError('column hr_employees.invoice_hod does not exist')
            return self.q.select(cols, *a, **k)
        def __getattr__(self, n): return getattr(self.q, n)

    monkeypatch.setattr(db, "table", lambda name: NoColumn(real_table(name)) if name == "hr_employees" else real_table(name))
    assert invoices._hod_ids() == {"h1"}
    assert [h["id"] for h in invoices.list_hods()] == ["h1"]
