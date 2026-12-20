-- Third-party / service staff (housekeeping, security, support) supplied by agencies. Kept OUT of hr_employees so they never
-- touch payroll, leave, the org chart or the employee master (19 Dec 2026 meeting). Codes are a separate series (SV0001...).
create table if not exists hr_service_agencies (
    id         uuid primary key default gen_random_uuid(),
    name       text not null unique,
    notes      text not null default '',
    is_active  boolean not null default true,
    created_at timestamptz not null default now()
);

create table if not exists hr_service_staff (
    id              uuid primary key default gen_random_uuid(),
    code            text not null unique,                      -- SV0001 ...; never a number, so it cannot clash with an employee code
    full_name       text not null,
    phone           text not null default '',
    agency_id       uuid not null references hr_service_agencies(id),
    location        text not null default '',                  -- store or office, e.g. "Mumbai", "Delhi"
    category        text not null check (category in ('housekeeping', 'security', 'support')),
    designation     text not null default '',
    biometric_code  text unique,                               -- the code enrolled on the biometric device (defaults to code)
    date_of_joining date,
    status          text not null default 'active' check (status in ('active', 'inactive')),
    exit_date       date,
    notes           text not null default '',
    created_by      uuid references hr_employees(id),
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now()
);
create index if not exists idx_hr_service_staff_agency on hr_service_staff (agency_id);
alter table hr_service_agencies enable row level security;
alter table hr_service_staff enable row level security;

insert into hr_service_agencies (name) values ('Servco'), ('AV Hind'), ('Jam Security') on conflict (name) do nothing;
notify pgrst, 'reload schema';
