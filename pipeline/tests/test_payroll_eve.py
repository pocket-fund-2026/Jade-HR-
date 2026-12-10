import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import payroll_eve_check as p


class T(unittest.TestCase):
    def test_build(self):
        s, i = p.build({"no_salary": [], "disputes": 0, "leave": 0, "absence": 0, "readiness": "ready"})
        self.assertIn("all clear", s); self.assertEqual(i, [])
        s, i = p.build({"no_salary": ["A (1)"], "disputes": 2, "leave": 0, "absence": 1, "readiness": "blocked"})
        self.assertIn("4 item", s); self.assertIn("1 active staff", i[0]); self.assertIn("blocked", i[-1])


if __name__ == "__main__":
    unittest.main()
