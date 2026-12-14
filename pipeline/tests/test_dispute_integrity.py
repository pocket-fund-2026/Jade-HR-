import os, sys, tempfile, unittest
from datetime import date
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import dispute_integrity_check as w

TODAY = date(2026, 12, 14)
EMP = {"first_name": "Jagdish", "last_name": "Sain", "employee_code": "14271"}


def disp(i, day, status="approved", filed="2026-12-05", emp="e1"):
    return {"id": i * 8, "employee_id": emp, "date": day, "status": status, "issue_type": "other", "created_at": filed, "hr_employees": EMP}


def leave(s, e, status="approved", typ="paid", emp="e1", filed="2026-12-01"):
    return {"employee_id": emp, "start_date": s, "end_date": e, "status": status, "leave_type": typ, "created_at": filed, "hr_employees": EMP}


def att(m):
    return lambda emp, a, b: [{"date": d, "status": s} for d, s in m.items()]


class T(unittest.TestCase):
    def setUp(self):
        w.STATE = os.path.join(tempfile.mkdtemp(), "s.json")
        self.sent = []

    def test_clean(self):
        r = w.find_problems([disp("a", "2026-12-01")], [leave("2026-12-02", "2026-12-03")],
                            att({"2026-12-01": "present", "2026-12-02": "leave", "2026-12-03": "leave"}), TODAY)
        self.assertEqual(r["failures"], [])
        self.assertEqual((r["disputes"], r["leaves"], r["employees"]), (1, 1, 1))

    def test_dispute_still_absent_fails(self):
        r = w.find_problems([disp("a", "2026-12-01")], [], att({"2026-12-01": "absent"}), TODAY)
        self.assertEqual(len(r["failures"]), 1)
        self.assertIn("2026-12-01", r["failures"][0])

    def test_leave_every_day_checked_and_unpaid_skipped(self):
        r = w.find_problems([], [leave("2026-12-02", "2026-12-04")], att({"2026-12-02": "leave", "2026-12-03": "absent", "2026-12-04": "leave"}), TODAY)
        self.assertEqual(len(r["failures"]), 1)
        r = w.find_problems([], [leave("2026-12-02", "2026-12-04", typ="unpaid")], att({"2026-12-03": "absent"}), TODAY)
        self.assertEqual(r["failures"], [])

    def test_missing_day_and_unreadable_employee_fail(self):
        r = w.find_problems([disp("a", "2026-12-01")], [], att({}), TODAY)
        self.assertIn("missing", r["failures"][0])
        def boom(*a): raise RuntimeError("503")
        r = w.find_problems([disp("a", "2026-12-01")], [], boom, TODAY)
        self.assertIn("could not be read", r["failures"][0])

    def test_pending_waiting_and_old_days_ignored(self):
        r = w.find_problems([disp("a", "2026-12-01", status="pending", filed="2026-12-05"), disp("b", "2026-01-01")], [],
                            att({"2026-12-01": "absent"}), TODAY)
        self.assertEqual(r["failures"], [])
        self.assertEqual(len(r["waiting"]), 1)

    def run_(self, disputes, attm):
        fetch = lambda p: disputes if p == "/api/disputes" else []
        return w.run(send=lambda s, t: self.sent.append(s), today=TODAY, fetch=fetch, attendance_for=att(attm), full=True)

    def test_alert_once_then_all_clear(self):
        d = [disp("a", "2026-12-01")]
        self.assertIn("1 failures", self.run_(d, {"2026-12-01": "absent"}))
        self.run_(d, {"2026-12-01": "absent"})
        self.assertEqual(len(self.sent), 1)  # same failure set: not repeated
        self.run_(d, {"2026-12-01": "present"})
        self.assertEqual(len(self.sent), 2)
        self.assertIn("again", self.sent[1])
        self.run_(d, {"2026-12-01": "present"})
        self.assertEqual(len(self.sent), 2)

    def test_rotating_batches_cover_everyone(self):
        ds = [disp(str(i), "2026-12-01", emp=f"e{i}") for i in range(6)]
        seen = []
        def a(e, x, y):
            seen.append(e)
            return [{"date": "2026-12-01", "status": "absent" if e == "e4" else "present"}]
        fetch = lambda p: ds if p == "/api/disputes" else []
        for _ in range(3):
            w.run(send=lambda s, t: self.sent.append(s), today=TODAY, fetch=fetch, attendance_for=a, batch=2)
        self.assertEqual(sorted(seen), [f"e{i}" for i in range(6)])  # each exactly once across 3 runs
        self.assertEqual(len(seen), 6)
        self.assertEqual(len(self.sent), 1)  # e4 found once, remembered, not re-alerted
        self.assertEqual(w._load()["cursor"], 0)

    def test_leave_absent_is_worded_as_balance_check(self):
        r = w.find_problems([], [leave("2026-12-02", "2026-12-02")], att({"2026-12-02": "absent"}), TODAY)
        self.assertIn("Paid Leave balance", r["failures"][0])
        fetch = lambda p: [] if p == "/api/disputes" else [leave("2026-12-02", "2026-12-02")]
        out = w.run(send=lambda s, t: self.sent.append(s), today=TODAY, fetch=fetch, attendance_for=att({"2026-12-02": "absent"}), full=True)
        self.assertIn("0 failures, 1 approved leave days not covered", out)
        self.assertEqual(self.sent, [])  # by design, never an alert


if __name__ == "__main__":
    unittest.main()
