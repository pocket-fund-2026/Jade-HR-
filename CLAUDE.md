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
| 2026-12-14 | Added ops_healer (every 5 min, code only): probes SmartOffice :92, office DB, HA authority, nginx, WhatsApp bridge; backfills attendance when SmartOffice returns; one alert per state change incl. "ready for failback". Never runs failback. | ops_healer.py, pipeline/hrpipe/config.py | Biometric pull and office link kept dropping; recovery should not wait for a slot |
| 2026-12-14 | Employee bills (My bills, /api/invoices/mine), photoshoot bridge (/api/invoices/bridge/*, key INVOICE_BRIDGE_KEY), bills_chaser job (POST /api/invoices/chase), sql/105 gives HR invoices.view/verify/approve (applied on Supabase). docs/BILLS_SOP.md. | backend/routers/invoices.py, frontend MyBills.jsx, pipeline | Every employee submits bills; HR reviews/approves; Accounts pays; PR photoshoot invoices flow into the same screens |
| 2026-12-14 | Added ops_summary (daily 09:00 IST, code only): ONE short outage-count email to Dev. ALERT_EMAIL (incident fallback) is now Tina only; SUMMARY_EMAIL=Dev. Routing: needs a person now -> Kabir WhatsApp (email fallback Tina); everything else -> the daily summary. | ops_summary.py, pipeline/hrpipe/config.py, /etc/hr-ha-monitor.env | Dev was getting every pipeline error mail |
| 2026-12-14 | Bills hardening: maker-checker (nobody verifies/approves/rejects/pays their own bill), generated bill numbers skip the number match, My bills keyed by employee id, future dates refused, rejected photoshoot bills resendable, retry on 502/503/504 in the forms, smoke check covers invoices, ops_healer probes bills + stuck photoshoot sends, failback now copies uploaded files (no HA_SKIP_FILES). | backend/routers/invoices.py, frontend, ops_healer.py, scripts/office_healer.sh | Bills must work every time; 51 files uploaded during the failover would have been lost on failback |

