"""Fashion schools: JADE Praxis Program and jobs outreach. jade-careers holds the school list, the wording and the once-only
send record; this console mails it through email_service with HR in cc. Order matters: claim (reserves the send) -> mail ->
report. If the report is lost the reservation stays, so a school can never be mailed twice by accident."""

import logging

from fastapi import APIRouter, Body, Depends, HTTPException, Query

import email_service
import workflow_log
from auth import require_permission
from routers.careers import _proxy

logger = logging.getLogger("jade_hr.careers")
router = APIRouter(prefix="/api/careers/schools", tags=["careers"])
_gate = Depends(require_permission("careers.manage"))
KINDS = ("intro", "followup")


def _kind(value: str | None) -> str:
    kind = value or "intro"
    if kind not in KINDS:
        raise HTTPException(status_code=400, detail="Unknown email")
    return kind


@router.get("")
def schools_list(user: dict = _gate):
    return _proxy("GET", "/api/admin/schools", user=user)


@router.post("")
def school_save(body: dict = Body(...), user: dict = _gate):
    return _proxy("POST", "/api/admin/schools", user=user, json=body)


@router.put("/templates/{kind}")
def school_template_save(kind: str, body: dict = Body(...), user: dict = _gate):
    return _proxy("PUT", f"/api/admin/schools/templates/{_kind(kind)}", user=user, json=body)


@router.delete("/{school_id}")
def school_delete(school_id: int, user: dict = _gate):
    return _proxy("DELETE", f"/api/admin/schools/{school_id}", user=user)


@router.post("/{school_id}/spoke")
def school_spoke(school_id: int, body: dict = Body(default={}), user: dict = _gate):
    return _proxy("POST", f"/api/admin/schools/{school_id}/spoke", user=user, json=body)


@router.get("/{school_id}/preview")
def school_preview(school_id: int, kind: str = Query("intro"), user: dict = _gate):
    return _proxy("GET", f"/api/admin/schools/{school_id}/preview", user=user, params={"kind": _kind(kind)})


@router.post("/{school_id}/test")
def school_test(school_id: int, body: dict = Body(default={}), user: dict = _gate):
    """Send this school's email to the signed-in person only, so they can see it in a real inbox. Records nothing."""
    to = (user.get("email") or "").strip()
    if not to:
        raise HTTPException(status_code=400, detail="Your login has no email address to send a test to")
    m = _proxy("GET", f"/api/admin/schools/{school_id}/preview", user=user, params={"kind": _kind(body.get("kind"))})
    ok, err = email_service.send_email_detailed(to, f"[Test] {m['subject']}", m["text"], html=m["html"], kind="school_outreach_test", reply_to=m["reply_to"])
    if not ok:
        raise HTTPException(status_code=502, detail=f"The test could not be sent ({err})")
    return {"ok": True, "to": to}


@router.post("/{school_id}/send")
def school_send(school_id: int, body: dict = Body(default={}), user: dict = _gate):
    kind = _kind(body.get("kind"))
    if email_service.HR_MAIL_TEST_ONLY:  # the mail would be redirected, yet the school would be marked as written to
        raise HTTPException(status_code=409, detail="HR email is in test mode, so nothing can be sent to schools")
    m = _proxy("POST", f"/api/admin/schools/{school_id}/claim", user=user, json={"kind": kind})
    ok, err = email_service.send_email_detailed(m["to"], m["subject"], m["text"], html=m["html"], kind="school_outreach", cc=m["cc"], reply_to=m["reply_to"])
    try:
        _proxy("POST", f"/api/admin/schools/sends/{m['send_id']}/result", user=user, json={"ok": ok, "error": err})
    except HTTPException:
        logger.exception("school send %s: mail ok=%s but the result was not recorded", m["send_id"], ok)
    workflow_log.record_step("careers_school", school_id, f"{kind}_{'sent' if ok else 'failed'}", user, basis={"school": m["school"], "send_id": m["send_id"]})
    if not ok:
        raise HTTPException(status_code=502, detail=f"The email to {m['school']} could not be sent ({err})")
    return {"ok": True, "to": m["to"], "school": m["school"]}
