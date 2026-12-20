import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from arrears_calc import REASONS, calculate_revision_arrear
from auth import require_permission, user_can
from database import maybe_single_data, supabase
from models import ArrearCalcRequest, ArrearCancel, ArrearCreate

router = APIRouter(prefix="/api/arrears", tags=["arrears"])

# Permission for entering arrears as DAYS (no salary access needed). Held per person,
# e.g. Laki Gupta; Accounts (and anyone with salary.edit) can always enter amounts.
DAYS_PERMISSION = "arrears.add_days"
# Days are kept in the remarks so no schema change is needed: "[ARREAR_DAYS=2.5] note".
_DAYS_TAG = re.compile(r"^\[ARREAR_DAYS=([0-9.]+)\]\s*")


def can_enter_amounts(user: dict) -> bool:
    """Money entry, approval and cancellation. Someone given the days-only permission who cannot
    see payroll figures (e.g. Laki) is held to days, even though HR's role default has salary.edit
    switched on: they must never type, approve or cancel an amount they cannot see."""
    return user_can(user, "salary.edit") and (user_can(user, "payroll.view") or not user_can(user, DAYS_PERMISSION))


def split_days(remarks: str | None) -> tuple[float | None, str]:
    m = _DAYS_TAG.match(remarks or "")
    if not m:
        return None, remarks or ""
    try:
        return float(m.group(1)), (remarks or "")[m.end():]
    except ValueError:
        return None, remarks or ""


def day_rate(employee: dict, pay_year: int, pay_month: int) -> float:
    """One day's full pay: the whole monthly rate (every earning component, the same
    ones payroll prorates by attendance) over the pay period's length, or the
    employee's own fixed working-days-per-month when one is set."""
    from payroll import days_in_month

    monthly = sum(float(employee.get(k) or 0) for k in (
        "basic", "hra", "conveyance", "other_allowance", "monthly_bonus", "retention", "incentive"))
    divisor = float(employee.get("standard_working_days_per_month") or 0) or days_in_month(pay_year, pay_month)
    return monthly / divisor if divisor else 0.0

COLUMNS = (
    "id,employee_id,pay_year,pay_month,arrear_amount,tds_amount,reason,period_from,period_to,"
    "remarks,status,created_by,created_at,approved_by,approved_at,cancelled_by,cancelled_at,cancel_reason,effective_date"
)


def fetch_approved_arrears(year: int, month: int, employee_id: str | None = None) -> dict[str, list[dict]]:
    """Approved hr_arrears rows paid in pay period (year, month), keyed by
    employee_id. Used by payroll to add arrears to net pay. Errors propagate:
    this is money, so it must fail loudly rather than silently pay short."""
    query = (
        supabase.table("hr_arrears")
        .select("employee_id,arrear_amount,tds_amount")
        .eq("pay_year", year)
        .eq("pay_month", month)
        .eq("status", "approved")
    )
    if employee_id:
        query = query.eq("employee_id", employee_id)
    by_employee: dict[str, list[dict]] = {}
    for r in query.execute().data or []:
        by_employee.setdefault(r["employee_id"], []).append(r)
    return by_employee


