from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from auth import require_permission
from database import maybe_single_data, supabase
from models import LeaveLedgerEntryCreate
import pl_engine
from paging import fetch_all_paged
from routers.leave import (
    MERGED_PAID_LEAVE_TYPES, _days_in_range, _pl_accrued_to_date, get_carried_forward, paid_leave_balance_as_of,
)

router = APIRouter(prefix="/api/leave-ledger", tags=["leave-ledger"])


@router.get("/balances")
def all_balances(
    status: str = Query(default="active"),  # active | inactive | both
    user: dict = Depends(require_permission("leave.manage", "payroll.view")),
):
    """Paid Leave balance of everyone as of today, for the Reports > Leave Ledger overview. One bulk read through the
    ledger engine, so the numbers equal each person's own ledger report closing balance."""
    today = datetime.now(timezone.utc).date()
    emps = fetch_all_paged(
        "hr_employees", "id,employee_code,first_name,last_name,location,department,is_active,role", ("id",),
        lambda q: q if status == "both" else q.eq("is_active", status == "active"),
    )
    if pl_engine.engine_active():
        sims = pl_engine.simulate_for(None, today)
        balances = {e["id"]: round(float((sims.get(e["id"]) or {}).get("balance", 0.0)), 2) for e in emps}
        # HR / Accounts staff (e.g. Head - Audit) have leave too; only shared console logins with nothing on the ledger are left out.
        emps = [e for e in emps if e.get("role") == "employee" or balances.get(e["id"])]
    else:
        full = {e["id"]: e for e in fetch_all_paged("hr_employees", "*", ("id",), lambda q: q)}
        emps = [e for e in emps if e.get("role") == "employee"]
        balances = {e["id"]: paid_leave_balance_as_of(full[e["id"]], today) for e in emps if e["id"] in full}
    rows = [{
        "id": e["id"], "employee_code": e["employee_code"], "name": f"{e['first_name']} {e.get('last_name') or ''}".strip(),
        "location": e.get("location"), "department": e.get("department"), "is_active": e.get("is_active"),
        "balance": balances.get(e["id"], 0.0),
    } for e in emps]
    rows.sort(key=lambda r: (r["name"] or "").lower())
    return {"as_of": today.isoformat(), "engine": pl_engine.engine_active(), "rows": rows}


@router.post("")
def create_entry(body: LeaveLedgerEntryCreate, user: dict = Depends(require_permission("leave.manage"))):
    if body.leave_type != "paid":
        raise HTTPException(status_code=400, detail="Only Paid Leave can be adjusted here")
    if not body.amount or abs(body.amount) > 60:
        raise HTTPException(status_code=400, detail="Amount must be non-zero and at most 60 days")
    if not (body.remarks or "").strip():
        raise HTTPException(status_code=400, detail="A reason is required for every leave adjustment")
    row = {
        "employee_id": body.employee_id,
        "leave_type": body.leave_type,
        "transaction_type": body.transaction_type,
        "amount": body.amount,
        "remarks": body.remarks,
        "entry_date": body.entry_date.isoformat(),
        "created_by": user["id"],
    }
    inserted = supabase.table("hr_leave_ledger").insert(row).execute()
    return inserted.data[0]


@router.delete("/{entry_id}")
def delete_entry(entry_id: str, user: dict = Depends(require_permission("leave.manage"))):
    resp = supabase.table("hr_leave_ledger").delete().eq("id", entry_id).execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"ok": True}


@router.get("")
def list_entries(
    employee_id: str | None = Query(default=None),
    status: str = Query(default="active"),  # active | inactive | both (inactive only on request)
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    user: dict = Depends(require_permission("leave.manage")),
):
    # Active/inactive is filtered through an inner join on the employee row. It used to send every matching
    # employee id in the URL (in_ over ~190 UUIDs), which the office DB's proxy rejects: the default
    # (active) view of the Leave Ledger page failed with a 500 for everyone.
    embed = "hr_employees!hr_leave_ledger_employee_id_fkey" + ("!inner" if status != "both" else "")
    query = supabase.table("hr_leave_ledger").select(
        f"*, {embed}(employee_code,first_name,last_name,is_active)",
        count="exact",
    )
    if employee_id:
        query = query.eq("employee_id", employee_id)
    if status != "both":
        query = query.eq("hr_employees.is_active", status == "active")
    start = (page - 1) * page_size
    resp = (
        query.order("entry_date", desc=True).order("created_at", desc=True).range(start, start + page_size - 1).execute()
    )
    return {"rows": resp.data, "total": resp.count}


