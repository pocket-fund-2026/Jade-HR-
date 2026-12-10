-- Run on the SUPABASE STANDBY. Schema only (rows, including the letter templates, arrive by replication). Idempotent.
begin;
-- 1. Absconding: a separate process from deactivation. The person stays visible in headcount/reports as Absconded,
--    login is blocked, pending salary is held, and a case row keeps the reason and the reversal trail.
alter table hr_employees add column if not exists absconded_at timestamptz;

create table if not exists hr_abscond_cases (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references hr_employees(id) on delete cascade,
    marked_by uuid references hr_employees(id),
    marked_at timestamptz not null default now(),
    reason text not null,
    last_working_date date,
    status text not null default 'open' check (status in ('open', 'reversed')),
    reversed_by uuid references hr_employees(id),
    reversed_at timestamptz,
    reverse_reason text,
    prior_employee_status text,
    prior_salary_hold boolean,
    notices jsonb not null default '[]'::jsonb
);
create unique index if not exists hr_abscond_one_open_case on hr_abscond_cases (employee_id) where status = 'open';
alter table hr_abscond_cases enable row level security;

-- 2. Dispute evidence: any number of images plus CCTV clips, each with who/when and (images) where.
create table if not exists hr_dispute_attachments (
    id uuid primary key default gen_random_uuid(),
    dispute_id uuid not null references hr_attendance_disputes(id) on delete cascade,
    kind text not null check (kind in ('image', 'cctv')),
    path text not null,
    filename text,
    content_type text,
    uploaded_by uuid references hr_employees(id),
    uploaded_by_role text,
    taken_at timestamptz,
    latitude double precision,
    longitude double precision,
    accuracy_m double precision,
    footage_time text,
    note text,
    created_at timestamptz not null default now()
);
create index if not exists hr_dispute_attachments_dispute on hr_dispute_attachments (dispute_id);
alter table hr_dispute_attachments enable row level security;

-- 3. Selfie check-in evidence: server time, the phone's own time, where, and how that compares to the store fence.
create table if not exists hr_selfie_checkins (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references hr_employees(id) on delete cascade,
    employee_code text not null,
    direction text,
    server_time timestamptz not null default now(),
    device_time timestamptz,
    photo_path text not null,
    latitude double precision,
    longitude double precision,
    accuracy_m double precision,
    fence_name text,
    fence_state text,          -- verified | outside | imprecise | unconfirmed | no_location | no_fence
    distance_m double precision,
    created_at timestamptz not null default now()
);
create index if not exists hr_selfie_checkins_emp_day on hr_selfie_checkins (employee_id, server_time desc);
alter table hr_selfie_checkins enable row level security;


insert into hr_ha.allowed_tables (name, pk) values ('hr_abscond_cases','{id}') on conflict (name) do nothing;
insert into hr_ha.allowed_tables (name, pk) values ('hr_dispute_attachments','{id}') on conflict (name) do nothing;
insert into hr_ha.allowed_tables (name, pk) values ('hr_selfie_checkins','{id}') on conflict (name) do nothing;

do $$
declare d record; stmt text; t text;
begin
  if (select count(*) from pg_trigger where tgrelid='public.hr_workflow_events'::regclass and not tgisinternal)=0 then
    raise exception 'hr_workflow_events has no triggers to copy; stop and tell Claude';
  end if;
  foreach t in array array['hr_abscond_cases','hr_dispute_attachments','hr_selfie_checkins'] loop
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
