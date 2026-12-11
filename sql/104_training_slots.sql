-- 104. Training slots: time of day for each schedule. Apply to the PRIMARY first, then the standby. Safe to re-run.
alter table hr_training_schedules add column if not exists start_time text;
alter table hr_training_schedules add column if not exists end_time text;
notify pgrst, 'reload schema';
