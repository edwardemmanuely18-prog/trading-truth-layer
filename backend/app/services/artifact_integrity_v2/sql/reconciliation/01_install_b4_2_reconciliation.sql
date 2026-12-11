-- B4.2 install: append-only, workspace-scoped reconciliation runs and findings.
-- Manual execution only. This script creates schema objects; it does not run scans.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_advisory_xact_lock(hashtextextended('ttl.artifact-integrity.b4.2-reconciliation.v2', 0));

DO $guard$
DECLARE
    v_runtime_bypass boolean;
    v_workspace_type text;
    v_temporal_columns integer;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'TTL_B4_2_WRONG_DATABASE: expected neondb';
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_B4_2_WRONG_ROLE: expected neondb_owner';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') THEN
        RAISE EXCEPTION 'TTL_B4_2_RUNTIME_ROLE_MISSING';
    END IF;
    SELECT rolbypassrls INTO v_runtime_bypass FROM pg_roles WHERE rolname = 'ttl_app_runtime';
    IF v_runtime_bypass IS DISTINCT FROM FALSE THEN
        RAISE EXCEPTION 'TTL_B4_2_RUNTIME_RLS_BYPASS_FORBIDDEN';
    END IF;
    SELECT data_type INTO v_workspace_type
    FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'workspaces' AND column_name = 'id';
    IF v_workspace_type IS DISTINCT FROM 'integer' THEN
        RAISE EXCEPTION 'TTL_B4_2_WORKSPACE_ID_TYPE_MISMATCH';
    END IF;
    IF to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()') IS NULL THEN
        RAISE EXCEPTION 'TTL_B4_2_APPEND_ONLY_FUNCTION_MISSING';
    END IF;
    IF (
        SELECT COUNT(*) FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname IN (
            'ttl_artifact_integrity_records_v2',
            'ttl_artifact_integrity_components_v2',
            'ttl_artifact_integrity_events_v2',
            'ttl_artifact_integrity_signing_keys_v2',
            'ttl_artifact_integrity_signing_key_events_v2',
            'ttl_artifact_integrity_inventory_runs_v2',
            'ttl_artifact_integrity_inventory_objects_v2'
          )
    ) <> 7 THEN
        RAISE EXCEPTION 'TTL_B4_2_FOUNDATION_TABLES_MISSING';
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
            'ttl_artifact_integrity_signing_key_events_v2',
            'ttl_artifact_integrity_inventory_runs_v2',
            'ttl_artifact_integrity_inventory_objects_v2'
          )
          AND (c.relrowsecurity IS DISTINCT FROM TRUE OR c.relforcerowsecurity IS DISTINCT FROM TRUE)
    ) THEN
        RAISE EXCEPTION 'TTL_B4_2_FOUNDATION_RLS_FORCE_REQUIRED';
    END IF;
    SELECT COUNT(*) INTO v_temporal_columns
    FROM information_schema.columns
    WHERE table_schema = 'public'
      AND data_type = 'timestamp with time zone'
      AND ((table_name = 'ttl_artifact_integrity_inventory_runs_v2' AND column_name = 'started_at')
        OR (table_name = 'ttl_artifact_integrity_records_v2' AND column_name = 'created_at'));
    IF v_temporal_columns <> 2 THEN
        RAISE EXCEPTION 'TTL_B4_2_TEMPORAL_CUTOFF_COLUMNS_MISSING_OR_WRONG_TYPE';
    END IF;

    IF NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_inventory_runs_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_inventory_objects_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_components_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_signing_keys_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_signing_key_events_v2', 'SELECT') THEN
        RAISE EXCEPTION 'TTL_B4_2_RUNTIME_READ_PREREQUISITE_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname IN (
            'ttl_artifact_integrity_reconciliation_runs_v2',
            'ttl_artifact_integrity_reconciliation_findings_v2',
            'ix_ttl_artifact_integrity_reconciliation_runs_created_v2',
            'ix_ttl_artifact_integrity_reconciliation_findings_code_v2',
            'ix_ttl_artifact_integrity_reconciliation_findings_object_v2'
          )
    ) THEN
        RAISE EXCEPTION 'TTL_B4_2_OBJECT_COLLISION: refusing to replace existing relation';
    END IF;
