import logging
import os

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exception_handlers import http_exception_handler
from postgrest.exceptions import APIError

from config import ALLOWED_ORIGINS
from resilience import CircuitOpenError
from routers import deduction_overrides as deduction_overrides_router
from routers import (
    tds_admin,
    attendance_register,
    absence, arrears, auth, biometric, careers, careers_recruitment, clocks, comp_off, confirmations, data_readiness, disputes, email_log, employee_profile, help_media, org_chart,
    employees,
    exit_procedure, hr_tasks_report, absconding, my_updates,
    celebrations, holidays, hr_actions, hr_tasks, invoice_reconciliation, invoices, late_policy, leave, leave_ledger, leave_reminders, letters, offers, loans, intern_ledger, dept_head, market_visits, new_joiner_email, nimit_requests, problems, onboarding,
    payroll,
    payslip_approvals, permissions, personal_info, policy_ack, policy_notices, assistant, reports, salary_paid, salary_structure,
    selfie, store_timings, tax_declaration, training, wfh, service_staff,
)

app = FastAPI(title="JADE HR")

# Pin one fenced database for the entire request.
from database import supabase as _database
if hasattr(_database, "middleware"):
    app.middleware("http")(_database.middleware)

# No request rate limiting: a whole office shares one IP and must never be throttled.
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def _no_store_api(request, call_next):
    """Personal HR data must never be stored by a shared cache (cache poisoning / cross-user leaks)."""
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Vary"] = "Authorization, Cookie"
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


@app.exception_handler(CircuitOpenError)
async def _circuit_open(request, exc: CircuitOpenError):
    return JSONResponse(
        {"detail": "The database is temporarily unavailable. Please retry in a few seconds."},
        status_code=503,
        headers={"Retry-After": str(exc.retry_after)},
    )


logger = logging.getLogger("jade_hr.rejections")


@app.exception_handler(HTTPException)
async def _log_rejections(request, exc: HTTPException):
    # Vercel logs only show "400"; record why a submission was refused so
    # "I can't submit" reports can be diagnosed from the logs.
    if request.method != "GET" and exc.status_code in (400, 403, 404, 409, 422, 423):
        logger.warning("%s %s -> %s: %s", request.method, request.url.path, exc.status_code, exc.detail)
    return await http_exception_handler(request, exc)


@app.exception_handler(APIError)
async def _db_write_refused(request, exc: APIError):
    # 55000 = the fenced primary's write lease lapsed during failover. The
    # database rejected the write, so nothing was saved and resubmitting is safe.
    if getattr(exc, "code", None) == "55000":
        logger.warning("%s %s refused during DB failover: %s", request.method, request.url.path, exc.message)
        return JSONResponse(
            {"detail": "The system is switching databases for a few seconds. Nothing was saved. Please try again."},
            status_code=503,
            headers={"Retry-After": "5"},
        )
    logger.error("Unhandled database error on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse({"detail": "Something went wrong saving that. Please try again."}, status_code=500)


app.include_router(auth.router)
app.include_router(employees.router)
app.include_router(employee_profile.router)
app.include_router(salary_structure.router)
app.include_router(deduction_overrides_router.router)
app.include_router(payroll.router)
app.include_router(reports.router)
app.include_router(biometric.router)
app.include_router(attendance_register.router)
app.include_router(tds_admin.router)
app.include_router(disputes.router)
app.include_router(leave.router)
app.include_router(selfie.router)
app.include_router(permissions.router)
app.include_router(holidays.router)
app.include_router(holidays.me_router)
app.include_router(tax_declaration.router)
app.include_router(letters.router)
app.include_router(offers.router)
app.include_router(leave_ledger.router)
app.include_router(celebrations.router)
app.include_router(payslip_approvals.router)
app.include_router(onboarding.router)
app.include_router(invoices.router)
app.include_router(invoice_reconciliation.router)
app.include_router(absence.router)
app.include_router(nimit_requests.router)
app.include_router(problems.router)
app.include_router(late_policy.router)
app.include_router(policy_ack.router)
app.include_router(policy_notices.router)
app.include_router(assistant.router)
app.include_router(personal_info.router)
app.include_router(wfh.router)
app.include_router(store_timings.router)
app.include_router(market_visits.router)
app.include_router(dept_head.router)
app.include_router(arrears.router)
app.include_router(salary_paid.router)
app.include_router(hr_tasks.router)
app.include_router(hr_tasks_report.router)
app.include_router(careers.router)
app.include_router(careers_recruitment.router)
app.include_router(clocks.router)
app.include_router(leave_reminders.router)
app.include_router(hr_actions.router)
app.include_router(comp_off.router)
app.include_router(comp_off.me_router)
app.include_router(confirmations.router)
app.include_router(org_chart.router)
app.include_router(exit_procedure.router)
app.include_router(absconding.router)
app.include_router(my_updates.router)
app.include_router(selfie.admin_router)
app.include_router(exit_procedure.me_router)
app.include_router(exit_procedure.signoff_router)
app.include_router(exit_procedure.public_router)
app.include_router(exit_procedure.assets_router)
app.include_router(exit_procedure.status_router)
app.include_router(loans.router)
app.include_router(intern_ledger.router)
app.include_router(new_joiner_email.router)
app.include_router(training.router)
app.include_router(email_log.router)
app.include_router(service_staff.router)
app.include_router(data_readiness.router)
app.include_router(help_media.router)

# Loads admin-defined shift time slots (hr_time_slots) into payroll.py's
# in-memory SHIFT_START_BY_TIME_SLOT so lateness grading picks them up from
# the first request — the 4 slots hardcoded there as defaults keep working
# even if this fails (e.g. DB unreachable at boot).
store_timings.load_time_slots_into_payroll()


@app.get("/api/health")
def health():
    # commit lets the Problems Agent confirm its fix is the one live before it checks salaries
    return {"ok": True, "service": "jade-hr", "commit": (os.environ.get("VERCEL_GIT_COMMIT_SHA") or "")[:12]}


class _ClientCrash(BaseModel):
    message: str = ""
    page: str = ""
    stack: str = ""


@app.post("/api/client-crash")
def client_crash(body: _ClientCrash, request: Request):
    """The browser's crash screen reports what broke and where, so a render crash on one team's phones shows up in the
    server logs with the exact error. No auth (the crash can happen before login); only short text is logged."""
    logging.getLogger("jade.client").error(
        "CLIENT CRASH page=%s ua=%s msg=%s stack=%s",
        body.page[:200], (request.headers.get("user-agent") or "")[:200], body.message[:400], body.stack[:1200],
    )
    return {"ok": True}
