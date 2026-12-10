import io, os, sys, tempfile, unittest, urllib.error
from datetime import date
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import console_smoke_check as c


def err(code, body=b'{"detail":"needs sql/101"}'):
    return urllib.error.HTTPError("u", code, "m", {}, io.BytesIO(body))


class T(unittest.TestCase):
    def setUp(self):
        c.STATE = os.path.join(tempfile.mkdtemp(), "s.json"); self.sent = []

    def go(self, failing, now):
        def fetch(path, tok):
            for p, e in failing.items():
                if path.startswith(p): raise e
            return b"[]"
        return c.run(token="t", fetch=fetch, send=lambda s, t: self.sent.append((s, t)), now=now, today=date(2026, 12, 10))

    def test_5xx_alerts_once_a_day_and_4xx_is_ignored(self):
        f = {"/api/absconding": err(503), "/api/disputes": err(403)}
        self.assertEqual(self.go(f, 1e9), "1 failing, 1 alerted")
        self.assertIn("needs sql/101", self.sent[0][1]); self.assertNotIn("disputes", self.sent[0][1])
        self.assertEqual(self.go(f, 1e9 + 2000), "1 failing, 0 alerted")
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.go({}, 1e9 + 3000), "all ok")
        self.assertEqual(self.go(f, 1e9 + 4000), "1 failing, 1 alerted")   # healed then failed again: alert again

    def test_unreachable(self):
        self.assertIn("1 alerted", self.go({"/api/employees": ConnectionError()}, 1e9))


if __name__ == "__main__":
    unittest.main()
