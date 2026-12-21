-- PTL-P01 account-aware controlled activation function replacement.
-- Function-body replacement and function EXECUTE ACL reset only.
-- No tables or RLS policies are created, dropped or altered by this migration.

BEGIN;

DO $ptl_p01_activation_preconditions$
DECLARE
    v_runtime_super boolean;
    v_runtime_bypass boolean;
    v_owner_bypass boolean;
    v_function_owner text;
    v_security_definer boolean;
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_P01_ACTIVATION_REPLACE_REQUIRES_NEONDB_OWNER';
    END IF;
    IF session_user='ttl_app_runtime' THEN
        RAISE EXCEPTION 'PTL_P01_ACTIVATION_REPLACE_MUST_NOT_RUN_AS_RUNTIME';
    END IF;
    IF to_regprocedure('public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text)') IS NULL
       OR to_regclass('public.ttl_ptl_subjects_v2') IS NULL
       OR to_regclass('public.workspace_accounts') IS NULL
       OR to_regclass('public.workspace_account_source_bindings') IS NULL THEN
        RAISE EXCEPTION 'PTL_P01_ACTIVATION_REPLACE_REQUIRED_OBJECT_MISSING';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_ptl_subjects_v2' AND column_name='workspace_account_id'
    ) THEN
        RAISE EXCEPTION 'PTL_P01_ACCOUNT_SUBJECT_SCHEMA_NOT_APPLIED';
    END IF;
    SELECT rolbypassrls INTO v_owner_bypass FROM pg_roles WHERE rolname='neondb_owner';
    SELECT rolsuper,rolbypassrls INTO v_runtime_super,v_runtime_bypass FROM pg_roles WHERE rolname='ttl_app_runtime';
    IF NOT FOUND OR NOT v_owner_bypass OR v_runtime_super OR v_runtime_bypass THEN
        RAISE EXCEPTION 'PTL_P01_ACTIVATION_ROLE_SECURITY_CONTRACT_INVALID';
    END IF;
    SELECT pg_get_userbyid(p.proowner),p.prosecdef
      INTO v_function_owner,v_security_definer
      FROM pg_proc p
     WHERE p.oid=to_regprocedure('public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text)');
    IF v_function_owner IS DISTINCT FROM 'neondb_owner' OR v_security_definer IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'PTL_P01_EXISTING_ACTIVATION_FUNCTION_OWNER_OR_SECURITY_MODE_INVALID';
    END IF;
    IF NOT has_table_privilege('neondb_owner','public.workspace_accounts','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.workspace_account_source_bindings','SELECT') THEN
        RAISE EXCEPTION 'PTL_P01_ACTIVATION_OWNER_CANNOT_READ_TOPOLOGY';
    END IF;
    IF has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','profile_status','UPDATE') THEN
        RAISE EXCEPTION 'PTL_P01_RUNTIME_MUST_NOT_DIRECTLY_UPDATE_PROFILE_STATUS';
    END IF;
END;
$ptl_p01_activation_preconditions$;

