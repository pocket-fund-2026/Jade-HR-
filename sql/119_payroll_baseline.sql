-- Frozen "as paid" record per employee per CLOSED pay cycle, so a later change to the rules or to the attendance of a paid cycle
-- can be turned into a pending arrear automatically (the difference in paid days x the day rate). Never overwritten once taken.
create table if not exists hr_payroll_baseline (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references hr_employees(id) on delete cascade,
    pay_year int not null,
    pay_month int not null,
    paid_days numeric(7,2) not null,
    day_rate numeric(12,4) not null,
    source text not null default 'cycle_close',   -- cycle_close | seed_19dec_code
    taken_at timestamptz not null default now(),
    unique (employee_id, pay_year, pay_month)
);
create index if not exists hr_payroll_baseline_cycle on hr_payroll_baseline (pay_year, pay_month);
notify pgrst, 'reload schema';
