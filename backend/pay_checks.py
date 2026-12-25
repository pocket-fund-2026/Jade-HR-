"""Dummy accounts, and the read-only "check before paying" flags on the payroll page. Nothing here writes."""
import re

# Test logins created for trying the app out (dummy salary and punches). They stay in the database and keep their own
# payslip, but are left out of payroll totals, exports and bank/statutory reports.
DUMMY_EMPLOYEE_CODES = {"99001", "99002"}
# Payroll (year, month): the 23 Nov - 22 Dec 2026 cycle. Reports for earlier, already-paid periods keep listing them,
# so a re-run matches what was paid from.
DUMMY_EXCLUDED_FROM = (2026, 12)

_RATE_FIELDS = (
    "basic_rate", "hra_rate", "conveyance_rate", "other_allowance_rate", "monthly_bonus_rate", "retention_rate",
    "incentive_rate",
)
_IFSC = re.compile(r"[A-Z]{4}0[A-Z0-9]{6}")
_ACCOUNT = re.compile(r"[0-9]{9,18}")


def is_dummy(employee: dict) -> bool:
    return str(employee.get("employee_code") or "").strip() in DUMMY_EMPLOYEE_CODES


def drop_dummy_accounts(employees: list[dict], period: tuple[int, int] | None = None) -> list[dict]:
    """`period` is the report's (year, month); leave it out for a report of the current position."""
    if period and period < DUMMY_EXCLUDED_FROM:
        return list(employees)
    return [e for e in employees if not is_dummy(e)]


def bank_problems(account, ifsc) -> list[str]:
    """What is wrong with the bank details, in words. Never includes the values themselves."""
    account = re.sub(r"\s", "", str(account or ""))
    ifsc = str(ifsc or "").strip().upper()
    problems = []
    if not account:
        problems.append("account number missing")
    elif not _ACCOUNT.fullmatch(account) or len(set(account)) == 1:
        problems.append("account number does not look valid")
    if not ifsc:
        problems.append("IFSC missing")
    elif not _IFSC.fullmatch(ifsc):
        problems.append("IFSC does not look valid")
    return problems


def pay_check_flags(summary: dict) -> list[dict]:
    """[{"key", "detail"}] for one payroll row. A row whose calculation failed is already reported on the page."""
    if summary.get("calc_error"):
        return []
    salaried = sum(float(summary.get(f) or 0) for f in _RATE_FIELDS) > 0
    payable = float(summary.get("total_payable") or 0)
    flags = []
    if salaried and float(summary.get("paid_days") or 0) <= 0:
        flags.append({"key": "zero_paid_days", "detail": ""})
    if not salaried and summary.get("punch_days"):
        days = summary["punch_days"]
        flags.append({"key": "punches_no_salary", "detail": f"punched on {days} day{'' if days == 1 else 's'}"})
    if payable < 0:
        flags.append({"key": "negative_pay", "detail": ""})
    by_bank = str(summary.get("payment_mode") or "").strip().lower() in ("", "bank transfer")
    if by_bank and (salaried or payable > 0):
        problems = bank_problems(summary.get("bank_account_no"), summary.get("bank_ifsc"))
        if problems:
            flags.append({"key": "bank_details", "detail": ", ".join(problems)})
    return flags
