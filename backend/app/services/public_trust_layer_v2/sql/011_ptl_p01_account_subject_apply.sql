-- PTL-P01 account subject schema extension.
-- Additive only. Apply as neondb_owner on the explicitly approved Neon branch.
-- No account records are created, reconciled or modified by this migration.
-- Existing topology read/write authorization and provider synchronization lifecycle are preserved.

BEGIN;

DO $ptl_p01_preconditions$
DECLARE
    v_runtime_super boolean;
    v_runtime_bypass boolean;
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_P01_APPLY_REQUIRES_NEONDB_OWNER';
    END IF;
    IF session_user = 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'PTL_P01_APPLY_MUST_NOT_RUN_AS_RUNTIME';
    END IF;
    IF to_regclass('public.workspace_accounts') IS NULL
       OR to_regclass('public.workspace_account_source_bindings') IS NULL
       OR to_regclass('public.ttl_ptl_subjects_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_P01_REQUIRED_TABLE_MISSING';
    END IF;
    SELECT rolsuper, rolbypassrls INTO v_runtime_super, v_runtime_bypass
      FROM pg_roles WHERE rolname='ttl_app_runtime';
    IF NOT FOUND OR v_runtime_super OR v_runtime_bypass THEN
        RAISE EXCEPTION 'PTL_P01_RUNTIME_ROLE_SECURITY_ATTRIBUTES_INVALID';
    END IF;

    -- Institutional Source Topology owns these tables. Preserve their
    -- existing workspace-scoped RLS SELECT policies; do not create, drop or
    -- relax upstream policies in the PTL migration.
    IF NOT has_table_privilege('ttl_app_runtime','public.workspace_accounts','SELECT')
       OR NOT has_table_privilege('ttl_app_runtime','public.workspace_account_source_bindings','SELECT') THEN
        RAISE EXCEPTION 'PTL_P01_TOPOLOGY_RUNTIME_READ_PRIVILEGE_REQUIRED';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM pg_class c
         WHERE c.oid='public.workspace_accounts'::regclass
           AND c.relrowsecurity IS TRUE
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_policies p
         WHERE p.schemaname='public'
           AND p.tablename='workspace_accounts'
           AND p.cmd='SELECT'
           AND 'ttl_app_runtime'=ANY(p.roles)
           AND COALESCE(p.qual,'') LIKE '%ttl.workspace_id%'
    ) OR NOT EXISTS (
        SELECT 1
          FROM pg_class c
         WHERE c.oid='public.workspace_account_source_bindings'::regclass
           AND c.relrowsecurity IS TRUE
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_policies p
         WHERE p.schemaname='public'
           AND p.tablename='workspace_account_source_bindings'
           AND p.cmd='SELECT'
           AND 'ttl_app_runtime'=ANY(p.roles)
           AND COALESCE(p.qual,'') LIKE '%ttl.workspace_id%'
    ) THEN
        RAISE EXCEPTION 'PTL_P01_TOPOLOGY_WORKSPACE_RLS_POLICY_REQUIRED';
    END IF;

    IF EXISTS (
        SELECT 1 FROM public.workspace_accounts
        GROUP BY workspace_id, workspace_account_id
        HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION 'PTL_P01_DUPLICATE_WORKSPACE_ACCOUNT_REFERENCE';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public'
          AND table_name='ttl_ptl_subjects_v2'
          AND column_name='iec_institutional_profile_id'
    ) THEN
        RAISE EXCEPTION 'PTL_P01_REQUIRES_EXISTING_IEC_SUBJECT_LINK_MIGRATION';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_ptl_subjects_v2'::regclass
          AND conname='ck_ttl_ptl_subject_iec_link_institution_only_v2'
    ) IS FALSE THEN
        RAISE EXCEPTION 'PTL_P01_REQUIRES_EXISTING_IEC_SUBJECT_LINK_CONSTRAINT';
    END IF;
    IF EXISTS (
        SELECT 1 FROM public.ttl_ptl_subjects_v2
        WHERE subject_type NOT IN ('INSTITUTION','FUND','STRATEGY')
    ) THEN
        RAISE EXCEPTION 'PTL_P01_UNEXPECTED_EXISTING_SUBJECT_TYPE';
    END IF;
    IF to_regprocedure('public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text)') IS NULL THEN
        RAISE EXCEPTION 'PTL_P01_CONTROLLED_ACTIVATION_FUNCTION_REQUIRED';
    END IF;
    IF current_user <> 'neondb_owner' OR NOT has_schema_privilege(current_user,'public','CREATE') THEN
        RAISE EXCEPTION 'PTL_P01_SCHEMA_OWNER_PRIVILEGE_INVALID';
    END IF;
END;
$ptl_p01_preconditions$;

DO $ptl_p01_composite_account_key$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.workspace_accounts'::regclass
          AND conname='uq_workspace_account_workspace_id'
    ) THEN
        ALTER TABLE public.workspace_accounts
            ADD CONSTRAINT uq_workspace_account_workspace_id
            UNIQUE (workspace_id, workspace_account_id);
    END IF;
END;
$ptl_p01_composite_account_key$;

ALTER TABLE public.ttl_ptl_subjects_v2
    ADD COLUMN IF NOT EXISTS workspace_account_id varchar(255) NULL;

DO $ptl_p01_constraints$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_ptl_subjects_v2'::regclass
          AND conname='fk_ttl_ptl_subject_workspace_account_v2'
    ) THEN
        ALTER TABLE public.ttl_ptl_subjects_v2
            ADD CONSTRAINT fk_ttl_ptl_subject_workspace_account_v2
            FOREIGN KEY (workspace_id, workspace_account_id)
            REFERENCES public.workspace_accounts(workspace_id, workspace_account_id)
            ON DELETE RESTRICT;
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_ptl_subjects_v2'::regclass
          AND conname='ck_ttl_ptl_subject_type_v2'
    ) THEN
        ALTER TABLE public.ttl_ptl_subjects_v2
            DROP CONSTRAINT ck_ttl_ptl_subject_type_v2;
    END IF;
    ALTER TABLE public.ttl_ptl_subjects_v2
        ADD CONSTRAINT ck_ttl_ptl_subject_type_v2
        CHECK (subject_type IN ('INSTITUTION','FUND','STRATEGY','ACCOUNT'));

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_ptl_subjects_v2'::regclass
          AND conname='ck_ttl_ptl_subject_account_identity_v2'
    ) THEN
        ALTER TABLE public.ttl_ptl_subjects_v2
            ADD CONSTRAINT ck_ttl_ptl_subject_account_identity_v2
            CHECK (
                (subject_type='ACCOUNT' AND workspace_account_id IS NOT NULL AND iec_institutional_profile_id IS NULL)
                OR (subject_type<>'ACCOUNT' AND workspace_account_id IS NULL)
            );
    END IF;
END;
$ptl_p01_constraints$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_ttl_ptl_subject_workspace_account_v2
    ON public.ttl_ptl_subjects_v2(workspace_id, workspace_account_id)
    WHERE workspace_account_id IS NOT NULL;

-- No upstream account RLS or grants are changed by this PTL migration.
GRANT INSERT (workspace_account_id) ON public.ttl_ptl_subjects_v2 TO ttl_app_runtime;

COMMIT;

SELECT 'PTL_P01_ACCOUNT_SUBJECT_SCHEMA_EXTENDED' AS installation_result;
