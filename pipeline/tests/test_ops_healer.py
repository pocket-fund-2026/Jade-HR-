import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import ops_healer as o  # noqa: E402


def probes(**kw):
    p = {"so": {"up": True},
         "bridge": {"logged_out": False}, "bills": {"api": True, "bridge": True, "stuck": 0}}
    for k, v in kw.items():
        p[k] = v
    return p


BF = lambda d: "ok"  # noqa: E731


class Healer(unittest.TestCase):
    def test_smartoffice_back_triggers_backfill_once(self):
        s, m, a = o.decide({"seen": True, "so_up": False}, probes(), 10_000, True, BF)
        self.assertEqual(a, ["attendance backfill ok"])
        s, m, a = o.decide(s, probes(), 20_000, True, BF)
        self.assertEqual(a, [])

    def test_bills_problem_alerts_once_then_reports_recovery(self):
        bad = probes(bills={"api": True, "bridge": False, "stuck": 0})
        s, m, _ = o.decide({"seen": True, "alert_ts": 0}, bad, 100_000, True, BF)
        self.assertTrue(any("PR dashboard to HR bills link" in x for x in m))
        s, m, _ = o.decide(s, bad, 200_000, True, BF)
        self.assertEqual(m, [])
        s, m, _ = o.decide(s, probes(), 300_000, True, BF)
        self.assertTrue(any("Bills are working again" in x for x in m))

    def test_alerts_are_batched_and_rate_limited(self):
        s, m, _ = o.decide({"seen": True, "alert_ts": 0}, probes(so={"up": False}, bridge={"logged_out": True}), 100_000, True, BF)
        self.assertEqual(len(m), 2)                                    # one message carries both
        s, m, _ = o.decide(s, probes(so={"up": False}, bridge={"logged_out": True}, bills={"api": False, "bridge": True, "stuck": 0}), 100_100, True, BF)
        self.assertEqual(m, [])                                        # held, not sent, inside 15 min
        s, m, _ = o.decide(s, probes(so={"up": False}, bridge={"logged_out": True}, bills={"api": False, "bridge": True, "stuck": 0}), 100_000 + 1000, True, BF)
        self.assertEqual(len(m), 1)                                    # released after the gap


class Sequences(unittest.TestCase):
    def test_a_fixed_counter_is_reported_once(self):
        s, m, _ = o.decide({"seen": True, "alert_ts": 0}, {**probes(), "seqs": 2}, 100_000, True, BF)
        self.assertTrue(any("stale reference counter" in x for x in m))
        s, m, _ = o.decide(s, {**probes(), "seqs": 0}, 200_000, True, BF)
        self.assertEqual(m, [])

    def test_sql_file_never_lowers_and_names_the_notice(self):
        sql = open(o.ALIGN_SQL_FILE).read()
        self.assertIn("setval(r.seq, m, true)", sql)
        self.assertIn("m > lv OR (m = lv AND NOT called)", sql)   # only raises
        self.assertNotIn("setval(r.seq, 1", sql)



class Mail(unittest.TestCase):
    def test_mail_failures_alert_once_and_report_recovery(self):
        bad = {**probes(), "mail": {"failed": 5, "error": "401 invalid token"}}
        s, m, _ = o.decide({"seen": True, "alert_ts": 0}, bad, 100_000, True, BF)
        self.assertTrue(any("HR email sending is failing" in x for x in m))
        s, m, _ = o.decide(s, bad, 200_000, True, BF)
        self.assertEqual(m, [])
        s, m, _ = o.decide(s, {**probes(), "mail": {"failed": 0, "error": ""}}, 300_000, True, BF)
        self.assertTrue(any("working again" in x for x in m))

    def test_one_or_two_failures_are_noise(self):
        s, m, _ = o.decide({"seen": True, "alert_ts": 0}, {**probes(), "mail": {"failed": 2, "error": "x"}}, 100_000, True, BF)
        self.assertEqual(m, [])

    def test_integrity_agent_silence_alerts_once_then_recovers(self):
        s, m, a = o.decide({"seen": True}, probes(integrity={"age_s": 600}), 1000, True, BF)
        self.assertEqual(m, [])
        s, m, a = o.decide(s, probes(integrity={"age_s": 3 * 3600}), 2000, True, BF)
        self.assertEqual(len(m), 1)
        self.assertIn("last ran 180 minutes ago", m[0])
        s, m, a = o.decide(s, probes(integrity={"age_s": 4 * 3600}), 3000, True, BF)
        self.assertEqual(m, [])  # not repeated
        s, m, a = o.decide(s, probes(integrity={"age_s": 100}), 4000, True, BF)
        self.assertEqual(len(m), 1)
        self.assertIn("running again", m[0])
        s, m, a = o.decide({"seen": True}, probes(integrity={"age_s": None}), 5000, True, BF)
        self.assertIn("never run", m[0])


    def test_no_bill_approvers_alerts_once_and_recovers(self):
        s, m, _ = o.decide({"seen": True, "alert_ts": 0}, probes(approvers={"count": 0}), 100_000, True, BF)
        self.assertTrue(any("NO bill approvers" in x for x in m))
        s, m, _ = o.decide(s, probes(approvers={"count": 0}), 200_000, True, BF)
        self.assertEqual(m, [])                                                    # not again
        s, m, _ = o.decide(s, probes(approvers={"count": 7}), 300_000, True, BF)
        self.assertTrue(any("back" in x for x in m))





if __name__ == "__main__":
    unittest.main()


def _stale_p(base, age):
    p = dict(base); p["punches"] = {"age_min": age}; return p


def test_stale_punches_in_staffed_hours_rerun_pull_and_alert_once():
    import datetime as _d, ops_healer as oh
    noon = _d.datetime(2026, 12, 21, 12, 0, tzinfo=oh.IST).timestamp()
    base = {"so": {"up": True},
            "bridge": {"logged_out": False}, "bills": {}, "mail": {"failed": 0}, "integrity": {"age_s": 1}, "approvers": {}, "seqs": 0}
    calls = []
    st, msgs, acts = oh.decide({}, _stale_p(base, 240), noon, dry=False, backfill=lambda d: calls.append(1) or "ok")
    assert calls and any("No new biometric punch" in m for m in msgs)
    st2, msgs2, _ = oh.decide(st, _stale_p(base, 250), noon + 300, dry=False, backfill=lambda d: calls.append(1) or "ok")
    assert len(calls) == 1 and not any("No new biometric punch" in m for m in msgs2)
    st3, msgs3, _ = oh.decide(st2, _stale_p(base, 5), noon + 1200, dry=False, backfill=lambda d: "ok")
    assert any("arriving again" in m for m in msgs3)
    night = _d.datetime(2026, 12, 21, 2, 0, tzinfo=oh.IST).timestamp()
    _, m4, _ = oh.decide({}, _stale_p(base, 600), night, dry=False, backfill=lambda d: "ok")
    assert not any("No new biometric punch" in m for m in m4)
