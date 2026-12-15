import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import bills_reconciler as br  # noqa: E402

TUE, MON = date(2026, 12, 15), date(2026, 12, 14)


def rep(*fs):
    return {"findings": list(fs), "checked": {"bills": 3, "bank_payments": 1}, "errors": sum(f["severity"] == "error" for f in fs), "warnings": sum(f["severity"] == "warn" for f in fs)}


E1 = {"key": "A:1", "code": "A", "severity": "error", "ref": 1, "text": "bill one broken"}
E2 = {"key": "B:2", "code": "B", "severity": "error", "ref": 2, "text": "bill two broken"}
W1 = {"key": "W:3", "code": "W", "severity": "warn", "ref": 3, "text": "tidy me"}
S0 = {"errors": [], "had_problems": False, "digest_week": None}


class Decide(unittest.TestCase):
    def test_new_error_alerts_once_not_again(self):
        m, s = br.decide(S0, rep(E1), TUE)
        self.assertEqual(len(m), 1)
        m2, s2 = br.decide(s, rep(E1), TUE)
        self.assertEqual(m2, [])
        m3, _ = br.decide(s2, rep(E1, E2), TUE)
        self.assertEqual(len(m3), 1)
        self.assertIn("bill two", m3[0][1])
        self.assertNotIn("bill one", m3[0][1])

    def test_all_clear_once_after_problems(self):
        _, s = br.decide(S0, rep(E1), TUE)
        m, s2 = br.decide(s, rep(), TUE)
        self.assertEqual(len(m), 1)
        self.assertIn("resolved", m[0][0])
        self.assertEqual(br.decide(s2, rep(), TUE)[0], [])

    def test_no_all_clear_when_it_was_never_broken(self):
        self.assertEqual(br.decide(S0, rep(), TUE)[0], [])

    def test_warnings_only_in_monday_digest_once_a_week(self):
        self.assertEqual(br.decide(S0, rep(W1), TUE)[0], [])
        m, s = br.decide(S0, rep(W1), MON)
        self.assertEqual(len(m), 1)
        self.assertEqual(br.decide(s, rep(W1), MON)[0], [])

    def test_long_lists_are_capped(self):
        many = [{**E1, "key": f"A:{i}", "text": f"p{i}"} for i in range(40)]
        m, _ = br.decide(S0, rep(*many), TUE)
        self.assertIn("and 25 more", m[0][1])


class Run(unittest.TestCase):
    def setUp(self):
        br.STATE = f"/tmp/br_test_{os.getpid()}.json"
        if os.path.exists(br.STATE):
            os.remove(br.STATE)

    def tearDown(self):
        if os.path.exists(br.STATE):
            os.remove(br.STATE)

    def test_failed_read_raises_and_leaves_state_alone(self):
        def boom():
            raise RuntimeError("503")
        with self.assertRaises(RuntimeError):
            br.run(send=lambda s, t: None, fetch=boom, today=TUE)
        self.assertFalse(os.path.exists(br.STATE))

    def test_garbage_answer_is_not_a_clean_audit(self):
        with self.assertRaises(RuntimeError):
            br.run(send=lambda s, t: None, fetch=lambda: {"detail": "x"}, today=TUE)

    def test_dry_run_sends_but_does_not_save(self):
        sent = []
        br.run(dry=True, send=lambda s, t: sent.append(s), fetch=lambda: rep(E1), today=TUE)
        self.assertEqual(len(sent), 1)
        self.assertFalse(os.path.exists(br.STATE))

    def test_state_persists_between_runs(self):
        sent = []
        for _ in range(2):
            br.run(send=lambda s, t: sent.append(s), fetch=lambda: rep(E1), today=TUE)
        self.assertEqual(len(sent), 1)


if __name__ == "__main__":
    unittest.main()
