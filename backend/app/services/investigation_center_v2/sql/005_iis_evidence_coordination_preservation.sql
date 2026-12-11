-- TTL IIS V2 — IIS-04 Evidence Coordination and Preservation
-- PostgreSQL / Neon. Additive migration. Requires IIS-01 SQL 002, IIS-02 SQL 003 and IIS-03 SQL 004.
-- Evidence Registry remains canonical; this migration stores investigation-specific references only.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.ttl_investigation_cases_v2') IS NULL
       OR to_regclass('public.ttl_investigation_events_v2') IS NULL
       OR to_regclass('public.ttl_iis_mandates_v2') IS NULL
       OR to_regclass('public.ttl_iis_scope_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_questions_v2') IS NULL
       OR to_regclass('public.ttl_iis_hypotheses_v2') IS NULL
       OR to_regclass('public.ttl_iis_workplans_v2') IS NULL
       OR to_regclass('public.v2_evidence_registry') IS NULL
       OR to_regclass('public.iec_institutional_profiles') IS NULL
       OR to_regclass('public.iec_institutional_system_connections') IS NULL
       OR to_regclass('public.iec_authorization_grants') IS NULL THEN
        RAISE EXCEPTION 'IIS-04 prerequisites are incomplete; run IIS04_NEON_PREFLIGHT.sql';
    END IF;
END $$;

