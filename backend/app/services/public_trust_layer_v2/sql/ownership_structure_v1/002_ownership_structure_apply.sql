-- TTL PTL Ownership & Structure V1
-- CONTROLLED APPLY. Review and execute manually only after preflight passes.
-- This creates one append-only, workspace-scoped version table. It does not
-- seed records, integrate registries, alter existing PTL relationships, or
-- change profile completeness / Trust Intelligence / CEI / publication gates.

BEGIN;

DO $$
BEGIN
    IF current_user = 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'Do not apply Ownership & Structure DDL as ttl_app_runtime';
    END IF;
    IF NOT has_schema_privilege(current_user, 'public', 'CREATE') THEN
        RAISE EXCEPTION 'The controlled migration operator lacks CREATE on public schema';
    END IF;
    IF to_regclass('public.ttl_ptl_ownership_structure_versions_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'Target table already exists; stop and reconcile rather than overwrite';
    END IF;
    IF to_regprocedure('public.ttl_ptl_ownership_reject_mutation_v2()') IS NOT NULL THEN
        RAISE EXCEPTION 'Append-only trigger function already exists; stop and reconcile';
    END IF;
    IF to_regclass('public.workspaces') IS NULL
       OR to_regclass('public.users') IS NULL
       OR to_regclass('public.ttl_ptl_subjects_v2') IS NULL
       OR to_regclass('public.v2_evidence_registry') IS NULL THEN
        RAISE EXCEPTION 'A required PTL parent table is missing';
    END IF;
    IF (SELECT count(*) FROM information_schema.columns
        WHERE table_schema='public' AND table_name='v2_evidence_registry'
          AND column_name IN ('workspace_id','canonical_evidence_id','evidence_version','evidence_hash')) <> 4 THEN
        RAISE EXCEPTION 'Evidence Registry reference columns are not present';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles r
        WHERE r.rolname='ttl_app_runtime' AND NOT r.rolsuper AND NOT r.rolbypassrls
    ) THEN
        RAISE EXCEPTION 'ttl_app_runtime is missing or has superuser/BYPASSRLS privilege';
    END IF;
    IF NOT has_schema_privilege('ttl_app_runtime', 'public', 'USAGE') THEN
        RAISE EXCEPTION 'ttl_app_runtime lacks USAGE on public schema';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid = 'public.ttl_ptl_subjects_v2'::regclass
          AND c.contype IN ('u','p')
          AND (SELECT array_agg(a.attname ORDER BY k.ordinality)
               FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, ordinality)
               JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.attnum)
              = ARRAY['workspace_id','subject_id']::name[]
    ) THEN
        RAISE EXCEPTION 'PTL subject composite workspace key is missing';
    END IF;
    IF to_regprocedure('gen_random_uuid()') IS NULL THEN
        RAISE EXCEPTION 'gen_random_uuid() is unavailable';
    END IF;
END;
$$;

