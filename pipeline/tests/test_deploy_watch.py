import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import deploy_salary_watch as w


class T(unittest.TestCase):
    def setUp(self):
        w.STATE = os.path.join(tempfile.mkdtemp(), "s.json")
        self.sent = []

    def go(self, commit, snap, now):
        return w.run(health=lambda: commit, snap=lambda: snap, send=lambda s, t: self.sent.append((s, t)), now=now)

    def test_flow(self):
        s1 = {"1": {"name": "A", "code": "X1", "ctc": 50000}, "2": {"name": "B", "code": "X2", "ctc": 30000}}
        self.assertIn("baseline", self.go("aaaa1111", s1, 1000))
        self.assertEqual(self.go("aaaa1111", s1, 1100), "no change")
        self.assertIn("0 drops", self.go("bbbb2222", {**s1, "1": {"name": "A", "code": "X1", "ctc": 55000}}, 1200))
        self.assertEqual(self.sent, [])
        bad = {"1": {"name": "A", "code": "X1", "ctc": 0}}  # A zeroed, B vanished
        self.assertIn("2 drops", self.go("cccc3333", bad, 1300))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("A (X1)", self.sent[0][1])
        self.assertIn("B (X2)", self.sent[0][1])
        # baseline kept (not overwritten with the bad values)
        self.assertEqual(w._load()["snapshot"]["1"]["ctc"], 55000)

    def test_refresh_after_interval(self):
        s = {"1": {"name": "A", "code": "X1", "ctc": 10}}
        self.go("a", s, 0)
        self.assertEqual(self.go("a", s, w.REFRESH_S + 5), "baseline refreshed")


if __name__ == "__main__":
    unittest.main()
