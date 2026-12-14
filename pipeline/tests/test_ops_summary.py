import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import ops_summary as o  # noqa: E402

MON = """2026-12-10 13:10:04 ALERT 1+ changes are waiting to replicate to Supabase (two checks in a row).
2026-12-10 13:55:07 RECOVERED {}
2026-12-11 09:10:03 ALERT FAILED OVER: Supabase is now the primary (epoch 227). | Office database unreachable through the tunnel: HTTPError 502
2026-12-11 09:15:04 ALERT FAILED OVER: Supabase is now the primary (epoch 227).""".splitlines()
BIO = """[2026-12-13 23:00:10] [pipeline] biometric_sync.py -> failed
[2026-12-13 23:02:10] [pipeline] biometric_sync.py -> failed
[2026-12-14 04:40:07] [pipeline] biometric_sync.py -> ok
[2026-12-14 05:00:07] [pipeline] biometric_sync.py -> ok""".splitlines()
NOW = datetime(2026, 12, 14, 5, 0, tzinfo=timezone.utc)


class Summary(unittest.TestCase):
    def test_kinds_are_tracked_separately(self):
        eps = o.monitor_episodes(MON)
        by = {e["start"].day: e for e in eps if "failover" in e["kinds"] or "lag" in e["kinds"]}
        lag = next(e for e in eps if "lag" in e["kinds"])
        self.assertEqual((lag["end"] - lag["start"]).seconds // 60, 45)
        office = next(e for e in eps if "office" in e["kinds"])
        self.assertEqual((office["end"] - office["start"]).seconds // 60, 5)   # closed when the next alert no longer lists it
        fo = next(e for e in eps if "failover" in e["kinds"])
        self.assertIsNone(fo["end"])
        self.assertTrue(by)

    def test_smartoffice_outage_is_first_failure_to_next_success(self):
        (e,) = o.smartoffice_episodes(BIO)
        self.assertEqual(int((e["end"] - e["start"]).total_seconds() // 60), 339)

    def test_email_counts_and_never_mentions_lag_in_headline(self):
        subject, body = o.build(o.monitor_episodes(MON) + o.smartoffice_episodes(BIO), NOW, "all checks healthy")
        self.assertIn("2 outages in the last 24h", subject)   # SmartOffice + failover (office blip ended 12-11, lag excluded)
        self.assertIn("still ongoing", body)
        self.assertIn("5h 39m total", body)


if __name__ == "__main__":
    unittest.main()
