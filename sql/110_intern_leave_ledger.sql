-- Separate Leave Ledger for interns. Entries live in hr_leave_ledger with leave_type='other' (the main PL engine only
-- reads 'paid', so it never touches them). Only Accounts logins and people granted intern_ledger.edit can change it.
insert into hr_permissions (permission_key, label, hr_can_access) values
    ('intern_ledger.edit', 'Add, edit and delete entries in the intern Leave Ledger', false)
on conflict (permission_key) do nothing;
-- Nimit (14456) is the one HR login allowed to edit it; Accounts always can.
insert into hr_permission_overrides (employee_id, permission_key, granted)
select id, 'intern_ledger.edit', true from hr_employees where employee_code = '14456'
on conflict (employee_id, permission_key) do update set granted = true;
notify pgrst, 'reload schema';
