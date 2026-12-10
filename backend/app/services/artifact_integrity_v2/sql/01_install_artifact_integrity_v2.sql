-- TTL Shared Artifact Integrity B1.1 — ADDITIVE INSTALL
-- Execute only after reviewing 00_preflight_artifact_integrity_v2.sql.
-- Expected role/database: neondb_owner / neondb.
-- No existing tables, policies, roles or application data are altered.

BEGIN;
SET LOCAL search_path TO public;

DO $guard$
DECLARE
    v_owner_bypass boolean;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_WRONG_DATABASE: expected neondb';
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_WRONG_ROLE: execute as neondb_owner';
    END IF;

    SELECT rolbypassrls INTO v_owner_bypass
    FROM pg_roles WHERE rolname = current_user;
    IF coalesce(v_owner_bypass, false) IS NOT TRUE THEN
        RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_OWNER_MUST_BYPASS_RLS';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'ttl_app_runtime' AND rolsuper = false AND rolbypassrls = false
    ) THEN
        RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_RUNTIME_ROLE_INVALID';
    END IF;

    IF to_regclass('public.workspaces') IS NULL THEN
        RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_WORKSPACES_TABLE_MISSING';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'workspaces'
          AND column_name = 'id' AND data_type = 'integer'
    ) THEN
        RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_WORKSPACE_ID_TYPE_MISMATCH: expected public.workspaces.id INTEGER';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname IN (
              'ttl_artifact_integrity_records_v2',
              'ttl_artifact_integrity_components_v2',
              'ttl_artifact_integrity_events_v2',
              'ttl_artifact_integrity_signing_keys_v2',
              'ttl_artifact_integrity_signing_key_events_v2'
          )
    ) THEN
        RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_TABLE_NAME_COLLISION: refusing to replace an existing object';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname IN (
              'ix_ttl_artifact_integrity_records_created_v2',
              'ix_ttl_artifact_integrity_records_producer_v2',
              'ix_ttl_artifact_integrity_records_hash_v2',
              'ix_ttl_artifact_integrity_components_path_v2',
              'ix_ttl_artifact_integrity_events_record_v2',
              'ix_ttl_artifact_integrity_key_events_v2'
          )
    ) THEN
        RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_INDEX_NAME_COLLISION: refusing to replace an existing object';
    END IF;

    IF to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()') IS NOT NULL THEN
        RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_FUNCTION_NAME_COLLISION: refusing to replace an existing function';
    END IF;
END
$guard$;

