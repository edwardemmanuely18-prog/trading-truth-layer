-- TTL Artifact Integrity B3.1 Public Verification -- ADDITIVE INSTALL
-- Execute manually only after 00_preflight passes, as neondb_owner, in neondb.
-- This script does not change PTL artifact publication flags or grant document access.
BEGIN;
DO $guard$
DECLARE v_count integer;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'B3_PUBLIC_VERIFY_WRONG_DATABASE_OR_ROLE';
    END IF;
    IF current_setting('transaction_read_only') <> 'off' THEN
        RAISE EXCEPTION 'B3_PUBLIC_VERIFY_READ_ONLY_TRANSACTION';
    END IF;
    IF to_regclass('public.ttl_ptl_artifacts_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_records_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_signing_keys_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_signing_key_events_v2') IS NULL
       OR to_regprocedure('public.ttl_resolve_public_ucs_certificate(text)') IS NULL
       OR to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()') IS NULL THEN
        RAISE EXCEPTION 'B3_PUBLIC_VERIFY_REQUIRED_FOUNDATION_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname='ttl_app_runtime' AND (rolsuper OR rolbypassrls)
    ) THEN
        RAISE EXCEPTION 'B3_PUBLIC_VERIFY_RUNTIME_ROLE_BYPASSES_RLS';
    END IF;
    IF to_regclass('public.ttl_artifact_public_verification_grants_v2') IS NOT NULL
       OR to_regclass('public.ttl_artifact_public_verification_events_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'B3_PUBLIC_VERIFY_TABLE_COLLISION';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public'
          AND policyname IN (
            'ttl_artifact_integrity_records_public_ptl_verification_v2',
            'ttl_app_runtime_ptl_pv_grant_ws_sel_v2',
            'ttl_app_runtime_ptl_pv_grant_ws_ins_v2',
            'ttl_app_runtime_ptl_pv_grant_pub_sel_v2',
            'ttl_app_runtime_ptl_pv_evt_ws_sel_v2',
            'ttl_app_runtime_ptl_pv_evt_ws_ins_v2',
            'ttl_app_runtime_ptl_pv_evt_pub_sel_v2'
          )
    ) THEN
        RAISE EXCEPTION 'B3_PUBLIC_VERIFY_POLICY_COLLISION';
    END IF;
    SELECT count(*) INTO v_count
    FROM pg_policies
    WHERE schemaname='public' AND tablename='ttl_artifact_integrity_records_v2'
      AND policyname='ttl_artifact_integrity_records_select_v2'
      AND cmd='SELECT';
    IF v_count <> 1 THEN
        RAISE EXCEPTION 'B3_PUBLIC_VERIFY_EXPECTED_INTEGRITY_WORKSPACE_SELECT_POLICY_MISSING';
    END IF;
END
$guard$;

