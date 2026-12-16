from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

import email_service
from auth import get_current_user, require_permission, ensure_applications_open
from database import drop_inactive, maybe_single_data, supabase
from workflow_log import record_step
from models import LoanRequestCreate, LoanResolve, LoanTermsUpdate

router = APIRouter(tags=["loans"])


@router.post("/api/me/loan-requests")
def create_loan_request(body: LoanRequestCreate, user: dict = Depends(get_current_user)):
    ensure_applications_open(user)
    if body.amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be greater than 0")
    if body.repayment_months < 1:
        raise HTTPException(status_code=400, detail="Repayment months must be at least 1")

    row = {
        "employee_id": user["id"],
        "department": body.department or user.get("department", ""),
        "employee_code": user["employee_code"],
        "first_name": user["first_name"],
        "last_name": user.get("last_name", ""),
        "email": user.get("email", ""),
        "amount": body.amount,
        "reason": body.reason,
        "repayment_months": body.repayment_months,
        "guarantor_name": body.guarantor_name,
        "guarantor_employee_code": body.guarantor_employee_code,
        "guarantor_details": body.guarantor_details,
        "pdc_details": body.pdc_details,
    }
    inserted = supabase.table("hr_loan_requests").insert(row).execute()

    employee_name = f"{user['first_name']} {user.get('last_name', '')}".strip()
    email_service.notify_loan_submitted(
        employee_name, row["department"], body.amount, body.reason, email_service.HR_NOTIFY_EMAIL,
    )

    return inserted.data[0]


@router.get("/api/me/loan-requests")
def my_loan_requests(user: dict = Depends(get_current_user)):
    resp = (
        supabase.table("hr_loan_requests")
        .select("*")
        .eq("employee_id", user["id"])
        .order("created_at", desc=True)
        .execute()
    )
    return resp.data


@router.get("/api/loan-requests")
def list_loan_requests(status: str | None = Query(default=None), user: dict = Depends(require_permission("loans.manage"))):
    query = supabase.table("hr_loan_requests").select(
        "*, hr_employees!hr_loan_requests_employee_id_fkey(first_name,last_name,employee_code,location,is_active)"
    )
    if status:
        query = query.eq("status", status)
    return drop_inactive(query.order("created_at", desc=True).execute().data)


@router.put("/api/loan-requests/{request_id}")
def resolve_loan_request(request_id: str, body: LoanResolve, user: dict = Depends(require_permission("loans.manage"))):
    existing = supabase.table("hr_loan_requests").select("*").eq("id", request_id).maybe_single().execute()
    loan_request = maybe_single_data(existing)
    if not loan_request:
        raise HTTPException(status_code=404, detail="Loan request not found")
    if loan_request["status"] != "pending":
        raise HTTPException(status_code=409, detail="Loan request already resolved")
    if body.action not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'")

    status = "approved" if body.action == "approve" else "rejected"
    supabase.table("hr_loan_requests").update({
        "status": status,
        "admin_note": body.admin_note,
        "resolved_by": user["id"],
        "resolved_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", request_id).execute()
    record_step(
        "loan", request_id, body.action, user, employee_id=loan_request.get("employee_id"),
        basis={"amount": loan_request.get("amount")}, note=body.admin_note or "",
    )

    employee_name = f"{loan_request.get('first_name', '')} {loan_request.get('last_name', '')}".strip()
    email_service.notify_loan_resolved(
        loan_request.get("email", ""), employee_name, status, loan_request["amount"], body.admin_note,
    )

    return {"ok": True}


# --- Running loans (editable) -------------------------------------------------
# The standing monthly deduction (standing_loan_emi) is what payroll takes; the
# loan_* columns hold the terms behind it, including the interest rate.

LOAN_COLS = "id,employee_code,first_name,last_name,location,department,is_active,standing_loan_emi,loan_principal,loan_interest_rate,loan_tenure_months,loan_start_date,loan_note"


def compute_emi(principal: float, annual_rate_pct: float, months: int) -> float:
    """Reducing-balance EMI. 0% interest = straight principal / months."""
    if principal <= 0 or months <= 0:
        return 0.0
    r = annual_rate_pct / 12 / 100
    if r == 0:
        return round(principal / months, 2)
    f = (1 + r) ** months
    return round(principal * r * f / (f - 1), 2)


@router.get("/api/loans/active")
def active_loans(user: dict = Depends(require_permission("loans.manage"))):
    rows = supabase.table("hr_employees").select(LOAN_COLS).eq("is_active", True).execute().data
    out = [r for r in rows if (r.get("standing_loan_emi") or 0) > 0 or (r.get("loan_principal") or 0) > 0]
    return sorted(out, key=lambda r: (r.get("first_name") or "").lower())


@router.get("/api/loans/employees")
def loan_employee_picker(user: dict = Depends(require_permission("loans.manage"))):
    rows = supabase.table("hr_employees").select("id,employee_code,first_name,last_name,location").eq("is_active", True).execute().data
    return sorted(rows, key=lambda r: (r.get("first_name") or "").lower())


@router.put("/api/loans/employee/{employee_id}")
def update_loan_terms(employee_id: str, body: LoanTermsUpdate, user: dict = Depends(require_permission("loans.manage"))):
    if body.loan_principal < 0 or body.loan_tenure_months < 0 or (body.emi is not None and body.emi < 0):
        raise HTTPException(status_code=400, detail="Amounts and months cannot be negative")
    if not 0 <= body.loan_interest_rate <= 100:
        raise HTTPException(status_code=400, detail="Interest rate must be between 0 and 100 (% per year)")
    existing = supabase.table("hr_employees").select(LOAN_COLS).eq("id", employee_id).maybe_single().execute()
    before = maybe_single_data(existing)
    if not before:
        raise HTTPException(status_code=404, detail="Employee not found")
    emi = body.emi if body.emi is not None else compute_emi(body.loan_principal, body.loan_interest_rate, body.loan_tenure_months)
    update = {
        "loan_principal": body.loan_principal,
        "loan_interest_rate": body.loan_interest_rate,
        "loan_tenure_months": body.loan_tenure_months,
        "loan_start_date": body.loan_start_date or None,
        "loan_note": body.loan_note,
        "standing_loan_emi": emi,
    }
    supabase.table("hr_employees").update(update).eq("id", employee_id).execute()
    record_step(
        "loan", employee_id, "edit_terms", user, employee_id=employee_id,
        basis={"before": {k: before.get(k) for k in update}, "after": update},
    )
    return {"ok": True, "emi": emi}
