import deduction_overrides as ov


def _set(monkeypatch, rows):
    ov.clear_cache()
    monkeypatch.setattr(ov, "_load", lambda y, m: {str(r["employee_id"]): r for r in rows})


def test_no_override_keeps_calculated(monkeypatch):
    _set(monkeypatch, [])
    out, used = ov.apply_overrides("e1", 2026, 11, {"ded_pf": 1800.0, "ded_tds": 0.0})
    assert out == {"ded_pf": 1800.0, "ded_tds": 0.0} and used == []


def test_override_replaces_only_set_keys_including_zero(monkeypatch):
    _set(monkeypatch, [{"employee_id": "e1", "ded_pf": 0, "ded_tds": 2500, "ded_esic": None}])
    out, used = ov.apply_overrides("e1", 2026, 11, {"ded_pf": 1800.0, "ded_esic": 90.0, "ded_tds": 0.0})
    assert out == {"ded_pf": 0.0, "ded_esic": 90.0, "ded_tds": 2500.0}
    assert sorted(used) == ["ded_pf", "ded_tds"]


def test_other_employee_untouched(monkeypatch):
    _set(monkeypatch, [{"employee_id": "e1", "ded_pf": 5}])
    out, used = ov.apply_overrides("e2", 2026, 11, {"ded_pf": 1800.0})
    assert out["ded_pf"] == 1800.0 and used == []


def test_missing_table_falls_back_to_calculated(monkeypatch):
    ov.clear_cache()
    class Boom:
        def table(self, *_): raise RuntimeError("relation does not exist")
    monkeypatch.setattr(ov, "supabase", Boom())
    out, used = ov.apply_overrides("e1", 2026, 12, {"ded_pf": 100.0})
    assert out["ded_pf"] == 100.0 and used == []