END
$guard$;

CREATE TABLE public.ttl_artifact_integrity_reconciliation_runs_v2 (
    workspace_id INTEGER NOT NULL,
    reconciliation_run_id UUID NOT NULL DEFAULT gen_random_uuid(),
    inventory_run_id UUID NOT NULL,
    provider_id VARCHAR(96) NOT NULL,
    database_transaction_isolation VARCHAR(16) NOT NULL,
    reference_catalog_cutoff_at TIMESTAMPTZ NOT NULL,
    integrity_records_created_after_inventory_start_count BIGINT NOT NULL,
    scope_prefix VARCHAR(128) NOT NULL,
    result_status VARCHAR(16) NOT NULL,
    inventory_consistency VARCHAR(16) NOT NULL,
    provider_snapshot_id_sha256 CHAR(64),
    provider_write_once BOOLEAN NOT NULL,
    provider_versioned_reads BOOLEAN NOT NULL,
    provider_read_after_write BOOLEAN NOT NULL,
    provider_version_inventory BOOLEAN NOT NULL,
    provider_retention_locked BOOLEAN NOT NULL,
    provider_includes_all_versions BOOLEAN NOT NULL,
    provider_includes_delete_markers BOOLEAN NOT NULL,
    inventory_snapshot_integrity_complete BOOLEAN NOT NULL,
    exact_version_content_checks_complete BOOLEAN NOT NULL,
    signed_reference_catalog_complete BOOLEAN NOT NULL,
    integrity_record_count BIGINT NOT NULL,
    inventory_object_count BIGINT NOT NULL,
    object_versions_hashed BIGINT NOT NULL,
    bytes_hashed BIGINT NOT NULL,
    object_versions_skipped BIGINT NOT NULL,
    finding_count BIGINT NOT NULL,
    critical_count BIGINT NOT NULL,
    high_count BIGINT NOT NULL,
    medium_count BIGINT NOT NULL,
    informational_count BIGINT NOT NULL,
    reconciliation_digest_sha256 CHAR(64) NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL,
    actor_user_id INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_integrity_reconciliation_runs_v2
        PRIMARY KEY (workspace_id, reconciliation_run_id),
    CONSTRAINT fk_ttl_artifact_integrity_reconciliation_run_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_artifact_integrity_reconciliation_run_inventory_v2
        FOREIGN KEY (workspace_id, inventory_run_id, provider_id)
        REFERENCES public.ttl_artifact_integrity_inventory_runs_v2(workspace_id, inventory_run_id, provider_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_provider_v2
        CHECK (length(btrim(provider_id)) BETWEEN 1 AND 96),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_database_isolation_v2
        CHECK (database_transaction_isolation IN ('REPEATABLE READ', 'SERIALIZABLE')),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_scope_v2
        CHECK (scope_prefix = 'workspaces/' || workspace_id::text || '/'),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_status_v2
        CHECK (result_status IN ('COMPLETE', 'LIMITED')),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_consistency_v2
        CHECK (
            (inventory_consistency = 'STABLE' AND provider_snapshot_id_sha256 IS NOT NULL AND provider_snapshot_id_sha256 ~ '^[0-9a-f]{64}$')
            OR
            (inventory_consistency = 'BEST_EFFORT' AND provider_snapshot_id_sha256 IS NULL)
        ),
    -- Capability flags are evidence, not installation prerequisites. LIMITED
    -- reconciliation results must be persistable when a development or partial
    -- provider lacks write-once, versioned-read, read-after-write, or inventory support.
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_complete_evidence_v2
        CHECK (result_status <> 'COMPLETE' OR (
            inventory_consistency = 'STABLE'
            AND provider_version_inventory IS TRUE
            AND provider_includes_all_versions IS TRUE
            AND provider_includes_delete_markers IS TRUE
            AND inventory_snapshot_integrity_complete IS TRUE
            AND exact_version_content_checks_complete IS TRUE
            AND signed_reference_catalog_complete IS TRUE
            AND object_versions_skipped = 0
        )),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_counts_v2
        CHECK (
            integrity_record_count >= 0 AND inventory_object_count >= 0
            AND object_versions_hashed >= 0 AND bytes_hashed >= 0
            AND object_versions_skipped >= 0 AND finding_count >= 0
            AND critical_count >= 0 AND high_count >= 0
            AND medium_count >= 0 AND informational_count >= 0
            AND integrity_records_created_after_inventory_start_count >= 0
            AND integrity_records_created_after_inventory_start_count <= integrity_record_count
            AND finding_count = critical_count + high_count + medium_count + informational_count
        ),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_digest_v2
        CHECK (reconciliation_digest_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_dates_v2
        CHECK (completed_at >= started_at)
);

CREATE INDEX ix_ttl_artifact_integrity_reconciliation_runs_created_v2
    ON public.ttl_artifact_integrity_reconciliation_runs_v2(workspace_id, completed_at DESC);

CREATE TABLE public.ttl_artifact_integrity_reconciliation_findings_v2 (
    workspace_id INTEGER NOT NULL,
    reconciliation_run_id UUID NOT NULL,
    finding_id UUID NOT NULL DEFAULT gen_random_uuid(),
    sequence_number INTEGER NOT NULL,
    finding_code VARCHAR(64) NOT NULL,
    severity VARCHAR(16) NOT NULL,
    certainty VARCHAR(16) NOT NULL,
    provider_id VARCHAR(96) NOT NULL,
    object_key VARCHAR(1024),
    version_id VARCHAR(256),
    artifact_id UUID,
    artifact_version INTEGER,
    expected_sha256 CHAR(64),
    observed_sha256 CHAR(64),
    expected_byte_length BIGINT,
    observed_byte_length BIGINT,
    detail_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_ttl_artifact_integrity_reconciliation_findings_v2
        PRIMARY KEY (workspace_id, reconciliation_run_id, finding_id),
    CONSTRAINT uq_ttl_artifact_integrity_reconciliation_finding_sequence_v2
        UNIQUE (workspace_id, reconciliation_run_id, sequence_number),
    CONSTRAINT fk_ttl_artifact_integrity_reconciliation_finding_run_v2
        FOREIGN KEY (workspace_id, reconciliation_run_id)
        REFERENCES public.ttl_artifact_integrity_reconciliation_runs_v2(workspace_id, reconciliation_run_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_artifact_integrity_reconciliation_finding_artifact_v2
        FOREIGN KEY (workspace_id, artifact_id, artifact_version)
        REFERENCES public.ttl_artifact_integrity_records_v2(workspace_id, artifact_id, artifact_version)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_finding_artifact_pair_v2
        CHECK ((artifact_id IS NULL AND artifact_version IS NULL)
            OR (artifact_id IS NOT NULL AND artifact_version IS NOT NULL)),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_finding_sequence_v2
        CHECK (sequence_number > 0),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_finding_code_v2
        CHECK (finding_code ~ '^[A-Z][A-Z0-9_]{2,63}$'),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_finding_severity_v2
        CHECK (severity IN ('CRITICAL', 'HIGH', 'MEDIUM', 'INFORMATIONAL')),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_finding_certainty_v2
        CHECK (certainty IN ('CONFIRMED', 'CANDIDATE', 'PROVISIONAL', 'OBSERVED')),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_finding_provider_v2
        CHECK (length(btrim(provider_id)) BETWEEN 1 AND 96),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_finding_object_key_v2
        CHECK (object_key IS NULL OR (length(btrim(object_key)) BETWEEN 1 AND 1024
            AND object_key LIKE 'workspaces/' || workspace_id::text || '/%'
            AND left(object_key, 1) <> '/' AND object_key !~ '(^|/)\.\.?(/|$)'
            AND position('//' in object_key) = 0)),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_finding_version_v2
        CHECK (version_id IS NULL OR length(btrim(version_id)) BETWEEN 1 AND 256),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_finding_hashes_v2
        CHECK ((expected_sha256 IS NULL OR expected_sha256 ~ '^[0-9a-f]{64}$')
           AND (observed_sha256 IS NULL OR observed_sha256 ~ '^[0-9a-f]{64}$')),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_finding_lengths_v2
        CHECK ((expected_byte_length IS NULL OR expected_byte_length >= 0)
           AND (observed_byte_length IS NULL OR observed_byte_length >= 0)
           AND (artifact_version IS NULL OR artifact_version > 0)),
    CONSTRAINT ck_ttl_artifact_integrity_reconciliation_finding_detail_v2
        CHECK (jsonb_typeof(detail_json) = 'object' AND pg_column_size(detail_json) <= 8192)
);

CREATE INDEX ix_ttl_artifact_integrity_reconciliation_findings_code_v2
    ON public.ttl_artifact_integrity_reconciliation_findings_v2(workspace_id, reconciliation_run_id, severity, finding_code);
CREATE INDEX ix_ttl_artifact_integrity_reconciliation_findings_object_v2
    ON public.ttl_artifact_integrity_reconciliation_findings_v2(workspace_id, provider_id, object_key, version_id);

ALTER TABLE public.ttl_artifact_integrity_reconciliation_runs_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_reconciliation_runs_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_reconciliation_findings_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_artifact_integrity_reconciliation_findings_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_artifact_integrity_reconciliation_runs_select_v2
ON public.ttl_artifact_integrity_reconciliation_runs_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_artifact_integrity_reconciliation_runs_insert_v2
ON public.ttl_artifact_integrity_reconciliation_runs_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_artifact_integrity_reconciliation_findings_select_v2
ON public.ttl_artifact_integrity_reconciliation_findings_v2 FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
CREATE POLICY ttl_artifact_integrity_reconciliation_findings_insert_v2
ON public.ttl_artifact_integrity_reconciliation_findings_v2 FOR INSERT TO ttl_app_runtime
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE TRIGGER trg_ttl_artifact_integrity_reconciliation_runs_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_reconciliation_runs_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();
CREATE TRIGGER trg_ttl_artifact_integrity_reconciliation_findings_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_artifact_integrity_reconciliation_findings_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_reject_artifact_integrity_mutation_v2();

REVOKE ALL PRIVILEGES ON TABLE
    public.ttl_artifact_integrity_reconciliation_runs_v2,
    public.ttl_artifact_integrity_reconciliation_findings_v2
FROM PUBLIC, ttl_app_runtime;
GRANT SELECT, INSERT ON TABLE
    public.ttl_artifact_integrity_reconciliation_runs_v2,
    public.ttl_artifact_integrity_reconciliation_findings_v2
TO ttl_app_runtime;

DO $privilege_guard$
DECLARE
    v_table regclass;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'public.ttl_artifact_integrity_reconciliation_runs_v2'::regclass,
        'public.ttl_artifact_integrity_reconciliation_findings_v2'::regclass
    ] LOOP
        IF NOT has_table_privilege('ttl_app_runtime', v_table, 'SELECT')
           OR NOT has_table_privilege('ttl_app_runtime', v_table, 'INSERT')
           OR has_table_privilege('ttl_app_runtime', v_table, 'UPDATE')
           OR has_table_privilege('ttl_app_runtime', v_table, 'DELETE')
           OR has_table_privilege('ttl_app_runtime', v_table, 'TRUNCATE')
           OR has_table_privilege('ttl_app_runtime', v_table, 'TRIGGER')
           OR has_table_privilege('ttl_app_runtime', v_table, 'REFERENCES') THEN
            RAISE EXCEPTION 'TTL_B4_2_RUNTIME_PRIVILEGE_GUARD_FAILED: %', v_table;
        END IF;
    END LOOP;
END
$privilege_guard$;

COMMENT ON TABLE public.ttl_artifact_integrity_reconciliation_runs_v2 IS
    'TTL V2 B4.2 immutable reconciliation summaries, scoped to one completed provider inventory and one authorized workspace.';
COMMENT ON TABLE public.ttl_artifact_integrity_reconciliation_findings_v2 IS
    'TTL V2 B4.2 append-only discrepancy findings; candidates are evidence only and never authorize automatic object repair or deletion.';

COMMIT;
