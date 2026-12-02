import pytest
from fastapi import HTTPException

from models import OnboardingResolve
from routers import onboarding


def test_intern_is_preset_not_stored_category():
    assert onboarding._category_fields("intern") == ("factory_retail", True)
    assert onboarding._category_fields("corporate") == ("corporate", False)
    assert onboarding._category_fields("factory_retail") == ("factory_retail", False)


def test_intern_slot_is_known_to_the_late_engine():
    import payroll
    assert onboarding.INTERN_TIME_SLOT in payroll.SHIFT_START_BY_TIME_SLOT


def test_profile_row_only_sets_time_slot_when_given():
    assert "time_slot" not in onboarding._profile_row_from_submission({}, "e1")
    assert onboarding._profile_row_from_submission({}, "e1", onboarding.INTERN_TIME_SLOT)["time_slot"] == onboarding.INTERN_TIME_SLOT


class _Sub:
    def __init__(self, rows): self.rows = rows
    def table(self, name): self.name = name; return self
    def select(self, *_): return self
    def eq(self, *_): return self
    def maybe_single(self): return self
    def execute(self):
        class R: pass
        r = R(); r.data = self.rows; return r


def test_invalid_category_is_rejected_before_any_write(monkeypatch):
    monkeypatch.setattr(onboarding, "supabase", _Sub({"id": "s1", "status": "pending"}))
    with pytest.raises(HTTPException) as e:
        onboarding.resolve_submission("s1", OnboardingResolve(action="approve", employee_category="bogus"), {"id": "u"})
    assert e.value.status_code == 400


def test_custom_slot_overrides_intern_default_in_profile_row():
    row = onboarding._profile_row_from_submission({}, "e1", "11:00 AM – 8:00 PM")
    assert row["time_slot"] == "11:00 AM – 8:00 PM"


def test_unknown_shift_timing_rejected_before_any_write(monkeypatch):
    monkeypatch.setattr(onboarding, "supabase", _Sub([{"label": "10:00 AM – 7:00 PM"}]))
    # first lookup (the submission) is a dict, the slot lookup a list: serve both
    calls = {"n": 0}
    real = _Sub
    class Multi(real):
        def execute(self):
            calls["n"] += 1
            self.rows = {"id": "s1", "status": "pending"} if calls["n"] == 1 else [{"label": "10:00 AM – 7:00 PM"}]
            return super().execute()
    monkeypatch.setattr(onboarding, "supabase", Multi(None))
    with pytest.raises(HTTPException) as e:
        onboarding.resolve_submission("s1", OnboardingResolve(action="approve", employee_category="intern", time_slot="3:00 AM – 4:00 AM"), {"id": "u"})
    assert e.value.status_code == 400 and "Unknown shift timing" in e.value.detail


def test_pay_at_approval_needs_salary_edit(monkeypatch):
    calls = {"n": 0}
    class Multi(_Sub):
        def execute(self):
            calls["n"] += 1
            self.rows = {"id": "s1", "status": "pending"}
            return super().execute()
    monkeypatch.setattr(onboarding, "supabase", Multi(None))
    monkeypatch.setattr(onboarding, "user_can", lambda u, p: False)
    with pytest.raises(HTTPException) as e:
        onboarding.resolve_submission("s1", OnboardingResolve(action="approve", employee_category="intern", pay={"basic": 15000}), {"id": "u"})
    assert e.value.status_code == 403


class _Codes:
    def __init__(self, codes): self.codes = codes
    def table(self, *_): return self
    def select(self, *_): return self
    def execute(self):
        class R: pass
        r = R(); r.data = [{"employee_code": c} for c in self.codes]; return r


def test_intern_codes_come_from_their_own_series(monkeypatch):
    monkeypatch.setattr(onboarding, "supabase", _Codes(["14851", "14852", "21192", "21185", "70463", "jadehr"]))
    assert onboarding._next_employee_code(intern=True) == "21193"
    assert onboarding._next_employee_code() == "14853"


def test_intern_code_skips_taken_numbers(monkeypatch):
    monkeypatch.setattr(onboarding, "supabase", _Codes(["21193", "21194"]))
    assert onboarding._next_employee_code(intern=True) == "21195"
