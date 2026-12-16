-- Editable loans with an interest rate. The standing monthly deduction
-- (standing_loan_emi) already feeds payroll; these columns hold the loan
-- terms behind it so Accounts/HR can edit them. Idempotent.
-- Run on the active writer first (select active from hr_ha.control).
alter table hr_employees add column if not exists loan_principal numeric(12,2) not null default 0;
alter table hr_employees add column if not exists loan_interest_rate numeric(5,2) not null default 0;  -- % per year, reducing balance
alter table hr_employees add column if not exists loan_tenure_months int not null default 0;
alter table hr_employees add column if not exists loan_start_date date;
alter table hr_employees add column if not exists loan_note text not null default '';
notify pgrst, 'reload schema';
