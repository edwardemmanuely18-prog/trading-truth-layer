-- PTL recipient redemption registration row-lock permissions v1.
-- Allows the SECURITY DEFINER consumer to lock one verified registration row.
-- Only registration_id is update-granted; the immutable registration trigger
-- rejects updates that try to change that key or any lifecycle/evidence state.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';

DO $preflight$
DECLARE
    v_rls boolean;
    v_force_rls boolean;
    v_trigger_enabled text;
    v_trigger_definition text;
    v_trigger_function text;
    v_policy record;
BEGIN
    IF current_database()<>'neondb'
       OR current_user<>'neondb_owner'
       OR session_user<>'neondb_owner'
       OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
       OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_LOCK_POLICY_WRONG_TARGET_OR_OPERATOR';
    END IF;

    IF to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL
       OR to_regclass('public.ttl_ptl_workspace_recipient_events_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_LOCK_POLICY_REQUIRED_RELATION_MISSING';
    END IF;

    SELECT c.relrowsecurity,c.relforcerowsecurity
      INTO v_rls,v_force_rls
      FROM pg_class c
     WHERE c.oid='public.ttl_ptl_workspace_recipient_registrations_v2'::regclass;
    IF v_rls IS DISTINCT FROM true OR v_force_rls IS DISTINCT FROM true THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_LOCK_POLICY_RLS_NOT_FORCED';
    END IF;

    SELECT t.tgenabled,pg_get_triggerdef(t.oid),pg_get_functiondef(t.tgfoid)
      INTO v_trigger_enabled,v_trigger_definition,v_trigger_function
      FROM pg_trigger t
     WHERE t.tgrelid='public.ttl_ptl_workspace_recipient_registrations_v2'::regclass
       AND t.tgname='trg_ttl_ptl_recipient_registration_guard_v2'
       AND NOT t.tgisinternal;
    IF NOT FOUND OR v_trigger_enabled NOT IN ('O','A')
       OR v_trigger_definition NOT LIKE '%BEFORE UPDATE%'
       OR v_trigger_function NOT LIKE '%NEW.registration_id IS DISTINCT FROM OLD.registration_id%'
       OR v_trigger_function NOT LIKE '%NEW.version_number <> OLD.version_number + 1%' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_LOCK_POLICY_IMMUTABLE_TRIGGER_MISSING_OR_CHANGED';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_ptl_file_access_definer')
       OR NOT pg_has_role('neondb_owner','ttl_ptl_file_access_definer','MEMBER') THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_LOCK_POLICY_DEFINER_ROLE_MEMBERSHIP_INVALID';
    END IF;

    IF has_table_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','UPDATE')
       OR has_column_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','lifecycle_state','UPDATE')
       OR has_column_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','suspended_at','UPDATE')
       OR has_column_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','revoked_at','UPDATE')
       OR has_column_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','evidence_sha256','UPDATE')
       OR has_column_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','version_number','UPDATE') THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_LOCK_POLICY_EXISTING_BROAD_UPDATE_PRIVILEGE';
    END IF;

    SELECT * INTO v_policy
      FROM pg_policies
     WHERE schemaname='public'
       AND tablename='ttl_ptl_workspace_recipient_registrations_v2'
       AND policyname='ttl_ptl_file_consumer_registration_lock_v2';
    IF FOUND AND (
        v_policy.cmd IS DISTINCT FROM 'UPDATE'
        OR NOT (v_policy.roles @> ARRAY['ttl_ptl_file_access_definer']::name[])
        OR v_policy.qual IS DISTINCT FROM '(CURRENT_USER = ''ttl_ptl_file_access_definer''::name)'
        OR v_policy.with_check IS DISTINCT FROM '(CURRENT_USER = ''ttl_ptl_file_access_definer''::name)'
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_LOCK_POLICY_EXISTING_POLICY_MISMATCH';
    END IF;
END;
$preflight$;

GRANT UPDATE (registration_id)
ON public.ttl_ptl_workspace_recipient_registrations_v2
TO ttl_ptl_file_access_definer;

DO $policy$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname='public'
           AND tablename='ttl_ptl_workspace_recipient_registrations_v2'
           AND policyname='ttl_ptl_file_consumer_registration_lock_v2'
    ) THEN
        CREATE POLICY ttl_ptl_file_consumer_registration_lock_v2
        ON public.ttl_ptl_workspace_recipient_registrations_v2
        FOR UPDATE TO ttl_ptl_file_access_definer
        USING (CURRENT_USER='ttl_ptl_file_access_definer')
        WITH CHECK (CURRENT_USER='ttl_ptl_file_access_definer');
    END IF;
END;
$policy$;

DO $postcheck$
DECLARE
    v_policy record;
    v_trigger_function text;
    v_rls boolean;
    v_force_rls boolean;
BEGIN
    IF current_database()<>'neondb'
       OR current_user<>'neondb_owner'
       OR session_user<>'neondb_owner'
       OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
       OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_LOCK_POLICY_WRONG_TARGET_OR_OPERATOR';
    END IF;

    SELECT c.relrowsecurity,c.relforcerowsecurity
      INTO v_rls,v_force_rls
      FROM pg_class c
     WHERE c.oid='public.ttl_ptl_workspace_recipient_registrations_v2'::regclass;

    SELECT * INTO v_policy
      FROM pg_policies
     WHERE schemaname='public'
       AND tablename='ttl_ptl_workspace_recipient_registrations_v2'
       AND policyname='ttl_ptl_file_consumer_registration_lock_v2';

    SELECT pg_get_functiondef(t.tgfoid)
      INTO v_trigger_function
      FROM pg_trigger t
     WHERE t.tgrelid='public.ttl_ptl_workspace_recipient_registrations_v2'::regclass
       AND t.tgname='trg_ttl_ptl_recipient_registration_guard_v2'
       AND NOT t.tgisinternal;

    IF v_rls IS DISTINCT FROM true OR v_force_rls IS DISTINCT FROM true
       OR NOT has_column_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','registration_id','UPDATE')
       OR has_table_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','UPDATE')
       OR has_column_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','lifecycle_state','UPDATE')
       OR has_column_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','suspended_at','UPDATE')
       OR has_column_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','revoked_at','UPDATE')
       OR has_column_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','evidence_sha256','UPDATE')
       OR has_column_privilege('ttl_ptl_file_access_definer',
          'public.ttl_ptl_workspace_recipient_registrations_v2','version_number','UPDATE')
       OR v_policy.cmd IS DISTINCT FROM 'UPDATE'
       OR NOT (v_policy.roles @> ARRAY['ttl_ptl_file_access_definer']::name[])
       OR v_policy.qual IS DISTINCT FROM '(CURRENT_USER = ''ttl_ptl_file_access_definer''::name)'
       OR v_policy.with_check IS DISTINCT FROM '(CURRENT_USER = ''ttl_ptl_file_access_definer''::name)'
       OR v_trigger_function NOT LIKE '%NEW.registration_id IS DISTINCT FROM OLD.registration_id%'
       OR v_trigger_function NOT LIKE '%NEW.version_number <> OLD.version_number + 1%' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_LOCK_POLICY_POSTCHECK_FAILED';
    END IF;
END;
$postcheck$;

COMMIT;
