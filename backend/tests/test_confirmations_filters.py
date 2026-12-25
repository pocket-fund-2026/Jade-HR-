"""Who appears on the probation lists: absconded / terminated people are left out,
a missing joining date does not hide anyone, and "today" is the date in India."""
from datetime import date, datetime, timedelta, timezone

import pytest

from fakedb import FakeDb
from routers import confirmations

TODAY = datetime.now(confirmations.IST).date()


def _emp(i, days_ago=100):
    return {"id": i, "employee_code": i, "first_name": i, "last_name": "", "is_active": True,
            "date_of_joining": None if days_ago is None else (TODAY - timedelta(days=days_ago)).isoformat()}


def _db(monkeypatch, emps, profiles, absconded=()):
    monkeypatch.setattr(confirmations, "supabase", FakeDb(hr_employees=emps, hr_employee_profile=profiles))
    monkeypatch.setattr(confirmations, "absconded_ids", lambda: set(absconded))


def _ids(status, month=None):
    return {r["employee_id"] for r in confirmations.list_confirmations(status=status, month=month, user={})}


GONE = ("case", "abs", "term", "exit", "notice")


def _gone_profiles(**extra):
    statuses = {"abs": "Absconded", "term": "Terminated", "exit": "Exited", "notice": "On Notice"}
    return [{"employee_id": i, "employee_status": statuses.get(i), **extra} for i in ("ok", *GONE)]


@pytest.mark.parametrize("status", ["due", "month"])
def test_gone_people_are_not_in_the_due_or_month_lists(monkeypatch, status):
    _db(monkeypatch, [_emp(i) for i in ("ok", *GONE)],
        _gone_profiles(probation_completion_date=TODAY.isoformat()), absconded=["case"])
    assert _ids(status, TODAY.strftime("%Y-%m")) == {"ok"}


def test_gone_people_are_not_in_unset_or_backfill(monkeypatch):
    _db(monkeypatch, [_emp(i, 200) for i in ("ok", *GONE)], _gone_profiles(), absconded=["case"])
    assert _ids("unset") == {"ok"}
    assert {r["employee_id"] for r in confirmations._backfill_candidates(126)} == {"ok"}


def test_confirmed_list_keeps_people_who_later_absconded_or_were_terminated(monkeypatch):
    _db(monkeypatch, [_emp(i) for i in ("case", "abs", "term")],
        _gone_profiles(confirmation_date="2026-01-01"), absconded=["case"])
    assert _ids("confirmed") == {"case", "abs", "term"}


def test_unset_includes_missing_joining_date_and_keeps_the_recent_cutoff(monkeypatch):
    _db(monkeypatch, [_emp("nodate", None), _emp("recent", 30), _emp("old", confirmations.UNSET_LOOKBACK_DAYS + 1)], [])
    rows = {r["employee_id"]: r for r in confirmations.list_confirmations(status="unset", month=None, user={})}
    assert set(rows) == {"nodate", "recent"}
    assert rows["nodate"]["date_of_joining"] is None


def test_today_is_the_date_in_india(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):  # 20:00 UTC on 31 Dec is already 1 Jan in India
            return datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(confirmations, "datetime", Clock)
    _db(monkeypatch, [_emp("a")], [{"employee_id": "a", "probation_completion_date": "2027-01-01"}])
    row = confirmations.list_confirmations(status="due", month=None, user={})[0]
    assert row["days_remaining"] == 0
    assert confirmations._today() == date(2027, 1, 1)
