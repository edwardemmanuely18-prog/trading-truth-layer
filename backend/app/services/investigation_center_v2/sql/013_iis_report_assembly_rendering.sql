-- IIS-08-03 additive, transaction-wrapped migration 013.
-- Adds immutable document assembly and internal PDF artifact registries.
-- Renderer output bytes remain in the configured Reporting V2 artifact store.
BEGIN;
SET LOCAL search_path TO public;

CREATE TABLE ttl_iis_report_documents_v2 (
    document_id TEXT NOT NULL,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    report_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    document_json JSONB NOT NULL,
    document_sha256 CHAR(64) NOT NULL,
    contract_hash CHAR(64) NOT NULL,
    source_snapshot_sha256 CHAR(64) NOT NULL,
    section_count INTEGER NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_by_assignment_id VARCHAR(256) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_iis0803_report_document PRIMARY KEY (workspace_id, investigation_id, document_id),
    CONSTRAINT uq_iis0803_report_document_identity UNIQUE (workspace_id, investigation_id, report_id, version_number, document_id),
    CONSTRAINT uq_iis0803_report_document_version UNIQUE (workspace_id, investigation_id, report_id, version_number),
    CONSTRAINT uq_iis0803_report_document_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis0803_document_report_version FOREIGN KEY
        (workspace_id, investigation_id, report_id, version_number)
        REFERENCES ttl_iis_report_versions_v2(workspace_id, investigation_id, report_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0803_document_assignment FOREIGN KEY (created_by_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis0803_document_json CHECK
        (jsonb_typeof(document_json)='object'
         AND document_json->>'schema_version'='1.0'
         AND NULLIF(document_json->'metadata'->>'report_id','')=report_id
         AND jsonb_typeof(document_json->'sections')='array'),
    CONSTRAINT ck_iis0803_document_hashes CHECK
        (document_sha256 ~ '^[0-9a-f]{64}$'
         AND contract_hash ~ '^[0-9a-f]{64}$'
         AND source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis0803_document_section_count CHECK (section_count BETWEEN 2 AND 80),
    CONSTRAINT ck_iis0803_document_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);

CREATE INDEX ix_iis0803_report_documents_case_created
    ON ttl_iis_report_documents_v2(workspace_id, investigation_id, created_at DESC);

CREATE TABLE ttl_iis_report_artifacts_v2 (
    artifact_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    report_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    document_id TEXT NOT NULL,
    artifact_format VARCHAR(16) NOT NULL,
    audience VARCHAR(32) NOT NULL,
    disclosure_layer VARCHAR(40) NOT NULL,
    classification VARCHAR(24) NOT NULL,
    layout_id VARCHAR(64) NOT NULL,
    layout_version VARCHAR(32) NOT NULL,
    renderer_id VARCHAR(96) NOT NULL,
    renderer_version VARCHAR(64) NOT NULL,
    engine_version VARCHAR(256) NOT NULL,
    media_type VARCHAR(96) NOT NULL,
    file_name VARCHAR(200) NOT NULL,
    storage_key TEXT NOT NULL,
    content_sha256 CHAR(64) NOT NULL,
    document_sha256 CHAR(64) NOT NULL,
    contract_hash CHAR(64) NOT NULL,
    source_snapshot_sha256 CHAR(64) NOT NULL,
    byte_length BIGINT NOT NULL,
    artifact_status VARCHAR(32) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_by_assignment_id VARCHAR(256) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    rendered_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_iis0803_artifact_identity UNIQUE (workspace_id, investigation_id, artifact_id),
    CONSTRAINT uq_iis0803_artifact_document_format_audience UNIQUE
        (workspace_id, investigation_id, report_id, version_number, document_id, artifact_format, audience),
    CONSTRAINT uq_iis0803_artifact_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT uq_iis0803_artifact_storage_key UNIQUE (storage_key),
    CONSTRAINT fk_iis0803_artifact_document FOREIGN KEY
        (workspace_id, investigation_id, report_id, version_number, document_id)
        REFERENCES ttl_iis_report_documents_v2(workspace_id, investigation_id, report_id, version_number, document_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0803_artifact_report_version FOREIGN KEY
        (workspace_id, investigation_id, report_id, version_number)
        REFERENCES ttl_iis_report_versions_v2(workspace_id, investigation_id, report_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0803_artifact_assignment FOREIGN KEY (created_by_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis0803_artifact_format CHECK (artifact_format='PDF'),
    CONSTRAINT ck_iis0803_artifact_audience CHECK (audience IN ('INTERNAL_REVIEWER','MANAGEMENT')),
    CONSTRAINT ck_iis0803_artifact_disclosure CHECK
        (disclosure_layer IN ('EXECUTIVE_SUMMARY','INVESTIGATIVE_ASSESSMENT','DETAILED_WORKPAPERS')),
    CONSTRAINT ck_iis0803_artifact_classification CHECK (classification IN ('INTERNAL','CONFIDENTIAL','RESTRICTED')),
    CONSTRAINT ck_iis0803_artifact_layout CHECK
        (layout_id IN ('institutional_standard','executive_brief','technical_report','evidence_report')),
    CONSTRAINT ck_iis0803_artifact_pdf_media CHECK (media_type='application/pdf'),
    CONSTRAINT ck_iis0803_artifact_file_name CHECK
        (file_name ~ '^[A-Za-z0-9][A-Za-z0-9._-]{2,199}[.]pdf$'),
    CONSTRAINT ck_iis0803_artifact_storage_key CHECK
        (storage_key !~ '(^/|\\|(^|/)\\.\\.?(/|$)|:|[[:cntrl:]])'),
    CONSTRAINT ck_iis0803_artifact_hashes CHECK
        (content_sha256 ~ '^[0-9a-f]{64}$'
         AND document_sha256 ~ '^[0-9a-f]{64}$'
         AND contract_hash ~ '^[0-9a-f]{64}$'
         AND source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis0803_artifact_byte_length CHECK (byte_length BETWEEN 1 AND 52428800),
    CONSTRAINT ck_iis0803_artifact_status CHECK (artifact_status='INTERNAL_REVIEW_COPY'),
    CONSTRAINT ck_iis0803_artifact_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);

CREATE INDEX ix_iis0803_report_artifacts_case_rendered
    ON ttl_iis_report_artifacts_v2(workspace_id, investigation_id, rendered_at DESC);

-- Only a case-operational assignee may assemble a DRAFT report document.
CREATE OR REPLACE FUNCTION ttl_iis0803_validate_report_document_insert() RETURNS TRIGGER AS $$
DECLARE v_status TEXT; v_authority TEXT; v_report_status TEXT; v_report_contract_hash TEXT;
        v_report_snapshot_hash TEXT; v_doc_audience TEXT; v_doc_classification TEXT;
        v_eligible BOOLEAN;
BEGIN
    SELECT c.status, c.authority_status INTO v_status, v_authority
      FROM ttl_investigation_cases_v2 c
     WHERE c.workspace_id=NEW.workspace_id AND c.investigation_id=NEW.investigation_id;
    IF v_authority IS DISTINCT FROM 'AUTHORIZED'
       OR COALESCE(upper(v_status),'') IN ('CLOSED','RESOLVED','CANCELLED') THEN
        RAISE EXCEPTION 'IIS report assembly requires an authorized active case';
    END IF;
    SELECT v.workflow_status, v.contract_hash, v.source_snapshot_sha256
      INTO v_report_status, v_report_contract_hash, v_report_snapshot_hash
      FROM ttl_iis_report_versions_v2 v
     WHERE v.workspace_id=NEW.workspace_id AND v.investigation_id=NEW.investigation_id
       AND v.report_id=NEW.report_id AND v.version_number=NEW.version_number;
    IF v_report_status IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'IIS report document assembly is only allowed for DRAFT report versions';
    END IF;
    IF v_report_contract_hash IS DISTINCT FROM NEW.contract_hash
       OR v_report_snapshot_hash IS DISTINCT FROM NEW.source_snapshot_sha256 THEN
        RAISE EXCEPTION 'IIS report document must bind to the exact immutable report contract and source snapshot';
    END IF;
    v_doc_audience := upper(COALESCE(NEW.document_json->'metadata'->>'intended_audience',''));
    v_doc_classification := upper(COALESCE(NEW.document_json->'metadata'->>'classification',''));
    IF v_doc_audience NOT IN ('INTERNAL_REVIEWER','MANAGEMENT')
       OR v_doc_classification NOT IN ('INTERNAL','CONFIDENTIAL','RESTRICTED') THEN
        RAISE EXCEPTION 'IIS-08-03 document assembly permits only internal review or management audiences';
    END IF;
    v_eligible :=
        ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'CASE_LEAD','MANAGE_REPORTS',NEW.created_at)
        OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'CASE_MANAGER','MANAGE_REPORTS',NEW.created_at)
        OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'INVESTIGATOR','MANAGE_REPORTS',NEW.created_at);
    IF NOT COALESCE(v_eligible,FALSE) THEN
        RAISE EXCEPTION 'IIS report document creator must hold an active case-operational MANAGE_REPORTS assignment';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.created_by_user_id) THEN
        RAISE EXCEPTION 'IIS report document creator has an active or unresolved case conflict';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis0803_validate_report_document_insert
    BEFORE INSERT ON ttl_iis_report_documents_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0803_validate_report_document_insert();

CREATE OR REPLACE FUNCTION ttl_iis0803_validate_report_artifact_insert() RETURNS TRIGGER AS $$
DECLARE v_case_status TEXT; v_authority_status TEXT; v_report_status TEXT;
        v_report_audience TEXT; v_report_layer TEXT; v_report_classification TEXT;
        v_report_contract_hash TEXT; v_report_snapshot_hash TEXT;
        v_doc_hash TEXT; v_doc_contract_hash TEXT; v_doc_snapshot_hash TEXT;
        v_eligible BOOLEAN;
BEGIN
    SELECT status, authority_status INTO v_case_status, v_authority_status
      FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    IF v_authority_status IS DISTINCT FROM 'AUTHORIZED'
       OR COALESCE(upper(v_case_status),'') IN ('CLOSED','RESOLVED','CANCELLED') THEN
        RAISE EXCEPTION 'IIS report artifact rendering requires an authorized active case';
    END IF;
    SELECT workflow_status, audience, disclosure_layer, classification, contract_hash, source_snapshot_sha256
      INTO v_report_status, v_report_audience, v_report_layer, v_report_classification,
           v_report_contract_hash, v_report_snapshot_hash
      FROM ttl_iis_report_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND report_id=NEW.report_id AND version_number=NEW.version_number;
    IF v_report_status IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'IIS-08-03 renders an internal review PDF only from a DRAFT report version';
    END IF;
    IF v_report_audience NOT IN ('INTERNAL_REVIEWER','MANAGEMENT')
       OR NEW.audience IS DISTINCT FROM v_report_audience
       OR NEW.disclosure_layer IS DISTINCT FROM v_report_layer
       OR NEW.classification IS DISTINCT FROM v_report_classification THEN
        RAISE EXCEPTION 'IIS report artifact audience/disclosure metadata does not match the internal report contract';
    END IF;
    SELECT document_sha256, contract_hash, source_snapshot_sha256
      INTO v_doc_hash, v_doc_contract_hash, v_doc_snapshot_hash
      FROM ttl_iis_report_documents_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND report_id=NEW.report_id AND version_number=NEW.version_number AND document_id=NEW.document_id;
    IF v_doc_hash IS NULL
       OR v_doc_hash IS DISTINCT FROM NEW.document_sha256
       OR v_doc_contract_hash IS DISTINCT FROM NEW.contract_hash
       OR v_doc_snapshot_hash IS DISTINCT FROM NEW.source_snapshot_sha256
       OR v_report_contract_hash IS DISTINCT FROM NEW.contract_hash
       OR v_report_snapshot_hash IS DISTINCT FROM NEW.source_snapshot_sha256 THEN
        RAISE EXCEPTION 'IIS PDF artifact must bind to the exact assembled document, report contract and source snapshot';
    END IF;
    v_eligible :=
        ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'CASE_LEAD','MANAGE_REPORTS',NEW.rendered_at)
        OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'CASE_MANAGER','MANAGE_REPORTS',NEW.rendered_at)
        OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'INVESTIGATOR','MANAGE_REPORTS',NEW.rendered_at);
    IF NOT COALESCE(v_eligible,FALSE) THEN
        RAISE EXCEPTION 'IIS PDF renderer actor must hold an active case-operational MANAGE_REPORTS assignment';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.created_by_user_id) THEN
        RAISE EXCEPTION 'IIS PDF renderer actor has an active or unresolved case conflict';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis0803_validate_report_artifact_insert
    BEFORE INSERT ON ttl_iis_report_artifacts_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0803_validate_report_artifact_insert();

