-- Migrations 106 + 107 + 108 for the SUPABASE STANDBY: schema only (rows arrive by replication, so no permission or override inserts here),
-- plus the replication registration and write-lease guard for the new table. Idempotent. Applied 2026-12-15.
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

insert into hr_ha.allowed_tables (name, pk) values ('hr_confirmation_acks','{employee_id,user_id,confirmed_on}') on conflict (name) do nothing;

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
