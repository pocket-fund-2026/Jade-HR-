from datetime import date

from routers import celebrations as c


def test_ordinals():
    assert [c.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 101)] == ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "101st"]


def test_is_on_matches_month_day_only():
    assert c._is_on(date(1990, 12, 1), date(2026, 12, 1))
    assert not c._is_on(date(1990, 12, 2), date(2026, 12, 1))
    assert not c._is_on(None, date(2026, 12, 1))


def test_leap_day_celebrated_on_28_feb_in_common_years():
    assert c._is_on(date(1992, 2, 29), date(2026, 2, 28))
    assert not c._is_on(date(1992, 2, 29), date(2028, 2, 28))  # leap year: real day is the 29th
    assert c._is_on(date(1992, 2, 29), date(2028, 2, 29))


def test_birthday_email_is_personal_and_has_no_invented_facts():
    subject, body = c.birthday_email("Priya", "seed")
    assert "Priya" in subject and body.startswith("Dear Priya,") and "Tina" in body
    assert "year" not in body.lower().replace("year ahead", "")


def test_anniversary_email_states_years_and_milestone():
    subject, body = c.anniversary_email("Ravi", 5, "s")
    assert "5th work anniversary" in subject and "5 years" in body and "milestone" in body
    _, body1 = c.anniversary_email("Ravi", 1, "s")
    assert "1 year since" in body1 and "milestone" not in body1


def test_wording_is_stable_per_person_per_day():
    assert c.birthday_email("A", "x") == c.birthday_email("A", "x")
