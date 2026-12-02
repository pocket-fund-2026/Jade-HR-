"""Per-employee, per-pay-month manual deductions set by Accounts.

compute_monthly_summary calls apply_overrides() on its calculated figures. A short-lived cache of one
query per (year, month) keeps reports over hundreds of employees at one extra query, and any save
clears it so the next payslip read is current."""
import time

from database import supabase

KEYS = ("ded_pf", "ded_esic", "ded_pt", "ded_lwf", "ded_tds", "ded_standing_loan")
_TTL = 5.0
_cache: dict[tuple[int, int], tuple[float, dict]] = {}


def _load(year: int, month: int) -> dict:
    now = time.monotonic()
    hit = _cache.get((year, month))
    if hit and now - hit[0] < _TTL:
        return hit[1]
    try:
        rows = (
            supabase.table("hr_payroll_deduction_overrides").select("*")
            .eq("period_year", year).eq("period_month", month).execute().data or []
        )
    except Exception:
        # Table not migrated yet (or DB blip): payroll must keep working on the calculated figures.
        rows = []
    data = {str(r["employee_id"]): r for r in rows}
    _cache[(year, month)] = (now, data)
    return data


def clear_cache() -> None:
    _cache.clear()


def for_employee(employee_id, year: int, month: int) -> dict | None:
    return _load(year, month).get(str(employee_id))


def apply_overrides(employee_id, year: int, month: int, calculated: dict) -> tuple[dict, list[str]]:
    """Returns (figures with overrides applied, keys that were overridden)."""
    row = for_employee(employee_id, year, month) if employee_id else None
    if not row:
        return calculated, []
    out, used = dict(calculated), []
    for k in KEYS:
        if row.get(k) is not None:
            out[k] = round(float(row[k]), 2)
            used.append(k)
    return out, used
