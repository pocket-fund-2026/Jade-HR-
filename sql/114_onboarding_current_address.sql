-- Onboarding form: separate CURRENT address next to the permanent one, with a "same as permanent" tick (19 Dec 2026 meeting).
-- Permanent address stays in address_line1..4. Additive and idempotent; nothing existing changes.
alter table hr_onboarding_submissions add column if not exists current_address_line1 text default '';
alter table hr_onboarding_submissions add column if not exists current_address_line2 text default '';
alter table hr_onboarding_submissions add column if not exists current_address_line3 text default '';
alter table hr_onboarding_submissions add column if not exists current_address_line4 text default '';
alter table hr_onboarding_submissions add column if not exists current_same_as_permanent boolean not null default false;
notify pgrst, 'reload schema';
