-- TTL IIS V2 — IIS-07 Batch 07-02: Finding and Conclusion Persistence Foundation
-- PostgreSQL / Neon. Additive migration 008. Requires IIS SQL 002 through 007.
-- Apply manually in the intended Neon branch after IIS07_NEON_PREFLIGHT.sql passes.
-- This migration does not use Alembic and does not alter legacy IIS compatibility tables.

BEGIN;

-- Force all unqualified DDL/references into the preflighted public schema for
-- this transaction only; do not persistently alter the operator's session.
SET LOCAL search_path TO public;

DO $$
BEGIN
    IF to_regclass('public.ttl_investigation_cases_v2') IS NULL
       OR to_regclass('public.ttl_iis_scope_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_analysis_workpapers_v2') IS NULL THEN
        RAISE EXCEPTION 'IIS-07-02 prerequisites are incomplete; run IIS07_NEON_PREFLIGHT.sql and complete IIS-01 through IIS-06 first';
    END IF;

    IF to_regclass('public.ttl_iis_findings_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_finding_versions_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_finding_evidence_relationships_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_finding_materiality_assessments_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_conclusions_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_conclusion_versions_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_conclusion_finding_refs_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_conclusion_materiality_assessments_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'One or more IIS-07-02 target tables already exist; stop and inspect IIS07_NEON_POSTCHECK.sql before applying or rerunning this migration';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_investigation_cases_v2'
          AND column_name='workspace_id' AND data_type='integer'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_investigation_cases_v2'
          AND column_name='investigation_id' AND data_type='text'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_iis_scope_versions_v2'
          AND column_name='workspace_id' AND data_type='integer'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_iis_scope_versions_v2'
          AND column_name='investigation_id' AND data_type='text'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_iis_scope_versions_v2'
          AND column_name='scope_version_id' AND data_type='text'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_iis_scope_versions_v2'
          AND column_name='version_number' AND data_type='integer'
    ) THEN
        RAISE EXCEPTION 'IIS-07-02 prerequisite key types do not match the reviewed IIS schema; stop and report the Neon catalog results';
    END IF;

    IF to_regclass('public.uq_iis_cases_workspace_investigation') IS NULL
       OR to_regclass('public.uq_iis_scope_reference') IS NULL THEN
        RAISE EXCEPTION 'Required IIS case/scope composite identity index is missing';
    END IF;
END $$;

-- Scope IDs are globally unique today, but the composite key binds a stored
-- finding/conclusion to the exact case and scope version, not merely an ID.
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis07_scope_version_ref
    ON ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, version_number);

