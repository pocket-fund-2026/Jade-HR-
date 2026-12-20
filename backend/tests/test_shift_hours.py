import pytest

from shift_hours import hours_from_work_hours as h


@pytest.mark.parametrize("text,expected", [
    ("10:00am to 07:00pm Monday to Saturday", 9.0),
    ("10:00 am to 6:30 pm", 8.5),
    ("Monday to Friday - 10:00 am to 6:30 pm; Saturday – 10:00 am to 3:00 pm.", 8.5),
    ("9am - 5pm", 8.0),
    ("9:30 AM to 6:30 PM", 9.0),
    ("10:00am to 03:00pm", None),
    ("flexible", None), ("", None), (None, None),
])
def test_hours_from_work_hours(text, expected):
    assert h(text) == expected
