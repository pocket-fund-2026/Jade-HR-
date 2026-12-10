import pytest
from fastapi import HTTPException

from models import AttachmentIn
from routers import disputes as d
from tests.fakedb import FakeDb

EMP = {"id": "e1", "role": "employee"}
HR = {"id": "hr1", "role": "hr"}


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    db = FakeDb(hr_attendance_disputes=[{"id": "d1", "employee_id": "e1", "status": "pending"}, {"id": "d2", "employee_id": "e1", "status": "approved"}],
                hr_dispute_attachments=[])
    monkeypatch.setattr(d, "supabase", db)
    monkeypatch.setattr(d, "ensure_applications_open", lambda u: None)
    monkeypatch.setattr(d, "user_can", lambda u, *k: u["role"] == "hr")
    monkeypatch.setattr(d, "_signed_urls", lambda paths: {p: "http://signed/" + p for p in paths if p})
    class _Q:
        def __init__(self, rows): self.rows = rows
        def eq(self, k, v): return _Q([r for r in self.rows if r.get(k) == v])
    monkeypatch.setattr(d, "fetch_all_paged", lambda t, c, o, f=lambda q: q: f(_Q(list(db.tables[t]))).rows if True else None)
    return db


def img(i, **kw):
    return AttachmentIn(kind="image", path=f"e1/20261210_{i}.jpg", filename=f"{i}.jpg", content_type="image/jpeg", latitude=18.93, longitude=72.84, **kw)


def clip(**kw):
    base = dict(kind="cctv", path="cctv/e1/clip.mp4", content_type="video/mp4", footage_time="09:42")
    base.update(kw)
    return AttachmentIn(**base)


def test_employee_adds_many_images_with_geotag(fake):
    out = d.add_attachments("d1", [img(1), img(2), img(3)], user=EMP)
    assert len(out) == 3 and out[0]["latitude"] == 18.93 and out[0]["uploaded_by"] == "e1"


def test_caps_and_rules(fake):
    d.add_attachments("d1", [img(i) for i in range(8)], user=EMP)
    with pytest.raises(HTTPException) as e:
        d.add_attachments("d1", [img(9)], user=EMP)
    assert "At most 8" in e.value.detail
    for bad in (clip(footage_time=" "), clip(content_type="image/png"), clip(path="cctv/other/clip.mp4"), img(1, ) .model_copy(update={"path": "e2/x.jpg"})):
        with pytest.raises(HTTPException) as e:
            d.add_attachments("d1", [bad], user=EMP)
        assert e.value.status_code == 400


def test_only_owner_while_pending_but_hr_any_time(fake):
    with pytest.raises(HTTPException) as e:
        d.add_attachments("d2", [img(1)], user=EMP)   # already decided
    assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        d.add_attachments("d1", [img(1)], user={"id": "e9", "role": "employee"})  # someone else's dispute
    assert e.value.status_code == 403
    out = d.add_attachments("d2", [AttachmentIn(kind="image", path="hr1/a.jpg", content_type="image/jpeg")], user=HR)
    assert out[0]["uploaded_by_role"] == "hr"


def test_cctv_hidden_from_non_console_lists(fake):
    d.add_attachments("d1", [img(1)], user=EMP)
    d.add_attachments("d1", [clip()], user=EMP)
    rows = [{"id": "d1"}]
    d._attach_files(rows, include_cctv=False)
    assert [a["kind"] for a in rows[0]["attachments"]] == ["image"]
    rows = [{"id": "d1"}]
    d._attach_files(rows, include_cctv=True)
    assert sorted(a["kind"] for a in rows[0]["attachments"]) == ["cctv", "image"] and rows[0]["attachments"][0]["url"].startswith("http://signed/")


def test_remove_own_pending_only(fake):
    a = d.add_attachments("d1", [img(1)], user=EMP)[0]
    with pytest.raises(HTTPException) as e:
        d.remove_attachment("d1", a["id"], user={"id": "e9", "role": "employee"})
    assert e.value.status_code == 403
    monkey_storage = type("S", (), {"from_": lambda self, b: type("B", (), {"remove": lambda s, p: None})()})()
    d.supabase.storage = monkey_storage
    assert d.remove_attachment("d1", a["id"], user=EMP) == {"ok": True}
