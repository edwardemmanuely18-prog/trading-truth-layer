-- PTL-01 IEC identity-link migration. Execute exactly once after preflight PASS.
-- This migration changes only PTL subject identity linkage and one INSERT column grant.
-- It does not create or modify IEC profiles, connections, provider sources, grants or credentials.

BEGIN;

DO $ptl01_iec_link_apply_preconditions$
BEGIN
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_WRONG_DATABASE: expected ttl244_acceptance, got %', current_database();
    END IF;
    IF current_user = 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_WRONG_ROLE: schema operator role required';
    END IF;
    IF to_regclass('public.ttl_ptl_subjects_v2') IS NULL
       OR to_regclass('public.iec_institutional_profiles') IS NULL THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_REQUIRED_TABLE_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_ptl_subjects_v2'
          AND column_name='iec_institutional_profile_id'
    ) THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_COLUMN_ALREADY_EXISTS: do not run this migration again';
    END IF;
    IF NOT has_table_privilege('ttl_app_runtime', 'public.iec_institutional_profiles', 'SELECT') THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_RUNTIME_CANNOT_READ_IEC_PROFILES';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.iec_institutional_profiles'::regclass
          AND conname='uq_iec_profile_workspace_id' AND contype='u'
    ) THEN
        RAISE EXCEPTION 'PTL01_IEC_LINK_IEC_WORKSPACE_UNIQUE_KEY_MISSING';
    END IF;
END;
$ptl01_iec_link_apply_preconditions$;

ALTER TABLE public.ttl_ptl_subjects_v2
    ADD COLUMN iec_institutional_profile_id varchar(128) NULL;

ALTER TABLE public.ttl_ptl_subjects_v2
    ADD CONSTRAINT fk_ttl_ptl_subject_iec_profile_workspace_v2
    FOREIGN KEY (workspace_id, iec_institutional_profile_id)
    REFERENCES public.iec_institutional_profiles (workspace_id, institutional_profile_id)
    ON DELETE RESTRICT;

ALTER TABLE public.ttl_ptl_subjects_v2
    ADD CONSTRAINT ck_ttl_ptl_subject_iec_link_institution_only_v2
    CHECK (iec_institutional_profile_id IS NULL OR subject_type = 'INSTITUTION');

CREATE UNIQUE INDEX uq_ttl_ptl_subject_iec_link_workspace_v2
    ON public.ttl_ptl_subjects_v2 (workspace_id, iec_institutional_profile_id)
    WHERE iec_institutional_profile_id IS NOT NULL;

COMMENT ON COLUMN public.ttl_ptl_subjects_v2.iec_institutional_profile_id IS
    'Workspace-scoped immutable reference to an IEC institutional profile. IEC retains ownership of source topology, connections, systems, grants and connectivity events.';

-- Insert-only at the runtime role. No UPDATE grant is issued for this column.
GRANT INSERT (iec_institutional_profile_id)
    ON public.ttl_ptl_subjects_v2 TO ttl_app_runtime;

COMMIT;
