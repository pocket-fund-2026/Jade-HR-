import json, os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "problem_agent"))
import problem_agent as pa


class HoldForApproval(unittest.TestCase):
    def test_saves_patch_and_never_pushes(self):
        with tempfile.TemporaryDirectory() as state, tempfile.TemporaryDirectory() as run:
            calls = []
            class R:  # minimal CompletedProcess
                returncode, stdout, stderr = 0, "diff --git a/x b/x\n", ""
            def fake_sh(cmd, cwd, **k):
                calls.append(cmd); return R()
            ans = {"detail": "d", "reply": "r"}
            with mock.patch.object(pa, "STATE", state), mock.patch.object(pa, "sh", fake_sh), \
                 mock.patch.object(pa, "verify", lambda wt, f: (True, "ok")), mock.patch.object(pa, "alert", lambda *a, **k: None):
                st, reply = pa.hold_for_approval("/wt", {"id": "p1", "reported_by": "L", "where": "x", "what_happened": "y"}, ans, ["backend/a.py"], run)
            self.assertEqual(st, "awaiting_approval")
            self.assertTrue(os.path.exists(os.path.join(state, "pending", "p1", "change.patch")))
            self.assertFalse(any("push" in c for c in calls))
            self.assertEqual(json.load(open(os.path.join(state, "pending", "p1", "meta.json")))["files"], ["backend/a.py"])

    def test_failed_verification_goes_to_a_person(self):
        with tempfile.TemporaryDirectory() as state, tempfile.TemporaryDirectory() as run:
            with mock.patch.object(pa, "STATE", state), mock.patch.object(pa, "verify", lambda wt, f: (False, "boom")):
                st, _ = pa.hold_for_approval("/wt", {"id": "p1"}, {"detail": ""}, ["a"], run)
            self.assertEqual(st, "needs_person")
            self.assertFalse(os.path.exists(os.path.join(state, "pending", "p1")))


if __name__ == "__main__":
    unittest.main()
