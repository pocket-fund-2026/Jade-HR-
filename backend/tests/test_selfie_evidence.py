from datetime import datetime, timezone

from models import SelfieCheckinRequest
from routers import selfie as s
from tests.fakedb import FakeDb

FENCE = {"id": "f1", "name": "Ballard Estate, Mint Road", "latitude": 18.9340, "longitude": 72.8400, "radius_m": 100, "center_confirmed": True, "is_active": True}
USER = {"id": "e1", "employee_code": "101", "location": "Ballard Estate"}


def req(**kw):
    return SelfieCheckinRequest(photo_base64="x", **kw)


def test_verdicts(monkeypatch):
    monkeypatch.setattr(s.geo, "load_fences", lambda *a, **k: [FENCE])
    assert s._location_verdict(USER, req())["fence_state"] == "no_location"
    assert s._location_verdict(USER, req(latitude=18.93405, longitude=72.84005, accuracy_m=8))["fence_state"] == "verified"
    out = s._location_verdict(USER, req(latitude=18.95, longitude=72.84, accuracy_m=10))
    assert out["fence_state"] == "outside" and out["distance_m"] > 1000
    assert s._location_verdict({**USER, "location": "Nowhere Branch"}, req(latitude=1, longitude=1))["fence_state"] == "no_fence"


def test_evidence_row_saved_and_missing_table_is_harmless(monkeypatch):
    monkeypatch.setattr(s.geo, "load_fences", lambda *a, **k: [FENCE])
    db = FakeDb(hr_selfie_checkins=[])
    monkeypatch.setattr(s, "supabase", db)
    now = datetime(2026, 12, 10, 4, 30, tzinfo=timezone.utc)
    out = s._record_evidence(USER, req(latitude=18.93405, longitude=72.84005, accuracy_m=8, device_time=now), "IN", now, "101/a.jpg")
    row = db.tables["hr_selfie_checkins"][0]
    assert out["fence_state"] == "verified" and row["direction"] == "IN" and row["photo_path"] == "101/a.jpg" and row["device_time"]

    class Boom:
        def table(self, n): raise Exception("relation does not exist")
    monkeypatch.setattr(s, "supabase", Boom())
    assert s._record_evidence(USER, req(), "IN", now, "p")["fence_state"] == "no_location"
