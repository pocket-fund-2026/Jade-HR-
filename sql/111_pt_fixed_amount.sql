-- Fixed monthly Professional Tax per employee. NULL = use the state rule (Maharashtra / Gujarat / West Bengal; Delhi has none).
-- Only takes effect while pt_applicable is on. Idempotent.
alter table hr_employee_profile add column if not exists pt_monthly_amount numeric(8,2);
notify pgrst, 'reload schema';
