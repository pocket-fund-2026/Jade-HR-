-- Accounts can set a deduction by hand for ONE employee and ONE pay month (PF, ESIC, PT, LWF, TDS, standing loan).
-- A NULL column means "keep the calculated figure". Nothing else about the payslip changes (attendance, earnings,
-- employer-side PF/ESIC). A note is mandatory so every manual figure has a reason on record.
-- Apply to the PRIMARY first, then mirror to Supabase (allowlist + cloud_guard trigger for the new table).

create table if not exists hr_payroll_deduction_overrides (
    id                 uuid primary key default gen_random_uuid(),
    employee_id        uuid not null references hr_employees(id) on delete cascade,
    period_year        int  not null,
    period_month       int  not null check (period_month between 1 and 12),
    ded_pf             numeric(12,2) check (ded_pf >= 0),
    ded_esic           numeric(12,2) check (ded_esic >= 0),
    ded_pt             numeric(12,2) check (ded_pt >= 0),
    ded_lwf            numeric(12,2) check (ded_lwf >= 0),
    ded_tds            numeric(12,2) check (ded_tds >= 0),
    ded_standing_loan  numeric(12,2) check (ded_standing_loan >= 0),
    note               text not null,
    set_by             uuid references hr_employees(id),
    updated_at         timestamptz not null default now(),
    unique (employee_id, period_year, period_month)
);
create index if not exists idx_ded_overrides_period on hr_payroll_deduction_overrides (period_year, period_month);
alter table hr_payroll_deduction_overrides enable row level security;
