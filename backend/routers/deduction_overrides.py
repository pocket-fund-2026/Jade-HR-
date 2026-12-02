from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import deduction_overrides as ov
from auth import require_accounts
from database import supabase
from workflow_log import record_step

router = APIRouter(prefix="/api/employees", tags=["deduction-overrides"])


class DeductionOverrideSave(BaseModel):
    # key -> amount; null/absent keeps the calculated figure. At least one amount and a note are required.
    values: dict[str, float | None] = {}
    note: str = ""


def _check_period(year: int, month: int) -> None:
    if not (2000 <= year <= 2100 and 1 <= month <= 12):
        raise HTTPException(status_code=400, detail="Invalid pay period")


@router.get("/{employee_id}/deduction-overrides/{year}/{month}")
def get_override(employee_id: str, year: int, month: int, user: dict = Depends(require_accounts)):
    _check_period(year, month)
    ov.clear_cache()
    return ov.for_employee(employee_id, year, month) or {}


@router.put("/{employee_id}/deduction-overrides/{year}/{month}")
def save_override(employee_id: str, year: int, month: int, body: DeductionOverrideSave, user: dict = Depends(require_accounts)):
    _check_period(year, month)
    note = body.note.strip()
    if not note:
        raise HTTPException(status_code=400, detail="A reason is required for a manual deduction")
    unknown = set(body.values) - set(ov.KEYS)
    if unknown:
        raise HTTPException(status_code=400, detail=f"Cannot override: {', '.join(sorted(unknown))}")
    row = {k: body.values.get(k) for k in ov.KEYS}
    if all(v is None for v in row.values()):
        raise HTTPException(status_code=400, detail="Enter at least one amount, or use Remove to go back to the calculated figures")
    if any(v is not None and v < 0 for v in row.values()):
        raise HTTPException(status_code=400, detail="Deductions cannot be negative")
    if not supabase.table("hr_employees").select("id").eq("id", employee_id).execute().data:
        raise HTTPException(status_code=404, detail="Employee not found")
    row.update({
        "employee_id": employee_id, "period_year": year, "period_month": month, "note": note,
        "set_by": user["id"], "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    saved = supabase.table("hr_payroll_deduction_overrides").upsert(row, on_conflict="employee_id,period_year,period_month").execute()
    ov.clear_cache()
    record_step("deduction_override", employee_id, "set", user, employee_id=employee_id,
                basis={"period": f"{year}-{month:02d}", **{k: v for k, v in row.items() if k in ov.KEYS and v is not None}}, note=note)
    return saved.data[0] if saved.data else row


@router.delete("/{employee_id}/deduction-overrides/{year}/{month}")
def remove_override(employee_id: str, year: int, month: int, user: dict = Depends(require_accounts)):
    _check_period(year, month)
    supabase.table("hr_payroll_deduction_overrides").delete().eq("employee_id", employee_id).eq("period_year", year).eq("period_month", month).execute()
    ov.clear_cache()
    record_step("deduction_override", employee_id, "removed", user, employee_id=employee_id, basis={"period": f"{year}-{month:02d}"})
    return {"removed": True}
