-- B4.1 install: workspace-scoped, append-only immutable object inventory.
-- Manual execution only. The installer does not execute this script.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_advisory_xact_lock(hashtextextended('ttl.artifact-integrity.b4.1-inventory.v2', 0));

DO $guard$
DECLARE
    v_workspace_type text;
    v_runtime_bypass boolean;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'TTL_B4_1_WRONG_DATABASE: expected neondb';
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_B4_1_WRONG_ROLE: expected neondb_owner';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') THEN
        RAISE EXCEPTION 'TTL_B4_1_RUNTIME_ROLE_MISSING';
    END IF;
    SELECT rolbypassrls INTO v_runtime_bypass FROM pg_roles WHERE rolname = 'ttl_app_runtime';
    IF v_runtime_bypass IS DISTINCT FROM FALSE THEN
        RAISE EXCEPTION 'TTL_B4_1_RUNTIME_RLS_BYPASS_FORBIDDEN';
    END IF;
    SELECT data_type INTO v_workspace_type
    FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'workspaces' AND column_name = 'id';
    IF v_workspace_type IS DISTINCT FROM 'integer' THEN
        RAISE EXCEPTION 'TTL_B4_1_WORKSPACE_ID_TYPE_MISMATCH';
    END IF;
    IF to_regclass('public.ttl_artifact_integrity_records_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_components_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_events_v2') IS NULL THEN
        RAISE EXCEPTION 'TTL_B4_1_ARTIFACT_INTEGRITY_FOUNDATION_MISSING';
    END IF;
    IF to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()') IS NULL THEN
        RAISE EXCEPTION 'TTL_B4_1_APPEND_ONLY_GUARD_MISSING';
    END IF;
    IF (
        SELECT COUNT(*)
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname IN (
              'ttl_artifact_integrity_records_v2',
              'ttl_artifact_integrity_components_v2',
              'ttl_artifact_integrity_events_v2'
          )
    ) <> 3 OR EXISTS (
        SELECT 1
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname IN (
              'ttl_artifact_integrity_records_v2',
              'ttl_artifact_integrity_components_v2',
              'ttl_artifact_integrity_events_v2'
          )
          AND (c.relrowsecurity IS DISTINCT FROM TRUE
               OR c.relforcerowsecurity IS DISTINCT FROM TRUE)
    ) THEN
        RAISE EXCEPTION 'TTL_B4_1_BASE_INTEGRITY_RLS_FORCE_REQUIRED';
    END IF;
    IF NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'INSERT')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'UPDATE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'DELETE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'TRUNCATE')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'REFERENCES')
       OR has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'TRIGGER') THEN
        RAISE EXCEPTION 'TTL_B4_1_BASE_INTEGRITY_RUNTIME_PRIVILEGE_MISMATCH';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname IN (
              'ttl_artifact_integrity_inventory_runs_v2',
              'ttl_artifact_integrity_inventory_objects_v2'
          )
    ) THEN
        RAISE EXCEPTION 'TTL_B4_1_TABLE_COLLISION: refusing to replace existing relation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname IN (
              'ix_ttl_artifact_integrity_inventory_runs_created_v2',
              'ix_ttl_artifact_integrity_inventory_objects_key_v2',
              'ix_ttl_artifact_integrity_inventory_objects_retention_v2'
          )
    ) THEN
        RAISE EXCEPTION 'TTL_B4_1_INDEX_COLLISION: refusing to replace existing relation';
    END IF;
END
$guard$;

