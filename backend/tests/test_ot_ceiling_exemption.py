from payroll import _is_ot_eligible

HIGH = {"basic": 25100, "hra": 8300, "conveyance": 1600}


def test_above_ceiling_has_no_ot():
    assert _is_ot_eligible({**HIGH, "employee_code": "99999"}) is False


def test_sarita_exception_only():
    assert _is_ot_eligible({**HIGH, "employee_code": "14025"}) is True
    assert _is_ot_eligible({**HIGH, "employee_code": "14026"}) is False


def test_exception_still_respects_ot_applicable_off():
    assert _is_ot_eligible({**HIGH, "employee_code": "14025", "ot_applicable": False}) is False
