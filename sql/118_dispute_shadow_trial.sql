-- Auto-approve TRIAL for leave disputes (suggest only): what the system would have suggested at the moment a person decided,
-- so the two can be compared before anything is ever automated. Nothing here changes how a dispute is decided.
alter table hr_attendance_disputes add column if not exists shadow_would text;
alter table hr_attendance_disputes add column if not exists shadow_reason text;
alter table hr_attendance_disputes add column if not exists shadow_at timestamptz;
notify pgrst, 'reload schema';