CREATE TABLE public.ttl_artifact_public_verification_grants_v2 (
    workspace_id INTEGER NOT NULL,
    verification_id UUID NOT NULL DEFAULT gen_random_uuid(),
    ptl_artifact_id UUID NOT NULL,
    ptl_artifact_version INTEGER NOT NULL,
    integrity_artifact_id UUID NOT NULL,
    integrity_artifact_version INTEGER NOT NULL,
    certificate_id VARCHAR(37) NOT NULL,
    manifest_sha256 CHAR(64) NOT NULL,
    created_by_user_id INTEGER NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_public_verification_grants_v2
        PRIMARY KEY (workspace_id, verification_id),
    CONSTRAINT uq_ttl_artifact_public_verification_grant_identity_v2
        UNIQUE (workspace_id, verification_id, certificate_id),
    CONSTRAINT fk_ttl_artifact_public_verification_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_artifact_public_verification_actor_v2
        FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_artifact_public_verification_ptl_artifact_v2
        FOREIGN KEY (workspace_id, ptl_artifact_id, ptl_artifact_version)
        REFERENCES public.ttl_ptl_artifacts_v2(workspace_id, artifact_id, artifact_version)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_artifact_public_verification_integrity_v2
        FOREIGN KEY (workspace_id, integrity_artifact_id, integrity_artifact_version)
        REFERENCES public.ttl_artifact_integrity_records_v2(workspace_id, artifact_id, artifact_version)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_public_verification_version_v2
        CHECK (ptl_artifact_version >= 1 AND integrity_artifact_version >= 1),
    CONSTRAINT ck_ttl_artifact_public_verification_certificate_v2
        CHECK (certificate_id ~ '^TVS2-[0-9A-Fa-f]{32}$'),
    CONSTRAINT ck_ttl_artifact_public_verification_manifest_hash_v2
        CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX ix_ttl_artifact_public_verification_certificate_v2
    ON public.ttl_artifact_public_verification_grants_v2(workspace_id, certificate_id, created_at DESC);
CREATE INDEX ix_ttl_artifact_public_verification_ptl_artifact_v2
    ON public.ttl_artifact_public_verification_grants_v2(workspace_id, ptl_artifact_id, ptl_artifact_version);

CREATE TABLE public.ttl_artifact_public_verification_events_v2 (
    workspace_id INTEGER NOT NULL,
    event_id UUID NOT NULL DEFAULT gen_random_uuid(),
    verification_id UUID NOT NULL,
    certificate_id VARCHAR(37) NOT NULL,
    event_type VARCHAR(16) NOT NULL,
    reason VARCHAR(500) NOT NULL,
    actor_user_id INTEGER NOT NULL,
    event_sha256 CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_public_verification_events_v2
        PRIMARY KEY (workspace_id, event_id),
    CONSTRAINT fk_ttl_artifact_public_verification_event_grant_v2
        FOREIGN KEY (workspace_id, verification_id, certificate_id)
        REFERENCES public.ttl_artifact_public_verification_grants_v2(workspace_id, verification_id, certificate_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_artifact_public_verification_event_actor_v2
        FOREIGN KEY (actor_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_public_verification_event_type_v2
        CHECK (event_type IN ('ISSUED','REVOKED')),
    CONSTRAINT ck_ttl_artifact_public_verification_event_reason_v2
        CHECK (length(btrim(reason)) BETWEEN 1 AND 500),
    CONSTRAINT ck_ttl_artifact_public_verification_event_hash_v2
        CHECK (event_sha256 ~ '^[0-9a-f]{64}$')
);
CREATE UNIQUE INDEX uq_ttl_artifact_public_verification_issued_v2
    ON public.ttl_artifact_public_verification_events_v2(workspace_id, verification_id)
    WHERE event_type='ISSUED';
CREATE UNIQUE INDEX uq_ttl_artifact_public_verification_revoked_v2
    ON public.ttl_artifact_public_verification_events_v2(workspace_id, verification_id)
    WHERE event_type='REVOKED';

ALTER TABLE public.ttl_artifact_public_verification_grants_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_public_verification_grants_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_public_verification_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_public_verification_events_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_app_runtime_ptl_pv_grant_ws_sel_v2
ON public.ttl_artifact_public_verification_grants_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_app_runtime_ptl_pv_grant_ws_ins_v2
ON public.ttl_artifact_public_verification_grants_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_app_runtime_ptl_pv_grant_pub_sel_v2
ON public.ttl_artifact_public_verification_grants_v2 FOR SELECT TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.public_verification_workspace_id', true), '')::integer
    AND certificate_id = NULLIF(current_setting('ttl.public_verification_certificate_id', true), '')
);

CREATE POLICY ttl_app_runtime_ptl_pv_evt_ws_sel_v2
ON public.ttl_artifact_public_verification_events_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_app_runtime_ptl_pv_evt_ws_ins_v2
ON public.ttl_artifact_public_verification_events_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_app_runtime_ptl_pv_evt_pub_sel_v2
ON public.ttl_artifact_public_verification_events_v2 FOR SELECT TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.public_verification_workspace_id', true), '')::integer
    AND certificate_id = NULLIF(current_setting('ttl.public_verification_certificate_id', true), '')
);

CREATE POLICY ttl_artifact_integrity_records_public_ptl_verification_v2
ON public.ttl_artifact_integrity_records_v2 FOR SELECT TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.public_verification_workspace_id', true), '')::integer
    AND EXISTS (
        SELECT 1
        FROM public.ttl_artifact_public_verification_grants_v2 AS g
        WHERE g.workspace_id = ttl_artifact_integrity_records_v2.workspace_id
          AND g.integrity_artifact_id = ttl_artifact_integrity_records_v2.artifact_id
          AND g.integrity_artifact_version = ttl_artifact_integrity_records_v2.artifact_version
          AND g.manifest_sha256 = ttl_artifact_integrity_records_v2.manifest_sha256
          AND g.certificate_id = NULLIF(current_setting('ttl.public_verification_certificate_id', true), '')
          AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp())
          AND NOT EXISTS (
              SELECT 1
              FROM public.ttl_artifact_public_verification_events_v2 AS e
              WHERE e.workspace_id = g.workspace_id
                AND e.verification_id = g.verification_id
                AND e.event_type = 'REVOKED'
          )
    )
);

CREATE TRIGGER trg_ttl_artifact_public_verification_grants_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_public_verification_grants_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();
CREATE TRIGGER trg_ttl_artifact_public_verification_events_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_public_verification_events_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();

REVOKE ALL PRIVILEGES ON TABLE
    public.ttl_artifact_public_verification_grants_v2,
    public.ttl_artifact_public_verification_events_v2
FROM PUBLIC, ttl_app_runtime;
GRANT SELECT, INSERT ON TABLE
    public.ttl_artifact_public_verification_grants_v2,
    public.ttl_artifact_public_verification_events_v2
TO ttl_app_runtime;

DO $post_guard$
DECLARE v_bad integer;
BEGIN
    SELECT count(*) INTO v_bad
    FROM (VALUES
      ('ttl_artifact_public_verification_grants_v2'),
      ('ttl_artifact_public_verification_events_v2')
    ) AS expected(name)
    JOIN pg_class c ON c.relname=expected.name
    JOIN pg_namespace n ON n.oid=c.relnamespace AND n.nspname='public'
    WHERE NOT c.relrowsecurity OR NOT c.relforcerowsecurity;
    IF v_bad <> 0 THEN RAISE EXCEPTION 'B3_PUBLIC_VERIFY_RLS_POSTCONDITION_FAILED'; END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_artifact_public_verification_grants_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_artifact_public_verification_grants_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_artifact_public_verification_events_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_artifact_public_verification_events_v2','DELETE') THEN
       RAISE EXCEPTION 'B3_PUBLIC_VERIFY_RUNTIME_WRITE_PRIVILEGE_TOO_BROAD';
    END IF;
END
$post_guard$;
COMMIT;
