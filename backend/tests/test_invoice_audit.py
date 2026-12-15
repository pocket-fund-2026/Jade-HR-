from datetime import datetime, timezone

from invoice_audit import audit

NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)
EMPS = {"hod1": {"is_active": True, "hod": True}, "gone": {"is_active": False, "hod": True}, "nohod": {"is_active": True, "hod": False}, "emp1": {"is_active": True, "hod": False}}


def inv(i, **kw):
    base = {"id": i, "reference_no": int(i[1:]) if i[1:].isdigit() else 1, "vendor_name": "Acme", "vendor_email": "a@x.com", "invoice_number": f"N{i}", "amount": 100,
            "invoice_date": f"2026-11-{int(i[1:]) % 28 + 1:02d}", "status": "verified", "extracted": {}}
    base.update(kw)
    return base


def codes(findings):
    return sorted(f["code"] for f in findings)


def test_clean_pipeline_has_no_findings():
    chain = inv("b1", status="paid", hod_id="hod1", hod_approved_at="2026-12-01", final_signoff_at="2026-12-02", paid_at="2026-12-03T00:00:00+00:00",
                approved_at="2026-12-02T00:00:00+00:00", paid_by="acc", payment_ref="UTR123456789")
    pay = {"line_hash": "h", "bank_date": "2026-12-03", "description": "x", "amount": 100, "invoice_id": "b1", "difference": 0}
    assert audit([chain], [pay], [], EMPS, NOW) == []


def test_chain_skips_and_missing_utr_are_errors():
    a = inv("b1", status="paid", hod_id="hod1", paid_at="2026-12-14T00:00:00+00:00", paid_by="acc", payment_ref="")
    f = audit([a], [], [], EMPS, NOW)
    assert {"CHAIN_SKIPPED_HOD", "CHAIN_SKIPPED_SIGNOFF", "PAID_NO_UTR"} <= set(codes(f))
    assert all(x["severity"] == "error" for x in f)


def test_signoff_link_missing():
    a = inv("b1", status="approved", hod_id="hod1", hod_approved_at="2026-12-01")
    assert "SIGNOFF_LINK_MISSING" in codes(audit([a], [], [], EMPS, NOW))


def test_hod_gone_or_unflagged():
    assert codes(audit([inv("b1", hod_id="gone")], [], [], EMPS, NOW)) == ["HOD_GONE"]
    assert codes(audit([inv("b2", hod_id="nohod")], [], [], EMPS, NOW)) == ["HOD_GONE"]
    assert audit([inv("b3", hod_id="hod1")], [], [], EMPS, NOW) == []


def test_paid_not_in_bank_only_after_grace():
    young = inv("b1", status="paid", paid_at="2026-12-13T00:00:00+00:00", paid_by="a")
    old = inv("b2", status="paid", paid_at="2026-12-01T00:00:00+00:00", paid_by="a")
    assert codes(audit([young], [], [], EMPS, NOW)) == []
    assert codes(audit([old], [], [], EMPS, NOW)) == ["PAID_NOT_IN_BANK"]


def test_duplicate_utr_and_duplicate_bill():
    a = inv("b1", status="paid", payment_ref="UTR-998877", paid_at="2026-12-14T00:00:00+00:00", paid_by="a", invoice_date="2026-11-01", vendor_name="X")
    b = inv("b2", status="paid", payment_ref="utr998877", paid_at="2026-12-14T00:00:00+00:00", paid_by="a", invoice_date="2026-11-01", vendor_name="X")
    c = codes(audit([a, b], [], [], EMPS, NOW))
    assert c.count("DUPLICATE_UTR") == 2 and c.count("POSSIBLE_DUPLICATE_BILL") == 1


def test_rejected_duplicate_is_ignored():
    a = inv("b1", invoice_date="2026-11-01")
    b = inv("b2", invoice_date="2026-11-01", status="rejected")
    assert audit([a, b], [], [], EMPS, NOW) == []


def test_maker_checker_breach():
    e = inv("b1", extracted={"submitter": {"kind": "employee_bill", "employee_id": "emp1", "name": "Em"}})
    ev = [{"invoice_id": "b1", "action": "approved", "actor_id": "emp1"}, {"invoice_id": "b1", "action": "submitted", "actor_id": "emp1"}]
    assert codes(audit([e], [], ev, EMPS, NOW)) == ["MAKER_CHECKER"]


def test_bank_payment_findings():
    a = inv("b1", status="approved")
    pays = [{"line_hash": "h1", "bank_date": "2026-12-01", "description": "d", "amount": 90, "invoice_id": "b1", "difference": -10},
            {"line_hash": "h2", "bank_date": "2026-12-01", "description": "NEFT RANDOM", "amount": 55, "invoice_id": None, "difference": 0},
            {"line_hash": "h3", "bank_date": "2026-12-14", "description": "fresh", "amount": 5, "invoice_id": None, "difference": 0}]
    assert codes(audit([a], pays, [], EMPS, NOW)) == ["AMOUNT_DIFFERS", "PAYMENT_ON_UNPAID", "UNMATCHED_BANK_PAYMENT"]


def test_bad_row_never_breaks_the_audit():
    bad = {"id": "z1", "status": "paid", "amount": None, "paid_at": "garbage", "hod_id": "hod1"}
    assert isinstance(audit([bad, inv("b1", hod_id="gone")], [], [], EMPS, NOW), list)
