"""Declarative job graph. Times are UTC (the VPS clock). Each job keeps the schedule it had in /etc/cron.d/jade-hr-sync;
what changes is that the order is enforced (gates) and every attempt is recorded.

Fields
  slots        "HH:MM" start times. Only the most recent slot that has started is considered, so a missed slot is superseded.
  window_min   how long after a slot starts the job may still be attempted/retried.
  dow          cron-style weekdays (1=Mon..7=Sun) or None for every day.  months/dom: calendar restriction (quarter jobs).
  gate         None | "attendance"  (biometric feed fresh + readiness not 'not_ready')  | "attendance_roster" (also roster feed ok).
  idempotent   True = safe to re-run after success; the ledger still records one success per slot, so this only documents intent.
               False = the job SENDS EMAIL or APPLIES A PENALTY: retried only after an attempt that provably failed.
  success_re   output must match this in addition to exit code 0 (verification, not trust).
  preview      optional command run first; the real command only runs if the preview succeeds.
  alert_missed False = do not alert when a slot's window closes without success (used where another check covers it).
  emits        topic of the hand-off this job sends when it succeeds (what it found travels with it); emit_if = only if that parsed field > 0.
  parse        regexes with named groups run over the job's output: the structured result passed downstream and shown in `status`.
  after        {"topic", "within_min"}: do not run until a hand-off of that topic was sent in the last within_min minutes (the usual
               slot time is still the earliest start). Runs by itself, within one tick, once the upstream job lands.
  triggers     [topics]: also run once per unconsumed hand-off of these topics, at any time of day (trigger_window_min, default 180).
  enabled      False = defined but never run (needs a human decision to turn on).
"""
import os

ROOT = "/root/jade-hr"
PY = "python3"
LOG = "/var/log"


# MAIL OFF (user request 2026-11-10): email-sending jobs disabled. Re-enable by removing enabled=MAIL_ENABLED / setting MAIL_ENABLED=True.
MAIL_ENABLED = True

# MAINTENANCE (2026-12-20): while the live site shows the maintenance page /api/* returns 404, so the API-reading watchers below
# would fail and alert. Set to False (and run `hr-pipeline status`) when the real site is restored.
MAINTENANCE = False


def _every(start_h, end_h, step_min):
    """HH:MM slots every step_min minutes from start_h:00 through end_h:59."""
    return [f"{m // 60:02d}:{m % 60:02d}" for m in range(start_h * 60, end_h * 60 + 60, step_min)]