-- Requirement definition is investigation-owned and bound to exact approved mandate/scope versions.
CREATE TABLE IF NOT EXISTS ttl_iis_evidence_requirements_v2 (
    evidence_requirement_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    requirement_code VARCHAR(48) NOT NULL,
    title VARCHAR(240) NOT NULL,
    purpose TEXT NOT NULL,
    evidence_family VARCHAR(96) NOT NULL,
    record_types_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    required_fields_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    scope_json JSONB NOT NULL,
    question_id TEXT,
    hypothesis_id TEXT,
    claim_requirement_ref TEXT,
    minimum_coverage_ratio NUMERIC(6,5) NOT NULL DEFAULT 1.00000,
    minimum_independent_sources INTEGER NOT NULL DEFAULT 1,
    independence_expectation VARCHAR(256) NOT NULL DEFAULT 'NOT_SPECIFIED',
    limitations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    next_action TEXT NOT NULL,
    coordination_status VARCHAR(24) NOT NULL DEFAULT 'OPEN',
    assessment_status VARCHAR(24) NOT NULL DEFAULT 'NOT_ASSESSED',
    assessment_rationale TEXT,
    assessed_by_user_id VARCHAR(128),
    assessed_at TIMESTAMPTZ,
    request_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_evidence_requirement_case_identity UNIQUE (workspace_id, investigation_id, evidence_requirement_id),
    CONSTRAINT uq_iis_evidence_requirement_code UNIQUE (workspace_id, investigation_id, scope_version_id, requirement_code),
    CONSTRAINT uq_iis_evidence_requirement_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis_evidence_requirement_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_evidence_requirement_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_evidence_requirement_question FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, question_id)
        REFERENCES ttl_iis_questions_v2(workspace_id, investigation_id, scope_version_id, question_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_evidence_requirement_hypothesis FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, hypothesis_id)
        REFERENCES ttl_iis_hypotheses_v2(workspace_id, investigation_id, scope_version_id, hypothesis_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_evidence_requirement_link_anchor CHECK
        (question_id IS NOT NULL OR hypothesis_id IS NOT NULL OR claim_requirement_ref IS NOT NULL),
    CONSTRAINT ck_iis_evidence_requirement_coverage CHECK
        (minimum_coverage_ratio >= 0 AND minimum_coverage_ratio <= 1 AND minimum_independent_sources BETWEEN 1 AND 100),
    CONSTRAINT ck_iis_evidence_requirement_coordination CHECK
        (coordination_status IN ('OPEN','REQUESTED','EVIDENCE_LINKED','PARTIAL','UNAVAILABLE','NOT_REQUIRED','CANCELLED')),
    CONSTRAINT ck_iis_evidence_requirement_assessment CHECK
        (assessment_status IN ('NOT_ASSESSED','MET','PARTIALLY_MET','NOT_MET','INCONCLUSIVE','NOT_REQUIRED')),
    CONSTRAINT ck_iis_evidence_requirement_hash CHECK (request_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_evidence_requirement_json CHECK
        (jsonb_typeof(record_types_json)='array' AND jsonb_typeof(required_fields_json)='array'
         AND jsonb_typeof(scope_json)='object' AND jsonb_typeof(limitations_json)='array')
);
CREATE INDEX IF NOT EXISTS ix_iis_evidence_requirements_case_scope
    ON ttl_iis_evidence_requirements_v2(workspace_id, investigation_id, scope_version_id, coordination_status, created_at);
CREATE INDEX IF NOT EXISTS ix_iis_evidence_requirements_question
    ON ttl_iis_evidence_requirements_v2(workspace_id, investigation_id, question_id) WHERE question_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_iis_evidence_requirements_hypothesis
    ON ttl_iis_evidence_requirements_v2(workspace_id, investigation_id, hypothesis_id) WHERE hypothesis_id IS NOT NULL;

-- Derived-artifact registration requests are not Registry writes. They preserve a reviewed request
-- until a separately authorized Registry registration workflow produces a canonical Registry ID.
CREATE TABLE IF NOT EXISTS ttl_iis_derived_artifact_requests_v2 (
    derived_request_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    artifact_type VARCHAR(96) NOT NULL,
    title VARCHAR(240) NOT NULL,
    producer VARCHAR(200) NOT NULL,
    producer_version VARCHAR(96) NOT NULL,
    methodology_name VARCHAR(200) NOT NULL,
    methodology_version VARCHAR(96) NOT NULL,
    input_evidence_link_ids_json JSONB NOT NULL,
    limitations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    access_policy_json JSONB NOT NULL,
    rationale TEXT NOT NULL,
    request_payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    request_status VARCHAR(24) NOT NULL DEFAULT 'DRAFT',
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    approved_by_user_id VARCHAR(128),
    approved_at TIMESTAMPTZ,
    approval_rationale TEXT,
    canonical_evidence_id TEXT,
    evidence_version INTEGER,
    evidence_hash CHAR(64),
    registry_linked_at TIMESTAMPTZ,
    reconciled_by_user_id VARCHAR(128),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_derived_request_case_identity UNIQUE (workspace_id, investigation_id, derived_request_id),
    CONSTRAINT uq_iis_derived_request_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis_derived_request_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_derived_request_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_derived_request_status CHECK
        (request_status IN ('DRAFT','READY_FOR_REGISTRY','REGISTERED','REJECTED','FAILED')),
    CONSTRAINT ck_iis_derived_request_hash CHECK (request_payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_derived_request_json CHECK
        (jsonb_typeof(input_evidence_link_ids_json)='array' AND jsonb_typeof(limitations_json)='array'
         AND jsonb_typeof(access_policy_json)='object'),
    CONSTRAINT ck_iis_derived_request_registry_receipt CHECK
        ((request_status='REGISTERED' AND canonical_evidence_id IS NOT NULL AND evidence_version IS NOT NULL AND evidence_hash IS NOT NULL)
         OR (request_status<>'REGISTERED' AND canonical_evidence_id IS NULL AND evidence_version IS NULL AND evidence_hash IS NULL))
);
CREATE INDEX IF NOT EXISTS ix_iis_derived_requests_case_status
    ON ttl_iis_derived_artifact_requests_v2(workspace_id, investigation_id, request_status, created_at DESC);

-- Investigation-specific evidence reference. Registry identity/version/hash remain canonical in Registry.
-- The JSON snapshot is deliberately limited to Registry identity/provider/source-context/provenance references;
-- canonical source payloads and original artifacts are not copied into IIS.
CREATE TABLE IF NOT EXISTS ttl_iis_evidence_links_v2 (
    evidence_link_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    evidence_requirement_id TEXT,
    derived_request_id TEXT,
    canonical_evidence_id TEXT NOT NULL,
    evidence_version INTEGER NOT NULL,
    evidence_type VARCHAR(96) NOT NULL,
    evidence_hash CHAR(64) NOT NULL,
    registry_lifecycle VARCHAR(48) NOT NULL,
    registry_identity_snapshot_json JSONB NOT NULL,
    relationship_type VARCHAR(32) NOT NULL,
    target_type VARCHAR(32) NOT NULL,
    target_id TEXT,
    independence_status VARCHAR(24) NOT NULL DEFAULT 'NOT_ASSESSED',
    independence_basis TEXT,
    dependency_group VARCHAR(256),
    relevance_rationale TEXT NOT NULL,
    linked_by_user_id VARCHAR(128) NOT NULL,
    linked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_evidence_link_case_identity UNIQUE (workspace_id, investigation_id, evidence_link_id),
    CONSTRAINT fk_iis_evidence_link_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_evidence_link_requirement FOREIGN KEY (workspace_id, investigation_id, evidence_requirement_id)
        REFERENCES ttl_iis_evidence_requirements_v2(workspace_id, investigation_id, evidence_requirement_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_evidence_link_derived_request FOREIGN KEY (workspace_id, investigation_id, derived_request_id)
        REFERENCES ttl_iis_derived_artifact_requests_v2(workspace_id, investigation_id, derived_request_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_evidence_link_owner CHECK
        ((evidence_requirement_id IS NOT NULL AND derived_request_id IS NULL)
         OR (evidence_requirement_id IS NULL AND derived_request_id IS NOT NULL)),
    CONSTRAINT ck_iis_evidence_link_identity CHECK
        (evidence_version > 0 AND evidence_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_evidence_link_relationship CHECK
        (relationship_type IN ('REQUIRED_FOR','RELEVANT_TO','SUPPORTS','CONTRADICTS','DERIVED_FROM','LIMITS','CORROBORATES','SUPERSEDES')),
    CONSTRAINT ck_iis_evidence_link_target CHECK
        (target_type IN ('QUESTION','HYPOTHESIS','CLAIM_REQUIREMENT','FINDING','EVIDENCE_REQUIREMENT','CASE')),
    CONSTRAINT ck_iis_evidence_link_independence CHECK
        (independence_status IN ('NOT_ASSESSED','INDEPENDENT','DEPENDENT','SHARED_SOURCE','UNKNOWN')),
    CONSTRAINT ck_iis_evidence_link_snapshot CHECK (jsonb_typeof(registry_identity_snapshot_json)='object')
);
CREATE INDEX IF NOT EXISTS ix_iis_evidence_links_requirement
    ON ttl_iis_evidence_links_v2(workspace_id, investigation_id, evidence_requirement_id, linked_at DESC);
CREATE INDEX IF NOT EXISTS ix_iis_evidence_links_canonical
    ON ttl_iis_evidence_links_v2(workspace_id, canonical_evidence_id, evidence_version);
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_evidence_link_requirement_identity
    ON ttl_iis_evidence_links_v2(workspace_id, investigation_id, evidence_requirement_id,
       canonical_evidence_id, evidence_version, relationship_type, target_type, COALESCE(target_id,''))
    WHERE evidence_requirement_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_evidence_link_derived_identity
    ON ttl_iis_evidence_links_v2(workspace_id, investigation_id, derived_request_id, canonical_evidence_id, evidence_version)
    WHERE derived_request_id IS NOT NULL;

-- IEC coordination intents point to the existing source-contract-driven IEC route.
-- IIS stores no provider credentials, arbitrary source instructions or acquisition engine state.
CREATE TABLE IF NOT EXISTS ttl_iis_evidence_acquisition_requests_v2 (
    acquisition_request_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    evidence_requirement_id TEXT NOT NULL,
    institutional_profile_id VARCHAR(128) NOT NULL,
    system_connection_id VARCHAR(128) NOT NULL,
    iec_method VARCHAR(8) NOT NULL DEFAULT 'POST',
    iec_endpoint_path TEXT NOT NULL,
    iec_request_body_json JSONB NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    correlation_id VARCHAR(128) NOT NULL,
    request_status VARCHAR(24) NOT NULL DEFAULT 'READY_FOR_IEC',
    iec_request_id VARCHAR(256),
    iec_result_id VARCHAR(256),
    registered_evidence_refs_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    registered_source_metric_refs_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    limitations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    result_summary_json JSONB,
    result_hash CHAR(64),
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    submitted_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    reconciled_by_user_id VARCHAR(128),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_acquisition_request_case_identity UNIQUE (workspace_id, investigation_id, acquisition_request_id),
    CONSTRAINT uq_iis_acquisition_request_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis_acquisition_request_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_acquisition_request_requirement FOREIGN KEY
        (workspace_id, investigation_id, evidence_requirement_id)
        REFERENCES ttl_iis_evidence_requirements_v2(workspace_id, investigation_id, evidence_requirement_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_acquisition_request_status CHECK
        (request_status IN ('READY_FOR_IEC','SUBMITTED','COMPLETED','PARTIAL','FAILED','CANCELLED')),
    CONSTRAINT ck_iis_acquisition_request_method CHECK (iec_method='POST'),
    CONSTRAINT ck_iis_acquisition_request_json CHECK
        (jsonb_typeof(iec_request_body_json)='object' AND jsonb_typeof(registered_evidence_refs_json)='array'
         AND jsonb_typeof(registered_source_metric_refs_json)='array' AND jsonb_typeof(limitations_json)='array'),
    CONSTRAINT ck_iis_acquisition_request_result_hash CHECK
        (result_hash IS NULL OR result_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_iis_acquisition_requests_case_status
    ON ttl_iis_evidence_acquisition_requests_v2(workspace_id, investigation_id, request_status, created_at DESC);

-- Preservation/handling records are IIS instructions and attestations; they do not mutate Registry lifecycle.
CREATE TABLE IF NOT EXISTS ttl_iis_preservation_records_v2 (
    preservation_record_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    evidence_link_id TEXT NOT NULL,
    canonical_evidence_id TEXT NOT NULL,
    evidence_version INTEGER NOT NULL,
    canonical_evidence_hash CHAR(64) NOT NULL,
    action_type VARCHAR(32) NOT NULL,
    reason TEXT NOT NULL,
    handling_instruction TEXT NOT NULL,
    restricted_access_requirements_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    transfer_from TEXT,
    transfer_to TEXT,
    transfer_occurred_at TIMESTAMPTZ,
    integrity_status VARCHAR(24) NOT NULL DEFAULT 'NOT_ASSESSED',
    integrity_hash CHAR(64),
    record_status VARCHAR(24) NOT NULL DEFAULT 'REQUESTED',
    action_detail TEXT,
    idempotency_key VARCHAR(256) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    verified_by_user_id VARCHAR(128),
    verified_at TIMESTAMPTZ,
    released_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_preservation_case_identity UNIQUE (workspace_id, investigation_id, preservation_record_id),
    CONSTRAINT uq_iis_preservation_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis_preservation_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_preservation_evidence_link FOREIGN KEY (workspace_id, investigation_id, evidence_link_id)
        REFERENCES ttl_iis_evidence_links_v2(workspace_id, investigation_id, evidence_link_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_preservation_version CHECK (evidence_version > 0),
    CONSTRAINT ck_iis_preservation_hash CHECK (canonical_evidence_hash ~ '^[0-9a-f]{64}$'
        AND (integrity_hash IS NULL OR integrity_hash ~ '^[0-9a-f]{64}$')),
    CONSTRAINT ck_iis_preservation_action CHECK
        (action_type IN ('PRESERVATION_INSTRUCTION','ACCESS_RESTRICTION','COPY_VERIFICATION','CUSTODY_TRANSFER','RETENTION_REVIEW','HOLD_RELEASE')),
    CONSTRAINT ck_iis_preservation_state CHECK
        (record_status IN ('REQUESTED','RECORDED','VERIFIED','NOT_APPLIED','RELEASED')),
    CONSTRAINT ck_iis_preservation_integrity CHECK
        (integrity_status IN ('NOT_ASSESSED','MATCHED','MISMATCHED','NOT_APPLICABLE','UNCONFIRMED')),
    CONSTRAINT ck_iis_preservation_json CHECK (jsonb_typeof(restricted_access_requirements_json)='array')
);
CREATE INDEX IF NOT EXISTS ix_iis_preservation_evidence_history
    ON ttl_iis_preservation_records_v2(workspace_id, investigation_id, canonical_evidence_id, evidence_version, created_at DESC);

-- Composite tenant/case uniqueness supports downstream workspace-safe references.
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_evidence_requirement_scope_ref
    ON ttl_iis_evidence_requirements_v2(workspace_id, investigation_id, evidence_requirement_id, scope_version_id);

-- Immutable requirement definition; status/assessment/next-action fields remain workflow mutable.
CREATE OR REPLACE FUNCTION ttl_iis_guard_evidence_requirement_payload()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.evidence_requirement_id IS DISTINCT FROM OLD.evidence_requirement_id
       OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.investigation_id IS DISTINCT FROM OLD.investigation_id
       OR NEW.mandate_id IS DISTINCT FROM OLD.mandate_id
       OR NEW.mandate_version IS DISTINCT FROM OLD.mandate_version
       OR NEW.scope_version_id IS DISTINCT FROM OLD.scope_version_id
       OR NEW.scope_version_number IS DISTINCT FROM OLD.scope_version_number
       OR NEW.requirement_code IS DISTINCT FROM OLD.requirement_code
       OR NEW.title IS DISTINCT FROM OLD.title
       OR NEW.purpose IS DISTINCT FROM OLD.purpose
       OR NEW.evidence_family IS DISTINCT FROM OLD.evidence_family
       OR NEW.record_types_json IS DISTINCT FROM OLD.record_types_json
       OR NEW.required_fields_json IS DISTINCT FROM OLD.required_fields_json
       OR NEW.scope_json IS DISTINCT FROM OLD.scope_json
       OR NEW.question_id IS DISTINCT FROM OLD.question_id
       OR NEW.hypothesis_id IS DISTINCT FROM OLD.hypothesis_id
       OR NEW.claim_requirement_ref IS DISTINCT FROM OLD.claim_requirement_ref
       OR NEW.minimum_coverage_ratio IS DISTINCT FROM OLD.minimum_coverage_ratio
       OR NEW.minimum_independent_sources IS DISTINCT FROM OLD.minimum_independent_sources
       OR NEW.independence_expectation IS DISTINCT FROM OLD.independence_expectation
       OR NEW.request_hash IS DISTINCT FROM OLD.request_hash
       OR NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'IIS evidence requirement definition is immutable; create a new requirement/version';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_iis_evidence_requirement_payload_immutable ON ttl_iis_evidence_requirements_v2;
CREATE TRIGGER trg_iis_evidence_requirement_payload_immutable
BEFORE UPDATE ON ttl_iis_evidence_requirements_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis_guard_evidence_requirement_payload();

CREATE OR REPLACE FUNCTION ttl_iis_evidence_link_immutable()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS canonical evidence links are append-only; add a superseding relationship instead of modifying/deleting a link';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_iis_evidence_link_immutable_update ON ttl_iis_evidence_links_v2;
CREATE TRIGGER trg_iis_evidence_link_immutable_update BEFORE UPDATE ON ttl_iis_evidence_links_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis_evidence_link_immutable();
DROP TRIGGER IF EXISTS trg_iis_evidence_link_immutable_delete ON ttl_iis_evidence_links_v2;
CREATE TRIGGER trg_iis_evidence_link_immutable_delete BEFORE DELETE ON ttl_iis_evidence_links_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis_evidence_link_immutable();

CREATE OR REPLACE FUNCTION ttl_iis_guard_evidence_acquisition_payload()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.acquisition_request_id IS DISTINCT FROM OLD.acquisition_request_id
       OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.investigation_id IS DISTINCT FROM OLD.investigation_id
       OR NEW.evidence_requirement_id IS DISTINCT FROM OLD.evidence_requirement_id
       OR NEW.institutional_profile_id IS DISTINCT FROM OLD.institutional_profile_id
       OR NEW.system_connection_id IS DISTINCT FROM OLD.system_connection_id
       OR NEW.iec_method IS DISTINCT FROM OLD.iec_method
       OR NEW.iec_endpoint_path IS DISTINCT FROM OLD.iec_endpoint_path
       OR NEW.iec_request_body_json IS DISTINCT FROM OLD.iec_request_body_json
       OR NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
       OR NEW.correlation_id IS DISTINCT FROM OLD.correlation_id
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'IIS IEC coordination request identity is immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_iis_evidence_acquisition_payload_immutable ON ttl_iis_evidence_acquisition_requests_v2;
CREATE TRIGGER trg_iis_evidence_acquisition_payload_immutable
BEFORE UPDATE ON ttl_iis_evidence_acquisition_requests_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis_guard_evidence_acquisition_payload();

CREATE OR REPLACE FUNCTION ttl_iis_guard_preservation_identity()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.preservation_record_id IS DISTINCT FROM OLD.preservation_record_id
       OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.investigation_id IS DISTINCT FROM OLD.investigation_id
       OR NEW.evidence_link_id IS DISTINCT FROM OLD.evidence_link_id
       OR NEW.canonical_evidence_id IS DISTINCT FROM OLD.canonical_evidence_id
       OR NEW.evidence_version IS DISTINCT FROM OLD.evidence_version
       OR NEW.canonical_evidence_hash IS DISTINCT FROM OLD.canonical_evidence_hash
       OR NEW.action_type IS DISTINCT FROM OLD.action_type
       OR NEW.reason IS DISTINCT FROM OLD.reason
       OR NEW.handling_instruction IS DISTINCT FROM OLD.handling_instruction
       OR NEW.restricted_access_requirements_json IS DISTINCT FROM OLD.restricted_access_requirements_json
       OR NEW.transfer_from IS DISTINCT FROM OLD.transfer_from
       OR NEW.transfer_to IS DISTINCT FROM OLD.transfer_to
       OR NEW.transfer_occurred_at IS DISTINCT FROM OLD.transfer_occurred_at
       OR NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'IIS preservation instruction identity is immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_iis_preservation_identity_immutable ON ttl_iis_preservation_records_v2;
CREATE TRIGGER trg_iis_preservation_identity_immutable
BEFORE UPDATE ON ttl_iis_preservation_records_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis_guard_preservation_identity();

CREATE OR REPLACE FUNCTION ttl_iis_guard_derived_request_payload()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.derived_request_id IS DISTINCT FROM OLD.derived_request_id
       OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.investigation_id IS DISTINCT FROM OLD.investigation_id
       OR NEW.mandate_id IS DISTINCT FROM OLD.mandate_id
       OR NEW.mandate_version IS DISTINCT FROM OLD.mandate_version
       OR NEW.scope_version_id IS DISTINCT FROM OLD.scope_version_id
       OR NEW.artifact_type IS DISTINCT FROM OLD.artifact_type
       OR NEW.title IS DISTINCT FROM OLD.title
       OR NEW.producer IS DISTINCT FROM OLD.producer
       OR NEW.producer_version IS DISTINCT FROM OLD.producer_version
       OR NEW.methodology_name IS DISTINCT FROM OLD.methodology_name
       OR NEW.methodology_version IS DISTINCT FROM OLD.methodology_version
       OR NEW.input_evidence_link_ids_json IS DISTINCT FROM OLD.input_evidence_link_ids_json
       OR NEW.limitations_json IS DISTINCT FROM OLD.limitations_json
       OR NEW.access_policy_json IS DISTINCT FROM OLD.access_policy_json
       OR NEW.rationale IS DISTINCT FROM OLD.rationale
       OR NEW.request_payload_hash IS DISTINCT FROM OLD.request_payload_hash
       OR NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'IIS derived artifact registration request payload is immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_iis_derived_request_payload_immutable ON ttl_iis_derived_artifact_requests_v2;
CREATE TRIGGER trg_iis_derived_request_payload_immutable
BEFORE UPDATE ON ttl_iis_derived_artifact_requests_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis_guard_derived_request_payload();

COMMIT;
