-- Leave disputes: what the employee is asking for (owner decision 2026-12-20).
-- worked | holiday | manager_approved | comp_off ; empty on older disputes (they keep the old behaviour).
alter table hr_attendance_disputes add column if not exists leave_outcome text default '';
alter table hr_attendance_disputes add column if not exists leave_request_id uuid;
notify pgrst, 'reload schema';
