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

notify pgrst, 'reload schema';
