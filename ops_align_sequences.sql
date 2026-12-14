-- Raise any sequence that lags the rows already in its table (never lowers one). Prints NOTICE aligned=<n>.
-- Needed because replication copies rows from the office to Supabase but not sequence counters: while Supabase is the writer,
-- the next invoice / onboarding reference number would collide with an existing one.
DO $$
DECLARE r record; m bigint; lv bigint; called boolean; n int := 0;
BEGIN
  FOR r IN SELECT c.table_name AS t, c.column_name AS col, substring(c.column_default from 'nextval\(''([^'']+)''') AS seq
           FROM information_schema.columns c WHERE c.table_schema = 'public' AND c.column_default LIKE 'nextval(%' LOOP
    EXECUTE format('select coalesce(max(%I),0) from public.%I', r.col, r.t) INTO m;
    EXECUTE format('select last_value, is_called from %s', r.seq) INTO lv, called;
    IF m > 0 AND (m > lv OR (m = lv AND NOT called)) THEN
      PERFORM setval(r.seq, m, true);
      n := n + 1;
    END IF;
  END LOOP;
  RAISE NOTICE 'aligned=%', n;
END $$;
