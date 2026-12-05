from datetime import date

from routers.payroll import _layer_register, _register_override


def _reg(created="2026-11-30T10:00:00+00:00"):
    return _register_override({
        "shift_code": "A", "first_in": None, "last_out": None, "credit": 0, "late_count": None,
        "work_hours": 0, "ot_hours": 0, "created_at": created,
    })


def _manual(created, note="Manual correction"):
    return {"status_override": "present", "first_in": None, "last_out": None, "from_dispute": False, "note": note, "created_at": created}


def test_manual_edit_after_register_load_wins():
    ex = _manual("2026-12-02T09:00:00+00:00")
    assert _layer_register(ex, date(2026, 11, 10), _reg()) is ex


def test_older_manual_edit_still_loses_to_register():
    out = _layer_register(_manual("2026-11-20T09:00:00+00:00"), date(2026, 11, 10), _reg())
    assert out["register"]["credit"] == 0


def test_bulk_import_never_outranks_register():
    out = _layer_register(_manual("2026-12-02T09:00:00+00:00", "Bulk import"), date(2026, 11, 10), _reg())
    assert out["register"]["credit"] == 0
