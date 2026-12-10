-- TTL IIS V2 — IIS-08-05: governed audience disclosure projections and field redaction.
-- Migration 015 is additive, transaction-wrapped and operator-applied in Neon.
-- Projections are immutable internal records, not publication or distribution permissions.
BEGIN;
SET LOCAL search_path TO public;

DO $$
BEGIN
    IF to_regclass('public.ttl_investigation_cases_v2') IS NULL
       OR to_regclass('public.ttl_investigation_events_v2') IS NULL
       OR to_regclass('public.ttl_iis_case_access_v2') IS NULL
       OR to_regclass('public.ttl_iis_report_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_report_documents_v2') IS NULL
       OR to_regclass('public.ttl_iis_report_artifacts_v2') IS NULL
       OR to_regclass('public.ttl_iis_report_generation_runs_v2') IS NULL THEN
        RAISE EXCEPTION 'IIS-08-05 prerequisites missing; require IIS-08-02/03/04 migrations 012/013/014';
    END IF;
    IF to_regclass('public.ttl_iis_report_disclosures_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'IIS-08-05 target table already exists; inspect IIS08_05_NEON_POSTCHECK.sql before taking further action';
    END IF;
    IF to_regprocedure('public.ttl_iis07_assignment_eligible(integer,text,character varying,character varying,character varying,character varying,timestamp with time zone)') IS NULL
       OR to_regprocedure('public.ttl_iis07_has_active_conflict(integer,text,character varying)') IS NULL THEN
        RAISE EXCEPTION 'Required IIS-07 assignment eligibility or conflict guard is missing';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_versions_v2' AND column_name='workflow_status' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_documents_v2' AND column_name='document_json' AND data_type='jsonb')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_generation_runs_v2' AND column_name='document_sha256' AND data_type='character')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_investigation_events_v2' AND column_name='event_hash' AND data_type='character') THEN
        RAISE EXCEPTION 'IIS-08-05 prerequisite report/document/generation/event columns differ from the reviewed release baseline';
    END IF;
END $$;

