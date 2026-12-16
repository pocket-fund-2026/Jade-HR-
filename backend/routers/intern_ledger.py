"""Separate Leave Ledger for interns (is_intern employees). Entries are hr_leave_ledger rows with leave_type='other',
which the main Paid Leave engine never reads. Viewing: leave.manage / payroll.view / intern_ledger.edit. Changing:
intern_ledger.edit only (every Accounts login, plus HR logins granted it, e.g. Nimit)."""
from fastapi import APIRouter, Depends, HTTPException, Query

from auth import require_permission
from database import maybe_single_data, supabase
from models import InternLedgerEntry
from workflow_log import record_step

router = APIRouter(prefix="/api/intern-ledger", tags=["intern-ledger"])
LEAVE_TYPE = "other"
VIEW = ("intern_ledger.edit", "leave.manage", "payroll.view")


def _check(body: InternLedgerEntry):
    if not body.amount or abs(body.amount) > 60:
        raise HTTPException(status_code=400, detail="Days must be non-zero and at most 60")
    if body.transaction_type not in ("credit", "debit", "adjustment"):
        raise HTTPException(status_code=400, detail="Type must be credit, debit or adjustment")
    if not (body.remarks or "").strip():
        raise HTTPException(status_code=400, detail="A description is required for every entry")


def _intern(employee_id: str) -> dict:
    emp = maybe_single_data(supabase.table("hr_employees").select("id,employee_code,first_name,last_name,is_intern").eq("id", employee_id).maybe_single().execute())
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    if not emp.get("is_intern"):
        raise HTTPException(status_code=400, detail="This ledger is for interns only")
    return emp


@router.get("")
def intern_ledgers(status: str = Query(default="active"), user: dict = Depends(require_permission(*VIEW))):
    q = supabase.table("hr_employees").select("id,employee_code,first_name,last_name,department,location,is_active").eq("is_intern", True)
    if status != "both":
        q = q.eq("is_active", status == "active")
    interns = q.execute().data or []
    ids = [i["id"] for i in interns]
    rows = []
    if ids:
        rows = supabase.table("hr_leave_ledger").select("id,employee_id,entry_date,amount,remarks,transaction_type").eq("leave_type", LEAVE_TYPE).in_("employee_id", ids).order("entry_date").order("created_at").execute().data or []
    by = {}
    for r in rows:
        by.setdefault(r["employee_id"], []).append(r)
    out = []
    for i in sorted(interns, key=lambda x: (x["first_name"] or "").lower()):
        entries = by.get(i["id"], [])
        bal = 0.0
        for e in entries:
            bal = round(bal + float(e["amount"]), 2)
            e["balance"] = bal
        out.append({**i, "name": f"{i['first_name']} {i.get('last_name') or ''}".strip(), "entries": entries,
                    "total_cr": round(sum(float(e["amount"]) for e in entries if float(e["amount"]) > 0), 2),
                    "total_debit": round(-sum(float(e["amount"]) for e in entries if float(e["amount"]) < 0), 2),
                    "balance": bal})
    return {"interns": out}


@router.post("")
def add_entry(body: InternLedgerEntry, user: dict = Depends(require_permission("intern_ledger.edit"))):
    _check(body)
    if not body.employee_id:
        raise HTTPException(status_code=400, detail="Pick an intern")
    emp = _intern(body.employee_id)
    row = {"employee_id": emp["id"], "leave_type": LEAVE_TYPE, "transaction_type": body.transaction_type, "amount": body.amount,
           "remarks": body.remarks.strip(), "entry_date": body.entry_date.isoformat(), "created_by": user["id"]}
    res = supabase.table("hr_leave_ledger").insert(row).execute().data[0]
    record_step("intern_leave", res["id"], "added", user, employee_id=emp["id"], basis={k: row[k] for k in ("amount", "entry_date", "transaction_type")}, note=row["remarks"])
    return res


def _entry(entry_id: str) -> dict:
    row = maybe_single_data(supabase.table("hr_leave_ledger").select("*").eq("id", entry_id).eq("leave_type", LEAVE_TYPE).maybe_single().execute())
    if not row:
        raise HTTPException(status_code=404, detail="Entry not found")
    _intern(row["employee_id"])
    return row


@router.put("/{entry_id}")
def edit_entry(entry_id: str, body: InternLedgerEntry, user: dict = Depends(require_permission("intern_ledger.edit"))):
    _check(body)
    before = _entry(entry_id)
    upd = {"transaction_type": body.transaction_type, "amount": body.amount, "remarks": body.remarks.strip(), "entry_date": body.entry_date.isoformat()}
    supabase.table("hr_leave_ledger").update(upd).eq("id", entry_id).execute()
    record_step("intern_leave", entry_id, "edited", user, employee_id=before["employee_id"],
                basis={"before": {k: before.get(k) for k in upd}, "after": upd}, note=upd["remarks"])
    return {"ok": True}


@router.delete("/{entry_id}")
def delete_entry(entry_id: str, user: dict = Depends(require_permission("intern_ledger.edit"))):
    before = _entry(entry_id)
    supabase.table("hr_leave_ledger").delete().eq("id", entry_id).execute()
    record_step("intern_leave", entry_id, "deleted", user, employee_id=before["employee_id"],
                basis={k: before.get(k) for k in ("amount", "entry_date", "transaction_type", "remarks")})
    return {"ok": True}
