"""Offer signed -> joining-form details reach the employee record (blanks only, never creates one)."""
from routers import offers, onboarding


class _R:
    def __init__(self, d): self.data = d


class _Q:
    def __init__(self, db, name): self.db, self.name, self.f, self.op, self.p, self.single = db, name, [], "select", None, False
    def select(self, *_): return self
    def eq(self, c, v): self.f.append((c, v)); return self
    def order(self, *_a, **_k): return self
    def limit(self, *_): return self
    def maybe_single(self): self.single = True; return self
    def update(self, row): self.op, self.p = "update", row; return self
    def upsert(self, row, **_k): self.op, self.p = "upsert", row; return self
    def execute(self):
        t = self.db.t[self.name]
        if self.op == "select":
            rows = [r for r in t if all(r.get(c) == v for c, v in self.f)]
            return _R((rows[0] if rows else None) if self.single else rows) if not self.single or rows else None
        self.db.writes.append((self.name, self.op, self.p))
        return _R([self.p])


class _DB:
    def __init__(self, **t): self.t, self.writes = t, []
    def table(self, n): return _Q(self, n)


SUB = {"id": "S1", "status": "pending", "email": "asha@example.com", "full_name": "Asha Rao", "mobile": "999", "designation": "Designer",
       "department": "Design", "place_of_work": "Mumbai", "date_of_joining": "2026-12-22", "address_line1": "12 Road", "submitted_at": "1"}
LETTER = {"id": "L1", "letter_type": "offer_employment", "candidate_email": "Asha@Example.com", "field_values": {"employee_name": "Asha Rao"}}


def _mails(monkeypatch):
    m = []
    monkeypatch.setattr(offers.email_service, "send_email_detailed", lambda to, subj, text, **kw: m.append((to, subj, text)) or (True, None))
    return m


def test_not_yet_an_employee_tells_hr_and_creates_nobody(monkeypatch):
    db = _DB(hr_onboarding_submissions=[SUB], hr_employees=[], hr_employee_profile=[])
    monkeypatch.setattr(offers, "supabase", db); m = _mails(monkeypatch)
    note = offers._sync_after_signing(LETTER)
    assert "ready to approve" in note and db.writes == [] and len(m) == 1


def test_existing_employee_gets_blanks_filled_and_nothing_overwritten(monkeypatch):
    sub = {**SUB, "status": "approved", "created_employee_id": "E1"}
    db = _DB(hr_onboarding_submissions=[sub],
             hr_employees=[{"id": "E1", "email": "", "phone": "111", "designation": "", "department": "HR-set", "location": "", "date_of_joining": None}],
             hr_employee_profile=[{"employee_id": "E1", "address": "", "date_of_birth": "1990-01-01"}])
    monkeypatch.setattr(offers, "supabase", db); monkeypatch.setattr(onboarding, "supabase", db); m = _mails(monkeypatch)
    note = offers._sync_after_signing(LETTER)
    emp = next(w for w in db.writes if w[0] == "hr_employees")[2]
    assert emp["email"] == "asha@example.com" and emp["designation"] == "Designer"
    assert "phone" not in emp and "department" not in emp          # already set: kept
    prof = [w for w in db.writes if w[0] == "hr_employee_profile"]
    assert all("date_of_birth" not in w[2] for w in prof)
    assert "updated from the joining form" in note and len(m) == 1


def test_no_form_or_a_crash_never_blocks(monkeypatch):
    monkeypatch.setattr(offers, "supabase", _DB(hr_onboarding_submissions=[], hr_employees=[], hr_employee_profile=[])); _mails(monkeypatch)
    assert offers._sync_after_signing(LETTER) == "no joining form found"
    monkeypatch.setattr(offers, "supabase", None)
    assert offers._sync_after_signing(LETTER) == "sync skipped"
