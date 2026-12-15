# Applied one-off HA scripts (history, do not run again)

Each pair wired one migration for replication: `primary_*` on the office primary, `standby_*` on Supabase. All of them were applied
(every object exists on Supabase; verified 2026-12-15). A failback rebuilds the office schema from Supabase and re-attaches
replication to every table (`ha_activate.sh` -> `ha/attach_local.sql`), so these are not needed to recover.

They are kept as worked examples of the pattern for a NEW table: DDL, copy the capture/guard triggers from `hr_workflow_events`
onto the new table, register it in `hr_ha.allowed_tables` (standby). The current example is `../primary_106_108.sql` and `../standby_106_108.sql`.
