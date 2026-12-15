# ops/ha

Live scripts only. History is in `applied/`.

| File | What it is |
| --- | --- |
| `schema_cloud.sql` / `schema_local.sql` | The `hr_ha` failover schema for Supabase / the office server (`schema_local.sql` is also copied into the office bundle, which `ha_activate.sh` reads). |
| `primary_catchup_2026_12_15.sql` | ONE script for the office primary: 065, 089, 105, 106-108 plus replication wiring (everything the office was missing on 15 Dec). |
| `primary_106_108.sql` / `standby_106_108.sql` | Latest migration wiring: run on the office primary only to make `ha_drift_check.sh` pass at failback; the standby one is applied on Supabase. |

## Adding a migration
1. Write `sql/NNN_name.sql` (idempotent, ends with `notify pgrst, 'reload schema';`). This is the file a fresh install replays.
2. If it adds a TABLE, also add `primary_NNN.sql` (trigger copy from `hr_workflow_events`) and `standby_NNN.sql` (the same plus an `hr_ha.allowed_tables` row; schema only, no data inserts). Copy the 106_108 pair.
3. Apply on whichever database is the active writer (`select active from hr_ha.control`), verify, then apply the standby/primary counterpart.
4. A failback rebuilds the office from Supabase, so the office only needs it to pass the drift check.