# Auto-credit "policy date" convention invented for this report — the 1st of
# each accruing month. jade-hr has no scheduled accrual job; this purely
# reconstructs, as display rows, the same running total _pl_accrued_to_date
# already produces everywhere else (payslip PL ledger, balance checks), so
# the numbers always reconcile with the rest of the app. Company-wide since
# the Jul 2026 Paid Leave merge (previously corporate-'earned'-only).
def _auto_credit_rows(employee: dict, leave_type: str, year: int) -> list[dict]:
    if leave_type != "paid":
        return []
    doj = employee.get("date_of_joining")
    today = datetime.now(timezone.utc).date()
    if year > today.year:
        return []
    rows = []
    carried_forward = get_carried_forward(employee, year)
    if carried_forward > 0:
        rows.append({
            "date": date(year, 1, 1).isoformat(),
            "description": f"Carried Forward from {year - 1}",
            "cr": carried_forward, "debit": 0, "adjusted_in_payslip": 0, "leave_approved": 0,
        })
    prev_total = 0
    last_month = today.month if year == today.year else 12
    for month in range(1, last_month + 1):
        reference = date(year, month, 28)
        total = _pl_accrued_to_date(doj, reference, year)
        delta = total - prev_total
        prev_total = total
        if delta <= 0:
            continue
        entry_date = date(year, month, 1)
        if doj:
            doj_date = date.fromisoformat(doj)
            if doj_date.year == year and doj_date.month == month and doj_date > entry_date:
                entry_date = doj_date
        rows.append({
            "date": entry_date.isoformat(),
            "description": f"Auto Credit, Policy Date {entry_date.strftime('%d-%b-%Y')}",
            "cr": delta, "debit": 0, "adjusted_in_payslip": 0, "leave_approved": 0,
        })
    return rows


def _approved_leave_rows(employee_id: str, leave_type: str, year: int) -> list[dict]:
    """Every approved leave request of this type in the year debits the
    balance — shown under Adjusted in Payslip AND Leave Approved (jade-hr
    has one debit signal, not two independently-reconciled pipelines like
    the legacy system this report is modeled on; both columns mirror it).
    'paid' pulls every merged type (see MERGED_PAID_LEAVE_TYPES) so a
    transition-year employee's casual/sick/earned debits still show up in
    the unified ledger instead of only new 'paid' requests."""
    types = list(MERGED_PAID_LEAVE_TYPES) if leave_type == "paid" else [leave_type]
    resp = (
        supabase.table("hr_leave_requests")
        .select("start_date,end_date")
        .eq("employee_id", employee_id)
        .in_("leave_type", types)
        .eq("status", "approved")
        .gte("start_date", f"{year}-01-01")
        .lte("start_date", f"{year}-12-31")
        .execute()
    )
    rows = []
    for r in resp.data:
        days = _days_in_range(r["start_date"], r["end_date"])
        rows.append({
            "date": r["start_date"],
            "description": f"Adjusted in Payslip ({r['start_date']} to {r['end_date']})",
            "cr": 0, "debit": 0, "adjusted_in_payslip": days, "leave_approved": days,
        })
    return rows


def _manual_rows(employee_id: str, leave_type: str, year: int) -> list[dict]:
    resp = (
        supabase.table("hr_leave_ledger")
        .select("*")
        .eq("employee_id", employee_id)
        .eq("leave_type", leave_type)
        .gte("entry_date", f"{year}-01-01")
        .lte("entry_date", f"{year}-12-31")
        .execute()
    )
    rows = []
    for r in resp.data:
        amount = float(r["amount"])
        label = r["remarks"] or r["transaction_type"].replace("_", " ").title()
        rows.append({
            "date": r["entry_date"],
            "description": label,
            "cr": amount if amount > 0 else 0,
            "debit": -amount if amount < 0 else 0,
            "adjusted_in_payslip": 0, "leave_approved": 0,
        })
    return rows


def _report_from_sim(employee: dict, sim: dict, year: int) -> dict:
    """Leave Ledger report (the sheet layout: Cr / Debit / Adjusted in Payslip / Leave Approved, TOTAL, CLOSING) from
    one employee's ledger-engine result."""
    prior = [e for e in sim["events"] if e["date"].year < year and e["kind"] != "leave_uncovered"]
    opening_balance = prior[-1]["balance"] if prior else 0.0
    rows = []
    for ev in sim["events"]:
        if ev["date"].year != year:
            continue
        amt, kind = ev["amount"], ev["kind"]
        row = {"date": ev["date"].isoformat(), "description": ev["desc"] or kind.replace("_", " ").title(),
               "cr": 0, "debit": 0, "adjusted_in_payslip": 0, "leave_approved": 0}
        if kind == "payslip_adj":
            row["adjusted_in_payslip"] = -amt
        elif kind == "leave":
            row["description"] = f"Adjusted in Payslip (Paid Leave {ev['date'].isoformat()})"
            row["adjusted_in_payslip"] = 1
            row["leave_approved"] = 1
        elif kind == "leave_half":
            row["description"] = f"Adjusted in Payslip (Half Day {ev['date'].isoformat()})"
            row["adjusted_in_payslip"] = 0.5
            row["leave_approved"] = 0.5
        elif kind == "leave_uncovered":
            row["description"] = f"Leave applied {ev['date'].isoformat()}: not covered by balance, counted absent"
        elif amt >= 0:
            row["cr"] = amt
        else:
            row["debit"] = -amt
        rows.append(row)
    total_cr = round(sum(r["cr"] for r in rows), 2)
    total_debit = round(sum(r["debit"] for r in rows), 2)
    total_adjusted = round(sum(r["adjusted_in_payslip"] for r in rows), 2)
    total_approved = round(sum(r["leave_approved"] for r in rows), 2)
    closing_balance = round(opening_balance + total_cr - total_debit - max(total_adjusted, total_approved), 2)
    return {
        "employee_code": employee["employee_code"],
        "employee_name": f"{employee['first_name']} {employee.get('last_name') or ''}".strip(),
        "leave_type": "paid", "year": year, "opening_balance": round(opening_balance, 2), "rows": rows,
        "total_cr": total_cr, "total_debit": total_debit, "total_adjusted_in_payslip": total_adjusted,
        "total_leave_approved": total_approved, "closing_balance": closing_balance,
    }


