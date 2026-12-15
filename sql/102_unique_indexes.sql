-- 102: database-level guards against double records. Run on the PRIMARY (office server) first, then on Supabase. Applied on Supabase (all three indexes exist).
-- Each index first checks for existing duplicates and stops with a clear message instead of half-applying.
-- Checked against the standby on 2026-12-10: no duplicates for any of these three.
-- NOT added: one-per-day leave/dispute rows. The live data already holds historic duplicates for those
-- (3 disputes, 5 leave groups), so a unique index would fail; they are guarded in the app instead.

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM hr_employees GROUP BY employee_code HAVING count(*) > 1) THEN
    RAISE EXCEPTION 'duplicate employee_code rows exist; clean them first';
  END IF;
  IF EXISTS (SELECT 1 FROM hr_aip_records WHERE status = 'active' GROUP BY employee_id HAVING count(*) > 1) THEN
    RAISE EXCEPTION 'an employee has more than one active AIP; close the extras first';
  END IF;
  IF to_regclass('hr_abscond_cases') IS NOT NULL
     AND EXISTS (SELECT 1 FROM hr_abscond_cases WHERE status = 'open' GROUP BY employee_id HAVING count(*) > 1) THEN
    RAISE EXCEPTION 'an employee has more than one open absconding case; reverse the extras first';
  END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_hr_employees_employee_code ON hr_employees (employee_code);
CREATE UNIQUE INDEX IF NOT EXISTS uq_hr_aip_one_active ON hr_aip_records (employee_id) WHERE status = 'active';
CREATE UNIQUE INDEX IF NOT EXISTS uq_hr_abscond_one_open ON hr_abscond_cases (employee_id) WHERE status = 'open';