CREATE TABLE public.ttl_artifact_integrity_inventory_runs_v2 (
    workspace_id INTEGER NOT NULL,
    inventory_run_id UUID NOT NULL DEFAULT gen_random_uuid(),
    provider_id VARCHAR(96) NOT NULL,
    scope_prefix VARCHAR(128) NOT NULL,
    inventory_status VARCHAR(16) NOT NULL DEFAULT 'COMPLETE',
    inventory_consistency VARCHAR(16) NOT NULL,
    provider_snapshot_id_sha256 CHAR(64),
    object_count BIGINT NOT NULL,
    page_count INTEGER NOT NULL,
    inventory_digest_sha256 CHAR(64) NOT NULL,
    provider_write_once BOOLEAN NOT NULL,
    provider_versioned_reads BOOLEAN NOT NULL,
    provider_read_after_write BOOLEAN NOT NULL,
    provider_retention_locked BOOLEAN NOT NULL,
    provider_includes_all_versions BOOLEAN NOT NULL,
    provider_includes_delete_markers BOOLEAN NOT NULL,
    provider_version_inventory BOOLEAN NOT NULL DEFAULT TRUE,
    started_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL,
    actor_user_id INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_integrity_inventory_runs_v2
        PRIMARY KEY (workspace_id, inventory_run_id),
    CONSTRAINT uq_ttl_artifact_integrity_inventory_run_provider_v2
        UNIQUE (workspace_id, inventory_run_id, provider_id),
    CONSTRAINT fk_ttl_artifact_integrity_inventory_run_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_inventory_run_provider_v2
        CHECK (length(btrim(provider_id)) BETWEEN 1 AND 96),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_run_scope_v2
        CHECK (scope_prefix = 'workspaces/' || workspace_id::text || '/'),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_run_status_v2
        CHECK (inventory_status = 'COMPLETE'),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_run_consistency_v2
        CHECK (
            (inventory_consistency = 'STABLE' AND provider_snapshot_id_sha256 IS NOT NULL AND provider_snapshot_id_sha256 ~ '^[0-9a-f]{64}$')
            OR
            (inventory_consistency = 'BEST_EFFORT' AND provider_snapshot_id_sha256 IS NULL)
        ),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_run_counts_v2
        CHECK (object_count >= 0 AND page_count >= 1),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_run_digest_v2
        CHECK (inventory_digest_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_run_capabilities_v2
        CHECK (provider_write_once IS TRUE
           AND provider_versioned_reads IS TRUE
           AND provider_read_after_write IS TRUE
           AND provider_version_inventory IS TRUE),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_run_dates_v2
        CHECK (completed_at >= started_at)
);

CREATE INDEX ix_ttl_artifact_integrity_inventory_runs_created_v2
    ON public.ttl_artifact_integrity_inventory_runs_v2(workspace_id, completed_at DESC);

CREATE TABLE public.ttl_artifact_integrity_inventory_objects_v2 (
    workspace_id INTEGER NOT NULL,
    inventory_run_id UUID NOT NULL,
    provider_id VARCHAR(96) NOT NULL,
    object_key VARCHAR(1024) NOT NULL,
    version_id VARCHAR(256) NOT NULL,
    byte_length BIGINT NOT NULL,
    media_type VARCHAR(120),
    provider_checksum_sha256 CHAR(64),
    provider_etag VARCHAR(256),
    last_modified_at TIMESTAMPTZ,
    retention_mode VARCHAR(16) NOT NULL,
    retention_until TIMESTAMPTZ,
    legal_hold BOOLEAN,
    is_latest BOOLEAN NOT NULL,
    is_delete_marker BOOLEAN NOT NULL,
    provider_metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    observed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_integrity_inventory_objects_v2
        PRIMARY KEY (workspace_id, inventory_run_id, object_key, version_id),
    CONSTRAINT fk_ttl_artifact_integrity_inventory_object_run_v2
        FOREIGN KEY (workspace_id, inventory_run_id, provider_id)
        REFERENCES public.ttl_artifact_integrity_inventory_runs_v2(workspace_id, inventory_run_id, provider_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_inventory_object_provider_v2
        CHECK (length(btrim(provider_id)) BETWEEN 1 AND 96),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_object_key_v2
        CHECK (length(btrim(object_key)) BETWEEN 1 AND 1024
           AND object_key LIKE 'workspaces/' || workspace_id::text || '/%'
           AND left(object_key, 1) <> '/'
           AND object_key !~ '(^|/)\.\.?(/|$)'
           AND position('//' in object_key) = 0),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_object_version_v2
        CHECK (length(btrim(version_id)) BETWEEN 1 AND 256),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_object_length_v2
        CHECK (byte_length >= 0),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_object_checksum_v2
        CHECK (provider_checksum_sha256 IS NULL OR provider_checksum_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_object_retention_v2
        CHECK (retention_mode IN ('COMPLIANCE', 'GOVERNANCE', 'NONE', 'UNKNOWN')),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_object_metadata_v2
        CHECK (jsonb_typeof(provider_metadata_json) = 'object'),
    CONSTRAINT ck_ttl_artifact_integrity_inventory_object_delete_marker_v2
        CHECK (NOT is_delete_marker OR byte_length = 0)
);

CREATE INDEX ix_ttl_artifact_integrity_inventory_objects_key_v2
    ON public.ttl_artifact_integrity_inventory_objects_v2(
        workspace_id, inventory_run_id, provider_id, object_key
    );
CREATE INDEX ix_ttl_artifact_integrity_inventory_objects_retention_v2
    ON public.ttl_artifact_integrity_inventory_objects_v2(
        workspace_id, inventory_run_id, retention_mode, retention_until
    );

ALTER TABLE public.ttl_artifact_integrity_inventory_runs_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_inventory_runs_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_inventory_objects_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_inventory_objects_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_artifact_integrity_inventory_runs_select_v2
ON public.ttl_artifact_integrity_inventory_runs_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_artifact_integrity_inventory_runs_insert_v2
ON public.ttl_artifact_integrity_inventory_runs_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_artifact_integrity_inventory_objects_select_v2
ON public.ttl_artifact_integrity_inventory_objects_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_artifact_integrity_inventory_objects_insert_v2
ON public.ttl_artifact_integrity_inventory_objects_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE TRIGGER trg_ttl_artifact_integrity_inventory_runs_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_inventory_runs_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();
CREATE TRIGGER trg_ttl_artifact_integrity_inventory_objects_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_inventory_objects_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();

REVOKE ALL PRIVILEGES ON TABLE
    public.ttl_artifact_integrity_inventory_runs_v2,
    public.ttl_artifact_integrity_inventory_objects_v2
FROM PUBLIC, ttl_app_runtime;
GRANT SELECT, INSERT ON TABLE
    public.ttl_artifact_integrity_inventory_runs_v2,
    public.ttl_artifact_integrity_inventory_objects_v2
TO ttl_app_runtime;

DO $privilege_guard$
DECLARE
    v_table regclass;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'public.ttl_artifact_integrity_inventory_runs_v2'::regclass,
        'public.ttl_artifact_integrity_inventory_objects_v2'::regclass
    ] LOOP
        IF NOT has_table_privilege('ttl_app_runtime', v_table, 'SELECT')
           OR NOT has_table_privilege('ttl_app_runtime', v_table, 'INSERT')
           OR has_table_privilege('ttl_app_runtime', v_table, 'UPDATE')
           OR has_table_privilege('ttl_app_runtime', v_table, 'DELETE')
           OR has_table_privilege('ttl_app_runtime', v_table, 'TRUNCATE')
           OR has_table_privilege('ttl_app_runtime', v_table, 'TRIGGER')
           OR has_table_privilege('ttl_app_runtime', v_table, 'REFERENCES') THEN
            RAISE EXCEPTION 'TTL_B4_1_RUNTIME_PRIVILEGE_GUARD_FAILED: %', v_table;
        END IF;
    END LOOP;
END
$privilege_guard$;

COMMENT ON TABLE public.ttl_artifact_integrity_inventory_runs_v2 IS
    'TTL V2 B4.1 append-only completed provider inventory snapshots, scoped to one authorized workspace and storage prefix.';
COMMENT ON TABLE public.ttl_artifact_integrity_inventory_objects_v2 IS
    'TTL V2 B4.1 append-only metadata-only inventory of exact immutable object versions; no object bodies or secrets are stored.';

COMMIT;