@router.get("")
def list_arrears(
    pay_year: int | None = Query(default=None),
    pay_month: int | None = Query(default=None, ge=1, le=12),
    status: str | None = Query(default=None),
    employee_id: str | None = Query(default=None),
    user: dict = Depends(require_permission("payroll.view", DAYS_PERMISSION)),
):
    """Arrears with employee + actor names, newest first — Accounts' working list.
    Someone who can only enter days (no payroll.view) sees just their own entries,
    in days, with every money figure left out."""
    money_visible = user_can(user, "payroll.view")
    query = supabase.table("hr_arrears").select(COLUMNS)
    if not money_visible:
        query = query.eq("created_by", user["id"])
    if pay_year:
        query = query.eq("pay_year", pay_year)
    if pay_month:
        query = query.eq("pay_month", pay_month)
    if status:
        query = query.eq("status", status)
    if employee_id:
        query = query.eq("employee_id", employee_id)
    rows = query.order("created_at", desc=True).limit(2000).execute().data or []
    if not rows:
        return []
    ids = {r["employee_id"] for r in rows}
    for key in ("created_by", "approved_by", "cancelled_by"):
        ids |= {r[key] for r in rows if r.get(key)}
    people = (
        supabase.table("hr_employees")
        .select("id,employee_code,first_name,last_name,location,is_active")
        .in_("id", list(ids))
        .execute()
        .data
    )
    by_id = {p["id"]: p for p in people}

    def name(pid):
        p = by_id.get(pid)
        return f"{p['first_name']} {p.get('last_name') or ''}".strip() if p else ""

    result = []
    for r in rows:
        e = by_id.get(r["employee_id"])
        if not e or not e.get("is_active"):  # deactivated employees stay off every screen until reactivated
            continue
        days, plain_remarks = split_days(r.get("remarks"))
        row = {
            **r,
            "remarks": plain_remarks,
            "arrear_days": days,
            "employee_code": e["employee_code"],
            "name": name(r["employee_id"]),
            "location": e.get("location", ""),
            "net_effect": round(float(r["arrear_amount"] or 0) - float(r["tds_amount"] or 0), 2),
            "created_by_name": name(r.get("created_by")),
            "approved_by_name": name(r.get("approved_by")),
            "cancelled_by_name": name(r.get("cancelled_by")),
        }
        if not money_visible:
            for k in ("arrear_amount", "tds_amount", "net_effect"):
                row[k] = None
        result.append(row)
    return result


