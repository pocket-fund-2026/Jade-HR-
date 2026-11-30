from datetime import date, time

from routers import payroll as pr


def _reg(credit=0.0, shift="A"):
    return {"status_override": "absent", "first_in": time(10, 0), "last_out": None,
            "register": {"credit": credit, "late_count": None, "shift_code": shift, "work_hours": 0.0, "ot_hours": 0.0}}


def _dispute(status="present"):
    return {"status_override": status, "first_in": time(11, 0), "last_out": time(20, 0), "from_dispute": True}


def test_register_wins_without_a_dispute():
    r = _reg(0.5, "P")
    assert pr._layer_register(None, date(2026, 11, 5), r) is r


def test_approved_dispute_lifts_register_day_to_full_day_with_its_times():
    out = pr._layer_register(_dispute(), date(2026, 11, 5), _reg(0.5, "P"))
    assert out["register"]["credit"] == 1.0
    assert out["status_override"] == "present"
    assert (out["first_in"], out["last_out"]) == (time(11, 0), time(20, 0))


def test_paid_cycles_before_nov_keep_the_sheet_exactly():
    r = _reg(0.5, "P")
    assert pr._layer_register(_dispute(), date(2026, 9, 10), r) is r


def test_full_credit_is_never_reduced():
    assert pr._layer_register(_dispute(), date(2026, 11, 5), _reg(1.0, "P"))["register"]["credit"] == 1.0


def test_register_pl_and_comp_off_days_show_as_leave_not_absent():
    row = {"shift_code": "PL", "first_in": None, "last_out": None, "credit": 1, "late_count": None, "work_hours": 0, "ot_hours": 0}
    o = pr._register_override(row)
    assert o["status_override"] == "leave" and o["register"]["leave_type"] == "paid"
    o = pr._register_override({**row, "shift_code": "CO"})
    assert o["status_override"] == "leave" and o["register"]["leave_type"] == "comp_off"
    assert pr._register_override({**row, "shift_code": "H"})["status_override"] == "holiday"
    assert pr._register_override({**row, "shift_code": "A"})["status_override"] == "absent"
