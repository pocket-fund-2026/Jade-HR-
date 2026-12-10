import os, sys, tempfile, unittest
from datetime import date
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import smartoffice_health_watch as w


class T(unittest.TestCase):
    def setUp(self):
        w.STATE = os.path.join(tempfile.mkdtemp(), "s.json")
        self.sent = []

    def go(self, age, log="", today=date(2026, 12, 10), now=1e9):
        rd = {"feeds": [{"feed": "Employee roster sync", "age_hours": age}]}
        return w.run(readiness=rd, log_text=log, send=lambda s, t: self.sent.append((s, t)), today=today, now=now)

    def test_fresh_no_alert(self):
        self.assertIn("fresh", self.go(10))
        self.assertEqual(self.sent, [])

    def test_stale_alerts_once_with_reason(self):
        log = 'x\nSmartOffice web login failed: SmartOffice says "Device count is exceeding then number of licensed employee"\n'
        self.assertEqual(self.go(50, log), "alerted")
        self.assertIn("Device count", self.sent[0][1])
        self.assertEqual(self.go(51, log, now=1e9 + 3600), "already alerted today")
        self.assertEqual(self.go(52, log, now=1e9 + 24 * 3600), "alerted")

    def test_red_card_window(self):
        self.assertIsNone(w.days_to_red_card(date(2026, 12, 10)))
        self.assertEqual(w.days_to_red_card(date(2026, 12, 20)), 3)
        self.assertEqual(w.days_to_red_card(date(2026, 12, 23)), 0)
        self.go(50, today=date(2026, 12, 21))
        self.assertIn("Red Card", self.sent[0][0])


if __name__ == "__main__":
    unittest.main()
