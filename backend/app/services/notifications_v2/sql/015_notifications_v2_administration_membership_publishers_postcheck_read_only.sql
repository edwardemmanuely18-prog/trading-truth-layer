-- TTL Notifications 02B-04D — read-only postcheck.
-- Run against the dedicated Notifications acceptance branch as neondb_owner.
-- This script performs catalog and privilege reads only.

DO $postcheck$
DECLARE
    v_expected_functions text[] := ARRAY[
        'ttl_notifications_administration_active_admin_recipients_v2(integer)',
        'ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)',
        'ttl_notifications_administration_append_invitation_accepted_v2(integer)',
        'ttl_notifications_administration_append_membership_lifecycle_v2(integer)',
        'ttl_notifications_administration_append_access_profile_assigned(integer)',
        'ttl_notifications_administration_append_elevated_permission_dec(integer)',
        'ttl_notifications_administration_reconcile_v2(integer)'
    ];
    v_signature text;
    v_oid oid;
    v_proc record;
    v_expected_app_functions text[] := ARRAY[
        'ttl_notifications_administration_append_invitation_accepted_v2(integer)',
        'ttl_notifications_administration_append_membership_lifecycle_v2(integer)',
        'ttl_notifications_administration_append_access_profile_assigned(integer)',
        'ttl_notifications_administration_append_elevated_permission_dec(integer)'
    ];
    v_constraint text;
    v_engine_definition text;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION '02B_04D_POSTCHECK_EXPECTED_NEONDB_AS_NEONDB_OWNER';
    END IF;

    FOREACH v_signature IN ARRAY v_expected_functions LOOP
        v_oid := pg_catalog.to_regprocedure('public.' || v_signature);
        IF v_oid IS NULL THEN
            RAISE EXCEPTION '02B_04D_POSTCHECK_FUNCTION_MISSING: %', v_signature;
        END IF;
        SELECT p.proowner,p.prosecdef,p.proconfig
          INTO v_proc
          FROM pg_catalog.pg_proc p
         WHERE p.oid=v_oid;
        IF pg_catalog.pg_get_userbyid(v_proc.proowner) <> 'neondb_owner'
           OR v_proc.prosecdef IS DISTINCT FROM true
           OR NOT ('search_path=pg_catalog'=ANY(COALESCE(v_proc.proconfig,ARRAY[]::text[])))
           OR NOT (('statement_timeout=10s'=ANY(COALESCE(v_proc.proconfig,ARRAY[]::text[])))
                OR ('statement_timeout=15s'=ANY(COALESCE(v_proc.proconfig,ARRAY[]::text[])))) THEN
            RAISE EXCEPTION '02B_04D_POSTCHECK_FUNCTION_SECURITY_MISMATCH: %', v_signature;
        END IF;
        IF EXISTS (
            SELECT 1
              FROM pg_catalog.aclexplode(
                    COALESCE(
                        (SELECT p2.proacl FROM pg_catalog.pg_proc p2 WHERE p2.oid=v_oid),
                        pg_catalog.acldefault('f',v_proc.proowner)
                    )
              ) a
             WHERE a.grantee=0 AND a.privilege_type='EXECUTE'
        ) THEN
            RAISE EXCEPTION '02B_04D_POSTCHECK_PUBLIC_EXECUTE_NOT_REVOKED: %', v_signature;
        END IF;
    END LOOP;

    FOREACH v_signature IN ARRAY v_expected_app_functions LOOP
        IF NOT pg_catalog.has_function_privilege('ttl_app_runtime','public.'||v_signature,'EXECUTE') THEN
            RAISE EXCEPTION '02B_04D_POSTCHECK_APP_EXECUTE_MISSING: %', v_signature;
        END IF;
    END LOOP;

    SELECT pg_catalog.pg_get_functiondef(
        'public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)'::regprocedure
    ) INTO v_engine_definition;
    IF v_engine_definition IS NULL
       OR pg_catalog.strpos(v_engine_definition,'v_resolver_policy_key')=0
       OR pg_catalog.strpos(v_engine_definition,'02B_04D_RECIPIENT_RESOLVER_POLICY_INVALID')=0
       OR pg_catalog.strpos(v_engine_definition,'active_original_inviter_membership')=0
       OR pg_catalog.strpos(v_engine_definition,'active_workspace_admin_assignment')=0
       OR pg_catalog.strpos(v_engine_definition,'affected_member_membership')=0
       OR pg_catalog.strpos(v_engine_definition,'original_requester_membership')=0
       OR pg_catalog.regexp_replace(v_engine_definition,'\s+','','g') ~ $$'resolver_policy_key',p_recipient_policy_key$$ THEN
        RAISE EXCEPTION '02B_04D_POSTCHECK_RECIPIENT_POLICY_RESOLUTION_MISMATCH';
    END IF;

    IF pg_catalog.has_function_privilege(
           'ttl_app_runtime',
           'public.ttl_notifications_administration_active_admin_recipients_v2(integer)',
           'EXECUTE'
       )
       OR pg_catalog.has_function_privilege(
           'ttl_app_runtime',
           'public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)',
           'EXECUTE'
       )
       OR pg_catalog.has_function_privilege(
           'ttl_app_runtime',
           'public.ttl_notifications_administration_reconcile_v2(integer)',
           'EXECUTE'
       ) THEN
        RAISE EXCEPTION '02B_04D_POSTCHECK_APP_HAS_PRIVATE_FUNCTION_EXECUTE';
    END IF;

    IF NOT pg_catalog.has_function_privilege(
           'ttl_notifications_source_projector',
           'public.ttl_notifications_administration_reconcile_v2(integer)',
           'EXECUTE'
       ) THEN
        RAISE EXCEPTION '02B_04D_POSTCHECK_PROJECTOR_RECONCILE_EXECUTE_MISSING';
    END IF;

    IF pg_catalog.has_function_privilege(
           'ttl_app_runtime',
           'public.ttl_notifications_administration_reconcile_v2(integer)',
           'EXECUTE'
       ) THEN
        RAISE EXCEPTION '02B_04D_POSTCHECK_APP_CAN_EXECUTE_RECONCILE';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM (VALUES
              ('ttl_notification_source_event_outbox_v2'),
              ('ttl_notification_source_event_recipients_v2')
          ) AS t(table_name)
          JOIN pg_catalog.pg_class c ON c.oid=pg_catalog.to_regclass('public.'||t.table_name)
         WHERE NOT c.relrowsecurity OR NOT c.relforcerowsecurity
    ) THEN
        RAISE EXCEPTION '02B_04D_POSTCHECK_OUTBOX_RLS_NOT_FORCED';
    END IF;

    IF pg_catalog.has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','SELECT')
       OR pg_catalog.has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','INSERT')
       OR pg_catalog.has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','UPDATE')
       OR pg_catalog.has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','SELECT')
       OR pg_catalog.has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','INSERT')
       OR pg_catalog.has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','UPDATE') THEN
        RAISE EXCEPTION '02B_04D_POSTCHECK_APP_DIRECT_OUTBOX_PRIVILEGE_CHANGED';
    END IF;

    SELECT pg_catalog.pg_get_constraintdef(c.oid)
      INTO v_constraint
      FROM pg_catalog.pg_constraint c
     WHERE c.conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND c.conname='ck_ttl_notification_source_event_domain_type_v2';
    IF v_constraint IS NULL
       OR pg_catalog.strpos(v_constraint,'WORKSPACE_INVITATION_ACCEPTED')=0
       OR pg_catalog.strpos(v_constraint,'WORKSPACE_MEMBER_LIFECYCLE_CHANGED')=0
       OR pg_catalog.strpos(v_constraint,'WORKSPACE_ACCESS_PROFILE_ASSIGNED')=0
       OR pg_catalog.strpos(v_constraint,'ELEVATED_PERMISSION_DECISION_RECORDED')=0 THEN
        RAISE EXCEPTION '02B_04D_POSTCHECK_EVENT_TYPE_CONSTRAINT_MISMATCH';
    END IF;

    SELECT pg_catalog.pg_get_constraintdef(c.oid)
      INTO v_constraint
      FROM pg_catalog.pg_constraint c
     WHERE c.conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND c.conname='ck_ttl_notification_source_event_recipient_policy_pair_v2';
    IF v_constraint IS NULL
       OR pg_catalog.strpos(v_constraint,'original_inviter_or_active_admin')=0
       OR pg_catalog.strpos(v_constraint,'active_workspace_admin_or_affected_member')=0
       OR pg_catalog.strpos(v_constraint,'affected_member')=0
       OR pg_catalog.strpos(v_constraint,'original_requester')=0 THEN
        RAISE EXCEPTION '02B_04D_POSTCHECK_POLICY_CONSTRAINT_MISMATCH';
    END IF;
END;
$postcheck$;

SELECT
    p.proname AS function_name,
    pg_catalog.pg_get_function_identity_arguments(p.oid) AS identity_arguments,
    pg_catalog.pg_get_userbyid(p.proowner) AS owner,
    p.prosecdef AS security_definer,
    p.proconfig AS function_settings,
    pg_catalog.has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS app_execute,
    pg_catalog.has_function_privilege('ttl_notifications_source_projector',p.oid,'EXECUTE') AS projector_execute
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public'
  AND p.proname LIKE 'ttl_notifications_administration_%'
ORDER BY p.proname,identity_arguments;

SELECT
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS force_rls,
    pg_catalog.has_table_privilege('ttl_app_runtime',c.oid,'SELECT') AS app_select,
    pg_catalog.has_table_privilege('ttl_app_runtime',c.oid,'INSERT') AS app_insert,
    pg_catalog.has_table_privilege('ttl_app_runtime',c.oid,'UPDATE') AS app_update
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN (
      'ttl_notification_source_event_outbox_v2',
      'ttl_notification_source_event_recipients_v2'
  )
ORDER BY c.relname;

SELECT '02B-04D POSTCHECK: PASS' AS result;