-- Immutable document and artifact records. Content corrections require a new report version.
CREATE OR REPLACE FUNCTION ttl_iis0803_append_only_guard() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS-08-03 report documents and rendered artifacts are append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis0803_document_append_only
    BEFORE UPDATE OR DELETE ON ttl_iis_report_documents_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0803_append_only_guard();
CREATE TRIGGER trg_iis0803_artifact_append_only
    BEFORE UPDATE OR DELETE ON ttl_iis_report_artifacts_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0803_append_only_guard();

-- A report cannot be submitted for independent review without one exact immutable document and PDF.
CREATE OR REPLACE FUNCTION ttl_iis0803_report_submit_artifact_guard() RETURNS TRIGGER AS $$
BEGIN
    IF OLD.workflow_status='DRAFT' AND NEW.workflow_status='SUBMITTED' THEN
        IF NOT EXISTS (
            SELECT 1 FROM ttl_iis_report_documents_v2 d
            JOIN ttl_iis_report_artifacts_v2 a
              ON a.workspace_id=d.workspace_id AND a.investigation_id=d.investigation_id
             AND a.report_id=d.report_id AND a.version_number=d.version_number
             AND a.document_id=d.document_id
            WHERE d.workspace_id=NEW.workspace_id AND d.investigation_id=NEW.investigation_id
              AND d.report_id=NEW.report_id AND d.version_number=NEW.version_number
              AND d.contract_hash=NEW.contract_hash
              AND d.source_snapshot_sha256=NEW.source_snapshot_sha256
              AND a.document_sha256=d.document_sha256
              AND a.contract_hash=NEW.contract_hash
              AND a.source_snapshot_sha256=NEW.source_snapshot_sha256
              AND a.artifact_status='INTERNAL_REVIEW_COPY'
        ) THEN
            RAISE EXCEPTION 'IIS report submission requires an assembled document and verified internal PDF artifact bound to the exact report contract';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis0803_report_submit_artifact_guard
    BEFORE UPDATE OF workflow_status ON ttl_iis_report_versions_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0803_report_submit_artifact_guard();

