-- Employee bills: HR reviews and approves; Accounts pays and reconciles. Idempotent.
-- Run on the PRIMARY first (office), then it replicates. Permissions only; no table changes.
update hr_permissions set hr_can_access = true where permission_key in ('invoices.view', 'invoices.verify', 'invoices.approve');