CREATE TABLE public.ttl_artifact_integrity_records_v2 (
    workspace_id INTEGER NOT NULL,
    artifact_id UUID NOT NULL DEFAULT gen_random_uuid(),
    artifact_version INTEGER NOT NULL,
    registration_key UUID NOT NULL,
    producer_domain VARCHAR(96) NOT NULL,
    producer_kind VARCHAR(96) NOT NULL,
    producer_artifact_ref VARCHAR(256) NOT NULL,
    producer_version VARCHAR(128) NOT NULL,
    artifact_role VARCHAR(64) NOT NULL,
    file_name VARCHAR(260) NOT NULL,
    media_type VARCHAR(120) NOT NULL,
    classification VARCHAR(24) NOT NULL,
    byte_length BIGINT NOT NULL,
    content_sha256 CHAR(64) NOT NULL,
    canonical_content_sha256 CHAR(64) NOT NULL,
    manifest_schema_id VARCHAR(128) NOT NULL,
    manifest_schema_version INTEGER NOT NULL,
    manifest_json JSONB NOT NULL,
    manifest_sha256 CHAR(64) NOT NULL,
    signature_algorithm VARCHAR(24) NOT NULL,
    signing_key_id VARCHAR(96) NOT NULL,
    manifest_signature_base64 VARCHAR(128) NOT NULL,
    storage_provider VARCHAR(96) NOT NULL,
    storage_key VARCHAR(700) NOT NULL,
    storage_version_id VARCHAR(256),
    storage_immutable BOOLEAN NOT NULL DEFAULT TRUE,
    source_lineage_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    producer_metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    actor_user_id INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_integrity_records_v2
        PRIMARY KEY (workspace_id, artifact_id, artifact_version),
    CONSTRAINT uq_ttl_artifact_integrity_registration_v2
        UNIQUE (workspace_id, registration_key),
    CONSTRAINT fk_ttl_artifact_integrity_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_version_v2
        CHECK (artifact_version >= 1 AND manifest_schema_version >= 1),
    CONSTRAINT ck_ttl_artifact_integrity_role_v2
        CHECK (length(btrim(artifact_role)) BETWEEN 1 AND 64
           AND length(btrim(producer_domain)) BETWEEN 1 AND 96
           AND length(btrim(producer_kind)) BETWEEN 1 AND 96
           AND length(btrim(producer_artifact_ref)) BETWEEN 1 AND 256
           AND length(btrim(producer_version)) BETWEEN 1 AND 128
           AND length(btrim(file_name)) BETWEEN 1 AND 260),
    CONSTRAINT ck_ttl_artifact_integrity_classification_v2
        CHECK (classification IN ('INTERNAL', 'CONFIDENTIAL', 'RESTRICTED')),
    CONSTRAINT ck_ttl_artifact_integrity_media_type_v2
        CHECK (media_type ~ '^[a-z0-9.+-]+/[a-z0-9.+-]+$'),
    CONSTRAINT ck_ttl_artifact_integrity_length_v2
        CHECK (byte_length > 0),
    CONSTRAINT ck_ttl_artifact_integrity_hashes_v2
        CHECK (content_sha256 ~ '^[0-9a-f]{64}$'
           AND canonical_content_sha256 ~ '^[0-9a-f]{64}$'
           AND manifest_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_artifact_integrity_signature_v2
        CHECK (signature_algorithm = 'ED25519'
           AND length(btrim(signing_key_id)) BETWEEN 1 AND 96
           AND manifest_signature_base64 ~ '^[A-Za-z0-9+/]{86}==$'),
    CONSTRAINT ck_ttl_artifact_integrity_storage_v2
        CHECK (storage_immutable IS TRUE
           AND length(btrim(storage_provider)) BETWEEN 1 AND 96
           AND length(btrim(storage_key)) BETWEEN 1 AND 700
           AND left(storage_key, 1) <> '/'
           AND storage_key !~ '(^|/)\.\.?(/|$)'
           AND position('//' in storage_key) = 0),
    CONSTRAINT ck_ttl_artifact_integrity_manifest_json_v2
        CHECK (jsonb_typeof(manifest_json) = 'object'
           AND jsonb_typeof(source_lineage_json) = 'array'
           AND jsonb_typeof(producer_metadata_json) = 'object'
           AND (
               NOT (manifest_json ? 'canonical_snapshot')
               OR (
                   jsonb_typeof(manifest_json->'canonical_snapshot') = 'object'
                   AND manifest_json->'canonical_snapshot'->>'content_sha256' = btrim(canonical_content_sha256)
                   AND jsonb_typeof(manifest_json->'canonical_snapshot'->'storage_reference') = 'object'
                   AND manifest_json->'canonical_snapshot'->'storage_reference'->>'immutable' = 'true'
                   AND length(btrim(manifest_json->'canonical_snapshot'->'storage_reference'->>'key')) BETWEEN 1 AND 700
                   AND left(manifest_json->'canonical_snapshot'->'storage_reference'->>'key', 1) <> '/'
                   AND (manifest_json->'canonical_snapshot'->'storage_reference'->>'key') !~ '(^|/)\.\.?(/|$)'
                   AND position('//' in (manifest_json->'canonical_snapshot'->'storage_reference'->>'key')) = 0
               )
           ))
);

CREATE INDEX ix_ttl_artifact_integrity_records_created_v2
    ON public.ttl_artifact_integrity_records_v2(workspace_id, created_at DESC);
CREATE INDEX ix_ttl_artifact_integrity_records_producer_v2
    ON public.ttl_artifact_integrity_records_v2(
        workspace_id, producer_domain, producer_kind, producer_artifact_ref, producer_version
    );
CREATE INDEX ix_ttl_artifact_integrity_records_hash_v2
    ON public.ttl_artifact_integrity_records_v2(workspace_id, content_sha256);

CREATE TABLE public.ttl_artifact_integrity_components_v2 (
    workspace_id INTEGER NOT NULL,
    artifact_id UUID NOT NULL,
    artifact_version INTEGER NOT NULL,
    component_id VARCHAR(256) NOT NULL,
    component_type VARCHAR(96) NOT NULL,
    component_path VARCHAR(1024) NOT NULL DEFAULT '',
    ordinal INTEGER NOT NULL,
    byte_length BIGINT NOT NULL,
    media_type VARCHAR(120),
    content_sha256 CHAR(64) NOT NULL,
    canonical_sha256 CHAR(64),
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_integrity_components_v2
        PRIMARY KEY (workspace_id, artifact_id, artifact_version, component_id),
    CONSTRAINT fk_ttl_artifact_integrity_component_record_v2
        FOREIGN KEY (workspace_id, artifact_id, artifact_version)
        REFERENCES public.ttl_artifact_integrity_records_v2(workspace_id, artifact_id, artifact_version)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_component_ordinal_v2
        CHECK (ordinal >= 0 AND byte_length >= 0),
    CONSTRAINT ck_ttl_artifact_integrity_component_hash_v2
        CHECK (content_sha256 ~ '^[0-9a-f]{64}$'
           AND (canonical_sha256 IS NULL OR canonical_sha256 ~ '^[0-9a-f]{64}$')),
    CONSTRAINT ck_ttl_artifact_integrity_component_metadata_v2
        CHECK (jsonb_typeof(metadata_json) = 'object')
);

CREATE INDEX ix_ttl_artifact_integrity_components_path_v2
    ON public.ttl_artifact_integrity_components_v2(workspace_id, artifact_id, artifact_version, ordinal);

CREATE TABLE public.ttl_artifact_integrity_events_v2 (
    event_id UUID NOT NULL DEFAULT gen_random_uuid(),
    workspace_id INTEGER NOT NULL,
    artifact_id UUID NOT NULL,
    artifact_version INTEGER NOT NULL,
    event_type VARCHAR(64) NOT NULL,
    event_payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    event_sha256 CHAR(64) NOT NULL,
    actor_user_id INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_integrity_events_v2 PRIMARY KEY (event_id),
    CONSTRAINT fk_ttl_artifact_integrity_event_record_v2
        FOREIGN KEY (workspace_id, artifact_id, artifact_version)
        REFERENCES public.ttl_artifact_integrity_records_v2(workspace_id, artifact_id, artifact_version)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_event_type_v2
        CHECK (event_type ~ '^[A-Z][A-Z0-9_]{2,63}$'),
    CONSTRAINT ck_ttl_artifact_integrity_event_hash_v2
        CHECK (event_sha256 ~ '^[0-9a-f]{64}$'
           AND jsonb_typeof(event_payload_json) = 'object')
);

CREATE INDEX ix_ttl_artifact_integrity_events_record_v2
    ON public.ttl_artifact_integrity_events_v2(workspace_id, artifact_id, artifact_version, created_at);

-- The key directory is platform-wide and contains public keys only. Private
-- signing material remains in the approved secret/key-management provider.
CREATE TABLE public.ttl_artifact_integrity_signing_keys_v2 (
    key_id VARCHAR(96) NOT NULL,
    algorithm VARCHAR(24) NOT NULL,
    public_key_bytes BYTEA NOT NULL,
    public_key_sha256 CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    not_before TIMESTAMPTZ NOT NULL,
    not_after TIMESTAMPTZ,
    registered_by_user_id INTEGER,
    CONSTRAINT pk_ttl_artifact_integrity_signing_keys_v2 PRIMARY KEY (key_id),
    CONSTRAINT ck_ttl_artifact_integrity_signing_key_algorithm_v2 CHECK (algorithm = 'ED25519'),
    CONSTRAINT ck_ttl_artifact_integrity_signing_key_bytes_v2 CHECK (octet_length(public_key_bytes) = 32),
    CONSTRAINT ck_ttl_artifact_integrity_signing_key_hash_v2 CHECK (public_key_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_artifact_integrity_signing_key_id_v2 CHECK (length(btrim(key_id)) BETWEEN 1 AND 96),
    CONSTRAINT ck_ttl_artifact_integrity_signing_key_dates_v2 CHECK (not_after IS NULL OR not_after > not_before)
);

ALTER TABLE public.ttl_artifact_integrity_records_v2
    ADD CONSTRAINT fk_ttl_artifact_integrity_record_signing_key_v2
    FOREIGN KEY (signing_key_id)
    REFERENCES public.ttl_artifact_integrity_signing_keys_v2(key_id)
    ON DELETE RESTRICT;

CREATE TABLE public.ttl_artifact_integrity_signing_key_events_v2 (
    key_event_id UUID NOT NULL DEFAULT gen_random_uuid(),
    key_id VARCHAR(96) NOT NULL,
    event_type VARCHAR(24) NOT NULL,
    event_payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    event_sha256 CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_integrity_signing_key_events_v2 PRIMARY KEY (key_event_id),
    CONSTRAINT fk_ttl_artifact_integrity_signing_key_event_key_v2
        FOREIGN KEY (key_id) REFERENCES public.ttl_artifact_integrity_signing_keys_v2(key_id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_signing_key_event_type_v2
        CHECK (event_type IN ('REGISTERED', 'ACTIVATED', 'RETIRED', 'REVOKED')),
    CONSTRAINT ck_ttl_artifact_integrity_signing_key_event_hash_v2
        CHECK (event_sha256 ~ '^[0-9a-f]{64}$' AND jsonb_typeof(event_payload_json) = 'object')
);

CREATE INDEX ix_ttl_artifact_integrity_key_events_v2
    ON public.ttl_artifact_integrity_signing_key_events_v2(key_id, created_at);

-- All integrity records and component/event rows are tenant-scoped and forced
-- through the same verified ttl.workspace_id context used by the rest of TTL.
ALTER TABLE public.ttl_artifact_integrity_records_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_records_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_components_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_components_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_events_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_artifact_integrity_records_select_v2
ON public.ttl_artifact_integrity_records_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_artifact_integrity_records_insert_v2
ON public.ttl_artifact_integrity_records_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_artifact_integrity_components_select_v2
ON public.ttl_artifact_integrity_components_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_artifact_integrity_components_insert_v2
ON public.ttl_artifact_integrity_components_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_artifact_integrity_events_select_v2
ON public.ttl_artifact_integrity_events_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_artifact_integrity_events_insert_v2
ON public.ttl_artifact_integrity_events_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

-- Public keys are non-secret platform metadata. Runtime receives SELECT only.
ALTER TABLE public.ttl_artifact_integrity_signing_keys_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_signing_keys_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_signing_key_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_signing_key_events_v2 FORCE ROW LEVEL SECURITY;
CREATE POLICY ttl_artifact_integrity_signing_keys_select_v2
ON public.ttl_artifact_integrity_signing_keys_v2 FOR SELECT TO ttl_app_runtime USING (TRUE);
CREATE POLICY ttl_artifact_integrity_signing_key_events_select_v2
ON public.ttl_artifact_integrity_signing_key_events_v2 FOR SELECT TO ttl_app_runtime USING (TRUE);

-- Database-level immutability guard. Correction/supersession/revocation is
-- represented by a new row/event; historical rows are never overwritten.
CREATE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_APPEND_ONLY: UPDATE and DELETE are prohibited on %', TG_TABLE_NAME;
END;
$function$;
REVOKE ALL ON FUNCTION public.ttl_reject_artifact_integrity_mutation_v2() FROM PUBLIC;

CREATE TRIGGER trg_ttl_artifact_integrity_records_append_only_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_records_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();
CREATE TRIGGER trg_ttl_artifact_integrity_components_append_only_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_components_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();
CREATE TRIGGER trg_ttl_artifact_integrity_events_append_only_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_events_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();
CREATE TRIGGER trg_ttl_artifact_integrity_signing_keys_append_only_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_signing_keys_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();
CREATE TRIGGER trg_ttl_artifact_integrity_signing_key_events_append_only_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_signing_key_events_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();

REVOKE ALL PRIVILEGES ON TABLE
    public.ttl_artifact_integrity_records_v2,
    public.ttl_artifact_integrity_components_v2,
    public.ttl_artifact_integrity_events_v2,
    public.ttl_artifact_integrity_signing_keys_v2,
    public.ttl_artifact_integrity_signing_key_events_v2
FROM PUBLIC, ttl_app_runtime;

GRANT SELECT, INSERT ON TABLE
    public.ttl_artifact_integrity_records_v2,
    public.ttl_artifact_integrity_components_v2,
    public.ttl_artifact_integrity_events_v2
TO ttl_app_runtime;
GRANT SELECT ON TABLE
    public.ttl_artifact_integrity_signing_keys_v2,
    public.ttl_artifact_integrity_signing_key_events_v2
TO ttl_app_runtime;

-- Fail the whole transaction if inherited role grants would give the runtime
-- more than the narrow table privileges intended by this capability.
DO $privilege_guard$
DECLARE
    v_table record;
BEGIN
    FOR v_table IN
        SELECT c.oid, c.relname,
               CASE WHEN c.relname IN (
                   'ttl_artifact_integrity_records_v2',
                   'ttl_artifact_integrity_components_v2',
                   'ttl_artifact_integrity_events_v2'
               ) THEN TRUE ELSE FALSE END AS expects_insert
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname IN (
              'ttl_artifact_integrity_records_v2',
              'ttl_artifact_integrity_components_v2',
              'ttl_artifact_integrity_events_v2',
              'ttl_artifact_integrity_signing_keys_v2',
              'ttl_artifact_integrity_signing_key_events_v2'
          ) AND c.relkind = 'r'
    LOOP
        IF NOT has_table_privilege('ttl_app_runtime', v_table.oid, 'SELECT') THEN
            RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_RUNTIME_SELECT_MISSING: %', v_table.relname;
        END IF;
        IF v_table.expects_insert AND NOT has_table_privilege('ttl_app_runtime', v_table.oid, 'INSERT') THEN
            RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_RUNTIME_INSERT_MISSING: %', v_table.relname;
        END IF;
        IF NOT v_table.expects_insert AND has_table_privilege('ttl_app_runtime', v_table.oid, 'INSERT') THEN
            RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_RUNTIME_INSERT_EXCESS: %', v_table.relname;
        END IF;
        IF has_table_privilege('ttl_app_runtime', v_table.oid, 'UPDATE')
           OR has_table_privilege('ttl_app_runtime', v_table.oid, 'DELETE')
           OR has_table_privilege('ttl_app_runtime', v_table.oid, 'TRUNCATE')
           OR has_table_privilege('ttl_app_runtime', v_table.oid, 'TRIGGER')
           OR has_table_privilege('ttl_app_runtime', v_table.oid, 'REFERENCES') THEN
            RAISE EXCEPTION 'TTL_ARTIFACT_INTEGRITY_RUNTIME_EXCESS_PRIVILEGE: %', v_table.relname;
        END IF;
    END LOOP;
END
$privilege_guard$;

COMMENT ON TABLE public.ttl_artifact_integrity_records_v2 IS
    'TTL V2 canonical artifact identity, immutable original storage reference, hash-pinned manifest and detached signature metadata.';
COMMENT ON TABLE public.ttl_artifact_integrity_components_v2 IS
    'TTL V2 immutable per-component fingerprints for artifact pages, archive members and structured content.';
COMMENT ON TABLE public.ttl_artifact_integrity_events_v2 IS
    'TTL V2 append-only artifact integrity lifecycle and audit events.';
COMMENT ON TABLE public.ttl_artifact_integrity_signing_keys_v2 IS
    'TTL V2 platform-wide public Ed25519 verification keys only; private signing keys are never stored in this table.';
COMMENT ON TABLE public.ttl_artifact_integrity_signing_key_events_v2 IS
    'TTL V2 append-only public signing-key registration, activation, retirement and revocation history.';

COMMIT;
