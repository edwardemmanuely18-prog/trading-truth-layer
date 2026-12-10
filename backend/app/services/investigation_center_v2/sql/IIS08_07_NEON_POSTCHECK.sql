-- IIS-08-07 read-only Neon postcheck. No DO block, DDL or DML.
BEGIN;
SET TRANSACTION READ ONLY;
WITH inventory AS (
  SELECT
    (SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_case_final_snapshots_v2') AS snapshot_columns,
    (SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_case_lifecycle_events_v2') AS lifecycle_columns,
    (SELECT count(*) FROM pg_constraint WHERE conrelid IN ('public.ttl_iis_case_final_snapshots_v2'::regclass,'public.ttl_iis_case_lifecycle_events_v2'::regclass) AND contype <> 't') AS ordinary_constraints,
    (SELECT count(*) FROM pg_indexes WHERE schemaname='public' AND indexname IN ('ix_iis0807_snapshots_case_time','ix_iis0807_snapshots_report_version','ix_iis0807_lifecycle_case_time','ix_iis0807_lifecycle_id')) AS named_indexes,
    (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal AND t.tgname IN ('trg_iis0807_case_status_transition_guard','trg_iis0807_snapshot_validate_insert','trg_iis0807_snapshot_append_only','trg_iis0807_event_validate_insert','trg_iis0807_event_append_only','trg_iis0807_event_pair_guard')) AS named_triggers,
    (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.proname IN ('ttl_iis0807_case_status_transition_guard','ttl_iis0807_snapshot_validate_insert','ttl_iis0807_snapshot_append_only','ttl_iis0807_event_validate_insert','ttl_iis0807_event_append_only','ttl_iis0807_event_pair_guard')) AS guard_functions,
    (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal AND t.tgname='trg_iis0807_event_pair_guard' AND t.tgdeferrable AND t.tginitdeferred) AS deferred_event_pair_triggers,
    (SELECT count(*) FROM pg_constraint WHERE conrelid='public.ttl_investigation_cases_v2'::regclass AND conname='ck_iis_case_status' AND pg_get_constraintdef(oid) LIKE '%REFERRED%' AND pg_get_constraintdef(oid) LIKE '%DEFERRED%' AND pg_get_constraintdef(oid) LIKE '%CANCELLED%') AS case_lifecycle_status_constraint,
    (SELECT count(*) FROM pg_constraint WHERE conrelid='public.ttl_iis_case_final_snapshots_v2'::regclass AND conname='ck_iis0807_snapshot_hashes') AS snapshot_hash_guard,
    (SELECT count(*) FROM pg_constraint WHERE conrelid='public.ttl_iis_case_lifecycle_events_v2'::regclass AND conname='ck_iis0807_lifecycle_hashes') AS lifecycle_hash_guard
), checks AS (
  SELECT 'final snapshot columns = 26' AS check_name, snapshot_columns=26 AS passed, snapshot_columns::text AS actual FROM inventory
  UNION ALL SELECT 'lifecycle event columns = 20', lifecycle_columns=20, lifecycle_columns::text FROM inventory
  UNION ALL SELECT 'ordinary named constraints = 34', ordinary_constraints=34, ordinary_constraints::text FROM inventory
  UNION ALL SELECT 'named indexes = 4', named_indexes=4, named_indexes::text FROM inventory
  UNION ALL SELECT 'named triggers = 6', named_triggers=6, named_triggers::text FROM inventory
  UNION ALL SELECT 'guard functions = 6', guard_functions=6, guard_functions::text FROM inventory
  UNION ALL SELECT 'deferred event-pair trigger = 1', deferred_event_pair_triggers=1, deferred_event_pair_triggers::text FROM inventory
  UNION ALL SELECT 'case status constraint extended with legacy and new IIS V2 states',
    (SELECT count(*) FROM pg_constraint WHERE conrelid='public.ttl_investigation_cases_v2'::regclass AND conname='ck_iis_case_status'
      AND pg_get_constraintdef(oid) LIKE '%OPEN%' AND pg_get_constraintdef(oid) LIKE '%TRIAGE%'
      AND pg_get_constraintdef(oid) LIKE '%IN_REVIEW%' AND pg_get_constraintdef(oid) LIKE '%REMEDIATION%'
      AND pg_get_constraintdef(oid) LIKE '%RESOLVED%' AND pg_get_constraintdef(oid) LIKE '%CLOSED%'
      AND pg_get_constraintdef(oid) LIKE '%REOPENED%' AND pg_get_constraintdef(oid) LIKE '%AUTHORIZATION_PENDING%'
      AND pg_get_constraintdef(oid) LIKE '%AUTHORIZED%' AND pg_get_constraintdef(oid) LIKE '%PLANNING%'
      AND pg_get_constraintdef(oid) LIKE '%ACTIVE_INVESTIGATION%' AND pg_get_constraintdef(oid) LIKE '%ANALYSIS%'
      AND pg_get_constraintdef(oid) LIKE '%INDEPENDENT_REVIEW%' AND pg_get_constraintdef(oid) LIKE '%REPORTING%'
      AND pg_get_constraintdef(oid) LIKE '%REFERRED%' AND pg_get_constraintdef(oid) LIKE '%DEFERRED%'
      AND pg_get_constraintdef(oid) LIKE '%CANCELLED%')=1,
    (SELECT count(*)::text FROM pg_constraint WHERE conrelid='public.ttl_investigation_cases_v2'::regclass AND conname='ck_iis_case_status'
      AND pg_get_constraintdef(oid) LIKE '%OPEN%' AND pg_get_constraintdef(oid) LIKE '%TRIAGE%'
      AND pg_get_constraintdef(oid) LIKE '%IN_REVIEW%' AND pg_get_constraintdef(oid) LIKE '%REMEDIATION%'
      AND pg_get_constraintdef(oid) LIKE '%RESOLVED%' AND pg_get_constraintdef(oid) LIKE '%CLOSED%'
      AND pg_get_constraintdef(oid) LIKE '%REOPENED%' AND pg_get_constraintdef(oid) LIKE '%AUTHORIZATION_PENDING%'
      AND pg_get_constraintdef(oid) LIKE '%AUTHORIZED%' AND pg_get_constraintdef(oid) LIKE '%PLANNING%'
      AND pg_get_constraintdef(oid) LIKE '%ACTIVE_INVESTIGATION%' AND pg_get_constraintdef(oid) LIKE '%ANALYSIS%'
      AND pg_get_constraintdef(oid) LIKE '%INDEPENDENT_REVIEW%' AND pg_get_constraintdef(oid) LIKE '%REPORTING%'
      AND pg_get_constraintdef(oid) LIKE '%REFERRED%' AND pg_get_constraintdef(oid) LIKE '%DEFERRED%'
      AND pg_get_constraintdef(oid) LIKE '%CANCELLED%') FROM inventory
  UNION ALL SELECT 'snapshot hash guard present', snapshot_hash_guard=1, snapshot_hash_guard::text FROM inventory
  UNION ALL SELECT 'snapshot JSON retains distribution event/grant history', (SELECT count(*) FROM pg_constraint WHERE conrelid='public.ttl_iis_case_final_snapshots_v2'::regclass AND conname='ck_iis0807_snapshot_json' AND pg_get_constraintdef(oid) LIKE '%report_distribution_history%')=1, (SELECT count(*)::text FROM pg_constraint WHERE conrelid='public.ttl_iis_case_final_snapshots_v2'::regclass AND conname='ck_iis0807_snapshot_json' AND pg_get_constraintdef(oid) LIKE '%report_distribution_history%') FROM inventory
  UNION ALL SELECT 'lifecycle hash guard present', lifecycle_hash_guard=1, lifecycle_hash_guard::text FROM inventory
  UNION ALL SELECT 'case status transition guard exists', (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal AND t.tgname='trg_iis0807_case_status_transition_guard' AND c.relname='ttl_investigation_cases_v2')=1, (SELECT count(*)::text FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal AND t.tgname='trg_iis0807_case_status_transition_guard' AND c.relname='ttl_investigation_cases_v2') FROM inventory
)
SELECT CASE WHEN bool_and(passed) THEN 'IIS08_07_POSTCHECK_PASSED' ELSE 'IIS08_07_POSTCHECK_FAILED' END AS postcheck_result,
       count(*) FILTER (WHERE passed) AS checks_passed,
       count(*) AS checks_total,
       jsonb_agg(jsonb_build_object('check',check_name,'passed',passed,'actual',actual) ORDER BY check_name) AS check_results
FROM checks;
COMMIT;
