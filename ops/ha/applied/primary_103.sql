-- Run on the OFFICE-SERVER PRIMARY (omsserver). Idempotent.
begin;
-- Training schedules for new joiners (trainer = L&D, e.g. Vikas Rane) + read-only "Leavers" permission.
create table if not exists hr_trainers (
    employee_id uuid primary key references hr_employees(id) on delete cascade,
    added_at timestamptz not null default now()
);
create table if not exists hr_training_schedules (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references hr_employees(id) on delete cascade,   -- the new joiner
    trainer_id uuid references hr_employees(id),
    start_date date not null,
    end_date date,
    topic text not null,
    venue text not null default '',
    notes text not null default '',
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create index if not exists idx_hr_training_schedules_employee on hr_training_schedules (employee_id, start_date);
alter table hr_trainers enable row level security;
alter table hr_training_schedules enable row level security;

insert into hr_permissions (permission_key, label, hr_can_access) values
    ('leavers.view', 'View employees who resigned, left or absconded (read-only)', false),
    ('training.view', 'View new-joiner training schedules and reminders (read-only)', false)
on conflict (permission_key) do nothing;
insert into hr_trainers (employee_id) select id from hr_employees where employee_code = '14028' on conflict do nothing;
insert into hr_permission_overrides (employee_id, permission_key, granted)
    select id, 'leavers.view', true from hr_employees where employee_code = '14271'
on conflict (employee_id, permission_key) do update set granted = true, updated_at = now();
insert into hr_permission_overrides (employee_id, permission_key, granted)
    select id, 'training.view', true from hr_employees where employee_code = '14456'
on conflict (employee_id, permission_key) do update set granted = true, updated_at = now();
do $$
declare d record; stmt text; t text;
begin
  if (select count(*) from pg_trigger where tgrelid='public.hr_workflow_events'::regclass and not tgisinternal)=0 then
    raise exception 'hr_workflow_events has no triggers to copy; stop and tell Claude';
  end if;
  foreach t in array array['hr_trainers','hr_training_schedules'] loop
    for d in select tgname, pg_get_triggerdef(oid) as def from pg_trigger
             where tgrelid='public.hr_workflow_events'::regclass and not tgisinternal loop
      if exists (select 1 from pg_trigger where tgrelid=('public.'||t)::regclass and tgname=d.tgname) then continue; end if;
      stmt := regexp_replace(d.def,' ON (public\.)?hr_workflow_events ',' ON public.'||t||' ');
      if stmt=d.def then raise exception 'could not rewrite trigger %', d.tgname; end if;
      execute stmt;
    end loop;
  end loop;
end $$;
commit;
notify pgrst, 'reload schema';