CREATE OR REPLACE FUNCTION public.ttl_ptl_activate_subject_v2(
    p_workspace_id integer,
    p_subject_id uuid,
    p_actor_user_id integer,
    p_expected_version integer,
    p_reason text
)
RETURNS TABLE (
    subject_id uuid,
    workspace_id integer,
    old_profile_status varchar,
    old_version integer,
    profile_status varchar,
    version integer,
    updated_by_user_id integer,
    updated_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '5s'
AS $ptl_activate_subject$
DECLARE
    v_context_workspace_id integer;
    v_context_actor_id integer;
    v_old_status varchar(16);
    v_old_version integer;
    v_subject_type varchar(24);
    v_workspace_account_id varchar(255);
    v_account_identity_state varchar(32);
    v_active_binding_id text;
    v_reason text;
    v_updated_rows integer;
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_ACTIVATION_CALLER_NOT_ALLOWED' USING ERRCODE='42501';
    END IF;

    v_context_workspace_id := NULLIF(pg_catalog.current_setting('ttl.workspace_id', true), '')::integer;
    v_context_actor_id := NULLIF(pg_catalog.current_setting('ttl.user_id', true), '')::integer;
    IF p_workspace_id IS NULL OR p_subject_id IS NULL
       OR p_actor_user_id IS NULL OR p_expected_version IS NULL
       OR v_context_workspace_id IS DISTINCT FROM p_workspace_id
       OR v_context_actor_id IS DISTINCT FROM p_actor_user_id THEN
        RAISE EXCEPTION 'PTL_ACTIVATION_VERIFIED_CONTEXT_MISMATCH' USING ERRCODE='42501';
    END IF;

    v_reason := pg_catalog.btrim(COALESCE(p_reason, ''));
    IF pg_catalog.char_length(v_reason) < 1 OR pg_catalog.char_length(v_reason) > 2000 THEN
        RAISE EXCEPTION 'PTL_ACTIVATION_REASON_INVALID' USING ERRCODE='22023';
    END IF;
    IF p_expected_version < 1 THEN
        RAISE EXCEPTION 'PTL_ACTIVATION_EXPECTED_VERSION_INVALID' USING ERRCODE='22023';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM public.workspace_memberships AS m
        JOIN public.users AS u ON u.id=m.user_id
        WHERE m.workspace_id=p_workspace_id
          AND m.user_id=p_actor_user_id
          AND m.membership_status='active'
          AND u.email_verified IS TRUE
    ) THEN
        RAISE EXCEPTION 'PTL_ACTIVATION_ACTIVE_VERIFIED_MEMBERSHIP_REQUIRED' USING ERRCODE='42501';
    END IF;

    SELECT s.profile_status, s.version, s.subject_type, s.workspace_account_id
      INTO v_old_status, v_old_version, v_subject_type, v_workspace_account_id
      FROM public.ttl_ptl_subjects_v2 AS s
     WHERE s.workspace_id=p_workspace_id
       AND s.subject_id=p_subject_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PTL_SUBJECT_NOT_FOUND_IN_WORKSPACE' USING ERRCODE='P0002';
    END IF;
    IF v_old_version IS DISTINCT FROM p_expected_version THEN
        RAISE EXCEPTION 'PTL_SUBJECT_VERSION_CONFLICT' USING ERRCODE='40001';
    END IF;
    IF v_old_status='ACTIVE' THEN
        RAISE EXCEPTION 'PTL_SUBJECT_ALREADY_ACTIVE' USING ERRCODE='55000';
    ELSIF v_old_status='ARCHIVED' THEN
        RAISE EXCEPTION 'PTL_ARCHIVED_SUBJECT_CANNOT_BE_ACTIVATED' USING ERRCODE='55000';
    ELSIF v_old_status IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'PTL_SUBJECT_STATE_NOT_ACTIVATABLE' USING ERRCODE='55000';
    END IF;

    IF v_subject_type = 'ACCOUNT' THEN
        IF v_workspace_account_id IS NULL THEN
            RAISE EXCEPTION 'PTL_ACCOUNT_SUBJECT_CANONICAL_IDENTITY_REQUIRED' USING ERRCODE='55000';
        END IF;
        -- Hold a shared row lock until this transaction commits so a
        -- concurrent identity-state change cannot invalidate the decision
        -- between verification and the PTL activation write.
        SELECT a.identity_state
          INTO v_account_identity_state
          FROM public.workspace_accounts AS a
         WHERE a.workspace_id = p_workspace_id
           AND a.workspace_account_id = v_workspace_account_id
         FOR SHARE;
        IF NOT FOUND OR v_account_identity_state IS DISTINCT FROM 'VERIFIED' THEN
            RAISE EXCEPTION 'PTL_ACCOUNT_SUBJECT_IDENTITY_NOT_VERIFIED' USING ERRCODE='55000';
        END IF;

        -- Lock one qualifying authoritative binding for the same reason.
        -- Its state cannot be revoked/deactivated until this activation
        -- transaction completes.
        SELECT b.binding_id
          INTO v_active_binding_id
          FROM public.workspace_account_source_bindings AS b
         WHERE b.workspace_id = p_workspace_id
           AND b.workspace_account_id = v_workspace_account_id
           AND b.state = 'ACTIVE'
           AND b.source_type IN ('PROVIDER_CONNECTION','PROVIDER_SOURCE_CONTEXT')
         ORDER BY b.binding_id
         LIMIT 1
         FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'PTL_ACCOUNT_SUBJECT_ACTIVE_AUTHORITATIVE_BINDING_REQUIRED' USING ERRCODE='55000';
        END IF;
    END IF;

    RETURN QUERY
    UPDATE public.ttl_ptl_subjects_v2 AS s
       SET profile_status='ACTIVE',
           version=s.version+1,
           updated_by_user_id=p_actor_user_id,
           updated_at=pg_catalog.now()
     WHERE s.workspace_id=p_workspace_id
       AND s.subject_id=p_subject_id
       AND s.profile_status='DRAFT'
       AND s.version=p_expected_version
    RETURNING s.subject_id, s.workspace_id, v_old_status, v_old_version,
              s.profile_status, s.version, s.updated_by_user_id, s.updated_at;
    GET DIAGNOSTICS v_updated_rows = ROW_COUNT;
    IF v_updated_rows <> 1 THEN
        RAISE EXCEPTION 'PTL_SUBJECT_ACTIVATION_TRANSITION_DID_NOT_UPDATE_ONE_ROW' USING ERRCODE='40001';
    END IF;
END;
$ptl_activate_subject$;

-- CREATE OR REPLACE retains the existing owner and ACL; restate them explicitly
-- to make the intended runtime-only function execution contract auditable.
ALTER FUNCTION public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text)
    OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text) FROM ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text) TO ttl_app_runtime;

COMMENT ON FUNCTION public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text) IS
    'Controlled PTL subject DRAFT-to-ACTIVE transition. ACCOUNT subjects additionally require a VERIFIED workspace account and an active provider connection or provider source context binding. Runtime has EXECUTE only; direct UPDATE(profile_status) remains denied.';

COMMIT;

SELECT 'PTL_P01_ACCOUNT_AWARE_ACTIVATION_FUNCTION_INSTALLED' AS installation_result;