@router.post("/calculate")
def calculate(body: ArrearCalcRequest, user: dict = Depends(require_permission("payroll.view"))):
    """Working for a retroactive pay revision: (new - old) monthly, pro-rated
    by days across each pay period in the range. Does not save anything."""
    try:
        return calculate_revision_arrear(body.old_monthly, body.new_monthly, body.from_date, body.to_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("")
def create_arrear(body: ArrearCreate, user: dict = Depends(require_permission("salary.edit", DAYS_PERMISSION))):
    can_amounts = can_enter_amounts(user)
    by_days = body.arrear_days is not None
    if not by_days and not can_amounts:
        raise HTTPException(status_code=403, detail="You can add arrears in days only. Enter the number of days instead of an amount.")
    if body.reason not in REASONS:
        raise HTTPException(status_code=400, detail=f"Reason must be one of: {', '.join(REASONS)}")
    if not by_days and not body.arrear_amount:
        raise HTTPException(status_code=400, detail="Arrear amount cannot be zero")
    if not by_days and body.tds_amount and body.tds_amount > abs(body.arrear_amount):
        raise HTTPException(status_code=400, detail="TDS cannot exceed the arrear amount")
    if body.period_from and body.period_to and body.period_to < body.period_from:
        raise HTTPException(status_code=400, detail="'Relates to' end date is before its start date")
    employee = maybe_single_data(
        supabase.table("hr_employees").select("*").eq("id", body.employee_id).maybe_single().execute()
    )
    if not employee:
        raise HTTPException(status_code=404, detail="Employee not found")
    remarks = body.remarks
    if by_days:
        rate = day_rate(employee, body.pay_year, body.pay_month)
        if rate <= 0:
            raise HTTPException(status_code=400, detail="This employee has no salary on file yet, so days cannot be turned into an arrear. Ask Accounts to add their salary first.")
        body = body.model_copy(update={
            "arrear_amount": round(rate * body.arrear_days, 2),
            "tds_amount": 0,
            # Only someone who can already approve money may skip the approval step.
            "approve_now": bool(body.approve_now and can_amounts),
        })
        remarks = f"[ARREAR_DAYS={body.arrear_days:g}] {remarks}".strip()

    # Duplicate guard: same employee, pay period, amount and reason, still live.
    dup = (
        supabase.table("hr_arrears").select("id")
        .eq("employee_id", body.employee_id).eq("pay_year", body.pay_year).eq("pay_month", body.pay_month)
        .eq("arrear_amount", body.arrear_amount).eq("reason", body.reason).neq("status", "cancelled")
        .execute().data
    )
    if dup:
        raise HTTPException(
            status_code=409,
            detail="An identical arrear (same employee, pay month, amount, reason) already exists — cancel it first if this is a correction",
        )

    now = datetime.now(timezone.utc).isoformat()
    row = {
        "employee_id": body.employee_id,
        "pay_year": body.pay_year,
        "pay_month": body.pay_month,
        "effective_date": (body.period_from or datetime.now(timezone.utc).date()).isoformat(),
        "arrear_amount": body.arrear_amount,
        "tds_amount": body.tds_amount,
        "reason": body.reason,
        "period_from": body.period_from.isoformat() if body.period_from else None,
        "period_to": body.period_to.isoformat() if body.period_to else None,
        "remarks": remarks,
        "status": "approved" if body.approve_now else "pending",
        "created_by": user["id"],
    }
    if body.approve_now:
        row.update({"approved_by": user["id"], "approved_at": now})
    saved = supabase.table("hr_arrears").insert(row).execute().data[0]
    if not can_amounts:  # a days-only entrant never gets the money figure back
        saved = {**saved, "arrear_amount": None, "tds_amount": None}
    return saved


def _load(arrear_id: str) -> dict:
    row = maybe_single_data(supabase.table("hr_arrears").select(COLUMNS).eq("id", arrear_id).maybe_single().execute())
    if not row:
        raise HTTPException(status_code=404, detail="Arrear not found")
    return row


@router.post("/{arrear_id}/approve")
def approve_arrear(arrear_id: str, user: dict = Depends(require_permission("salary.edit"))):
    if not can_enter_amounts(user):
        raise HTTPException(status_code=403, detail="Approving an arrear needs access to payroll figures. Ask Accounts to approve it.")
    row = _load(arrear_id)
    if row["status"] != "pending":
        raise HTTPException(status_code=409, detail=f"Only pending arrears can be approved (this one is {row['status']})")
    upd = {"status": "approved", "approved_by": user["id"], "approved_at": datetime.now(timezone.utc).isoformat()}
    return supabase.table("hr_arrears").update(upd).eq("id", arrear_id).eq("status", "pending").execute().data[0]


@router.post("/{arrear_id}/cancel")
def cancel_arrear(arrear_id: str, body: ArrearCancel, user: dict = Depends(require_permission("salary.edit"))):
    """Cancel rather than delete: keeps the audit trail. A cancelled arrear
    stops counting in payroll immediately."""
    if not can_enter_amounts(user):
        raise HTTPException(status_code=403, detail="Cancelling an arrear needs access to payroll figures. Ask Accounts.")
    row = _load(arrear_id)
    if row["status"] == "cancelled":
        raise HTTPException(status_code=409, detail="Already cancelled")
    upd = {
        "status": "cancelled", "cancelled_by": user["id"],
        "cancelled_at": datetime.now(timezone.utc).isoformat(), "cancel_reason": body.reason,
    }
    return supabase.table("hr_arrears").update(upd).eq("id", arrear_id).execute().data[0]


# ── Automatic arrears for closed cycles ──────────────────────────────────────────────────────────────────────────────────────
# Owner 2026-12-20: arrears for closed cycles must be automated. The job freezes what a cycle paid (baseline) and then, every night,
# raises a PENDING arrear for any employee who now has more paid days than were paid. Approval stays with Accounts.

def _cycle_closed(year: int, month: int) -> bool:
    from datetime import timezone as _tz
    from arrears_calc import period_bounds as _bounds
    import dispute_policy
    today = datetime.now(_tz.utc).astimezone(dispute_policy.IST).date()
    return _bounds(year, month)[1] < today


def _cycle_paid_days(year: int, month: int) -> dict[str, dict]:
    """employee_id -> {paid_days, day_rate} for the cycle with the code that is live now (the same bulk path as the payroll page)."""
    from routers import payroll as pr
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=3) as pool:
        emps_f = pool.submit(lambda: supabase.table("hr_employees").select("*").eq("is_active", True).execute().data)
        profs_f = pool.submit(pr._fetch_all_compliance_profiles)
        hol_f = pool.submit(pr._fetch_holidays)
        employees, profiles, holidays = emps_f.result(), profs_f.result(), hol_f.result()
    employees = [e for e in pr.drop_left_before_cycle(employees, profiles, year, month) if not str(e.get("employee_code", "")).startswith("99")]
    summaries = pr._all_summaries_for_month(employees, profiles, holidays, year, month)
    out = {}
    for e, s in zip(employees, summaries):
        if s.get("calc_error"):
            continue    # never guess a figure for someone whose payroll could not be worked out
        out[e["id"]] = {"paid_days": float(s.get("paid_days") or 0), "day_rate": day_rate({**e, **profiles.get(e["id"], {})}, year, month)}
    return out


