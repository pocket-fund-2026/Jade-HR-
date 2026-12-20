"""Onboarding form changes from the 19 Dec 2026 meeting: current address (+ same-as-permanent) and offer-letter prefill."""
from routers import onboarding as ob

SUB = {"address_line1": "Flat 1", "address_line2": "Main Rd", "address_line3": "", "address_line4": "Mumbai - 400001 - India",
       "current_address_line1": "", "current_address_line2": "", "current_address_line3": "", "current_address_line4": "",
       "current_same_as_permanent": False}


def test_same_as_permanent_gives_the_permanent_address_as_current():
    row = ob._profile_row_from_submission({**SUB, "current_same_as_permanent": True}, "e1")
    assert row["current_address"] == row["permanent_address"] == "Flat 1\nMain Rd\nMumbai - 400001 - India"


def test_a_different_current_address_is_kept_separately():
    row = ob._profile_row_from_submission({**SUB, "current_address_line1": "PG 7", "current_address_line2": "Link Rd", "current_address_line4": "Pune - 411001 - India"}, "e1")
    assert row["current_address"] == "PG 7\nLink Rd\nPune - 411001 - India"
    assert row["permanent_address"].startswith("Flat 1")


def test_older_submission_without_current_address_falls_back_to_permanent():
    assert ob._profile_row_from_submission({k: v for k, v in SUB.items() if not k.startswith("current")}, "e1")["current_address"].startswith("Flat 1")


class _Q:
    def __init__(self, rows): self.rows = rows
    def select(self, *_): return self
    def in_(self, *_): return self
    def order(self, *_, **__): return self
    def limit(self, *_): return self
    def eq(self, *_): return self
    def execute(self):
        class R: pass
        r = R(); r.data = self.rows; return r


class _DB:
    def __init__(self, letters, people=()): self.l, self.p = letters, list(people)
    def table(self, name): return _Q(self.l if name == "hr_generated_letters" else self.p)


def test_offer_details_are_pulled_by_email_newest_first_and_skip_withdrawn(monkeypatch):
    letters = [
        {"letter_type": "offer_employment", "field_values": {"email": "A@x.com", "department": "Retail", "designation": "Sales Associate", "company_name": "JADE Lifestyles India", "approval_status": "cancelled"}},
        {"letter_type": "offer_employment", "field_values": {"email": "a@x.com", "department": "Retail", "designation": "Store Manager", "company_name": "JADE Lifestyles India", "reporting_manager": "Asha Rao"}},
    ]
    monkeypatch.setattr(ob, "supabase", _DB(letters, [{"id": "m1", "first_name": "Asha", "last_name": "Rao"}]))
    out = ob._offer_details_for({"email": "a@x.com", "full_name": "Anyone"})
    assert out["designation"] == "Store Manager" and out["department"] == "Retail" and out["company"] == "JADE Lifestyles India"
    assert out["reporting_to_id"] == "m1"


def test_internship_offer_sets_intern_category(monkeypatch):
    monkeypatch.setattr(ob, "supabase", _DB([{"letter_type": "offer_internship", "field_values": {"employee_name": "Riya Shah", "designation": "Design Intern"}}]))
    assert ob._offer_details_for({"email": "", "full_name": "riya shah"})["employee_category"] == "intern"


def test_no_offer_letter_or_a_failure_returns_nothing(monkeypatch):
    monkeypatch.setattr(ob, "supabase", _DB([]))
    assert ob._offer_details_for({"email": "z@x.com", "full_name": "Z"}) == {}
    class Boom:
        def table(self, _): raise RuntimeError("down")
    monkeypatch.setattr(ob, "supabase", Boom())
    assert ob._offer_details_for({"email": "z@x.com", "full_name": "Z"}) == {}
