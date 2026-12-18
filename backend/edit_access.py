"""Who may edit attendance and read the attendance / salary edit log (user, 16 Dec 2026): Rushikesh, Nimit, the
jadehr account and the Nehal account. Nobody else, whatever their role or permissions."""

from fastapi import Depends, HTTPException

from auth import get_current_user

# 18 Dec 2026: Laki (14591) and Jagdish (14271), the HR team, get the full day popup back (status, times, PL, Comp-Off).
ATTENDANCE_EDITOR_CODES = {"14570", "14456", "jadehr", "nehal", "14591", "14271"}
# The before/after edit log stays with the original four.
EDIT_LOG_VIEWER_CODES = {"14570", "14456", "jadehr", "nehal"}
# Workflows only these people may read in the log (they carry before/after values).
RESTRICTED_LOG_WORKFLOWS = ("attendance_override", "salary_edit")


def is_attendance_editor(user: dict) -> bool:
    """True for the four named logins, whatever role permissions they hold (Rushikesh's disputes/leave
    permissions are off, yet he is an allowed editor: the Attendance Sheet popup must work for him)."""
    return str((user or {}).get("employee_code")) in ATTENDANCE_EDITOR_CODES


def is_edit_log_viewer(user: dict) -> bool:
    return str((user or {}).get("employee_code")) in EDIT_LOG_VIEWER_CODES


def require_edit_log_viewer(user: dict = Depends(get_current_user)) -> dict:
    if not is_edit_log_viewer(user):
        raise HTTPException(status_code=403, detail="Only Rushikesh, Nimit, the jadehr account and Nehal can see this log.")
    return user