JOBS = {
    "attendance_sync": dict(
        cmd=[PY, f"{ROOT}/biometric_sync.py"], slots=["23:00", "04:00", "04:30", "05:00", "05:30", "06:00", "07:00", "10:45"],
        window_min=180, gate=None, idempotent=True, max_attempts=90, timeout_s=240, retry_min=2, alert_missed=False,
        success_re=r"Sync complete|Nothing to push\.", log=f"{LOG}/jade-hr-biometric-sync.log",
        emits="attendance_synced", parse=[r"inserted=(?P<inserted>\d+)\s+skipped=(?P<skipped>\d+)\s+total=(?P<total>\d+)(?:\s+auto_provisioned=(?P<auto_provisioned>\d+))?"]),
    "roster_sync": dict(
        cmd=[PY, f"{ROOT}/employee_roster_sync.py"], slots=["06:30"], window_min=240, gate=None, idempotent=True,
        max_attempts=4, timeout_s=900, retry_min=20, success_re=None, log=f"{LOG}/jade-hr-roster-sync.log",
        emits="roster_synced", parse=[r"Updated: (?P<updated>\d+) \(of which deactivated: (?P<deactivated>\d+)\)", r"Created: (?P<created>\d+)"]),
    "roster_new_joiners": dict(
        cmd=[PY, f"{ROOT}/employee_roster_sync.py", "--new-only"], slots=_every(3, 15, 15),
        window_min=14, gate=None, idempotent=True, alert_missed=False, max_attempts=1, timeout_s=300, retry_min=15, success_re=None,
        log=f"{LOG}/jade-hr-roster-sync.log", emits="employees_added", emit_if="created",
        enabled=False,  # 2026-12-17: roster sync runs once a day (roster_sync 06:30 UTC), not every 15 min
        parse=[r"Updated: (?P<updated>\d+) \(of which deactivated: (?P<deactivated>\d+)\)", r"Created: (?P<created>\d+)"]),
    # Code-only org chart snapshot the agents read (see pipeline/org_snapshot.py). Read-only against the console; no email.
    "org_snapshot": dict(
        cmd=[PY, f"{ROOT}/pipeline/org_snapshot.py"], slots=["06:40"], window_min=360, gate=None, idempotent=True,
        max_attempts=6, timeout_s=120, retry_min=15, success_re=r"org snapshot written", log=f"{LOG}/jade-hr-org-snapshot.log",
        triggers=["roster_synced", "employees_added"], trigger_window_min=180, emits="org_updated",
        parse=[r"org snapshot written: (?P<people>\d+) people, (?P<departments>\d+) departments"]),
    "late_digest": dict(
        cmd=[PY, f"{ROOT}/late_digest_notify.py"], slots=["06:15"], window_min=360, gate="attendance", idempotent=False,
        max_attempts=12, timeout_s=180, retry_min=5, success_re=r"late-digest run finished", log=f"{LOG}/jade-hr-late-digest.log",
        after={"topic": "attendance_synced", "within_min": 120}, parse=[r"(?P<late>\d+) late on (?P<date>[\d-]+), emailed=(?P<emailed>\w+)"], enabled=MAIL_ENABLED),
    "leave_reminders": dict(
        cmd=[PY, f"{ROOT}/leave_reminder_notify.py"], slots=["04:00"], dow={1, 2, 3, 4, 5, 6}, window_min=360, gate=None,
        idempotent=False, max_attempts=6, timeout_s=180, retry_min=10, success_re=r"leave-reminder run finished",
        log=f"{LOG}/jade-hr-leave-reminders.log", parse=[r"(?P<pending>\d+) pending, (?P<sent>\d+)/(?P<managers>\d+) manager reminders sent, hr_emailed=(?P<hr_emailed>\w+)"], enabled=MAIL_ENABLED),
    # Friday 5 PM IST = 11:30 UTC. ONE email to Nehal sir (bills-only login): leave applications and disputes his team made this week. Nothing else leave-related reaches him.
    "leave_weekly_summary": dict(
        cmd=[PY, f"{ROOT}/leave_weekly_summary_notify.py"], slots=["11:30"], dow={5}, window_min=180, gate=None,
        idempotent=False, max_attempts=4, timeout_s=180, retry_min=15, success_re=r"leave-weekly-summary finished",
        log=f"{LOG}/jade-hr-leave-weekly-summary.log", parse=[r"(?P<sent>\d+)/(?P<total>\d+) sent, (?P<failed>\d+) failed"], enabled=MAIL_ENABLED),
    # 09:00 IST = 03:30 UTC. Warm birthday / work-anniversary email from Tina to each celebrating employee (all locations).
    # Greets each person at most once a day (the endpoint checks hr_email_log), so it is safe to retry after a failed attempt.
    "celebrations": dict(
        cmd=[PY, f"{ROOT}/celebrations_notify.py"], slots=["03:30"], window_min=360, gate=None, idempotent=False,
        max_attempts=6, timeout_s=180, retry_min=10, success_re=r"celebrations run finished", log=f"{LOG}/jade-hr-celebrations.log",
        parse=[r"celebrations: (?P<birthdays>\d+) birthdays, (?P<anniversaries>\d+) anniversaries on [\d-]+, sent=(?P<sent>\d+) already_sent=(?P<already_sent>\d+) no_email=(?P<no_email>\d+) failed=(?P<failed>\d+)"],
        enabled=MAIL_ENABLED),
    "clocks_digest": dict(
        cmd=[PY, f"{ROOT}/clocks_digest_notify.py"], slots=["08:05"], window_min=360, gate="attendance", idempotent=False,
        max_attempts=6, timeout_s=180, retry_min=10, success_re=None, log=f"{LOG}/jade-hr-clocks-digest.log",
        parse=[r"clocks-digest: \{'aip': (?P<aip>\d+), 'probation': (?P<probation>\d+), 'notice': (?P<notice>\d+)\} on [\d-]+, emailed=(?P<emailed>\w+)"], enabled=MAIL_ENABLED),
    "aip_enforce": dict(
        cmd=[PY, f"{ROOT}/aip_enforce_notify.py"], slots=["08:15"], window_min=360, gate="attendance", idempotent=False,
        max_attempts=6, timeout_s=175, retry_min=10, success_re=r"aip-enforce: ", log=f"{LOG}/jade-hr-aip-enforce.log",
        after={"topic": "attendance_synced", "within_min": 240},
        parse=[r"aip-enforce: (?P<started>\d+) started, (?P<flagged>\d+) flagged on [\d-]+, emailed=(?P<emailed>\w+)(?: closed=(?P<closed>\d+))?"], enabled=MAIL_ENABLED),
    # Daily list of what still needs a person (prepare + one-click; applies nothing) plus leave escalation to the approver's manager.
    # /api/hr-actions deployed 2026-11-26, so this is on.
    "hr_actions": dict(
        cmd=[PY, f"{ROOT}/hr_actions_notify.py"], slots=["05:00"], window_min=360, gate="attendance", idempotent=False,
        max_attempts=4, timeout_s=120, retry_min=10, success_re=r"hr-actions: ", log=f"{LOG}/jade-hr-hr-actions.log",
        after={"topic": "attendance_synced", "within_min": 360},
        parse=[r"hr-actions: (?P<total>\d+) items on [\d-]+, emailed=(?P<emailed>\w+)"],
        enabled=MAIL_ENABLED),
    # One summary email to HR of the routine mail email_service held back (user request 2026-12-16). 12:00 UTC = 17:30 IST.
    "hr_summary": dict(
        cmd=[PY, f"{ROOT}/hr_summary_notify.py"], slots=["12:00"], window_min=360, gate=None, idempotent=False,
        max_attempts=4, timeout_s=120, retry_min=10, success_re=r"hr-summary: ", log=f"{LOG}/jade-hr-hr-summary.log",
        parse=[r"hr-summary: (?P<held>\d+) held, emailed=(?P<emailed>\w+)"], enabled=MAIL_ENABLED),
    # Read-only watchers (moved here from stand-alone cron files). They only read the console and alert Kabir; no HR rules involved.
    # Notices a new deploy and compares every CTC with the last snapshot; alerts on any drop.
    "deploy_salary_watch": dict(
        cmd=[PY, f"{ROOT}/deploy_salary_watch.py"], slots=_every(0, 23, 5), window_min=4, gate=None, idempotent=True, alert_missed=False,
        max_attempts=1, timeout_s=240, retry_min=5, success_re=r"baseline|commit [0-9a-f]+: \d+ drops|no change|health unreadable", log=f"{LOG}/jade-hr-deploy-watch.log", enabled=not MAINTENANCE),
    # Off-site HR backup (2026-12-24): the office server pushes last night's backup here; this restores it in a throwaway container to prove it.
    "office_backup_check": dict(
        cmd=[PY, f"{ROOT}/office_backup_check.py"], slots=["21:30"], window_min=240, gate=None, idempotent=True,
        max_attempts=4, timeout_s=900, retry_min=45, success_re=r"office_backup_check: OK", log=f"{LOG}/jade-hr-office-backup.log"),
    # Self-healing agent (code only): probes SmartOffice :92, stale punches, the WhatsApp bridge, bills, HR email, bill approvers and the
    # integrity agent; backfills attendance the moment SmartOffice returns; one consolidated alert per state change. Supabase is the only database.
    "ops_healer": dict(
        cmd=[PY, f"{ROOT}/ops_healer.py"], slots=_every(0, 23, 5), window_min=4, gate=None, idempotent=True, alert_missed=False,
        max_attempts=1, timeout_s=700, retry_min=5, success_re=r"ops_healer: ", log=f"{LOG}/jade-hr-ops-healer.log"),
    # Bills (vendor invoices + employee bills): nudge HR about bills waiting 2+ days, Accounts about approved bills unpaid 5+ days. Mon-Sat 05:00 UTC.
    "bills_chaser": dict(
        cmd=[PY, f"{ROOT}/bills_chaser.py"], slots=["05:00"], dow={1, 2, 3, 4, 5, 6}, window_min=360, gate=None, idempotent=False,
        max_attempts=3, timeout_s=180, retry_min=15, success_re=r"bills-chaser run finished", log=f"{LOG}/jade-hr-bills-chaser.log",
        parse=[r"(?P<awaiting_review>\d+) awaiting review, (?P<approved_unpaid>\d+) approved unpaid"],
        enabled=MAIL_ENABLED),
    # Bills reconciliation agent (code only, READ-ONLY): audits every bill (approval chain, UTRs, duplicates, maker-checker, bank gaps) and
    # alerts Kabir once per NEW problem, a Monday digest of warnings, one all-clear. Never changes a bill. 04:30 UTC daily.
    "bills_reconciler": dict(
        cmd=[PY, f"{ROOT}/bills_reconciler.py"], slots=["04:30"], window_min=360, gate=None, idempotent=True, alert_missed=False,
        max_attempts=3, timeout_s=300, retry_min=15, success_re=r"bills_reconciler: ", log=f"{LOG}/jade-hr-bills-reconciler.log"),
    # ONE short outage-count email a day to Dev (replaces per-incident error mails to him). 09:00 IST. Urgent alerts go to Kabir on WhatsApp.
    "ops_summary": dict(
        cmd=[PY, f"{ROOT}/ops_summary.py"], slots=["03:30"], window_min=360, gate=None, idempotent=False,
        max_attempts=3, timeout_s=120, retry_min=15, success_re=r"ops-summary run finished", log=f"{LOG}/jade-hr-ops-summary.log"),
    # Calls the key read endpoints every 30 min; a 5xx (bad deploy, migration missing on the primary, outage) raises one alert a day per endpoint.
    # Approved-request integrity (code only, read-only): every employee with an approved dispute / paid leave in the last 45 days must NOT read
    # "absent" on those days. One alert per change in the failure set, one all-clear. Lists requests nobody has decided for 3+ days.
    "dispute_integrity_check": dict(
        cmd=[PY, f"{ROOT}/dispute_integrity_check.py"], slots=_every(0, 23, 30), window_min=25, gate=None, idempotent=True, alert_missed=False,
        max_attempts=2, timeout_s=900, retry_min=10, success_re=r"dispute_integrity_check: \d+ employees", log=f"{LOG}/jade-hr-dispute-integrity.log", enabled=not MAINTENANCE),
    "console_smoke_check": dict(
        cmd=[PY, f"{ROOT}/console_smoke_check.py"], slots=_every(0, 23, 30), window_min=25, gate=None, idempotent=True, alert_missed=False,
        max_attempts=1, timeout_s=290, retry_min=30, success_re=r"all ok|\d+ failing", log=f"{LOG}/jade-hr-smoke-check.log"),
    # Roster feed stale > 36h: say why (SmartOffice's own message) and warn ahead of the Quarter Red Card. One alert a day.
    "so_watch": dict(
        cmd=[PY, f"{ROOT}/smartoffice_health_watch.py"], slots=["04:30"], window_min=360, gate=None, idempotent=False,
        max_attempts=3, timeout_s=120, retry_min=15, success_re=r"roster fresh|alerted|already alerted|roster feed not found", log=f"{LOG}/jade-hr-so-watch.log"),
    # Mondays: console logins and who holds roles.manage / policy.manage / employees.manage, with week-on-week changes.
    "security_digest": dict(
        cmd=[PY, f"{ROOT}/security_digest.py"], slots=["04:15"], dow={1}, window_min=360, gate=None, idempotent=False,
        max_attempts=3, timeout_s=180, retry_min=15, success_re=r"sent, \d+ changes", log=f"{LOG}/jade-hr-security-digest.log"),
    # The 20th (cycle closes on the 22nd): what would make payroll wrong or late.
    "payroll_eve_check": dict(
        cmd=[PY, f"{ROOT}/payroll_eve_check.py"], slots=["04:20"], dom={20}, window_min=360, gate=None, idempotent=False,
        max_attempts=3, timeout_s=180, retry_min=15, success_re=r"Payroll eve check", log=f"{LOG}/jade-hr-payroll-eve.log"),
    "dispute_ai_review": dict(
        cmd=[PY, f"{ROOT}/dispute_ai_review.py"], slots=["04:30", "07:30", "10:30", "13:30"], window_min=120, gate=None, idempotent=True,
        max_attempts=3, timeout_s=900, retry_min=10, success_re=r"dispute-ai: ", log=f"{LOG}/jade-hr-dispute-ai.log",
        parse=[r"dispute-ai: (?P<rejected>\d+) rejected, (?P<kept>\d+) kept for a person, (?P<failed>\d+) failed of (?P<total>\d+) new"],
        enabled=False),  # OFF (user request 2026-11-27): AI auto-rejection paused; set enabled=True to resume
    # Reads the time shown in photos on pending disputes (advice for the reviewer only, never decides). Uses the claude CLI.
    "dispute_photo_reader": dict(
        cmd=[PY, f"{ROOT}/dispute_photo_reader.py"], slots=["04:40", "07:40", "10:40", "13:40"], window_min=120, gate=None, idempotent=True,
        max_attempts=2, timeout_s=900, retry_min=10, success_re=r"dispute-photos: ", log=f"{LOG}/jade-hr-dispute-photos.log",
        parse=[r"dispute-photos: (?P<read>\d+) read, (?P<failed>\d+) failed of (?P<total>\d+) new"]),
    # Arrears for CLOSED pay cycles (owner 2026-12-20): freezes what a cycle paid, then raises PENDING arrears for anyone now owed more.
    # Code only. Accounts approves; nothing is paid or deducted automatically. 02:10 IST.
    "arrears_auto": dict(
        cmd=[PY, f"{ROOT}/arrears_auto_job.py"], slots=["20:40"], window_min=240, gate=None, idempotent=True,
        max_attempts=3, timeout_s=600, retry_min=20, success_re=r"arrears-auto: ", log=f"{LOG}/jade-hr-arrears-auto.log",
        parse=[r"arrears-auto: (?P<raised>\d+) raised, (?P<baselined>\d+) baselined"]),
    # 02:30 IST = 21:00 UTC. Credits late-night comp-off (clock-out 12:30 AM or later) as soon as the night's punches are in.
    "comp_off_night": dict(
        cmd=[PY, f"{ROOT}/comp_off_accrual.py"], slots=["21:00"], window_min=240, gate=None, idempotent=True,
        max_attempts=4, timeout_s=180, retry_min=15, success_re=None, log=f"{LOG}/jade-hr-comp-off-night.log",
        parse=[r"comp-off accrual: (?P<credited>\d+) credited, (?P<already_on_file>\d+) already on file"]),
    "comp_off_accrual": dict(
        cmd=[PY, f"{ROOT}/comp_off_accrual.py"], slots=["08:10"], window_min=360, gate="attendance", idempotent=True,
        max_attempts=6, timeout_s=180, retry_min=10, success_re=None, log=f"{LOG}/jade-hr-comp-off.log",
        after={"topic": "attendance_synced", "within_min": 240}, parse=[r"comp-off accrual: (?P<credited>\d+) credited, (?P<already_on_file>\d+) already on file"]),
    # Was NOT scheduled anywhere before this pipeline (found 2026-11-04). It puts salaries on hold, so it stays off until HR/the user
    # decides it should run daily. Turn on with: HRPIPE_ENABLE_ABSENCE_HOLD=1 in /etc/hr-pipeline.env
    "absence_hold": dict(
        cmd=[PY, f"{ROOT}/absence_hold_notify.py"], slots=["08:20"], window_min=360, gate="attendance_roster", idempotent=False,
        max_attempts=6, timeout_s=180, retry_min=10, success_re=None, log=f"{LOG}/jade-hr-absence-hold.log", after={"topic": "attendance_synced", "within_min": 240},
        enabled=os.environ.get("HRPIPE_ENABLE_ABSENCE_HOLD") == "1"),
    # Final Warning letter + forfeiture of 2 PL days. Preview first; apply only if the preview is clean AND attendance + roster are fresh.
    "quarter_red_card": dict(
        cmd=[PY, f"{ROOT}/quarter_red_card_notify.py"], preview=[PY, f"{ROOT}/quarter_red_card_notify.py", "--dry-run"],
        slots=["09:00"], months={3, 6, 9, 12}, dom={23}, window_min=900, gate="attendance_roster", idempotent=False,
        max_attempts=6, timeout_s=240, retry_min=30, success_re=r"quarter-red-cards:", log=f"{LOG}/jade-hr-quarter-red-card.log",
        after={"topic": "attendance_synced", "within_min": 360}, parse=[r"quarter-red-cards: (?P<quarter>.+?) — (?P<qualifying>\d+) qualifying, (?P<applied>\d+) actioned"], enabled=MAIL_ENABLED),
}

ENV_FILES = ["/etc/jade-hr-sync.env"]          # credentials for the scripts (never printed)
ALERT_ENV = "/etc/hr-ha-monitor.env"           # ALERT_EMAIL / ALERT_FROM / RESEND_API_KEY, shared with the HA monitor
STATE_DIR = "/var/lib/jade-hr-pipeline"
LEDGER = f"{STATE_DIR}/ledger.db"
LOCK = "/var/lock/jade-hr-pipeline.lock"
PIPE_LOG = f"{LOG}/jade-hr-pipeline.log"
JADE_HR_URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
DOWN_ALERT_AFTER_MIN = 15   # one alert per incident, only once something has been down this long, plus one recovery note if an alert went out. No reminders, no success messages.
