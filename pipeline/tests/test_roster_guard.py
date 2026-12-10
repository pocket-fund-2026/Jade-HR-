"""Guards on the roster sync's destructive path. No network: the console API is replaced by a fake."""
import importlib.util
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load():
    sys.path.insert(0, ROOT)
    os.environ.setdefault("JADE_HR_USER", "svc")
    spec = importlib.util.spec_from_file_location("roster_sync_under_test", os.path.join(ROOT, "employee_roster_sync.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.STREAK_DAY_FILE = os.path.join(tempfile.mkdtemp(), "day.txt")
    return m


def emp(i, streak=0):
    return {"id": f"id{i}", "employee_code": f"E{i}", "role": "employee", "is_active": True, "first_name": "A", "last_name": "B",
            "roster_last_seen_at": "2026-12-01T00:00:00Z", "roster_unmatched_streak": streak}


def csv_for(codes):
    return "EmployeeCode,EmployeeName,Department,Status,DOJ\n" + "\n".join(f"{c},Name {c},Mumbai Pedder Road,Working,2020-01-01" for c in codes)


class Guard(unittest.TestCase):
    def setUp(self):
        self.m = load()
        self.calls = []

    def run_reconcile(self, existing, codes, new_only=False):
        def fake(token, method, path, body=None):
            self.calls.append((method, path))
            if method == "GET" and path == "/api/employees":
                return 200, existing
            if method == "GET":
                return 200, []
            return 200, {}
        self.m._api = fake
        return self.m.reconcile(csv_for(codes), "t", new_only=new_only)

    def deletes(self):
        return [c for c in self.calls if c[0] == "DELETE"]

    def test_empty_export_deletes_nobody(self):
        existing = [emp(i, streak=1) for i in range(20)]
        self.run_reconcile(existing, [])
        self.assertEqual(self.deletes(), [])
        self.assertFalse(any(c[0] == "PUT" and "streak" in str(c) for c in self.calls))

    def test_truncated_export_deletes_nobody(self):
        existing = [emp(i, streak=1) for i in range(20)]
        self.run_reconcile(existing, [f"E{i}" for i in range(10)])  # half the roster
        self.assertEqual(self.deletes(), [])

    def test_two_misses_delete_but_only_once_per_day(self):
        existing = [emp(i) for i in range(20)] + [emp(99, streak=1)]
        codes = [f"E{i}" for i in range(20)]
        self.run_reconcile(existing, codes)
        self.assertEqual(len(self.deletes()), 1)       # streak 1 -> 2 on the first run of the day
        self.calls.clear()
        existing2 = [emp(i) for i in range(20)] + [emp(98, streak=1)]
        self.run_reconcile(existing2, codes)           # a retry the same day must not count again
        self.assertEqual(self.deletes(), [])

    def test_delete_cap(self):
        existing = [emp(i) for i in range(100)] + [emp(200 + i, streak=1) for i in range(6)]
        self.run_reconcile(existing, [f"E{i}" for i in range(100)])
        self.assertEqual(len(self.deletes()), self.m.MAX_DELETES_PER_RUN)

    def test_name_only_onboarding_match_is_left_to_hr(self):
        subs = [{"id": "s1", "full_name": "Asha Rao", "place_of_work": "Somewhere Else"}]
        self.assertIsNone(self.m._match_onboarding_submission(subs, set(), "Asha Rao", "Pedder Road, Mumbai"))
        subs[0]["place_of_work"] = "Pedder Road, Mumbai"
        self.assertEqual(self.m._match_onboarding_submission(subs, set(), "Asha Rao", "Pedder Road, Mumbai"), "s1")


if __name__ == "__main__":
    unittest.main()


class LoginPause(unittest.TestCase):
    def test_pause_after_rejected_login(self):
        m = load()
        d = tempfile.mkdtemp()
        m.LOGIN_BLOCK_FILE = os.path.join(d, "block")
        os.environ["ROSTER_ENV_FILE"] = os.path.join(d, "missing.env")
        self.assertEqual(m.login_block_remaining_min(), 0)
        m._login_block_set(True)
        self.assertGreater(m.login_block_remaining_min(), 300)
        os.environ["ROSTER_FORCE"] = "1"
        try:
            self.assertEqual(m.login_block_remaining_min(), 0)
        finally:
            del os.environ["ROSTER_FORCE"]
        m._login_block_set(False)
        self.assertEqual(m.login_block_remaining_min(), 0)

    def test_editing_the_credentials_file_lifts_the_pause(self):
        m = load()
        d = tempfile.mkdtemp()
        m.LOGIN_BLOCK_FILE = os.path.join(d, "block")
        env = os.path.join(d, "sync.env")
        os.environ["ROSTER_ENV_FILE"] = env
        m._login_block_set(True)
        open(env, "w").write("x")
        os.utime(env, (os.path.getmtime(m.LOGIN_BLOCK_FILE) + 60,) * 2)
        self.assertEqual(m.login_block_remaining_min(), 0)
