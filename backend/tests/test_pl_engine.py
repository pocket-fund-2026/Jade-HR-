from datetime import date

import pl_engine as pe

T = pe.LEDGER_IMPORT_TAG


def row(desc, amount, d):
    return {"remarks": f"{desc} {T}", "amount": amount, "entry_date": d, "transaction_type": "credit"}


LEDGER = [row("Opening Balance", 6, "2026-01-01"), row("Auto Credit", 2, "2026-11-10")]
CONF = {"confirmation_date": "2025-01-01", "location": "Madhu Estate, Mumbai", "date_of_joining": "2024-01-01"}


def test_ledger_balance_is_sum_of_rows():
    assert pe.simulate(CONF, LEDGER, [], date(2026, 11, 30))["balance"] == 8


def test_monthly_auto_credit_continues_after_import():
    sim = pe.simulate(CONF, LEDGER, [], date(2027, 1, 31))
    # Dec + Jan credits (+4); 12 <= HQ cap 15 so nothing expires on 1 Jan.
    assert sim["balance"] == 12


def test_leave_charged_after_cutoff_not_before():
    leaves = [("2026-10-20", "2026-10-22"), ("2026-12-01", "2026-12-02")]
    sim = pe.simulate(CONF, LEDGER, leaves, date(2026, 12, 5))
    assert sim["covered"] == {date(2026, 12, 1), date(2026, 12, 2)}
    assert sim["balance"] == 6


def test_shortfall_goes_to_absent_not_negative():
    one = [row("Opening Balance", 1, "2026-01-01")]
    leaves = [("2026-11-02", "2026-11-04")]
    sim = pe.simulate(CONF, one, leaves, date(2026, 11, 30))
    assert sim["covered"] == {date(2026, 11, 2)}
    assert sim["uncovered"] == {date(2026, 11, 3), date(2026, 11, 4)}
    assert sim["balance"] == 0


def test_probation_has_no_pl_even_with_balance():
    prob = {**CONF, "confirmation_date": None}
    sim = pe.simulate(prob, LEDGER, [("2026-11-02", "2026-11-02")], date(2026, 11, 30))
    assert sim["uncovered"] == {date(2026, 11, 2)}
    # No new credits until HR enters a confirmation date (owner, 22 Dec 2026): only HR's imported rows remain.
    assert pe.simulate(prob, LEDGER, [], date(2027, 3, 1))["balance"] == 8


def test_not_in_ledger_accrues_from_engine_start_only():
    """Confirmed long ago but missing from HR's sheet: monthly credits from the Dec cycle on, nothing back-dated
    into paid cycles, so a leave on 2 Dec (before the 10 Dec credit) is still uncovered."""
    old = {**CONF, "confirmation_date": "2026-05-01"}
    sim = pe.simulate(old, [], [("2026-12-02", "2026-12-02")], date(2027, 2, 1))
    assert all(e["date"] >= pe.NON_LEDGER_CREDITS_FROM for e in sim["events"] if e["kind"] == "auto_credit")
    assert sim["uncovered"] == {date(2026, 12, 2)}
    assert sim["balance"] == 4  # 10 Dec + 10 Jan (horizon 1 Feb)


def test_new_confirmation_on_or_before_15th_gets_two_then_two():
    c = {"confirmation_date": "2026-12-15", "date_of_joining": "2026-09-01", "location": "Ahmedabad"}
    sim = pe.simulate(c, [], [], date(2027, 1, 31))
    assert [e["amount"] for e in sim["events"] if e["kind"] == "auto_credit"] == [2.0, 2.0]  # 15 Dec, 10 Jan


def test_credit_starts_at_confirmation_date_not_joining_date():
    c = {"confirmation_date": "2026-12-16", "date_of_joining": "2026-09-01", "location": "Ahmedabad"}
    credits = [e for e in pe.simulate(c, [], [], date(2027, 1, 31))["events"] if e["kind"] == "auto_credit"]
    assert [(e["date"], e["amount"]) for e in credits] == [(date(2026, 12, 16), 1.0), (date(2027, 1, 10), 2.0)]


def test_old_joiner_missing_from_sheet_is_not_back_credited_for_years():
    old = {"confirmation_date": "2023-05-09", "date_of_joining": "2023-02-09", "location": "Madhu Estate, Mumbai"}
    assert pe.simulate(old, [], [], date(2026, 12, 16))["balance"] == 2.0  # only the 10 Dec credit, not 94 days


def test_unconfirmed_joiner_gets_no_pl():
    n = {"confirmation_date": None, "date_of_joining": "2026-10-05", "location": "Madhu Estate, Mumbai"}
    sim = pe.simulate(n, [], [("2026-12-20", "2026-12-20")], date(2027, 1, 31))
    assert sim["balance"] == 0 and sim["uncovered"] == {date(2026, 12, 20)}


