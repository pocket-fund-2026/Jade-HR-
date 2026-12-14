-- Run on the OFFICE-SERVER PRIMARY before failback (Supabase already has these). Idempotent. Schema first; rows arrive by replication.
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
