from datetime import date, datetime

from routers import late_policy as lp


def test_aip_enforcement_is_paused_until_23_december_2026(monkeypatch):
    class FakeDT:
        @staticmethod
        def now(tz=None): return datetime(2026, 12, 22, 9, 0, tzinfo=tz)
    monkeypatch.setattr(lp, "datetime", FakeDT)
    monkeypatch.setattr(lp, "_corporate_roster", lambda: (_ for _ in ()).throw(AssertionError("must not even read the roster while paused")))
    out = lp.enforce_aip(dry_run=False, user={"id": "u"})
    assert out["paused_until"] == "2026-12-23" and out["started"] == []


def test_the_pause_date_is_the_start_of_the_january_cycle():
    assert lp.AIP_ENFORCE_FROM == date(2026, 12, 23)
    assert lp._cycle_label_for(lp.AIP_ENFORCE_FROM) == (2027, 1)
