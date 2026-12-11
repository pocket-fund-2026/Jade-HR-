import os
import pytest
from datetime import date

os.environ.setdefault("SUPABASE_URL", "http://x")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "x")
os.environ.setdefault("JWT_SECRET", "x" * 40)

from fastapi import HTTPException
from routers.training import ScheduleIn, _check_times


def body(**kw):
    return ScheduleIn(start_date=date(2026, 12, 14), topic="OMS", **kw)


def test_valid_slot_passes():
    _check_times(body(start_time="10:00", end_time="13:00"))


def test_no_time_is_allowed():
    _check_times(body())


@pytest.mark.parametrize("start,end", [("10:00", "09:00"), ("10:00", "10:00"), ("25:00", "26:00"), ("9:00", "10:00")])
def test_bad_slot_rejected(start, end):
    with pytest.raises(HTTPException):
        _check_times(body(start_time=start, end_time=end))
