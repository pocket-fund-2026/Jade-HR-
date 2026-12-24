from fastapi import APIRouter, Depends

from applications_window import window
from auth import CONSOLE_ROLES, get_current_user

router = APIRouter(tags=["applications"])


@router.get("/api/applications-window")
def applications_window_status(user: dict = Depends(get_current_user)):
    return {**window(), "exempt": user.get("role") in CONSOLE_ROLES}
