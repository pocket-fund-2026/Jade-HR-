-- Who may approve vendor bills as department head (HR meeting, 16 Dec 2026): restricted to a named list,
-- starting with the head-office (Madhu Estate, Mumbai) HODs; store managers are added later from the
-- console (Invoices > Bill approvers). Idempotent. Run on the active writer first (select active from hr_ha.control).
alter table hr_employees add column if not exists invoice_hod boolean not null default false;

-- One-time seed from the old rule (head-of-department flag or somebody's reporting manager), HQ only.
-- The final approver is never a HOD. Only ever switches ON, so re-running it never undoes a later removal
-- except for people the rule still selects on a fresh install.
update hr_employees e set invoice_hod = true
where e.is_active and e.location = 'Madhu Estate, Mumbai' and not e.invoice_hod
  and lower(coalesce(e.first_name, '')) not like 'nehal%'
  and (e.id in (select employee_id from hr_employee_profile where head_of_department)
       or e.id in (select reporting_to_id from hr_employee_profile where reporting_to_id is not null))
  and not exists (select 1 from hr_employees x where x.invoice_hod);  -- seed only while nobody has been set yet
notify pgrst, 'reload schema';