def test_year_end_cap_expires_excess():
    big = [row("Opening Balance", 30, "2026-01-01")]
    retail = {**CONF, "location": "Ahmedabad"}
    sim = pe.simulate(retail, big, [], date(2027, 1, 1))
    assert sim["balance"] == 7 + 0 and any(e["kind"] == "expiry" for e in sim["events"])
    hq = pe.simulate(CONF, big, [], date(2027, 1, 1))
    assert hq["balance"] == 15


def test_credit_stops_after_exit():
    c = {**CONF, "exit_date": "2026-12-20"}
    sim = pe.simulate(c, LEDGER, [], date(2027, 3, 1))
    assert sim["balance"] == 10  # only the Dec credit


def test_period_ledger_opening_credit_debit_closing():
    sim = pe.simulate(CONF, LEDGER, [("2026-12-12", "2026-12-12")], date(2026, 12, 22))
    led = pe.period_ledger(sim, date(2026, 11, 23), date(2026, 12, 22))
    assert led == {"opening": 8.0, "credit": 2.0, "debit": 1.0, "closing": 9.0}


def test_compassionate_leave_uses_pl_balance_so_no_balance_is_absent():
    # Compassionate is ledger-governed: it is part of the types strip_uncovered_leave removes.
    assert "compassionate" in pe.MERGED_TYPES
    by_emp = {"e": {date(2026, 11, 18): "compassionate", date(2026, 11, 19): "comp_off"}}
    sims = {"e": {"uncovered": {date(2026, 11, 18), date(2026, 11, 19)}}}
    orig, pe.simulate_for = pe.simulate_for, lambda *a, **k: sims
    try:
        pe.strip_uncovered_leave(by_emp, date(2026, 11, 22), ["e"])
    finally:
        pe.simulate_for = orig
    assert by_emp["e"][date(2026, 11, 18)] == pe.UNCOVERED_LEAVE      # compassionate not covered -> marker (shown as approved leave without pay unless they worked)
    assert by_emp["e"][date(2026, 11, 19)] == "comp_off"  # comp-off has its own balance, untouched


def test_confirmed_27_nov_not_in_sheet_gets_policy_pl():
    """Hardik Chheda 14745: joined 29 Jun 2026, confirmed 27 Nov 2026, not in HR's ledger sheet."""
    h = {"confirmation_date": "2026-11-27", "date_of_joining": "2026-06-29", "location": "Madhu Estate, Mumbai"}
    assert pe.simulate(h, [], [], date(2026, 12, 9))["balance"] == 1.0     # 27 Nov, after the 15th
    assert pe.simulate(h, [], [], date(2026, 12, 10))["balance"] == 3.0    # + 2 on 10 Dec


class _Boom:
    def table(self, *a):
        raise ConnectionError("tunnel down")


class _Marker:
    def __init__(self, rows): self.rows = rows
    def table(self, *a): return self
    def select(self, *a): return self
    def eq(self, *a): return self
    def ilike(self, *a): return self
    def limit(self, *a): return self
    def execute(self):
        class R: pass
        r = R(); r.data = self.rows
        return r


def test_engine_switch_never_guesses_off_on_a_fresh_instance(monkeypatch):
    import pytest
    monkeypatch.setattr(pe.time, "sleep", lambda s: None)
    pe.reset_marker_cache()
    monkeypatch.setattr(pe, "supabase", _Boom())
    with pytest.raises(RuntimeError):
        pe.engine_active()


def test_engine_switch_keeps_last_read_value_on_error(monkeypatch):
    monkeypatch.setattr(pe.time, "sleep", lambda s: None)
    pe.reset_marker_cache()
    monkeypatch.setattr(pe, "supabase", _Marker([{"id": "m"}]))
    assert pe.engine_active() is True
    pe._marker_cache["at"] = 0.0  # cache expired
    monkeypatch.setattr(pe, "supabase", _Boom())
    assert pe.engine_active() is True
    pe.reset_marker_cache()


def test_exited_without_exit_date_gets_no_new_credits():
    gone = {**CONF, "employee_status": "Exited", "exit_date": None}
    assert pe.simulate(gone, LEDGER, [], date(2027, 1, 31))["balance"] == 8  # ledger only, no Dec/Jan credits
    still = {**CONF, "employee_status": "Active"}
    assert pe.simulate(still, LEDGER, [], date(2027, 1, 31))["balance"] == 12


def test_running_cycle_does_not_show_a_future_credit(monkeypatch):
    from datetime import datetime, timedelta, timezone
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    seen = []
    monkeypatch.setattr(pe, "simulate_for", lambda ids, horizon: seen.append(horizon) or {"e": {"events": []}})
    pe.ledger_for_period("e", today - timedelta(days=1), today + timedelta(days=30))
    pe.ledger_for_period_bulk(["e"], today - timedelta(days=1), today + timedelta(days=30))
    pe.ledger_for_period("e", date(2026, 10, 23), date(2026, 11, 22))
    assert seen == [today, today, min(today, date(2026, 11, 22))]
