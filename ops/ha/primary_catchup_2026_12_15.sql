-- ONE script for the OFFICE-SERVER PRIMARY: everything the office is missing (checked read-only 15 Dec): 065, 089, 105, 106, 107, 108 + replication wiring.
-- Idempotent. Run: psql <office primary> -v ON_ERROR_STOP=1 -f primary_catchup_2026_12_15.sql
-- Optional for the system to work (a failback rebuilds this schema from Supabase); needed so ha_drift_check.sh passes at failback.

begin;

-- ===== 065 comp_off.manage permission =====
-- Dedicated Comp-Off visibility/approval permission (HR meeting 25 Sept
-- 2026): "Need to build a new section so HR can also see and approve comp
-- offs" — the Comp-Off console page was gated on employees.manage/
-- policy.manage, two broad admin permissions only Rishikesh and Nimit hold,
-- which is why the rest of HR couldn't see it. hr_can_access=true grants the
-- whole HR team view+grant access by default; still toggleable per person
-- via Team Access like every other permission.
insert into hr_permissions (permission_key, label, hr_can_access) values
    ('comp_off.manage', 'View and approve Comp-Off (grant, mark attendance dates)', true)
on conflict (permission_key) do nothing;

-- ===== 089 requests.view_all permission =====
-- Company-wide "All Requests" page was tied to one employee code (14456). It is now a
-- permission: hr_can_access is FALSE so nobody on the hr role gets it by default; grant it
-- per person in Team Access > Person Overrides. Accounts logins always pass permission checks.
-- Idempotent. The old employee-code check stays as a fallback until the grant below is done.
insert into hr_permissions (permission_key, label, hr_can_access) values
    ('requests.view_all', 'View all leave, absence and dispute requests company-wide (All Requests page)', false)
on conflict (permission_key) do nothing;

-- ===== 105 HR access to bills =====
-- Employee bills: HR reviews and approves; Accounts pays and reconciles. Idempotent.
-- Run on the PRIMARY first (office), then it replicates. Permissions only; no table changes.
update hr_permissions set hr_can_access = true where permission_key in ('invoices.view', 'invoices.verify', 'invoices.approve');
commit;

-- ===== 106 + 107 + 108 + replication wiring =====
begin;
-- Confirmation pop-up: whoever is a notice recipient sees a persistent pop-up for every
-- recently confirmed employee until they press Acknowledge (same idea as the FNF pop-up).
-- Recipients are set per person via the override below; no role-wide default. Idempotent.
create table if not exists hr_confirmation_acks (
    employee_id  uuid not null references hr_employees(id) on delete cascade,
    user_id      uuid not null references hr_employees(id) on delete cascade,
    confirmed_on date not null,
    acked_at     timestamptz not null default now(),
    primary key (employee_id, user_id, confirmed_on)
);
alter table hr_confirmation_acks enable row level security;

insert into hr_permissions (permission_key, label, hr_can_access) values
    ('confirmations.notify', 'Get a pop-up when an employee is confirmed (until acknowledged)', false)
on conflict (permission_key) do nothing;

-- Rushikesh Chande (14570, Accounts) receives the pop-up.
insert into hr_permission_overrides (employee_id, permission_key, granted)
select id, 'confirmations.notify', true from hr_employees
where is_active and employee_code = '14570'
on conflict (employee_id, permission_key) do update set granted = true;

-- Vendor bills: routed to a HOD, approved HOD -> Accounts -> final sign-off (Nehal sir, by emailed link),
-- then Accounts pays and records the UTR. Idempotent. Run on the PRIMARY first (office), then it replicates.
alter table hr_invoices add column if not exists hod_id uuid references hr_employees(id) on delete set null;
alter table hr_invoices add column if not exists hod_decided_by uuid references hr_employees(id) on delete set null;
alter table hr_invoices add column if not exists hod_approved_at timestamptz;
alter table hr_invoices add column if not exists final_token text;
alter table hr_invoices add column if not exists final_signoff_at timestamptz;
alter table hr_invoices add column if not exists final_signoff_by text not null default '';
create index if not exists idx_invoices_hod on hr_invoices (hod_id, status);
create unique index if not exists idx_invoices_final_token on hr_invoices (final_token) where final_token is not null;

alter table hr_invoices drop constraint if exists hr_invoices_status_check;
alter table hr_invoices add constraint hr_invoices_status_check
    check (status in ('pending_verification', 'verification_rejected', 'verified', 'hod_approved', 'approved', 'rejected', 'paid'));

-- Letter builder: HR can drag the input fields of a template into the order they should be filled in.
-- Stored as the list of field keys; blank = the default order. Idempotent.
alter table hr_letter_templates add column if not exists field_order jsonb not null default '[]'::jsonb;

-- Replication capture + write-lease guard on the new table: copy whatever triggers hr_workflow_events has (it is already wired).
do $$
declare d record; stmt text; t text;
begin
  if (select count(*) from pg_trigger where tgrelid='public.hr_workflow_events'::regclass and not tgisinternal)=0 then
    raise exception 'hr_workflow_events has no triggers to copy; stop and tell Claude';
  end if;
  foreach t in array array['hr_confirmation_acks'] loop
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
