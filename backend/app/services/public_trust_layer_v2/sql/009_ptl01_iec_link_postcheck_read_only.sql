-- PTL-01 IEC identity-link postcheck. READ ONLY: no schema, data or grant changes.

DO $ptl01_iec_link_postcheck$
DECLARE
    v_rls boolean;
    v_force_rls boolean;
    v_fk boolean;
    v_check boolean;
    v_index boolean;
    v_workspace_policy boolean;
BEGIN
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_POSTCHECK_WRONG_DATABASE';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_ptl_subjects_v2'
          AND column_name='iec_institutional_profile_id'
          AND data_type='character varying' AND character_maximum_length=128
          AND is_nullable='YES'
    ) THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_COLUMN_INVALID';
    END IF;
    SELECT c.relrowsecurity, c.relforcerowsecurity INTO v_rls, v_force_rls
    FROM pg_class c WHERE c.oid='public.ttl_ptl_subjects_v2'::regclass;
    IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_force_rls,false) THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_RLS_NOT_FORCED';
    END IF;
    SELECT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_ptl_subjects_v2'::regclass
          AND conname='fk_ttl_ptl_subject_iec_profile_workspace_v2'
          AND contype='f' AND confdeltype='r'
    ) INTO v_fk;
    IF NOT v_fk THEN RAISE EXCEPTION 'PTL01_IEC_LINK_COMPOSITE_RESTRICT_FK_MISSING'; END IF;
    SELECT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_ptl_subjects_v2'::regclass
          AND conname='ck_ttl_ptl_subject_iec_link_institution_only_v2'
          AND contype='c'
    ) INTO v_check;
    IF NOT v_check THEN RAISE EXCEPTION 'PTL01_IEC_LINK_INSTITUTION_TYPE_CHECK_MISSING'; END IF;
    SELECT EXISTS (
        SELECT 1 FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid
        WHERE i.indrelid='public.ttl_ptl_subjects_v2'::regclass
          AND idx.relname='uq_ttl_ptl_subject_iec_link_workspace_v2'
          AND i.indisunique AND i.indisvalid AND i.indpred IS NOT NULL
    ) INTO v_index;
    IF NOT v_index THEN RAISE EXCEPTION 'PTL01_IEC_LINK_UNIQUE_WORKSPACE_INDEX_MISSING'; END IF;
    SELECT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public' AND tablename='ttl_ptl_subjects_v2'
          AND policyname='ttl_ptl_subjects_workspace_scope_v2'
          AND roles @> ARRAY['ttl_app_runtime']::name[]
    ) INTO v_workspace_policy;
    IF NOT v_workspace_policy THEN RAISE EXCEPTION 'PTL01_IEC_LINK_WORKSPACE_RLS_POLICY_MISSING'; END IF;
    IF NOT has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','iec_institutional_profile_id','INSERT') THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_RUNTIME_INSERT_COLUMN_PRIVILEGE_MISSING';
    END IF;
    IF has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','iec_institutional_profile_id','UPDATE') THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_RUNTIME_MUST_NOT_UPDATE_IDENTITY_LINK';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','UPDATE') THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_UNEXPECTED_TABLE_LEVEL_WRITE_PRIVILEGE';
    END IF;
    IF NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','SELECT') THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_RUNTIME_SUBJECT_SELECT_MISSING';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','TRUNCATE') THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_UNEXPECTED_RUNTIME_DESTRUCTIVE_PRIVILEGE';
    END IF;
END;
$ptl01_iec_link_postcheck$;

SELECT
    current_database() AS database_name,
    current_user AS executing_role,
    session_user AS session_role,
    'PTL01 IEC IDENTITY LINK POSTCHECK PASS' AS result,
    has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','iec_institutional_profile_id','INSERT') AS runtime_can_insert_iec_reference,
    has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','iec_institutional_profile_id','UPDATE') AS runtime_can_update_iec_reference,
    (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_ptl_subjects_v2'::regclass) AS rls_enabled,
    (SELECT relforcerowsecurity FROM pg_class WHERE oid='public.ttl_ptl_subjects_v2'::regclass) AS force_rls,
    (SELECT count(*) FROM pg_constraint WHERE conrelid='public.ttl_ptl_subjects_v2'::regclass AND conname IN ('fk_ttl_ptl_subject_iec_profile_workspace_v2','ck_ttl_ptl_subject_iec_link_institution_only_v2')) AS identity_constraints,
    (SELECT count(*) FROM pg_indexes WHERE schemaname='public' AND indexname='uq_ttl_ptl_subject_iec_link_workspace_v2') AS unique_identity_index_count;
