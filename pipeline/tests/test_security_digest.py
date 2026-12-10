import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import security_digest as s


class T(unittest.TestCase):
    def test_diff_and_run(self):
        s.STATE = os.path.join(tempfile.mkdtemp(), "x.json")
        sent = []
        a = {"console": ["A (1) [hr]"], "holders": {"roles.manage": ["A (1)"]}}
        b = {"console": ["A (1) [hr]", "B (2) [accounts]"], "holders": {"roles.manage": ["A (1)", "C (3)"]}}
        s.run(collect_fn=lambda: a, send=lambda *x: sent.append(x))
        self.assertIn("baseline", sent[0][1])
        s.run(collect_fn=lambda: b, send=lambda *x: sent.append(x))
        self.assertIn("CHANGES", sent[1][0])
        self.assertIn("+ roles.manage: C (3)", sent[1][1])
        self.assertIn("+ console login: B (2) [accounts]", sent[1][1])
        s.run(collect_fn=lambda: b, send=lambda *x: sent.append(x))
        self.assertNotIn("CHANGES", sent[2][0])


if __name__ == "__main__":
    unittest.main()
