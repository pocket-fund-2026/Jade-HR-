"""Accounts-only TDS control: see the TDS every employee gets in a pay period, set it by hand for one period (or put it
back to the projection), and edit anyone's tax declaration.  A manual amount wins over the projection on the payslip
(routers/payroll.py reads hr_tds_overrides); removing it returns to the projection.  Needs sql/100 on both databases."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auth import require_accounts
from database import supabase
from models import TaxDeclarationSave
from paging import fetch_all_paged
from payroll import fy_label_for_month
from routers.payroll import _fetch_all_compliance_profiles, _fetch_all_tax_declarations, _fetch_tds_overrides
from routers.tax_declaration import _get_declaration
from tds import DEFAULT_DECLARATION, project_annual_tax
from workflow_log import record_step

router = APIRouter(prefix="/api/tds", tags=["tds"])


class TdsOverride(BaseModel):
    year: int = Field(ge=2020, le=2100)
    month: int = Field(ge=1, le=12)
    amount: float = Field(ge=0)
    note: str = Field(default="", max_length=300)


@router.get("")
def tds_for_period(year: int = Query(...), month: int = Query(..., ge=1, le=12), user: dict = Depends(require_accounts)):
    """Every active employee with the projected TDS, any manual amount and the amount the payslip will deduct."""
    fy = fy_label_for_month(year, month)
    employees = fetch_all_paged("hr_employees", "*", ("employee_code",), lambda q: q.eq("is_active", True))
    profiles = _fetch_all_compliance_profiles()
    declarations = _fetch_all_tax_declarations(fy)
    manual = _fetch_tds_overrides(year, month)
    notes = {}
    try:
        for r in fetch_all_paged("hr_tds_overrides", "employee_id,note,updated_at", ("employee_id",),
                                 lambda q: q.eq("period_year", year).eq("period_month", month)):
            notes[r["employee_id"]] = {"note": r.get("note") or "", "updated_at": r.get("updated_at")}
    except Exception:
        pass
    out = []
    for e in employees:
        decl = declarations.get(e["id"]) or DEFAULT_DECLARATION
        try:
            projected = project_annual_tax({**e, **profiles.get(e["id"], {})}, fy, decl, year, month)["monthly_tds"]
        except Exception:
            projected = None
        m = manual.get(e["id"])
        out.append({
            "employee_id": e["id"], "employee_code": e["employee_code"],
            "name": f"{e.get('first_name', '')} {e.get('last_name') or ''}".strip(),
            "location": e.get("location"), "department": e.get("department"),
            "regime": decl.get("regime", "new"),
            "projected": projected, "manual": m, "effective": m if m is not None else projected,
            "note": (notes.get(e["id"]) or {}).get("note", ""),
        })
    out.sort(key=lambda r: (r["name"] or "").lower())
    return {"year": year, "month": month, "financial_year": fy, "rows": out}


@router.put("/overrides/{employee_id}")
def set_override(employee_id: str, body: TdsOverride, user: dict = Depends(require_accounts)):
    row = {
        "employee_id": employee_id, "period_year": body.year, "period_month": body.month, "amount": round(body.amount, 2),
        "note": body.note, "updated_by": user["id"], "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        supabase.table("hr_tds_overrides").upsert(row, on_conflict="employee_id,period_year,period_month").execute()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="TDS editing is not switched on yet: the database table hr_tds_overrides is missing") from exc
    record_step("tds", employee_id, "set", user, employee_id=employee_id, basis={"year": body.year, "month": body.month, "amount": body.amount}, note=body.note)
    return {"ok": True, "amount": row["amount"]}


@router.delete("/overrides/{employee_id}")
def clear_override(employee_id: str, year: int = Query(...), month: int = Query(..., ge=1, le=12), user: dict = Depends(require_accounts)):
    (supabase.table("hr_tds_overrides").delete().eq("employee_id", employee_id).eq("period_year", year).eq("period_month", month).execute())
    record_step("tds", employee_id, "cleared", user, employee_id=employee_id, basis={"year": year, "month": month}, note="")
    return {"ok": True}


@router.get("/declaration/{employee_id}")
def get_declaration(employee_id: str, financial_year: str = Query(...), user: dict = Depends(require_accounts)):
    return _get_declaration(employee_id, financial_year)


@router.put("/declaration/{employee_id}")
def save_declaration(employee_id: str, body: TaxDeclarationSave, user: dict = Depends(require_accounts)):
    if body.regime not in ("old", "new"):
        raise HTTPException(status_code=400, detail="regime must be old or new")
    row = body.model_dump()
    row["employee_id"] = employee_id
    row["updated_at"] = datetime.now(timezone.utc).isoformat()
    supabase.table("hr_tax_declarations").upsert(row, on_conflict="employee_id,financial_year").execute()
    record_step("tds", employee_id, "declaration", user, employee_id=employee_id, basis={"financial_year": body.financial_year, "regime": body.regime}, note="")
    return _get_declaration(employee_id, body.financial_year)
