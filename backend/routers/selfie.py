import base64
from datetime import datetime, time

from fastapi import APIRouter, Depends, HTTPException

import geofence as geo
from auth import get_current_user, require_permission
from config import IST
from database import supabase
from models import SelfieCheckinRequest

router = APIRouter(prefix="/api/me", tags=["selfie"])


def _today_punches(employee_code: str) -> list[dict]:
    now = datetime.now(IST)
    today_start = datetime.combine(now.date(), time.min, tzinfo=IST)
    resp = (
        supabase.table("hr_biometric_punches")
        .select("punch_time,punch_direction")
        .eq("employee_code", employee_code)
        .gte("punch_time", today_start.isoformat())
        .order("punch_time")
        .execute()
    )
    return resp.data


@router.get("/selfie-status")
def selfie_status(user: dict = Depends(get_current_user)):
    return {
        "requires_selfie_checkin": bool(user.get("requires_selfie_checkin")),
        "todays_punches": _today_punches(user["employee_code"]),
    }


@router.post("/selfie-checkin")
def selfie_checkin(body: SelfieCheckinRequest, user: dict = Depends(get_current_user)):
    if not user.get("requires_selfie_checkin"):
        raise HTTPException(status_code=403, detail="Selfie check-in isn't enabled for this account")

    now = datetime.now(IST)
    direction = "IN" if len(_today_punches(user["employee_code"])) == 0 else "OUT"

    try:
        raw = body.photo_base64.split(",", 1)[-1]
        photo_bytes = base64.b64decode(raw)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid photo data")
    if len(photo_bytes) > 8 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Photo too large")

    path = f"{user['employee_code']}/{now.strftime('%Y%m%d_%H%M%S')}.jpg"
    try:
        supabase.storage.from_("selfies").upload(path, photo_bytes, {"content-type": "image/jpeg"})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Photo upload failed: {e}")

    supabase.table("hr_biometric_punches").insert({
        "employee_code": user["employee_code"],
        "punch_time": now.isoformat(),
        "serial_number": "WEB_SELFIE",
        "punch_direction": direction,
        "device_location": user.get("location") or "",
    }).execute()

    evidence = _record_evidence(user, body, direction, now, path)
    return {"direction": direction, "time": now.isoformat(), "photo_path": path, "location": evidence}


def _location_verdict(user: dict, body: SelfieCheckinRequest) -> dict:
    """Where the selfie was taken compared with the person's store fence. Evidence only; never blocks a check-in."""
    if body.latitude is None or body.longitude is None:
        return {"fence_name": None, "fence_state": "no_location", "distance_m": None}
    fence = geo.match_fence(user.get("location") or "", geo.load_fences())
    if not fence:
        return {"fence_name": None, "fence_state": "no_fence", "distance_m": None}
    r = geo.evaluate(fence, body.latitude, body.longitude, body.accuracy_m)
    return {"fence_name": fence["name"], "fence_state": r["state"], "distance_m": r["distance_m"]}


def _record_evidence(user: dict, body: SelfieCheckinRequest, direction: str, now: datetime, path: str) -> dict:
    verdict = _location_verdict(user, body)
    row = {
        "employee_id": user["id"], "employee_code": user["employee_code"], "direction": direction,
        "server_time": now.isoformat(), "device_time": body.device_time.isoformat() if body.device_time else None,
        "photo_path": path, "latitude": body.latitude, "longitude": body.longitude, "accuracy_m": body.accuracy_m, **verdict,
    }
    try:
        supabase.table("hr_selfie_checkins").insert(row).execute()
    except Exception:
        pass  # sql/101 not applied yet: the check-in itself must still succeed
    return verdict


admin_router = APIRouter(prefix="/api/selfie-checkins", tags=["selfie"])


@admin_router.get("")
def list_selfie_checkins(from_date: str, to_date: str, employee_id: str | None = None, limit: int = 300,
                         user: dict = Depends(require_permission("employees.view"))):
    """Selfie evidence for HR: photo link, server time vs the phone's own time, where, and the fence verdict."""
    q = (supabase.table("hr_selfie_checkins")
         .select("*, hr_employees!hr_selfie_checkins_employee_id_fkey(first_name,last_name,employee_code,location)")
         .gte("server_time", f"{from_date}T00:00:00+05:30").lte("server_time", f"{to_date}T23:59:59+05:30"))
    if employee_id:
        q = q.eq("employee_id", employee_id)
    try:
        rows = q.order("server_time", desc=True).limit(min(limit, 500)).execute().data or []
    except Exception:
        raise HTTPException(status_code=503, detail="Selfie evidence needs the latest database update (sql/101)")
    paths = [r["photo_path"] for r in rows]
    urls = {}
    if paths:
        try:
            res = supabase.storage.from_("selfies").create_signed_urls(paths, 3600)
            urls = {x["path"]: (x.get("signedURL") or x.get("signedUrl")) for x in res if not x.get("error")}
        except Exception:
            pass
    for r in rows:
        r["photo_url"] = urls.get(r["photo_path"])
    return rows
