import pytest

import dispute_rules as r


def test_reason_needs_50_characters_for_every_type():
    assert r.reason_problem("x" * 49) and r.reason_problem("   ") and r.reason_problem(None)
    assert r.reason_problem("x" * 50) is None
    assert r.reason_problem("  " + "y" * 49 + "  ") and "49" in r.reason_problem("y" * 49)


@pytest.mark.parametrize("kind", ["missed_clock_in", "missed_clock_out", "both", "late_coming"])
def test_punch_and_late_disputes_need_a_proof_kind(kind):
    assert r.proof_problem(kind, "", has_image=True, has_cctv=False, has_geotag=False)
    assert r.proof_problem(kind, "register", has_image=True, has_cctv=False, has_geotag=False)   # a register photo is never a proof kind


@pytest.mark.parametrize("kind", ["leave", "weekly_off", "other"])
def test_other_disputes_need_the_reason_only(kind):
    assert r.proof_problem(kind, "", has_image=False, has_cctv=False, has_geotag=False) is None


def test_the_chosen_proof_must_actually_exist():
    assert r.proof_problem("both", "cctv", has_image=False, has_cctv=False, has_geotag=False)
    assert r.proof_problem("both", "cctv", has_image=True, has_cctv=False, has_geotag=False) is None   # photo of the CCTV screen
    assert r.proof_problem("both", "cctv", has_image=False, has_cctv=True, has_geotag=False) is None
    assert r.proof_problem("both", "selfie", has_image=False, has_cctv=True, has_geotag=True)
    assert r.proof_problem("both", "selfie", has_image=True, has_cctv=False, has_geotag=False) is None
    assert r.proof_problem("late_coming", "geotag", has_image=False, has_cctv=False, has_geotag=False)
    assert r.proof_problem("late_coming", "geotag", has_image=False, has_cctv=False, has_geotag=True) is None


def test_pending_disputes_are_flagged_never_rejected():
    short = r.flags_for_pending({"reason": "forgot", "issue_type": "both"}, has_cctv=False, has_geotag=False)
    assert len(short) == 2
    fine = r.flags_for_pending({"reason": "x" * 60, "issue_type": "both"}, has_cctv=True, has_geotag=False)
    assert fine == []
    assert r.flags_for_pending({"reason": "x" * 60, "issue_type": "leave"}, has_cctv=False, has_geotag=False) == []
