-- PTL-01 IEC identity-link preflight. READ ONLY: no schema, data, role or grant changes.
-- Execute only on the isolated Neon acceptance branch, database ttl244_acceptance.

DO $ptl01_iec_link_preflight$
DECLARE
    v_role_super boolean;
    v_role_bypass boolean;
    v_runtime_select boolean;
    v_subject_rls boolean;
    v_subject_force_rls boolean;
    v_iec_unique boolean;
BEGIN
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_WRONG_DATABASE: expected ttl244_acceptance, got %', current_database();
    END IF;
    IF current_user = 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_WRONG_ROLE: apply/preflight operator must not be ttl_app_runtime';
    END IF;
    IF to_regclass('public.ttl_ptl_subjects_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_PTL_SUBJECTS_MISSING';
    END IF;
    IF to_regclass('public.iec_institutional_profiles') IS NULL THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_IEC_PROFILES_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_ptl_subjects_v2'
          AND column_name='iec_institutional_profile_id'
    ) THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_COLUMN_ALREADY_EXISTS: inspect state; do not reapply';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_ptl_subjects_v2'::regclass
          AND conname IN (
              'fk_ttl_ptl_subject_iec_profile_workspace_v2',
              'ck_ttl_ptl_subject_iec_link_institution_only_v2'
          )
    ) THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_CONSTRAINT_ALREADY_EXISTS: inspect state; do not reapply';
    END IF;
    SELECT rolsuper, rolbypassrls INTO v_role_super, v_role_bypass
    FROM pg_roles WHERE rolname='ttl_app_runtime';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_RUNTIME_ROLE_MISSING';
    END IF;
    IF v_role_super OR v_role_bypass THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_RUNTIME_ROLE_BYPASSES_RLS';
    END IF;
    SELECT has_table_privilege('ttl_app_runtime', 'public.iec_institutional_profiles', 'SELECT')
      INTO v_runtime_select;
    IF NOT v_runtime_select THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_RUNTIME_CANNOT_READ_IEC_PROFILES: inspect existing IEC grants; do not broaden privileges automatically';
    END IF;
    SELECT c.relrowsecurity, c.relforcerowsecurity
      INTO v_subject_rls, v_subject_force_rls
    FROM pg_class c WHERE c.oid='public.ttl_ptl_subjects_v2'::regclass;
    IF NOT COALESCE(v_subject_rls, false) OR NOT COALESCE(v_subject_force_rls, false) THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_SUBJECT_RLS_NOT_FORCED';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public' AND tablename='ttl_ptl_subjects_v2'
          AND policyname='ttl_ptl_subjects_workspace_scope_v2'
          AND roles @> ARRAY['ttl_app_runtime']::name[]
    ) THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_WORKSPACE_POLICY_MISSING';
    END IF;
    SELECT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.iec_institutional_profiles'::regclass
          AND conname='uq_iec_profile_workspace_id' AND contype='u'
    ) INTO v_iec_unique;
    IF NOT v_iec_unique THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_IEC_WORKSPACE_UNIQUE_KEY_MISSING';
    END IF;
    IF NOT has_schema_privilege('ttl_app_runtime', 'public', 'USAGE') THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_RUNTIME_SCHEMA_USAGE_MISSING';
    END IF;
    -- Column-level INSERT/UPDATE grants are expected. Table-level grants would
    -- bypass the intended insert-only protection for the new identity field.
    IF has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_subjects_v2', 'INSERT') THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_UNEXPECTED_TABLE_LEVEL_INSERT_PRIVILEGE';
    END IF;
    IF has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_subjects_v2', 'UPDATE') THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_UNEXPECTED_TABLE_LEVEL_UPDATE_PRIVILEGE';
    END IF;
END;
$ptl01_iec_link_preflight$;

SELECT
    current_database() AS database_name,
    current_user AS executing_role,
    session_user AS session_role,
    'PTL01 IEC IDENTITY LINK PREFLIGHT PASS' AS result,
    to_regclass('public.ttl_ptl_subjects_v2') IS NOT NULL AS ptl_subjects_present,
    to_regclass('public.iec_institutional_profiles') IS NOT NULL AS iec_profiles_present,
    has_table_privilege('ttl_app_runtime', 'public.iec_institutional_profiles', 'SELECT') AS runtime_can_read_iec_profiles,
    (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_ptl_subjects_v2'::regclass) AS ptl_subjects_rls_enabled,
    (SELECT relforcerowsecurity FROM pg_class WHERE oid='public.ttl_ptl_subjects_v2'::regclass) AS ptl_subjects_force_rls;
