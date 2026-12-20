from arrears_auto import MIN_AMOUNT, plan, tag


def b(days, rate=1000.0):
    return {"paid_days": days, "day_rate": rate}


def test_raises_only_for_more_paid_days_at_the_frozen_rate():
    r = plan({"a": b(20), "b": b(20), "c": b(20)}, {"a": 21, "b": 20, "c": 19.5}, {})
    assert [i["employee_id"] for i in r["raise"]] == ["a"] and r["raise"][0]["amount"] == 1000.0
    assert r["reduced"] == [{"employee_id": "c", "delta_days": -0.5}] and r["unchanged"] == 1


def test_half_and_quarter_days_are_paid_proportionally():
    r = plan({"a": b(20, 1774.19)}, {"a": 20.75}, {})
    assert r["raise"][0]["amount"] == round(0.75 * 1774.19, 2)


def test_already_raised_money_is_not_raised_twice_and_only_the_extra_is():
    assert plan({"a": b(20)}, {"a": 21}, {"a": 1000.0})["raise"] == []
    assert plan({"a": b(20)}, {"a": 22}, {"a": 1000.0})["raise"][0]["amount"] == 1000.0


def test_nobody_without_a_baseline_or_rate_is_touched():
    r = plan({"a": b(20, 0)}, {"a": 21, "z": 30}, {})
    assert r["raise"] == [] and r["no_baseline"] == 1


def test_noise_below_a_rupee_is_ignored_and_tag_is_stable():
    assert plan({"a": b(20, 40)}, {"a": 20.02}, {})["raise"] == [] and MIN_AMOUNT == 1.0
    assert tag(2026, 11) == "[AUTO-CYCLE 2026-11]"