-- Stable finding identity. All substantive content is stored in immutable versions.
CREATE TABLE IF NOT EXISTS ttl_iis_findings_v2 (
    finding_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis07_finding_case_identity UNIQUE (workspace_id, investigation_id, finding_id),
    CONSTRAINT fk_iis07_finding_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS ix_iis07_findings_case_created
    ON ttl_iis_findings_v2(workspace_id, investigation_id, created_at DESC);

-- Each substantive revision is a distinct immutable version. Workflow state is
-- the only field that may transition in place; reviewer history is a later batch.
CREATE TABLE IF NOT EXISTS ttl_iis_finding_versions_v2 (
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    finding_id TEXT NOT NULL,
    finding_version INTEGER NOT NULL,
    supersedes_version INTEGER,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    finding_type VARCHAR(64) NOT NULL,
    title VARCHAR(240) NOT NULL,
    statement TEXT NOT NULL,
    subject_reference_json JSONB NOT NULL,
    scope_statement TEXT NOT NULL,
    criteria_json JSONB NOT NULL,
    epistemic_support VARCHAR(32) NOT NULL,
    evidence_condition VARCHAR(32) NOT NULL,
    outcome VARCHAR(40) NOT NULL,
    workflow_status VARCHAR(24) NOT NULL DEFAULT 'DRAFT',
    limitations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    unresolved_matters_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    claim_verification_reference_json JSONB,
    payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_iis07_finding_version PRIMARY KEY (workspace_id, investigation_id, finding_id, finding_version),
    CONSTRAINT uq_iis07_finding_version_scope UNIQUE
        (workspace_id, investigation_id, finding_id, finding_version, scope_version_id, scope_version_number),
    CONSTRAINT uq_iis07_finding_version_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis07_finding_version_anchor FOREIGN KEY (workspace_id, investigation_id, finding_id)
        REFERENCES ttl_iis_findings_v2(workspace_id, investigation_id, finding_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_finding_version_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, scope_version_number)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_finding_version_supersedes FOREIGN KEY
        (workspace_id, investigation_id, finding_id, supersedes_version)
        REFERENCES ttl_iis_finding_versions_v2(workspace_id, investigation_id, finding_id, finding_version) ON DELETE RESTRICT,
    CONSTRAINT ck_iis07_finding_version_chain CHECK
        (finding_version > 0 AND ((finding_version=1 AND supersedes_version IS NULL)
          OR (finding_version > 1 AND supersedes_version=finding_version-1))),
    CONSTRAINT ck_iis07_finding_content_bounds CHECK
        (finding_type ~ '^[A-Z][A-Z0-9_]{1,63}$'
         AND char_length(btrim(title)) BETWEEN 5 AND 240
         AND char_length(btrim(statement)) BETWEEN 24 AND 10000
         AND char_length(btrim(scope_statement)) BETWEEN 12 AND 4000),
    CONSTRAINT ck_iis07_finding_epistemic CHECK
        (epistemic_support IN ('OBSERVED','CALCULATED','CORROBORATED','INFERRED','NOT_ESTABLISHED')),
    CONSTRAINT ck_iis07_finding_evidence_condition CHECK
        (evidence_condition IN ('COMPLETE','PARTIAL','GAP','CONFLICT','STALE','REVISED','UNAVAILABLE')),
    CONSTRAINT ck_iis07_finding_outcome CHECK
        (outcome IN ('ESTABLISHED_WITHIN_SCOPE','PARTIALLY_ESTABLISHED','NOT_ESTABLISHED','INCONCLUSIVE','UNABLE_TO_ASSESS')),
    CONSTRAINT ck_iis07_finding_workflow CHECK
        (workflow_status IN ('DRAFT','UNDER_REVIEW','APPROVED','SUPERSEDED','WITHDRAWN')),
    CONSTRAINT ck_iis07_finding_json CHECK
        (jsonb_typeof(subject_reference_json)='object'
         AND NULLIF(subject_reference_json->>'type','') IS NOT NULL
         AND NULLIF(subject_reference_json->>'id','') IS NOT NULL
         AND CASE WHEN jsonb_typeof(criteria_json)='array' THEN jsonb_array_length(criteria_json) BETWEEN 1 AND 50 ELSE FALSE END
         AND CASE WHEN jsonb_typeof(limitations_json)='array' THEN jsonb_array_length(limitations_json) <= 100 ELSE FALSE END
         AND CASE WHEN jsonb_typeof(unresolved_matters_json)='array' THEN jsonb_array_length(unresolved_matters_json) <= 100 ELSE FALSE END),
    CONSTRAINT ck_iis07_finding_claim_tvs CHECK
        (claim_verification_reference_json IS NULL OR
         CASE WHEN jsonb_typeof(claim_verification_reference_json)='object' THEN
          (claim_verification_reference_json->>'domain'='TVS'
           AND claim_verification_reference_json->>'object_type'='VERIFICATION_CERTIFICATE'
           AND (NULLIF(claim_verification_reference_json->>'version','') IS NOT NULL
                OR NULLIF(claim_verification_reference_json->>'snapshot_id','') IS NOT NULL))
         ELSE FALSE END),
    CONSTRAINT ck_iis07_finding_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis07_finding_scope_version CHECK (scope_version_number > 0)
);
CREATE INDEX IF NOT EXISTS ix_iis07_finding_versions_case_status
    ON ttl_iis_finding_versions_v2(workspace_id, investigation_id, workflow_status, outcome, created_at DESC);

-- Typed links to canonical records owned by Evidence Registry, UCS/TVS, TPS/DAS,
-- Market Environment, IEC, or other approved source domains. IIS stores references only.
CREATE TABLE IF NOT EXISTS ttl_iis_finding_evidence_relationships_v2 (
    relationship_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    finding_id TEXT NOT NULL,
    finding_version INTEGER NOT NULL,
    relationship_type VARCHAR(24) NOT NULL,
    canonical_domain VARCHAR(256) NOT NULL,
    canonical_object_type VARCHAR(256) NOT NULL,
    canonical_id TEXT NOT NULL,
    canonical_version VARCHAR(256),
    canonical_snapshot_id VARCHAR(256),
    canonical_reference_json JSONB NOT NULL,
    rationale TEXT NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis07_finding_relationship_case_identity UNIQUE (workspace_id, investigation_id, relationship_id),
    CONSTRAINT fk_iis07_finding_relationship_version FOREIGN KEY
        (workspace_id, investigation_id, finding_id, finding_version)
        REFERENCES ttl_iis_finding_versions_v2(workspace_id, investigation_id, finding_id, finding_version) ON DELETE RESTRICT,
    CONSTRAINT ck_iis07_finding_relationship_type CHECK
        (relationship_type IN ('SUPPORTS','CONTRADICTS','DERIVED_FROM','LIMITS','CORROBORATES')),
    CONSTRAINT ck_iis07_finding_relationship_reference CHECK
        (CASE WHEN jsonb_typeof(canonical_reference_json)='object' THEN
          (canonical_reference_json->>'domain'=canonical_domain
           AND canonical_reference_json->>'object_type'=canonical_object_type
           AND canonical_reference_json->>'canonical_id'=canonical_id
           AND canonical_reference_json->>'version' IS NOT DISTINCT FROM canonical_version
           AND canonical_reference_json->>'snapshot_id' IS NOT DISTINCT FROM canonical_snapshot_id)
         ELSE FALSE END),
    CONSTRAINT ck_iis07_finding_relationship_rationale CHECK (char_length(btrim(rationale)) BETWEEN 8 AND 2000),
    CONSTRAINT ck_iis07_finding_relationship_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$')
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis07_finding_relationship_identity
    ON ttl_iis_finding_evidence_relationships_v2
       (workspace_id, investigation_id, finding_id, finding_version, relationship_type,
        canonical_domain, canonical_object_type, canonical_id,
        COALESCE(canonical_version,''), COALESCE(canonical_snapshot_id,''));
CREATE INDEX IF NOT EXISTS ix_iis07_finding_relationship_version
    ON ttl_iis_finding_evidence_relationships_v2(workspace_id, investigation_id, finding_id, finding_version, relationship_type);

-- Materiality is a scoped, policy-versioned assessment with immutable history.
CREATE TABLE IF NOT EXISTS ttl_iis_finding_materiality_assessments_v2 (
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    assessment_id TEXT NOT NULL,
    assessment_version INTEGER NOT NULL,
    finding_id TEXT NOT NULL,
    finding_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    assessment VARCHAR(24) NOT NULL,
    reason_codes_json JSONB NOT NULL,
    rationale TEXT NOT NULL,
    policy_code VARCHAR(64) NOT NULL,
    policy_version VARCHAR(96) NOT NULL,
    assessed_at TIMESTAMPTZ NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_iis07_finding_materiality PRIMARY KEY (workspace_id, investigation_id, assessment_id, assessment_version),
    CONSTRAINT fk_iis07_finding_materiality_version FOREIGN KEY
        (workspace_id, investigation_id, finding_id, finding_version, scope_version_id, scope_version_number)
        REFERENCES ttl_iis_finding_versions_v2
        (workspace_id, investigation_id, finding_id, finding_version, scope_version_id, scope_version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_finding_materiality_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, scope_version_number)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT uq_iis07_finding_materiality_subject_version UNIQUE
        (workspace_id, investigation_id, finding_id, finding_version, assessment_id, assessment_version),
    CONSTRAINT ck_iis07_finding_materiality_version CHECK (assessment_version > 0 AND scope_version_number > 0),
    CONSTRAINT ck_iis07_finding_materiality_assessment CHECK
        (assessment IN ('MATERIAL','NON_MATERIAL','UNKNOWN','NOT_ASSESSED')),
    CONSTRAINT ck_iis07_finding_materiality_reasons CHECK
        (CASE WHEN jsonb_typeof(reason_codes_json)='array' THEN jsonb_array_length(reason_codes_json) BETWEEN 1 AND 30 ELSE FALSE END
         AND char_length(btrim(rationale)) BETWEEN 12 AND 4000
         AND policy_code ~ '^[A-Z][A-Z0-9_]{1,63}$'
         AND char_length(policy_version) BETWEEN 1 AND 96),
    CONSTRAINT ck_iis07_finding_materiality_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_iis07_finding_mat_version
    ON ttl_iis_finding_materiality_assessments_v2(workspace_id, investigation_id, finding_id, finding_version, assessed_at DESC);

-- Stable conclusion identity and immutable, versioned conclusion content.
CREATE TABLE IF NOT EXISTS ttl_iis_conclusions_v2 (
    conclusion_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis07_conclusion_case_identity UNIQUE (workspace_id, investigation_id, conclusion_id),
    CONSTRAINT fk_iis07_conclusion_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS ix_iis07_conclusions_case_created
    ON ttl_iis_conclusions_v2(workspace_id, investigation_id, created_at DESC);

CREATE TABLE IF NOT EXISTS ttl_iis_conclusion_versions_v2 (
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    conclusion_id TEXT NOT NULL,
    conclusion_version INTEGER NOT NULL,
    supersedes_version INTEGER,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    title VARCHAR(240) NOT NULL,
    statement TEXT NOT NULL,
    conclusion_basis TEXT NOT NULL,
    outcome VARCHAR(40) NOT NULL,
    workflow_status VARCHAR(24) NOT NULL DEFAULT 'DRAFT',
    limitations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    unresolved_matters_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    claim_verification_reference_json JSONB,
    payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_iis07_conclusion_version PRIMARY KEY (workspace_id, investigation_id, conclusion_id, conclusion_version),
    CONSTRAINT uq_iis07_conclusion_version_scope UNIQUE
        (workspace_id, investigation_id, conclusion_id, conclusion_version, scope_version_id, scope_version_number),
    CONSTRAINT uq_iis07_conclusion_version_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis07_conclusion_version_anchor FOREIGN KEY (workspace_id, investigation_id, conclusion_id)
        REFERENCES ttl_iis_conclusions_v2(workspace_id, investigation_id, conclusion_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_conclusion_version_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, scope_version_number)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_conclusion_version_supersedes FOREIGN KEY
        (workspace_id, investigation_id, conclusion_id, supersedes_version)
        REFERENCES ttl_iis_conclusion_versions_v2(workspace_id, investigation_id, conclusion_id, conclusion_version) ON DELETE RESTRICT,
    CONSTRAINT ck_iis07_conclusion_version_chain CHECK
        (conclusion_version > 0 AND ((conclusion_version=1 AND supersedes_version IS NULL)
          OR (conclusion_version > 1 AND supersedes_version=conclusion_version-1))),
    CONSTRAINT ck_iis07_conclusion_content_bounds CHECK
        (char_length(btrim(title)) BETWEEN 5 AND 240
         AND char_length(btrim(statement)) BETWEEN 24 AND 10000
         AND char_length(btrim(conclusion_basis)) BETWEEN 16 AND 8000),
    CONSTRAINT ck_iis07_conclusion_outcome CHECK
        (outcome IN ('ESTABLISHED_WITHIN_SCOPE','PARTIALLY_ESTABLISHED','NOT_ESTABLISHED','INCONCLUSIVE','UNABLE_TO_ASSESS')),
    CONSTRAINT ck_iis07_conclusion_workflow CHECK
        (workflow_status IN ('DRAFT','UNDER_REVIEW','APPROVED','SUPERSEDED','WITHDRAWN')),
    CONSTRAINT ck_iis07_conclusion_json CHECK
        (CASE WHEN jsonb_typeof(limitations_json)='array' THEN jsonb_array_length(limitations_json) <= 100 ELSE FALSE END
         AND CASE WHEN jsonb_typeof(unresolved_matters_json)='array' THEN jsonb_array_length(unresolved_matters_json) <= 100 ELSE FALSE END),
    CONSTRAINT ck_iis07_conclusion_claim_tvs CHECK
        (claim_verification_reference_json IS NULL OR
         CASE WHEN jsonb_typeof(claim_verification_reference_json)='object' THEN
          (claim_verification_reference_json->>'domain'='TVS'
           AND claim_verification_reference_json->>'object_type'='VERIFICATION_CERTIFICATE'
           AND (NULLIF(claim_verification_reference_json->>'version','') IS NOT NULL
                OR NULLIF(claim_verification_reference_json->>'snapshot_id','') IS NOT NULL))
         ELSE FALSE END),
    CONSTRAINT ck_iis07_conclusion_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis07_conclusion_scope_version CHECK (scope_version_number > 0)
);
CREATE INDEX IF NOT EXISTS ix_iis07_conclusion_versions_case_status
    ON ttl_iis_conclusion_versions_v2(workspace_id, investigation_id, workflow_status, outcome, created_at DESC);

-- Conclusions cite exact finding versions. The FK prevents a reference to a
-- non-existent, superseded-by-identity, or cross-investigation finding version.
CREATE TABLE IF NOT EXISTS ttl_iis_conclusion_finding_refs_v2 (
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    conclusion_id TEXT NOT NULL,
    conclusion_version INTEGER NOT NULL,
    finding_id TEXT NOT NULL,
    finding_version INTEGER NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_iis07_conclusion_finding_ref PRIMARY KEY
        (workspace_id, investigation_id, conclusion_id, conclusion_version, finding_id, finding_version),
    CONSTRAINT fk_iis07_conclusion_finding_ref_conclusion FOREIGN KEY
        (workspace_id, investigation_id, conclusion_id, conclusion_version)
        REFERENCES ttl_iis_conclusion_versions_v2(workspace_id, investigation_id, conclusion_id, conclusion_version) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_conclusion_finding_ref_finding FOREIGN KEY
        (workspace_id, investigation_id, finding_id, finding_version)
        REFERENCES ttl_iis_finding_versions_v2(workspace_id, investigation_id, finding_id, finding_version) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS ix_iis07_conclusion_refs_finding
    ON ttl_iis_conclusion_finding_refs_v2(workspace_id, investigation_id, finding_id, finding_version);

CREATE TABLE IF NOT EXISTS ttl_iis_conclusion_materiality_assessments_v2 (
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    assessment_id TEXT NOT NULL,
    assessment_version INTEGER NOT NULL,
    conclusion_id TEXT NOT NULL,
    conclusion_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    assessment VARCHAR(24) NOT NULL,
    reason_codes_json JSONB NOT NULL,
    rationale TEXT NOT NULL,
    policy_code VARCHAR(64) NOT NULL,
    policy_version VARCHAR(96) NOT NULL,
    assessed_at TIMESTAMPTZ NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_iis07_conclusion_materiality PRIMARY KEY (workspace_id, investigation_id, assessment_id, assessment_version),
    CONSTRAINT fk_iis07_conclusion_materiality_version FOREIGN KEY
        (workspace_id, investigation_id, conclusion_id, conclusion_version, scope_version_id, scope_version_number)
        REFERENCES ttl_iis_conclusion_versions_v2
        (workspace_id, investigation_id, conclusion_id, conclusion_version, scope_version_id, scope_version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_conclusion_materiality_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, scope_version_number)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT uq_iis07_conclusion_materiality_subject_version UNIQUE
        (workspace_id, investigation_id, conclusion_id, conclusion_version, assessment_id, assessment_version),
    CONSTRAINT ck_iis07_conclusion_materiality_version CHECK (assessment_version > 0 AND scope_version_number > 0),
    CONSTRAINT ck_iis07_conclusion_materiality_assessment CHECK
        (assessment IN ('MATERIAL','NON_MATERIAL','UNKNOWN','NOT_ASSESSED')),
    CONSTRAINT ck_iis07_conclusion_materiality_reasons CHECK
        (CASE WHEN jsonb_typeof(reason_codes_json)='array' THEN jsonb_array_length(reason_codes_json) BETWEEN 1 AND 30 ELSE FALSE END
         AND char_length(btrim(rationale)) BETWEEN 12 AND 4000
         AND policy_code ~ '^[A-Z][A-Z0-9_]{1,63}$'
         AND char_length(policy_version) BETWEEN 1 AND 96),
    CONSTRAINT ck_iis07_conclusion_materiality_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_iis07_conclusion_mat_version
    ON ttl_iis_conclusion_materiality_assessments_v2(workspace_id, investigation_id, conclusion_id, conclusion_version, assessed_at DESC);

-- Generic append-only guard for immutable identity, relationship and assessment ledgers.
CREATE OR REPLACE FUNCTION ttl_iis07_append_only_guard() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS-07 persistence records are immutable; create a new version or append a new record';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_finding_version_guard() RETURNS TRIGGER AS $$
BEGIN
    IF ROW(
        NEW.workspace_id, NEW.investigation_id, NEW.finding_id, NEW.finding_version,
        NEW.supersedes_version, NEW.scope_version_id, NEW.scope_version_number,
        NEW.finding_type, NEW.title, NEW.statement, NEW.subject_reference_json,
        NEW.scope_statement, NEW.criteria_json, NEW.epistemic_support, NEW.evidence_condition,
        NEW.outcome, NEW.limitations_json, NEW.unresolved_matters_json,
        NEW.claim_verification_reference_json, NEW.payload_hash, NEW.idempotency_key,
        NEW.created_by_user_id, NEW.created_at
    ) IS DISTINCT FROM ROW(
        OLD.workspace_id, OLD.investigation_id, OLD.finding_id, OLD.finding_version,
        OLD.supersedes_version, OLD.scope_version_id, OLD.scope_version_number,
        OLD.finding_type, OLD.title, OLD.statement, OLD.subject_reference_json,
        OLD.scope_statement, OLD.criteria_json, OLD.epistemic_support, OLD.evidence_condition,
        OLD.outcome, OLD.limitations_json, OLD.unresolved_matters_json,
        OLD.claim_verification_reference_json, OLD.payload_hash, OLD.idempotency_key,
        OLD.created_by_user_id, OLD.created_at
    ) THEN
        RAISE EXCEPTION 'IIS-07 finding content is immutable; create a superseding finding version';
    END IF;
    IF NEW.workflow_status IS DISTINCT FROM OLD.workflow_status AND NOT (
        (OLD.workflow_status='DRAFT' AND NEW.workflow_status IN ('UNDER_REVIEW','WITHDRAWN')) OR
        (OLD.workflow_status='UNDER_REVIEW' AND NEW.workflow_status IN ('DRAFT','APPROVED','WITHDRAWN')) OR
        (OLD.workflow_status='APPROVED' AND NEW.workflow_status IN ('SUPERSEDED','WITHDRAWN'))
    ) THEN
        RAISE EXCEPTION 'Invalid IIS-07 finding workflow transition: % -> %', OLD.workflow_status, NEW.workflow_status;
    END IF;
    NEW.updated_at := NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_conclusion_version_guard() RETURNS TRIGGER AS $$
BEGIN
    IF ROW(
        NEW.workspace_id, NEW.investigation_id, NEW.conclusion_id, NEW.conclusion_version,
        NEW.supersedes_version, NEW.scope_version_id, NEW.scope_version_number,
        NEW.title, NEW.statement, NEW.conclusion_basis, NEW.outcome,
        NEW.limitations_json, NEW.unresolved_matters_json,
        NEW.claim_verification_reference_json, NEW.payload_hash, NEW.idempotency_key,
        NEW.created_by_user_id, NEW.created_at
    ) IS DISTINCT FROM ROW(
        OLD.workspace_id, OLD.investigation_id, OLD.conclusion_id, OLD.conclusion_version,
        OLD.supersedes_version, OLD.scope_version_id, OLD.scope_version_number,
        OLD.title, OLD.statement, OLD.conclusion_basis, OLD.outcome,
        OLD.limitations_json, OLD.unresolved_matters_json,
        OLD.claim_verification_reference_json, OLD.payload_hash, OLD.idempotency_key,
        OLD.created_by_user_id, OLD.created_at
    ) THEN
        RAISE EXCEPTION 'IIS-07 conclusion content is immutable; create a superseding conclusion version';
    END IF;
    IF NEW.workflow_status IS DISTINCT FROM OLD.workflow_status AND NOT (
        (OLD.workflow_status='DRAFT' AND NEW.workflow_status IN ('UNDER_REVIEW','WITHDRAWN')) OR
        (OLD.workflow_status='UNDER_REVIEW' AND NEW.workflow_status IN ('DRAFT','APPROVED','WITHDRAWN')) OR
        (OLD.workflow_status='APPROVED' AND NEW.workflow_status IN ('SUPERSEDED','WITHDRAWN'))
    ) THEN
        RAISE EXCEPTION 'Invalid IIS-07 conclusion workflow transition: % -> %', OLD.workflow_status, NEW.workflow_status;
    END IF;
    NEW.updated_at := NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_require_finding_relationships() RETURNS TRIGGER AS $$
DECLARE relationship_count INTEGER;
BEGIN
    IF NEW.workflow_status IN ('UNDER_REVIEW','APPROVED','SUPERSEDED') THEN
        SELECT COUNT(*) INTO relationship_count
        FROM ttl_iis_finding_evidence_relationships_v2
        WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
          AND finding_id=NEW.finding_id AND finding_version=NEW.finding_version;
        IF relationship_count < 1 THEN
            RAISE EXCEPTION 'IIS-07 finding versions entering review/approval require at least one canonical evidence relationship';
        END IF;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_require_conclusion_finding_refs() RETURNS TRIGGER AS $$
DECLARE reference_count INTEGER;
BEGIN
    SELECT COUNT(*) INTO reference_count
    FROM ttl_iis_conclusion_finding_refs_v2
    WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
      AND conclusion_id=NEW.conclusion_id AND conclusion_version=NEW.conclusion_version;
    IF reference_count < 1 THEN
        RAISE EXCEPTION 'IIS-07 conclusion versions require at least one exact finding-version reference';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

-- Stable identity rows and all child ledgers cannot be edited or deleted.
DROP TRIGGER IF EXISTS trg_iis07_finding_anchor_immutable ON ttl_iis_findings_v2;
CREATE TRIGGER trg_iis07_finding_anchor_immutable BEFORE UPDATE OR DELETE ON ttl_iis_findings_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_append_only_guard();
DROP TRIGGER IF EXISTS trg_iis07_finding_version_delete_guard ON ttl_iis_finding_versions_v2;
CREATE TRIGGER trg_iis07_finding_version_delete_guard BEFORE DELETE ON ttl_iis_finding_versions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_append_only_guard();
DROP TRIGGER IF EXISTS trg_iis07_finding_version_update_guard ON ttl_iis_finding_versions_v2;
CREATE TRIGGER trg_iis07_finding_version_update_guard BEFORE UPDATE ON ttl_iis_finding_versions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_finding_version_guard();
DROP TRIGGER IF EXISTS trg_iis07_finding_relationship_immutable ON ttl_iis_finding_evidence_relationships_v2;
CREATE TRIGGER trg_iis07_finding_relationship_immutable BEFORE UPDATE OR DELETE ON ttl_iis_finding_evidence_relationships_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_append_only_guard();
DROP TRIGGER IF EXISTS trg_iis07_finding_materiality_immutable ON ttl_iis_finding_materiality_assessments_v2;
CREATE TRIGGER trg_iis07_finding_materiality_immutable BEFORE UPDATE OR DELETE ON ttl_iis_finding_materiality_assessments_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_append_only_guard();
DROP TRIGGER IF EXISTS trg_iis07_conclusion_anchor_immutable ON ttl_iis_conclusions_v2;
CREATE TRIGGER trg_iis07_conclusion_anchor_immutable BEFORE UPDATE OR DELETE ON ttl_iis_conclusions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_append_only_guard();
DROP TRIGGER IF EXISTS trg_iis07_conclusion_version_delete_guard ON ttl_iis_conclusion_versions_v2;
CREATE TRIGGER trg_iis07_conclusion_version_delete_guard BEFORE DELETE ON ttl_iis_conclusion_versions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_append_only_guard();
DROP TRIGGER IF EXISTS trg_iis07_conclusion_version_update_guard ON ttl_iis_conclusion_versions_v2;
CREATE TRIGGER trg_iis07_conclusion_version_update_guard BEFORE UPDATE ON ttl_iis_conclusion_versions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_conclusion_version_guard();
DROP TRIGGER IF EXISTS trg_iis07_conclusion_refs_immutable ON ttl_iis_conclusion_finding_refs_v2;
CREATE TRIGGER trg_iis07_conclusion_refs_immutable BEFORE UPDATE OR DELETE ON ttl_iis_conclusion_finding_refs_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_append_only_guard();
DROP TRIGGER IF EXISTS trg_iis07_conclusion_materiality_immutable ON ttl_iis_conclusion_materiality_assessments_v2;
CREATE TRIGGER trg_iis07_conclusion_materiality_immutable BEFORE UPDATE OR DELETE ON ttl_iis_conclusion_materiality_assessments_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_append_only_guard();

-- These checks run at transaction end so the service can insert a parent and its
-- relationship/reference rows atomically in either order within one transaction.
DROP TRIGGER IF EXISTS trg_iis07_finding_requires_relationships ON ttl_iis_finding_versions_v2;
CREATE CONSTRAINT TRIGGER trg_iis07_finding_requires_relationships
AFTER INSERT OR UPDATE OF workflow_status ON ttl_iis_finding_versions_v2
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
EXECUTE FUNCTION ttl_iis07_require_finding_relationships();
DROP TRIGGER IF EXISTS trg_iis07_conclusion_requires_finding_refs ON ttl_iis_conclusion_versions_v2;
CREATE CONSTRAINT TRIGGER trg_iis07_conclusion_requires_finding_refs
AFTER INSERT ON ttl_iis_conclusion_versions_v2
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
EXECUTE FUNCTION ttl_iis07_require_conclusion_finding_refs();

COMMIT;
