-- TTL Task 2 / Batch 2 / D09
-- Read-only preflight for the additive IIS two-distinct-approver database guard.
-- Target: trading-truth-layer / ttl-02b04a-notifications-acceptance / neondb.
-- This file performs catalog and aggregate-count reads only. It does not mutate data or schema.

DO $iis_d09_quorum_preflight$
DECLARE
    v_event_rows bigint;
    v_grant_rows bigint;
    v_missing text[];
    v_old_event_constraint text;
    v_old_grant_constraint text;
    v_runtime_super boolean;
    v_runtime_bypass boolean;
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_PREFLIGHT_TARGET_OR_ROLE_MISMATCH';
    END IF;

    IF to_regclass('public.ttl_iis_report_distribution_events_v2') IS NULL
       OR to_regclass('public.ttl_iis_report_recipient_grants_v2') IS NULL THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_PREFLIGHT_REQUIRED_TABLE_MISSING';
    END IF;

    SELECT pg_get_constraintdef(oid, true)
      INTO v_old_event_constraint
      FROM pg_constraint
     WHERE conrelid='public.ttl_iis_report_distribution_events_v2'::regclass
       AND conname='ck_iis0806_event_quorum'
       AND contype='c' AND convalidated;

    SELECT pg_get_constraintdef(oid, true)
      INTO v_old_grant_constraint
      FROM pg_constraint
     WHERE conrelid='public.ttl_iis_report_recipient_grants_v2'::regclass
       AND conname='ck_iis0806_grant_quorum'
       AND contype='c' AND convalidated;

    IF v_old_event_constraint IS NULL
       OR position('INTERNAL_PORTAL' in v_old_event_constraint)=0
       OR position('required_approvals = 1' in v_old_event_constraint)=0
       OR v_old_grant_constraint IS NULL
       OR position('INTERNAL_PORTAL' in v_old_grant_constraint)=0
       OR position('required_approvals = 1' in v_old_grant_constraint)=0
       OR position('approved_count >= 1' in v_old_grant_constraint)=0 THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_PREFLIGHT_EXPECTED_LEGACY_CONSTRAINTS_NOT_FOUND_OR_DRIFTED';
    END IF;

    SELECT count(*) INTO v_event_rows FROM public.ttl_iis_report_distribution_events_v2;
    SELECT count(*) INTO v_grant_rows FROM public.ttl_iis_report_recipient_grants_v2;
    IF v_event_rows <> 0 OR v_grant_rows <> 0 THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_PREFLIGHT_EXISTING_HISTORY_PRESENT: events=%, grants=%; no schema change applied',
          v_event_rows, v_grant_rows;
    END IF;

    SELECT array_agg(required.name ORDER BY required.name)
      INTO v_missing
      FROM (VALUES
        ('ck_ttl_task2_iis0806_event_quorum_v2'),
        ('ck_ttl_task2_iis0806_grant_quorum_v2')
      ) AS required(name)
     WHERE EXISTS (SELECT 1 FROM pg_constraint c WHERE c.conname=required.name);

    IF v_missing IS NOT NULL THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_PREFLIGHT_NEW_CONSTRAINT_NAME_ALREADY_EXISTS: %', v_missing;
    END IF;

    IF to_regprocedure('public.ttl_task2_iis0806_validate_two_approver_event()') IS NOT NULL
       OR to_regprocedure('public.ttl_task2_iis0806_validate_two_approver_grant()') IS NOT NULL
       OR EXISTS (
         SELECT 1 FROM pg_trigger t
         WHERE t.tgrelid IN (
           'public.ttl_iis_report_distribution_events_v2'::regclass,
           'public.ttl_iis_report_recipient_grants_v2'::regclass
         )
         AND NOT t.tgisinternal
         AND t.tgname IN (
           'trg_ttl_task2_iis0806_two_approver_event_v2',
           'trg_ttl_task2_iis0806_two_approver_grant_v2'
         )
       ) THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_PREFLIGHT_NEW_FUNCTION_OR_TRIGGER_ALREADY_EXISTS';
    END IF;

    SELECT rolsuper, rolbypassrls INTO v_runtime_super, v_runtime_bypass
      FROM pg_roles WHERE rolname='ttl_app_runtime';
    IF v_runtime_super IS DISTINCT FROM false OR v_runtime_bypass IS DISTINCT FROM false THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_PREFLIGHT_RUNTIME_ROLE_MUST_NOT_BE_SUPERUSER_OR_BYPASSRLS';
    END IF;

    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_iis_report_distribution_events_v2'::regclass)
       OR NOT (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_iis_report_recipient_grants_v2'::regclass) THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_PREFLIGHT_RLS_DISABLED';
    END IF;

    IF has_table_privilege('ttl_app_runtime','public.ttl_iis_report_distribution_events_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_iis_report_distribution_events_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_iis_report_distribution_events_v2','TRUNCATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_iis_report_recipient_grants_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_iis_report_recipient_grants_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_iis_report_recipient_grants_v2','TRUNCATE') THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_PREFLIGHT_RUNTIME_APPEND_ONLY_PRIVILEGES_MISMATCH';
    END IF;
END
$iis_d09_quorum_preflight$;

SELECT
    'IIS_D09_TWO_APPROVER_QUORUM_PREFLIGHT_PASS_READ_ONLY' AS result,
    current_database() AS database_name,
    current_setting('neon.branch_id', true) AS neon_branch_id,
    current_setting('neon.project_id', true) AS neon_project_id,
    current_user AS current_role,
    session_user AS session_role,
    (SELECT count(*) FROM public.ttl_iis_report_distribution_events_v2) AS existing_distribution_events,
    (SELECT count(*) FROM public.ttl_iis_report_recipient_grants_v2) AS existing_recipient_grants;
