"""Bulk-load imported attendance register rows (the sheet Accounts/HR calculate pay from; see sql/074).

Accounts only. Goes through the app's own database connection, so the write lands on the primary and replicates
like any other change. Rows are matched to EXISTING employees by employee_code; unknown codes are reported and
skipped (never auto-created). Upsert on (employee_id, date), so re-sending the same file is safe.
"""

from datetime import date as date_cls

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import require_permissions_manage
from database import supabase
from paging import fetch_all_paged

router = APIRouter(prefix="/api/attendance-register", tags=["attendance-register"])


class RegisterRow(BaseModel):
    employee_code: str
    date: date_cls
    shift_code: str = Field(min_length=1, max_length=10)
    first_in: str | None = None
    last_out: str | None = None
    work_hours: float = Field(default=0, ge=0, le=24)
    ot_hours: float = Field(default=0, ge=0, le=24)
    credit: float = Field(ge=0, le=1)
    late_count: int | None = None
    remark: str = Field(default="", max_length=300)


class RegisterImport(BaseModel):
    rows: list[RegisterRow] = Field(max_length=2000)
    dry_run: bool = True


@router.post("/import")
def import_register(body: RegisterImport, admin: dict = Depends(require_permissions_manage)):
    codes = sorted({r.employee_code for r in body.rows})
    emps = fetch_all_paged("hr_employees", "id,employee_code", ("employee_code",))
    by_code = {str(e["employee_code"]): e["id"] for e in emps}
    unknown = [c for c in codes if c not in by_code]
    good = [r for r in body.rows if r.employee_code in by_code]
    per_emp: dict[str, dict] = {}
    for r in good:
        d = per_emp.setdefault(r.employee_code, {"days": 0, "paid_days": 0.0})
        d["days"] += 1
        d["paid_days"] += r.credit
    summary = {"rows": len(good), "employees": len(per_emp), "unknown_codes": unknown, "per_employee": per_emp}
    if body.dry_run:
        return {"dry_run": True, **summary}
    if not good:
        raise HTTPException(status_code=400, detail="No rows match an existing employee")
    payload = [
        {
            "employee_id": by_code[r.employee_code], "date": r.date.isoformat(), "shift_code": r.shift_code,
            "first_in": r.first_in, "last_out": r.last_out, "work_hours": r.work_hours, "ot_hours": r.ot_hours,
            "credit": r.credit, "late_count": r.late_count, "remark": r.remark, "source": "sheet",
        }
        for r in good
    ]
    for i in range(0, len(payload), 200):
        supabase.table("hr_attendance_register").upsert(payload[i:i + 200], on_conflict="employee_id,date").execute()
    return {"dry_run": False, **summary}
