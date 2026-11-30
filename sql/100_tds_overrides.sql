-- Manual TDS for one employee in one pay period (Accounts only). When a row exists, the payslip deducts exactly this
-- amount instead of the projected figure from backend/tds.py; deleting the row returns to the projection.
-- Apply to the PRIMARY first (ops/ha/primary_100.sql), then the Supabase standby (ops/ha/standby_100.sql).
create table if not exists hr_tds_overrides (
    id            uuid primary key default gen_random_uuid(),
    employee_id   uuid not null references hr_employees(id) on delete cascade,
    period_year   int  not null,
    period_month  int  not null check (period_month between 1 and 12),
    amount        numeric(12,2) not null check (amount >= 0),
    note          text not null default '',
    updated_by    uuid references hr_employees(id),
    updated_at    timestamptz not null default now(),
    unique (employee_id, period_year, period_month)
);
create index if not exists idx_tds_overrides_period on hr_tds_overrides (period_year, period_month);
alter table hr_tds_overrides enable row level security;