CREATE TABLE public.ttl_ptl_ownership_structure_versions_v2 (
    record_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL
        REFERENCES public.workspaces(id) ON DELETE CASCADE,
    subject_id uuid NOT NULL,
    record_version integer NOT NULL,
    lifecycle_state varchar(32) NOT NULL DEFAULT 'DRAFT',
    structure_payload_json jsonb NOT NULL,
    payload_sha256 char(64) NOT NULL,
    attestation_json jsonb NULL,
    review_json jsonb NULL,
    withdrawal_json jsonb NULL,
    created_by_user_id integer NOT NULL
        REFERENCES public.users(id) ON DELETE RESTRICT,
    submitted_by_user_id integer NULL
        REFERENCES public.users(id) ON DELETE RESTRICT,
    reviewed_by_user_id integer NULL
        REFERENCES public.users(id) ON DELETE RESTRICT,
    withdrawn_by_user_id integer NULL
        REFERENCES public.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    submitted_at timestamptz NULL,
    reviewed_at timestamptz NULL,
    withdrawn_at timestamptz NULL,

    CONSTRAINT fk_ttl_ptl_ownership_subject_workspace_v2
        FOREIGN KEY (workspace_id, subject_id)
        REFERENCES public.ttl_ptl_subjects_v2(workspace_id, subject_id)
        ON DELETE RESTRICT,
    CONSTRAINT uq_ttl_ptl_ownership_subject_version_v2
        UNIQUE (workspace_id, subject_id, record_version),
    CONSTRAINT ck_ttl_ptl_ownership_record_version_v2
        CHECK (record_version >= 1),
    CONSTRAINT ck_ttl_ptl_ownership_lifecycle_v2
        CHECK (lifecycle_state IN (
            'DRAFT', 'SUBMITTED', 'WORKSPACE_REVIEWED',
            'WORKSPACE_REVIEW_CONFLICTED', 'WITHDRAWN'
        )),
    CONSTRAINT ck_ttl_ptl_ownership_payload_hash_v2
        CHECK (length(payload_sha256) = 64),
    CONSTRAINT ck_ttl_ptl_ownership_payload_object_v2
        CHECK (jsonb_typeof(structure_payload_json) = 'object'),
    CONSTRAINT ck_ttl_ptl_ownership_attestation_object_v2
        CHECK (attestation_json IS NULL OR jsonb_typeof(attestation_json) = 'object'),
    CONSTRAINT ck_ttl_ptl_ownership_review_object_v2
        CHECK (review_json IS NULL OR jsonb_typeof(review_json) = 'object'),
    CONSTRAINT ck_ttl_ptl_ownership_withdrawal_object_v2
        CHECK (withdrawal_json IS NULL OR jsonb_typeof(withdrawal_json) = 'object'),
    CONSTRAINT ck_ttl_ptl_ownership_submitted_metadata_v2
        CHECK (
            lifecycle_state NOT IN ('SUBMITTED','WORKSPACE_REVIEWED','WORKSPACE_REVIEW_CONFLICTED')
            OR (submitted_by_user_id IS NOT NULL AND submitted_at IS NOT NULL
                AND attestation_json IS NOT NULL)
        ),
    CONSTRAINT ck_ttl_ptl_ownership_reviewed_metadata_v2
        CHECK (
            lifecycle_state NOT IN ('WORKSPACE_REVIEWED','WORKSPACE_REVIEW_CONFLICTED')
            OR (reviewed_by_user_id IS NOT NULL AND reviewed_at IS NOT NULL
                AND review_json IS NOT NULL)
        ),
    CONSTRAINT ck_ttl_ptl_ownership_withdrawn_metadata_v2
        CHECK (
            lifecycle_state <> 'WITHDRAWN'
            OR (withdrawn_by_user_id IS NOT NULL AND withdrawn_at IS NOT NULL
                AND withdrawal_json IS NOT NULL)
        ),
    CONSTRAINT ck_ttl_ptl_ownership_created_metadata_v2
        CHECK (created_by_user_id IS NOT NULL AND created_at IS NOT NULL)
);

COMMENT ON TABLE public.ttl_ptl_ownership_structure_versions_v2 IS
    'Append-only PTL institution-subject ownership declarations. Workspace review is not independent legal verification.';
COMMENT ON COLUMN public.ttl_ptl_ownership_structure_versions_v2.structure_payload_json IS
    'Subject-declared ownership entities, typed relationships, as-of date and exact Evidence Registry references.';
COMMENT ON COLUMN public.ttl_ptl_ownership_structure_versions_v2.payload_sha256 IS
    'SHA-256 of canonical versioned structure payload and subject identity; integrity marker, not truth verification.';

CREATE FUNCTION public.ttl_ptl_ownership_reject_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    RAISE EXCEPTION 'PTL Ownership & Structure versions are append-only; % is prohibited', TG_OP
        USING ERRCODE = '55000';
END;
$$;

REVOKE ALL ON FUNCTION public.ttl_ptl_ownership_reject_mutation_v2() FROM PUBLIC;

CREATE TRIGGER trg_ttl_ptl_ownership_append_only_v2
BEFORE UPDATE OR DELETE ON public.ttl_ptl_ownership_structure_versions_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_ownership_reject_mutation_v2();

ALTER TABLE public.ttl_ptl_ownership_structure_versions_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_ownership_structure_versions_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_ptl_ownership_workspace_select_v2
ON public.ttl_ptl_ownership_structure_versions_v2
FOR SELECT
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
);

CREATE POLICY ttl_ptl_ownership_actor_insert_v2
ON public.ttl_ptl_ownership_structure_versions_v2
FOR INSERT
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    AND (
        lifecycle_state <> 'SUBMITTED'
        OR submitted_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    )
    AND (
        lifecycle_state NOT IN ('WORKSPACE_REVIEWED','WORKSPACE_REVIEW_CONFLICTED')
        OR reviewed_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    )
    AND (
        lifecycle_state <> 'WITHDRAWN'
        OR withdrawn_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    )
);

REVOKE ALL ON TABLE public.ttl_ptl_ownership_structure_versions_v2 FROM PUBLIC;
REVOKE ALL ON TABLE public.ttl_ptl_ownership_structure_versions_v2 FROM ttl_app_runtime;
GRANT SELECT, INSERT ON TABLE public.ttl_ptl_ownership_structure_versions_v2 TO ttl_app_runtime;

COMMIT;
