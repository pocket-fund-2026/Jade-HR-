from datetime import time

import dispute_photo as p


def test_clean_read_keeps_good_fields_and_drops_bad_ones():
    r = p.clean_read({"time": "10:42", "date": "2026-12-14", "source": "Phone Clock", "confidence": 1.7, "note": "x" * 500})
    assert r == {"time": "10:42", "date": "2026-12-14", "source": "phone clock", "confidence": 1.0, "note": "x" * 300,
                 "kind": "clock", "summary": "", "people": [], "approved": None, "recommendation": None, "recommendation_reason": ""}
    bad = p.clean_read({"time": "25:99", "date": "yesterday", "source": "magic", "confidence": "high"})
    assert bad == {"time": None, "date": None, "source": "other", "confidence": 0.0, "note": "",
                   "kind": "other", "summary": "", "people": [], "approved": None, "recommendation": None, "recommendation_reason": ""}
    assert p.clean_read("garbage")["time"] is None and p.clean_read(None)["confidence"] == 0.0


def test_compare_matches_within_fifteen_minutes():
    read = p.clean_read({"time": "10:42", "date": "2026-12-14", "confidence": 0.9})
    assert p.compare(read, time(10, 30), time(19, 0), "2026-12-14")["status"] == "matches"
    assert p.compare(read, None, time(10, 50), "2026-12-14")["status"] == "matches"


def test_compare_flags_a_different_time_or_day():
    read = p.clean_read({"time": "10:42", "date": "2026-12-14", "confidence": 0.9})
    far = p.compare(read, time(9, 0), None, "2026-12-14")
    assert far["status"] == "differs" and "102 minutes" in far["text"]
    other_day = p.compare(read, time(10, 40), None, "2026-12-15")
    assert other_day["status"] == "differs" and "disputed day" in other_day["text"]


def test_compare_unreadable_and_no_claim():
    assert p.compare(None, time(10, 0), None, "2026-12-14")["status"] == "unreadable"
    assert p.compare({"time": None}, time(10, 0), None, "2026-12-14")["status"] == "unreadable"
    assert p.compare(p.clean_read({"time": "10:42"}), None, None, "2026-12-14")["status"] == "no_claim"


def test_chat_screenshot_gets_a_recommendation_for_hr():
    read = p.clean_read({"kind": "chat", "summary": "Manager says it is fine to take 3 Dec off.", "people": ["Asha", "Ravi"],
                         "approved": True, "confidence": 0.9, "recommendation": "approve", "recommendation_reason": "Manager agreed."})
    out = p.compare(read, None, None, "2026-12-03")
    assert out["status"] == "chat" and out["recommendation"] == "approve"
    assert "Chat screenshot (Asha, Ravi)" in out["text"] and "approval" in out["text"]


def test_unsure_or_low_confidence_chat_goes_to_a_person():
    assert p.chat_recommendation({"recommendation": "approve", "confidence": 0.3}) == "review"
    assert p.chat_recommendation({"approved": False, "confidence": 0.9}) == "reject"
    assert p.chat_recommendation({"approved": None, "confidence": 0.9}) == "review"


def test_clock_photo_recommendation_follows_the_match():
    near = p.compare(p.clean_read({"time": "10:40", "date": "2026-12-03", "confidence": 0.9}), "10:30", None, "2026-12-03")
    wrong_day = p.compare(p.clean_read({"time": "10:40", "date": "2026-12-01", "confidence": 0.9}), "10:30", None, "2026-12-03")
    nothing = p.compare(p.clean_read({}), "10:30", None, "2026-12-03")
    assert (near["recommendation"], wrong_day["recommendation"], nothing["recommendation"]) == ("approve", "reject", "review")
