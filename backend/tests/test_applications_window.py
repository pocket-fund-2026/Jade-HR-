from datetime import datetime

import pytest
from fastapi import HTTPException

import applications_window as aw
import auth


def at(*a):
    return datetime(*a, tzinfo=aw.IST)


def test_closes_noon_25th_and_reopens_after_the_26th():
    assert not aw.window(at(2026, 12, 25, 11, 59))["locked"]
    assert aw.window(at(2026, 12, 25, 12, 0))["locked"]
    assert aw.window(at(2026, 12, 26, 23, 59))["locked"]
    after = aw.window(at(2026, 12, 27, 0, 0))
    assert not after["locked"] and after["closes_at"].startswith("2027-01-25T12:00")


def test_staff_blocked_while_locked_but_console_logins_are_not(monkeypatch):
    monkeypatch.setattr(auth, "APPLICATIONS_OPEN", True)
    real = aw.window
    monkeypatch.setattr(aw, "window", lambda: real(at(2026, 12, 26, 9, 0)))
    with pytest.raises(HTTPException) as e:
        auth.ensure_applications_open({"role": "employee"})
    assert "27 December" in e.value.detail
    auth.ensure_applications_open({"role": "hr"})
    auth.ensure_applications_open({"role": "accounts"})
