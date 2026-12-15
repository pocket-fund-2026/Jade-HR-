-- Letter builder: HR can drag the input fields of a template into the order they should be filled in.
-- Stored as the list of field keys; blank = the default order. Idempotent.
alter table hr_letter_templates add column if not exists field_order jsonb not null default '[]'::jsonb;

notify pgrst, 'reload schema';
