# security_digest: weekly security digest

**Job:** Every Monday list the console logins (hr/accounts roles), who holds `roles.manage`, `policy.manage`, `employees.manage`, `permissions.manage`, `salary.edit`, and what changed since last week.
**Code:** `../../security_digest.py`; job `security_digest`; state `/var/lib/jade-hr-pipeline/security_digest.json`
**Schedule (UTC):** Mondays 04:15 (window 6 h)
**Console API:** `GET /api/employees?lite=true`, `GET /api/permissions/overrides` (read-only)
**Cost:** none.

## Rules & failure behaviour
- First run stores a baseline. Not included: count of accounts still on the default `Jade@xxx` password (needs password hashes; needs a person's approval to read).
