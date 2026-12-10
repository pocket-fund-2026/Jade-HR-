## Harness: HR ops pipeline

**Goal:** Run the VPS-side HR jobs (attendance/roster sync, digests, comp-off, Quarter Red Card) in order, behind the data-readiness gate, with retries, a ledger and alerts. Code in `pipeline/`.

**Invocation:** For any question about why an HR cron job did/didn't run, or to add/retime a job, use the `hr-pipeline-ops` skill / `hr-pipeline-operator` agent and read `pipeline/AGENTS.md`. Never edit /etc/cron.d by hand: use `pipeline/cutover.sh` / `rollback.sh`.

**Change history:**
| Date | Change | Target | Reason |
| --- | --- | --- | --- |
| 2026-11-04 | Built pipeline (engine, gates, ledger, alerts, tests, cutover/rollback). Not yet cut over: old cron still live. | pipeline/ | Duplicate watchdogs; penalties and digests ran without checking data freshness |
| 2026-11-04 | Connected the jobs: typed hand-offs (attendance_synced, roster_synced, employees_added, org_updated), `after` gating, trigger-driven org_snapshot, parsed results passed downstream, per-job agent specs in pipeline/agents/. Baseline no longer skips a failed idempotent slot. | pipeline/hrpipe, pipeline/agents | Agents must be connected, not just scheduled |
| 2026-12-10 | Added read-only watchers as ledgered jobs: deploy_salary_watch (every 5 min), so_watch (daily), security_digest (Mondays), payroll_eve_check (20th). Specs in pipeline/agents/. | pipeline/hrpipe/config.py | Salary check after every deploy, early warning when the SmartOffice roster goes stale, weekly permission audit, pre-payroll checklist |
| 2026-12-10 | Added console_smoke_check (every 30 min, read-only): alerts on any 5xx from the key console endpoints. | pipeline/hrpipe/config.py | Catches a bad deploy or a migration missing on the primary before staff notice |
