-- IIS-08-04 additive, transaction-wrapped migration 014.
-- Records completed generation orchestration over IIS-08-02 immutable versions
-- and IIS-08-03 immutable documents/PDF artifacts. No second version store.
BEGIN;
SET LOCAL search_path TO public;

DO $$
BEGIN
    IF to_regclass('public.ttl_iis_report_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_report_documents_v2') IS NULL
       OR to_regclass('public.ttl_iis_report_artifacts_v2') IS NULL
       OR to_regclass('public.ttl_investigation_events_v2') IS NULL
       OR to_regclass('public.ttl_iis_case_access_v2') IS NULL
       OR to_regclass('public.ttl_investigation_cases_v2') IS NULL THEN
        RAISE EXCEPTION 'IIS-08-04 requires IIS-08-02, IIS-08-03, case access, case and event foundations';
    END IF;
    IF to_regclass('public.ttl_iis_report_generation_runs_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'IIS-08-04 target table already exists; inspect state, do not rerun migration 014';
    END IF;
END;
$$;

CREATE TABLE ttl_iis_report_generation_runs_v2 (
    generation_run_id TEXT NOT NULL,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    report_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    generation_mode VARCHAR(16) NOT NULL,
    generation_reason TEXT NOT NULL,
    request_sha256 CHAR(64) NOT NULL,
    report_contract_hash CHAR(64) NOT NULL,
    source_snapshot_id TEXT NOT NULL,
    source_snapshot_sha256 CHAR(64) NOT NULL,
    document_id TEXT NOT NULL,
    document_sha256 CHAR(64) NOT NULL,
    artifact_id TEXT NOT NULL,
    artifact_sha256 CHAR(64) NOT NULL,
    artifact_byte_length BIGINT NOT NULL,
    file_name VARCHAR(200) NOT NULL,
    layout_id VARCHAR(64) NOT NULL,
    layout_version VARCHAR(32) NOT NULL,
    renderer_id VARCHAR(96) NOT NULL,
    renderer_version VARCHAR(64) NOT NULL,
    engine_version VARCHAR(256) NOT NULL,
    generator_id VARCHAR(96) NOT NULL,
    generator_version VARCHAR(32) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_by_assignment_id VARCHAR(256) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    generation_event_id TEXT NOT NULL,
    generation_event_hash CHAR(64) NOT NULL,
    generated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_iis0804_generation_run PRIMARY KEY (generation_run_id),
    CONSTRAINT uq_iis0804_generation_version UNIQUE (workspace_id, investigation_id, report_id, version_number),
    CONSTRAINT uq_iis0804_generation_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT uq_iis0804_generation_event UNIQUE (generation_event_id),
    CONSTRAINT fk_iis0804_generation_version FOREIGN KEY
        (workspace_id, investigation_id, report_id, version_number)
        REFERENCES ttl_iis_report_versions_v2(workspace_id, investigation_id, report_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0804_generation_document FOREIGN KEY
        (workspace_id, investigation_id, report_id, version_number, document_id)
        REFERENCES ttl_iis_report_documents_v2(workspace_id, investigation_id, report_id, version_number, document_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0804_generation_artifact FOREIGN KEY (artifact_id)
        REFERENCES ttl_iis_report_artifacts_v2(artifact_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0804_generation_assignment FOREIGN KEY (created_by_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis0804_generation_mode CHECK (generation_mode IN ('CREATE','NEW_VERSION')),
    CONSTRAINT ck_iis0804_generation_reason CHECK (char_length(btrim(generation_reason)) BETWEEN 16 AND 2000),
    CONSTRAINT ck_iis0804_generation_hashes CHECK
        (request_sha256 ~ '^[0-9a-f]{64}$' AND report_contract_hash ~ '^[0-9a-f]{64}$'
         AND source_snapshot_sha256 ~ '^[0-9a-f]{64}$' AND document_sha256 ~ '^[0-9a-f]{64}$'
         AND artifact_sha256 ~ '^[0-9a-f]{64}$' AND generation_event_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis0804_generation_byte_length CHECK (artifact_byte_length BETWEEN 1 AND 52428800),
    CONSTRAINT ck_iis0804_generation_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256),
    CONSTRAINT ck_iis0804_generation_identity CHECK
        (generation_run_id LIKE 'IIS-RPT-GEN-%' AND generation_event_id LIKE 'iis-event:%')
);

CREATE INDEX ix_iis0804_generation_case_time
    ON ttl_iis_report_generation_runs_v2(workspace_id, investigation_id, generated_at DESC);
CREATE INDEX ix_iis0804_generation_report_version
    ON ttl_iis_report_generation_runs_v2(workspace_id, investigation_id, report_id, version_number DESC);

CREATE OR REPLACE FUNCTION ttl_iis0804_validate_generation_insert() RETURNS TRIGGER AS $$
DECLARE v_case_status TEXT; v_authority_status TEXT; v_current_version INTEGER;
        v_workflow_status TEXT; v_contract_hash TEXT; v_snapshot_hash TEXT;
        v_doc_hash TEXT; v_artifact_hash TEXT; v_artifact_doc_hash TEXT;
        v_artifact_status TEXT; v_audience TEXT; v_eligible BOOLEAN;
BEGIN
    SELECT c.status, c.authority_status INTO v_case_status, v_authority_status
      FROM ttl_investigation_cases_v2 c
     WHERE c.workspace_id=NEW.workspace_id AND c.investigation_id=NEW.investigation_id;
    IF v_authority_status IS DISTINCT FROM 'AUTHORIZED'
       OR COALESCE(upper(v_case_status),'') IN ('CLOSED','RESOLVED','CANCELLED') THEN
        RAISE EXCEPTION 'IIS-08-04 generation requires an authorized active investigation';
    END IF;
    SELECT r.current_version INTO v_current_version
      FROM ttl_iis_reports_v2 r
     WHERE r.workspace_id=NEW.workspace_id AND r.investigation_id=NEW.investigation_id
       AND r.report_id=NEW.report_id;
    SELECT v.workflow_status, v.contract_hash, v.source_snapshot_sha256, v.audience
      INTO v_workflow_status, v_contract_hash, v_snapshot_hash, v_audience
      FROM ttl_iis_report_versions_v2 v
     WHERE v.workspace_id=NEW.workspace_id AND v.investigation_id=NEW.investigation_id
       AND v.report_id=NEW.report_id AND v.version_number=NEW.version_number;
    IF v_current_version IS DISTINCT FROM NEW.version_number OR v_workflow_status IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'IIS-08-04 generation ledger may only record the current unsubmitted DRAFT version';
    END IF;
    IF (NEW.generation_mode='CREATE' AND NEW.version_number<>1)
       OR (NEW.generation_mode='NEW_VERSION' AND NEW.version_number<=1) THEN
        RAISE EXCEPTION 'IIS-08-04 generation mode does not match the immutable report version sequence';
    END IF;
    IF v_audience NOT IN ('INTERNAL_REVIEWER','MANAGEMENT') THEN
        RAISE EXCEPTION 'IIS-08-04 generation ledger records internal reviewer or management artifacts only';
    END IF;
    IF v_contract_hash IS DISTINCT FROM NEW.report_contract_hash
       OR v_snapshot_hash IS DISTINCT FROM NEW.source_snapshot_sha256 THEN
        RAISE EXCEPTION 'IIS-08-04 generation record must bind to the exact immutable report contract and source snapshot';
    END IF;
    SELECT d.document_sha256 INTO v_doc_hash
      FROM ttl_iis_report_documents_v2 d
     WHERE d.workspace_id=NEW.workspace_id AND d.investigation_id=NEW.investigation_id
       AND d.report_id=NEW.report_id AND d.version_number=NEW.version_number
       AND d.document_id=NEW.document_id AND d.contract_hash=NEW.report_contract_hash
       AND d.source_snapshot_sha256=NEW.source_snapshot_sha256;
    SELECT a.content_sha256, a.document_sha256, a.artifact_status INTO v_artifact_hash, v_artifact_doc_hash, v_artifact_status
      FROM ttl_iis_report_artifacts_v2 a
     WHERE a.artifact_id=NEW.artifact_id AND a.workspace_id=NEW.workspace_id
       AND a.investigation_id=NEW.investigation_id AND a.report_id=NEW.report_id
       AND a.version_number=NEW.version_number AND a.document_id=NEW.document_id
       AND a.contract_hash=NEW.report_contract_hash AND a.source_snapshot_sha256=NEW.source_snapshot_sha256
       AND a.byte_length=NEW.artifact_byte_length AND a.file_name=NEW.file_name;
    IF v_doc_hash IS DISTINCT FROM NEW.document_sha256
       OR v_artifact_hash IS DISTINCT FROM NEW.artifact_sha256
       OR v_artifact_doc_hash IS DISTINCT FROM NEW.document_sha256
       OR v_artifact_status IS DISTINCT FROM 'INTERNAL_REVIEW_COPY' THEN
        RAISE EXCEPTION 'IIS-08-04 generation record must reference the exact assembled document and internal PDF artifact';
    END IF;
    v_eligible :=
        ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'CASE_LEAD','MANAGE_REPORTS',NEW.generated_at)
        OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'CASE_MANAGER','MANAGE_REPORTS',NEW.generated_at)
        OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'INVESTIGATOR','MANAGE_REPORTS',NEW.generated_at);
    IF NOT COALESCE(v_eligible,FALSE) THEN
        RAISE EXCEPTION 'IIS-08-04 generation actor lacks an eligible case-operational MANAGE_REPORTS assignment';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.created_by_user_id) THEN
        RAISE EXCEPTION 'IIS-08-04 generation actor has an active or unresolved case conflict';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis0804_validate_generation_insert
    BEFORE INSERT ON ttl_iis_report_generation_runs_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0804_validate_generation_insert();

CREATE OR REPLACE FUNCTION ttl_iis0804_generation_append_only() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS-08-04 generation run ledger is append-only';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_iis0804_generation_no_update
    BEFORE UPDATE ON ttl_iis_report_generation_runs_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0804_generation_append_only();
CREATE TRIGGER trg_iis0804_generation_no_delete
    BEFORE DELETE ON ttl_iis_report_generation_runs_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0804_generation_append_only();

CREATE OR REPLACE FUNCTION ttl_iis0804_generation_event_pair_guard() RETURNS TRIGGER AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM ttl_investigation_events_v2 e
         WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
           AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
           AND e.event_type='INVESTIGATION_REPORT_GENERATION_COMPLETED'
           AND e.actor_id=NEW.created_by_user_id
           AND e.event_id=NEW.generation_event_id AND e.event_hash=NEW.generation_event_hash
           AND e.payload_json->>'generation_run_id'=NEW.generation_run_id
           AND e.payload_json->>'report_id'=NEW.report_id
           AND (e.payload_json->>'version_number')::integer=NEW.version_number
           AND e.payload_json->>'generation_mode'=NEW.generation_mode
           AND e.payload_json->>'generation_reason'=NEW.generation_reason
           AND e.payload_json->>'request_sha256'=NEW.request_sha256
           AND e.payload_json->>'report_contract_hash'=NEW.report_contract_hash
           AND e.payload_json->>'source_snapshot_id'=NEW.source_snapshot_id
           AND e.payload_json->>'source_snapshot_sha256'=NEW.source_snapshot_sha256
           AND e.payload_json->>'document_id'=NEW.document_id
           AND e.payload_json->>'document_sha256'=NEW.document_sha256
           AND e.payload_json->>'artifact_id'=NEW.artifact_id
           AND e.payload_json->>'artifact_sha256'=NEW.artifact_sha256
           AND (e.payload_json->>'artifact_byte_length')::bigint=NEW.artifact_byte_length
           AND e.payload_json->>'idempotency_key'=NEW.idempotency_key
    ) THEN
        RAISE EXCEPTION 'IIS-08-04 generation ledger insert must be paired with its exact append-only case event';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;
CREATE CONSTRAINT TRIGGER trg_iis0804_generation_event_pair
    AFTER INSERT ON ttl_iis_report_generation_runs_v2 DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0804_generation_event_pair_guard();

COMMIT;