-- Pair each document/artifact insert with the exact case event in the same transaction.
CREATE OR REPLACE FUNCTION ttl_iis0803_report_event_pair_guard() RETURNS TRIGGER AS $$
DECLARE v_event_type TEXT; v_id TEXT; v_hash TEXT; v_payload_hash TEXT;
BEGIN
    IF TG_TABLE_NAME='ttl_iis_report_documents_v2' THEN
        v_event_type := 'INVESTIGATION_REPORT_DOCUMENT_ASSEMBLED';
        v_id := NEW.document_id;
        v_hash := NEW.document_sha256;
        v_payload_hash := NEW.document_sha256;
    ELSE
        v_event_type := 'INVESTIGATION_REPORT_ARTIFACT_RENDERED';
        v_id := NEW.artifact_id;
        v_hash := NEW.content_sha256;
        v_payload_hash := NEW.document_sha256;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM ttl_investigation_events_v2 e
         WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
           AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
           AND e.event_type=v_event_type AND e.actor_id=NEW.created_by_user_id
           AND e.payload_json->>'report_id'=NEW.report_id
           AND (e.payload_json->>'version_number')::integer=NEW.version_number
           AND e.payload_json->>'document_id'=CASE WHEN TG_TABLE_NAME='ttl_iis_report_documents_v2' THEN NEW.document_id ELSE NEW.document_id END
           AND e.payload_json->>'document_sha256'=v_payload_hash
           AND e.payload_json->>'contract_hash'=NEW.contract_hash
           AND e.payload_json->>'source_snapshot_sha256'=NEW.source_snapshot_sha256
           AND e.payload_json->>'idempotency_key'=NEW.idempotency_key
           AND (
                TG_TABLE_NAME='ttl_iis_report_documents_v2'
                OR (e.payload_json->>'artifact_id'=NEW.artifact_id
                    AND e.payload_json->>'content_sha256'=NEW.content_sha256
                    AND e.payload_json->>'artifact_status'='INTERNAL_REVIEW_COPY')
           )
    ) THEN
        RAISE EXCEPTION 'IIS-08-03 document/artifact insert must be paired with its exact append-only case event';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER trg_iis0803_document_event_pair
    AFTER INSERT ON ttl_iis_report_documents_v2 DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0803_report_event_pair_guard();
CREATE CONSTRAINT TRIGGER trg_iis0803_artifact_event_pair
    AFTER INSERT ON ttl_iis_report_artifacts_v2 DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0803_report_event_pair_guard();

COMMIT;