CREATE TABLE ttl_iis_report_disclosures_v2 (
    disclosure_id TEXT NOT NULL,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    report_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    document_id TEXT NOT NULL,
    disclosure_layer VARCHAR(40) NOT NULL,
    recipient_class VARCHAR(32) NOT NULL,
    projection_status VARCHAR(40) NOT NULL,
    projection_json JSONB NOT NULL,
    projection_sha256 CHAR(64) NOT NULL,
    redaction_count INTEGER NOT NULL DEFAULT 0,
    redaction_manifest_json JSONB NOT NULL,
    redaction_manifest_sha256 CHAR(64) NOT NULL,
    policy_snapshot_json JSONB NOT NULL,
    policy_sha256 CHAR(64) NOT NULL,
    document_sha256 CHAR(64) NOT NULL,
    contract_hash CHAR(64) NOT NULL,
    source_snapshot_sha256 CHAR(64) NOT NULL,
    request_sha256 CHAR(64) NOT NULL,
    rationale TEXT NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_by_assignment_id VARCHAR(256) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    disclosure_event_id VARCHAR(256) NOT NULL,
    disclosure_event_hash CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),

    CONSTRAINT pk_iis0805_report_disclosure PRIMARY KEY (workspace_id, investigation_id, disclosure_id),
    CONSTRAINT uq_iis0805_disclosure_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT uq_iis0805_disclosure_event UNIQUE (disclosure_event_id),
    CONSTRAINT fk_iis0805_disclosure_report_version FOREIGN KEY
        (workspace_id, investigation_id, report_id, version_number)
        REFERENCES ttl_iis_report_versions_v2(workspace_id, investigation_id, report_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0805_disclosure_document FOREIGN KEY
        (workspace_id, investigation_id, report_id, version_number, document_id)
        REFERENCES ttl_iis_report_documents_v2(workspace_id, investigation_id, report_id, version_number, document_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0805_disclosure_generation FOREIGN KEY
        (workspace_id, investigation_id, report_id, version_number)
        REFERENCES ttl_iis_report_generation_runs_v2(workspace_id, investigation_id, report_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0805_disclosure_assignment FOREIGN KEY (created_by_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis0805_disclosure_layer CHECK
        (disclosure_layer IN ('EXECUTIVE_SUMMARY','INVESTIGATIVE_ASSESSMENT','DETAILED_WORKPAPERS')),
    CONSTRAINT ck_iis0805_disclosure_recipient CHECK
        (recipient_class IN ('INTERNAL_REVIEWER','MANAGEMENT','ALLOCATOR')),
    CONSTRAINT ck_iis0805_disclosure_matrix CHECK
        (disclosure_layer <> 'DETAILED_WORKPAPERS' OR recipient_class='INTERNAL_REVIEWER'),
    CONSTRAINT ck_iis0805_disclosure_status CHECK (projection_status='PROJECTION_CREATED_NOT_PUBLISHED'),
    CONSTRAINT ck_iis0805_disclosure_projection CHECK
        (jsonb_typeof(projection_json)='object'
         AND projection_json->>'schema_version'='1.0'
         AND projection_json->>'disclosure_id'=disclosure_id
         AND projection_json->>'disclosure_layer'=disclosure_layer
         AND projection_json->>'recipient_class'=recipient_class
         AND projection_json->>'projection_status'='PROJECTION_CREATED_NOT_PUBLISHED'
         AND projection_json->>'publication_authorized'='false'
         AND jsonb_typeof(projection_json->'sections')='array'),
    CONSTRAINT ck_iis0805_disclosure_redactions CHECK
        (jsonb_typeof(redaction_manifest_json)='object'
         AND jsonb_typeof(redaction_manifest_json->'entries')='array'
         AND (redaction_manifest_json->>'redaction_count')::integer=redaction_count
         AND redaction_count BETWEEN 0 AND 5000),
    CONSTRAINT ck_iis0805_disclosure_policy CHECK
        (jsonb_typeof(policy_snapshot_json)='object'
         AND policy_snapshot_json->>'policy_id'='IIS_REPORT_DISCLOSURE_POLICY'
         AND policy_snapshot_json->>'publication_authorized'='false'
         AND policy_snapshot_json->>'external_distribution_supported'='false'),
    CONSTRAINT ck_iis0805_disclosure_hashes CHECK
        (projection_sha256 ~ '^[0-9a-f]{64}$'
         AND redaction_manifest_sha256 ~ '^[0-9a-f]{64}$'
         AND policy_sha256 ~ '^[0-9a-f]{64}$'
         AND document_sha256 ~ '^[0-9a-f]{64}$'
         AND contract_hash ~ '^[0-9a-f]{64}$'
         AND source_snapshot_sha256 ~ '^[0-9a-f]{64}$'
         AND request_sha256 ~ '^[0-9a-f]{64}$'
         AND disclosure_event_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis0805_disclosure_rationale CHECK (char_length(btrim(rationale)) BETWEEN 16 AND 2000),
    CONSTRAINT ck_iis0805_disclosure_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256),
    CONSTRAINT ck_iis0805_disclosure_identity CHECK
        (disclosure_id LIKE 'IIS-RPT-DISC-%' AND disclosure_event_id LIKE 'iis-event:%')
);

CREATE INDEX ix_iis0805_disclosure_case_time
    ON ttl_iis_report_disclosures_v2(workspace_id, investigation_id, created_at DESC);
CREATE INDEX ix_iis0805_disclosure_report_version
    ON ttl_iis_report_disclosures_v2(workspace_id, investigation_id, report_id, version_number, created_at DESC);

CREATE OR REPLACE FUNCTION ttl_iis0805_validate_disclosure_insert() RETURNS TRIGGER AS $$
DECLARE
    v_authority_status TEXT;
    v_workflow_status TEXT;
    v_report_audience TEXT;
    v_contract_hash TEXT;
    v_snapshot_hash TEXT;
    v_document_hash TEXT;
    v_document_contract_hash TEXT;
    v_document_snapshot_hash TEXT;
    v_generation_document_id TEXT;
    v_generation_document_hash TEXT;
    v_generation_contract_hash TEXT;
    v_generation_snapshot_hash TEXT;
    v_eligible BOOLEAN;
BEGIN
    SELECT c.authority_status INTO v_authority_status
      FROM ttl_investigation_cases_v2 c
     WHERE c.workspace_id=NEW.workspace_id AND c.investigation_id=NEW.investigation_id;
    IF v_authority_status IS DISTINCT FROM 'AUTHORIZED' THEN
        RAISE EXCEPTION 'IIS disclosure projection requires a formally authorized investigation';
    END IF;

    SELECT v.workflow_status, v.audience, v.contract_hash, v.source_snapshot_sha256
      INTO v_workflow_status, v_report_audience, v_contract_hash, v_snapshot_hash
      FROM ttl_iis_report_versions_v2 v
     WHERE v.workspace_id=NEW.workspace_id AND v.investigation_id=NEW.investigation_id
       AND v.report_id=NEW.report_id AND v.version_number=NEW.version_number;
    IF v_workflow_status IS DISTINCT FROM 'APPROVED' THEN
        RAISE EXCEPTION 'IIS audience disclosure requires an internally APPROVED immutable report version';
    END IF;
    IF v_report_audience NOT IN ('INTERNAL_REVIEWER','MANAGEMENT') THEN
        RAISE EXCEPTION 'IIS-08-05 may project only from an internal reviewer or management source report';
    END IF;
    IF v_contract_hash IS DISTINCT FROM NEW.contract_hash OR v_snapshot_hash IS DISTINCT FROM NEW.source_snapshot_sha256 THEN
        RAISE EXCEPTION 'IIS disclosure must bind to the exact approved report contract and source snapshot';
    END IF;

    SELECT d.document_sha256, d.contract_hash, d.source_snapshot_sha256
      INTO v_document_hash, v_document_contract_hash, v_document_snapshot_hash
      FROM ttl_iis_report_documents_v2 d
     WHERE d.workspace_id=NEW.workspace_id AND d.investigation_id=NEW.investigation_id
       AND d.report_id=NEW.report_id AND d.version_number=NEW.version_number AND d.document_id=NEW.document_id;
    IF v_document_hash IS DISTINCT FROM NEW.document_sha256
       OR v_document_contract_hash IS DISTINCT FROM NEW.contract_hash
       OR v_document_snapshot_hash IS DISTINCT FROM NEW.source_snapshot_sha256 THEN
        RAISE EXCEPTION 'IIS disclosure must reference the exact IIS-08-03 immutable report document';
    END IF;

    SELECT g.document_id, g.document_sha256, g.report_contract_hash, g.source_snapshot_sha256
      INTO v_generation_document_id, v_generation_document_hash, v_generation_contract_hash, v_generation_snapshot_hash
      FROM ttl_iis_report_generation_runs_v2 g
     WHERE g.workspace_id=NEW.workspace_id AND g.investigation_id=NEW.investigation_id
       AND g.report_id=NEW.report_id AND g.version_number=NEW.version_number;
    IF v_generation_document_id IS DISTINCT FROM NEW.document_id
       OR v_generation_document_hash IS DISTINCT FROM NEW.document_sha256
       OR v_generation_contract_hash IS DISTINCT FROM NEW.contract_hash
       OR v_generation_snapshot_hash IS DISTINCT FROM NEW.source_snapshot_sha256 THEN
        RAISE EXCEPTION 'IIS disclosure must reference the exact IIS-08-04 generation-run record';
    END IF;

    IF NEW.recipient_class='ALLOCATOR' AND (
        NEW.projection_json::text ~* '(canonical_id|source_snapshot_ref|content_sha256|source_snapshot_sha256|contract_hash|document_sha256|workspace_id|workspace_ref|generated_by|hypothesis|workpaper|remediation_comment|raw_payload|provider_name|counterparty_name|account_number)'
    ) THEN
        RAISE EXCEPTION 'Allocator projection contains a restricted identity, source metadata or internal field';
    END IF;
    IF NEW.projection_json->>'publication_authorized' IS DISTINCT FROM 'false'
       OR NEW.projection_json->>'publication_status' IS NOT NULL THEN
        RAISE EXCEPTION 'IIS disclosure projection cannot grant publication or distribution authority';
    END IF;

    v_eligible :=
        ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'CASE_LEAD','MANAGE_REPORTS',NEW.created_at)
        OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'CASE_MANAGER','MANAGE_REPORTS',NEW.created_at)
        OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'INVESTIGATOR','MANAGE_REPORTS',NEW.created_at);
    IF NOT COALESCE(v_eligible,FALSE) THEN
        RAISE EXCEPTION 'IIS disclosure creator must hold an eligible case-operational MANAGE_REPORTS assignment';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.created_by_user_id) THEN
        RAISE EXCEPTION 'IIS disclosure creator has an active or unresolved case conflict';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis0805_validate_disclosure_insert
    BEFORE INSERT ON ttl_iis_report_disclosures_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0805_validate_disclosure_insert();

