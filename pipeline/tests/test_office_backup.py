import calendar
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import office_backup_check as b  # noqa: E402

GOOD = {t: n for t, n in b.MINIMUM.items()}


def test_good_backup_passes_and_short_ones_fail():
    assert b.judge(GOOD, 67) == []
    assert "hr_employees" in b.judge({**GOOD, "hr_employees": 12}, 67)[0]
    assert b.judge(GOOD, 58) and b.judge({}, 0)


def test_age_comes_from_the_name():
    now = calendar.timegm((2026, 12, 25, 20, 30, 0))
    assert b.age_hours("/x/db-20261224-2030.sql.gz", now) == 24


def test_cleanup_keeps_newest_and_ignores_other_files():
    names = [f"files-202612{d:02d}-2030.tgz" for d in range(1, 6)] + ["db-20261201-2030.sql.gz", "notes.txt"]
    assert b.to_delete(names) == ["files-20261201-2030.tgz", "files-20261202-2030.tgz"]
