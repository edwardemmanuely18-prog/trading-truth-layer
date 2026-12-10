-- TTL Task 2 / Batch 2 / D09
-- Read-only postcheck. No data or schema mutation.

DO $iis_d09_quorum_postcheck$
DECLARE
    v_event_constraint boolean;
    v_grant_constraint boolean;
    v_event_trigger boolean;
    v_grant_trigger boolean;
    v_event_function boolean;
    v_grant_function boolean;
    v_old_event_constraint boolean;
    v_old_grant_constraint boolean;
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_POSTCHECK_TARGET_OR_ROLE_MISMATCH';
    END IF;

    SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_iis_report_distribution_events_v2'::regclass
      AND conname='ck_ttl_task2_iis0806_event_quorum_v2' AND contype='c' AND convalidated)
      INTO v_event_constraint;
    SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_iis_report_recipient_grants_v2'::regclass
      AND conname='ck_ttl_task2_iis0806_grant_quorum_v2' AND contype='c' AND convalidated)
      INTO v_grant_constraint;
    SELECT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='public.ttl_iis_report_distribution_events_v2'::regclass
      AND tgname='trg_ttl_task2_iis0806_two_approver_event_v2' AND NOT tgisinternal AND tgenabled='O')
      INTO v_event_trigger;
    SELECT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='public.ttl_iis_report_recipient_grants_v2'::regclass
      AND tgname='trg_ttl_task2_iis0806_two_approver_grant_v2' AND NOT tgisinternal AND tgenabled='O')
      INTO v_grant_trigger;
    SELECT to_regprocedure('public.ttl_task2_iis0806_validate_two_approver_event()') IS NOT NULL INTO v_event_function;
    SELECT to_regprocedure('public.ttl_task2_iis0806_validate_two_approver_grant()') IS NOT NULL INTO v_grant_function;
    SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_iis_report_distribution_events_v2'::regclass
      AND conname='ck_iis0806_event_quorum' AND convalidated) INTO v_old_event_constraint;
    SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_iis_report_recipient_grants_v2'::regclass
      AND conname='ck_iis0806_grant_quorum' AND convalidated) INTO v_old_grant_constraint;

    IF NOT v_event_constraint OR NOT v_grant_constraint OR NOT v_event_trigger OR NOT v_grant_trigger
       OR NOT v_event_function OR NOT v_grant_function
       OR NOT v_old_event_constraint OR NOT v_old_grant_constraint THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_POSTCHECK_OBJECT_OR_PRESERVATION_FAILURE';
    END IF;

    IF has_table_privilege('ttl_app_runtime','public.ttl_iis_report_distribution_events_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_iis_report_distribution_events_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_iis_report_distribution_events_v2','TRUNCATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_iis_report_recipient_grants_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_iis_report_recipient_grants_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_iis_report_recipient_grants_v2','TRUNCATE') THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_POSTCHECK_RUNTIME_APPEND_ONLY_PRIVILEGES_CHANGED';
    END IF;
END
$iis_d09_quorum_postcheck$;

SELECT
    'IIS_D09_TWO_APPROVER_QUORUM_POSTCHECK_PASS_READ_ONLY' AS result,
    current_database() AS database_name,
    current_setting('neon.branch_id', true) AS neon_branch_id,
    (SELECT convalidated FROM pg_constraint WHERE conrelid='public.ttl_iis_report_distribution_events_v2'::regclass AND conname='ck_ttl_task2_iis0806_event_quorum_v2') AS new_event_constraint_validated,
    (SELECT convalidated FROM pg_constraint WHERE conrelid='public.ttl_iis_report_recipient_grants_v2'::regclass AND conname='ck_ttl_task2_iis0806_grant_quorum_v2') AS new_grant_constraint_validated,
    (SELECT count(*) FROM public.ttl_iis_report_distribution_events_v2) AS distribution_event_rows,
    (SELECT count(*) FROM public.ttl_iis_report_recipient_grants_v2) AS recipient_grant_rows,
    (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_iis_report_distribution_events_v2'::regclass) AS event_rls_enabled,
    (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_iis_report_recipient_grants_v2'::regclass) AS grant_rls_enabled;
