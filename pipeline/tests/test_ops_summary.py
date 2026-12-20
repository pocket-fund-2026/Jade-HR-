import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import ops_summary as o  # noqa: E402

BIO = """[2026-12-13 23:00:10] [pipeline] biometric_sync.py -> failed
[2026-12-13 23:02:10] [pipeline] biometric_sync.py -> failed
[2026-12-14 04:40:07] [pipeline] biometric_sync.py -> ok
[2026-12-14 05:00:07] [pipeline] biometric_sync.py -> ok""".splitlines()
NOW = datetime(2026, 12, 14, 5, 0, tzinfo=timezone.utc)


class Summary(unittest.TestCase):
    def test_smartoffice_outage_is_first_failure_to_next_success(self):
        (e,) = o.smartoffice_episodes(BIO)
        self.assertEqual(int((e["end"] - e["start"]).total_seconds() // 60), 339)

    def test_email_counts_the_outage_and_says_when_it_is_over(self):
        eps = o.smartoffice_episodes(BIO)
        subject, body = o.build(eps, NOW, o.current_state(eps))
        self.assertIn("1 outage in the last 24h", subject)
        self.assertIn("5h 39m total", body)
        self.assertNotIn("ongoing", body)
        self.assertEqual(o.current_state(eps), "all checks healthy")

    def test_a_pull_still_failing_is_ongoing(self):
        eps = o.smartoffice_episodes(BIO[:2])
        self.assertIn("failing right now", o.current_state(eps))
        self.assertIn("still ongoing", o.build(eps, NOW, o.current_state(eps))[1])


if __name__ == "__main__":
    unittest.main()
