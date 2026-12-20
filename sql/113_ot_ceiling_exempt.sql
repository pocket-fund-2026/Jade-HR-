-- Per-person OT override (2026-12-20). OT is normally paid only when Basic + HRA + Conveyance <= 25,000.
-- Accounts/HR can now switch it on for one person above that ceiling: "Pay OT even above the Rs 25,000 ceiling".
-- It only matters while ot_applicable is also on. Default false = the company rule applies, so nothing changes for anyone.
alter table hr_employees add column if not exists ot_ceiling_exempt boolean not null default false;
notify pgrst, 'reload schema';
