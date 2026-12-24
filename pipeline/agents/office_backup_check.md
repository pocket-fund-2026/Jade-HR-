# office_backup_check: daily off-site HR backup

**Job:** Prove that last night's office HR backup arrived here and restores. The office server (omsserver) pushes it at 20:45 UTC (2:15 AM IST) with `/opt/jade-hr/scripts/push_backup.sh`.
**Code:** `../../office_backup_check.py`; receiver `/usr/local/sbin/hr-backup-receive`; copies in `/var/backups/jade-hr-office` (root only)
**Schedule (UTC):** 21:30 daily (3:00 AM IST), up to 4 tries over 4 h
**Cost:** none (code only).

## Rules & failure behaviour
- Restores into a throwaway container with no network. Never touches the live database.
- Fails (one pipeline alert) if a backup is missing, older than 26 h, does not restore, or has too few rows.
- Keeps 30 database copies and 3 uploaded-file copies; deletes old ones only after a good check.
- The sending key can only store backups: it cannot read, delete or run anything here.
