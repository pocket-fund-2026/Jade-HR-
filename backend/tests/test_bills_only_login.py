"""Nehal sir's login is vendor-bills only: every other console endpoint refuses him."""
import pytest
from fastapi import HTTPException
from types import SimpleNamespace

import auth


def _req(path):
    return SimpleNamespace(url=SimpleNamespace(path=path))


NEHAL = {"employee_code": "nehal", "role": "accounts"}
OTHER = {"employee_code": "jadehr", "role": "accounts"}


@pytest.mark.parametrize("path", [
    "/api/invoices", "/api/invoices/signoff-queue", "/api/invoices/hod/queue", "/api/invoices/reconcile/summary",
    "/api/auth/me", "/api/auth/logout", "/api/policy/acknowledgement/me", "/api/me/personal-info", "/api/permissions/me",
])
def test_allowed(path):
    auth._enforce_bills_only(NEHAL, _req(path))


@pytest.mark.parametrize("path", [
    "/api/exit-records", "/api/absence-requests", "/api/disputes", "/api/leave-requests", "/api/wfh-requests",
    "/api/payroll", "/api/employees", "/api/reports/full-and-final", "/api/invoicesX",
])
def test_blocked(path):
    with pytest.raises(HTTPException) as e:
        auth._enforce_bills_only(NEHAL, _req(path))
    assert e.value.status_code == 403


def test_other_logins_unaffected():
    auth._enforce_bills_only(OTHER, _req("/api/disputes"))