def _engine_report(employee: dict, employee_id: str, year: int) -> dict:
    """One person's report straight from the ledger engine (pl_engine)."""
    horizon = min(date(year, 12, 31), datetime.now(timezone.utc).date())  # never project future credits/leave
    sim = pl_engine.simulate_for([employee_id], horizon)[employee_id]
    return _report_from_sim(employee, sim, year)


@router.get("/report-all")
def leave_ledger_report_all(
    year: int = Query(...),
    status: str = Query(default="active"),  # active | inactive | both
    user: dict = Depends(require_permission("leave.manage", "payroll.view")),
):
    """Everyone's ledger in the sheet layout (one bulk engine run), for the Leave Ledger report and its Excel."""
    if not pl_engine.engine_active():
        raise HTTPException(status_code=409, detail="The ledger engine is not switched on yet")
    emps = fetch_all_paged(
        "hr_employees", "id,employee_code,first_name,last_name,location,is_active,role", ("id",),
        lambda q: q if status == "both" else q.eq("is_active", status == "active"),
    )
    horizon = min(date(year, 12, 31), datetime.now(timezone.utc).date())
    sims = pl_engine.simulate_for([e["id"] for e in emps], horizon)
    # HR / Accounts staff are included when they have anything on the ledger; shared console logins drop out below (empty).
    out = []
    for e in sorted(emps, key=lambda x: (x["first_name"] or "").lower()):
        sim = sims.get(e["id"])
        if not sim:
            continue
        rep = _report_from_sim(e, sim, year)
        if not rep["rows"] and not rep["opening_balance"]:
            continue  # nothing on the ledger that year
        rep["employee_id"] = e["id"]
        rep["location"] = e.get("location")
        rep["is_active"] = e.get("is_active")
        out.append(rep)
    return {"year": year, "reports": out}


@router.get("/report/{employee_id}")
def leave_ledger_report(
    employee_id: str,
    leave_type: str = Query(default="paid"),
    year: int = Query(...),
    user: dict = Depends(require_permission("leave.manage", "payroll.view")),
):
    emp_resp = supabase.table("hr_employees").select("*").eq("id", employee_id).maybe_single().execute()
    employee = maybe_single_data(emp_resp)
    if not employee:
        raise HTTPException(status_code=404, detail="Employee not found")

    if leave_type == "paid" and pl_engine.engine_active():
        return _engine_report(employee, employee_id, year)

    opening_balance = (
        paid_leave_balance_as_of(employee, date(year - 1, 12, 31)) if leave_type == "paid" else 0.0
    )

    rows = (
        _auto_credit_rows(employee, leave_type, year)
        + _approved_leave_rows(employee_id, leave_type, year)
        + _manual_rows(employee_id, leave_type, year)
    )
    rows.sort(key=lambda r: r["date"])

    total_cr = round(sum(r["cr"] for r in rows), 2)
    total_debit = round(sum(r["debit"] for r in rows), 2)
    total_adjusted = round(sum(r["adjusted_in_payslip"] for r in rows), 2)
    total_approved = round(sum(r["leave_approved"] for r in rows), 2)
    closing_balance = round(opening_balance + total_cr - total_debit - max(total_adjusted, total_approved), 2)

    return {
        "employee_code": employee["employee_code"],
        "employee_name": f"{employee['first_name']} {employee.get('last_name', '')}".strip(),
        "leave_type": leave_type,
        "year": year,
        "opening_balance": round(opening_balance, 2),
        "rows": rows,
        "total_cr": total_cr,
        "total_debit": total_debit,
        "total_adjusted_in_payslip": total_adjusted,
        "total_leave_approved": total_approved,
        "closing_balance": closing_balance,
    }