CREATE OR REPLACE FUNCTION ttl_iis0805_disclosure_append_only() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS report disclosure projections and redaction histories are immutable and append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis0805_disclosure_no_update
    BEFORE UPDATE ON ttl_iis_report_disclosures_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0805_disclosure_append_only();
CREATE TRIGGER trg_iis0805_disclosure_no_delete
    BEFORE DELETE ON ttl_iis_report_disclosures_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0805_disclosure_append_only();

CREATE OR REPLACE FUNCTION ttl_iis0805_disclosure_event_pair_guard() RETURNS TRIGGER AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM ttl_investigation_events_v2 e
         WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
           AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
           AND e.event_type='INVESTIGATION_REPORT_DISCLOSURE_PROJECTED'
           AND e.actor_id=NEW.created_by_user_id
           AND e.event_id=NEW.disclosure_event_id AND e.event_hash=NEW.disclosure_event_hash
           AND e.payload_json->>'disclosure_id'=NEW.disclosure_id
           AND e.payload_json->>'report_id'=NEW.report_id
           AND (e.payload_json->>'version_number')::integer=NEW.version_number
           AND e.payload_json->>'document_id'=NEW.document_id
           AND e.payload_json->>'document_sha256'=NEW.document_sha256
           AND e.payload_json->>'contract_hash'=NEW.contract_hash
           AND e.payload_json->>'source_snapshot_sha256'=NEW.source_snapshot_sha256
           AND e.payload_json->>'disclosure_layer'=NEW.disclosure_layer
           AND e.payload_json->>'recipient_class'=NEW.recipient_class
           AND e.payload_json->>'projection_sha256'=NEW.projection_sha256
           AND e.payload_json->>'redaction_manifest_sha256'=NEW.redaction_manifest_sha256
           AND e.payload_json->>'policy_sha256'=NEW.policy_sha256
           AND (e.payload_json->>'redaction_count')::integer=NEW.redaction_count
           AND e.payload_json->>'idempotency_key'=NEW.idempotency_key
           AND e.payload_json->>'publication_authorized'='false'
    ) THEN
        RAISE EXCEPTION 'IIS disclosure insert must be paired with its exact append-only case event';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER trg_iis0805_disclosure_event_pair
    AFTER INSERT ON ttl_iis_report_disclosures_v2 DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION ttl_iis0805_disclosure_event_pair_guard();

COMMIT;