@router.post("/auto/baseline")
def auto_baseline(year: int, month: int, user: dict = Depends(require_permission("salary.edit"))):
    """Freeze what a CLOSED cycle paid. Rows that already exist are never changed, so this is safe to call every night."""
    if not _cycle_closed(year, month):
        raise HTTPException(status_code=400, detail="That pay cycle is still open; its baseline is taken after it closes")
    have = {r["employee_id"] for r in (supabase.table("hr_payroll_baseline").select("employee_id").eq("pay_year", year).eq("pay_month", month).execute().data or [])}
    now = _cycle_paid_days(year, month)
    rows = [{"employee_id": eid, "pay_year": year, "pay_month": month, "paid_days": round(v["paid_days"], 2), "day_rate": round(v["day_rate"], 4), "source": "cycle_close"}
            for eid, v in now.items() if eid not in have]
    for i in range(0, len(rows), 100):
        supabase.table("hr_payroll_baseline").insert(rows[i:i + 100]).execute()
    return {"year": year, "month": month, "already_had": len(have), "added": len(rows)}


@router.post("/auto/scan")
def auto_scan(year: int, month: int, dry_run: bool = True, user: dict = Depends(require_permission("salary.edit"))):
    """Compare a closed cycle with its baseline and raise PENDING arrears for people who are now owed more. dry_run (default) only reports."""
    import arrears_auto
    from arrears_calc import pay_period_for_date, ARREAR_NET_PAY_FROM
    import dispute_policy
    if not _cycle_closed(year, month):
        raise HTTPException(status_code=400, detail="That pay cycle is still open; arrears are only raised for closed cycles")
    base_rows = supabase.table("hr_payroll_baseline").select("employee_id,paid_days,day_rate").eq("pay_year", year).eq("pay_month", month).execute().data or []
    if not base_rows:
        raise HTTPException(status_code=409, detail="No baseline for this cycle yet: take it first (POST /api/arrears/auto/baseline)")
    baseline = {r["employee_id"]: r for r in base_rows}
    tag = arrears_auto.tag(year, month)
    already = {}
    for r in supabase.table("hr_arrears").select("employee_id,arrear_amount,remarks").like("remarks", f"%{tag}%").execute().data or []:
        already[r["employee_id"]] = already.get(r["employee_id"], 0) + float(r.get("arrear_amount") or 0)
    current = {eid: v["paid_days"] for eid, v in _cycle_paid_days(year, month).items()}
    result = arrears_auto.plan(baseline, current, already)
    today = datetime.now(timezone.utc).astimezone(dispute_policy.IST).date()
    pay_year, pay_month = max(pay_period_for_date(today), ARREAR_NET_PAY_FROM)
    from arrears_calc import period_bounds
    p_from, p_to = period_bounds(year, month)
    created = 0
    if not dry_run:
        for item in result["raise"]:
            supabase.table("hr_arrears").insert({
                "employee_id": item["employee_id"], "pay_year": pay_year, "pay_month": pay_month, "effective_date": p_from.isoformat(),
                "arrear_amount": item["amount"], "tds_amount": 0, "reason": "attendance_correction",
                "period_from": p_from.isoformat(), "period_to": p_to.isoformat(),
                "remarks": f"{tag} {item['delta_days']:g} more paid day(s) than were paid for the {p_from.strftime('%d %b')} to {p_to.strftime('%d %b %Y')} cycle, at {item['day_rate']:.2f} per day. Raised automatically; Accounts approves.",
                "status": "pending", "created_by": user["id"]}).execute()
            created += 1
    return {"year": year, "month": month, "dry_run": dry_run, "pay_year": pay_year, "pay_month": pay_month, "created": created,
            "to_raise": len(result["raise"]), "to_raise_total": round(sum(i["amount"] for i in result["raise"]), 2),
            "fewer_paid_days_now": result["reduced"], "unchanged": result["unchanged"], "no_baseline": result["no_baseline"],
            "items": result["raise"]}
