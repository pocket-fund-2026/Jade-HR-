from types import SimpleNamespace

from routers import payroll


class Q:
    def __init__(self, rows): self.rows = rows
    def select(self, *a): return self
    def in_(self, col, vals): return Q([r for r in self.rows if r.get(col) in vals])
    def eq(self, col, val): return Q([r for r in self.rows if r.get(col) == val])
    def execute(self): return SimpleNamespace(data=self.rows)


def test_a_manager_who_left_is_not_mailed_even_if_typed_on_the_profile(monkeypatch):
    tables = {
        "hr_employee_profile": [
            {"employee_id": "e1", "reporting_to_id": "gone", "reporting_to_email": "left@x.com"},
            {"employee_id": "e2", "reporting_to_id": None, "reporting_to_email": "outside@x.com"},
        ],
        "hr_employees": [{"id": "gone", "email": "left@x.com", "is_active": False}],
    }
    monkeypatch.setattr(payroll, "supabase", SimpleNamespace(table=lambda n: Q(tables[n])))
    assert payroll._reporting_manager_emails({"e1", "e2"}) == {"e2": ["outside@x.com"]}
