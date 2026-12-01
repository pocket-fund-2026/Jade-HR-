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
