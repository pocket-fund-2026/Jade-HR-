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

notify pgrst, 'reload schema';
