-- TTL IIS V2 — IIS-02 Authority, Mandate, Jurisdiction and Scope
-- PostgreSQL / Neon. Additive and re-runnable. Preserves all IIS-01 tables and records.
-- Review and execute in the intended Neon branch before installing IIS-02 Python files.

BEGIN;

-- ---------------------------------------------------------------------------
-- 1. Case-level authority and effective scope pointers.
-- ---------------------------------------------------------------------------
ALTER TABLE ttl_investigation_cases_v2
    ADD COLUMN IF NOT EXISTS authority_status VARCHAR(32) NOT NULL DEFAULT 'PENDING';
ALTER TABLE ttl_investigation_cases_v2
    ADD COLUMN IF NOT EXISTS current_mandate_version INTEGER;
ALTER TABLE ttl_investigation_cases_v2
    ADD COLUMN IF NOT EXISTS current_scope_version INTEGER;

ALTER TABLE ttl_investigation_cases_v2
    DROP CONSTRAINT IF EXISTS ck_iis_case_authority_status;
ALTER TABLE ttl_investigation_cases_v2
    ADD CONSTRAINT ck_iis_case_authority_status CHECK (
        authority_status IN ('PENDING', 'DRAFT', 'SUBMITTED', 'AUTHORIZED', 'REJECTED')
    );
ALTER TABLE ttl_investigation_cases_v2
    DROP CONSTRAINT IF EXISTS ck_iis_case_authority_versions;
ALTER TABLE ttl_investigation_cases_v2
    ADD CONSTRAINT ck_iis_case_authority_versions CHECK (
        (current_mandate_version IS NULL OR current_mandate_version > 0)
        AND (current_scope_version IS NULL OR current_scope_version > 0)
    );

-- ---------------------------------------------------------------------------
-- 2. Versioned authority mandates. The authority basis is a typed reference;
--    IIS records the asserted basis and decision lineage, not a legal opinion.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ttl_iis_mandates_v2 (
    mandate_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'DRAFT',
    title VARCHAR(300) NOT NULL,
    authority_type VARCHAR(40) NOT NULL,
    authority_basis_json JSONB NOT NULL,
    purpose TEXT NOT NULL,
    permitted_activities_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    limitations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    mandate_payload_json JSONB NOT NULL,
    mandate_hash CHAR(64) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    submitted_by_user_id VARCHAR(128),
    submitted_at TIMESTAMPTZ,
    decided_by_user_id VARCHAR(128),
    decided_at TIMESTAMPTZ,
    decision_rationale TEXT,
    CONSTRAINT fk_iis_mandate_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT uq_iis_mandate_case_version UNIQUE (workspace_id, investigation_id, mandate_version),
    CONSTRAINT ck_iis_mandate_version CHECK (mandate_version > 0),
    CONSTRAINT ck_iis_mandate_status CHECK (status IN ('DRAFT', 'SUBMITTED', 'APPROVED', 'REJECTED', 'WITHDRAWN')),
    CONSTRAINT ck_iis_mandate_hash CHECK (mandate_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_mandate_basis_object CHECK (jsonb_typeof(authority_basis_json) = 'object'),
    CONSTRAINT ck_iis_mandate_activities_array CHECK (jsonb_typeof(permitted_activities_json) = 'array'),
    CONSTRAINT ck_iis_mandate_limitations_array CHECK (jsonb_typeof(limitations_json) = 'array')
);
CREATE INDEX IF NOT EXISTS ix_iis_mandates_case_status
    ON ttl_iis_mandates_v2(workspace_id, investigation_id, status, mandate_version DESC);

-- Composite unique target for workspace/case/mandate/version foreign keys.
-- The simple primary-key references below are retained for direct identity,
-- while these additional keys prevent a row from binding to another case's
-- mandate even if a caller supplies a valid mandate_id from another workspace.
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_mandate_reference
    ON ttl_iis_mandates_v2(workspace_id, investigation_id, mandate_id, mandate_version);

-- ---------------------------------------------------------------------------
-- 3. Explicit jurisdiction assessments attached to one mandate version.
--    UNDETERMINED is permitted in draft but blocks submission/approval.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ttl_iis_jurisdiction_assessments_v2 (
    assessment_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL REFERENCES ttl_iis_mandates_v2(mandate_id) ON DELETE RESTRICT,
    mandate_version INTEGER NOT NULL,
    jurisdiction_code VARCHAR(32) NOT NULL,
    jurisdiction_name VARCHAR(200) NOT NULL,
    determination VARCHAR(40) NOT NULL,
    rationale TEXT NOT NULL,
    basis_reference_json JSONB NOT NULL,
    assessed_by_user_id VARCHAR(128) NOT NULL,
    assessed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_iis_jurisdiction_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT uq_iis_jurisdiction_mandate_code UNIQUE
        (workspace_id, investigation_id, mandate_version, jurisdiction_code),
    CONSTRAINT ck_iis_jurisdiction_mandate_version CHECK (mandate_version > 0),
    CONSTRAINT ck_iis_jurisdiction_code CHECK (jurisdiction_code ~ '^[A-Z0-9][A-Z0-9._-]{1,31}$'),
    CONSTRAINT ck_iis_jurisdiction_determination CHECK
        (determination IN ('IN_SCOPE', 'OUT_OF_SCOPE', 'REQUIRES_EXTERNAL_AUTHORITY', 'UNDETERMINED')),
    CONSTRAINT ck_iis_jurisdiction_basis CHECK (jsonb_typeof(basis_reference_json) = 'object')
);
CREATE INDEX IF NOT EXISTS ix_iis_jurisdiction_mandate
    ON ttl_iis_jurisdiction_assessments_v2(workspace_id, investigation_id, mandate_version, determination);

ALTER TABLE ttl_iis_jurisdiction_assessments_v2
    DROP CONSTRAINT IF EXISTS fk_iis_jurisdiction_mandate_case;
ALTER TABLE ttl_iis_jurisdiction_assessments_v2
    ADD CONSTRAINT fk_iis_jurisdiction_mandate_case
    FOREIGN KEY (workspace_id, investigation_id, mandate_id, mandate_version)
    REFERENCES ttl_iis_mandates_v2(workspace_id, investigation_id, mandate_id, mandate_version)
    ON DELETE RESTRICT;

-- ---------------------------------------------------------------------------
-- 4. Immutable, versioned investigation scope. Approved versions remain
--    inspectable; amendments are new rows and do not overwrite prior payloads.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ttl_iis_scope_versions_v2 (
    scope_version_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL REFERENCES ttl_iis_mandates_v2(mandate_id) ON DELETE RESTRICT,
    mandate_version INTEGER NOT NULL,
    version_number INTEGER NOT NULL,
    base_scope_version_id TEXT REFERENCES ttl_iis_scope_versions_v2(scope_version_id) ON DELETE RESTRICT,
    status VARCHAR(24) NOT NULL DEFAULT 'DRAFT',
    scope_payload_json JSONB NOT NULL,
    scope_hash CHAR(64) NOT NULL,
    change_reason TEXT NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    submitted_by_user_id VARCHAR(128),
    submitted_at TIMESTAMPTZ,
    decided_by_user_id VARCHAR(128),
    decided_at TIMESTAMPTZ,
    decision_rationale TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_iis_scope_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT uq_iis_scope_case_version UNIQUE (workspace_id, investigation_id, version_number),
    CONSTRAINT ck_iis_scope_versions_positive CHECK (version_number > 0 AND mandate_version > 0),
    CONSTRAINT ck_iis_scope_status CHECK (status IN ('DRAFT', 'SUBMITTED', 'APPROVED', 'REJECTED', 'SUPERSEDED')),
    CONSTRAINT ck_iis_scope_hash CHECK (scope_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_scope_payload_object CHECK (jsonb_typeof(scope_payload_json) = 'object')
);
CREATE INDEX IF NOT EXISTS ix_iis_scope_case_status
    ON ttl_iis_scope_versions_v2(workspace_id, investigation_id, status, version_number DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_scope_one_approved_current
    ON ttl_iis_scope_versions_v2(workspace_id, investigation_id)
    WHERE status = 'APPROVED';

-- Composite scope identity used by the append-only decision ledger.
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_scope_reference
    ON ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version);

ALTER TABLE ttl_iis_scope_versions_v2
    DROP CONSTRAINT IF EXISTS fk_iis_scope_mandate_case;
ALTER TABLE ttl_iis_scope_versions_v2
    ADD CONSTRAINT fk_iis_scope_mandate_case
    FOREIGN KEY (workspace_id, investigation_id, mandate_id, mandate_version)
    REFERENCES ttl_iis_mandates_v2(workspace_id, investigation_id, mandate_id, mandate_version)
    ON DELETE RESTRICT;

-- ---------------------------------------------------------------------------
-- 5. Append-only authority/scope decisions. Decision payload hash preserves
--    the exact mandate/scope version that was presented to the approver.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ttl_iis_authority_decisions_v2 (
    decision_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL REFERENCES ttl_iis_mandates_v2(mandate_id) ON DELETE RESTRICT,
    mandate_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL REFERENCES ttl_iis_scope_versions_v2(scope_version_id) ON DELETE RESTRICT,
    decision_type VARCHAR(32) NOT NULL,
    decision VARCHAR(16) NOT NULL,
    rationale TEXT NOT NULL,
    decision_payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    payload_hash CHAR(64) NOT NULL,
    decided_by_user_id VARCHAR(128) NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_iis_decision_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_decision_type CHECK (decision_type IN ('INITIAL_AUTHORITY', 'SCOPE_AMENDMENT')),
    CONSTRAINT ck_iis_decision CHECK (decision IN ('APPROVE', 'REJECT')),
    CONSTRAINT ck_iis_decision_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_decision_payload CHECK (jsonb_typeof(decision_payload_json) = 'object')
);
CREATE INDEX IF NOT EXISTS ix_iis_authority_decisions_case_time
    ON ttl_iis_authority_decisions_v2(workspace_id, investigation_id, decided_at DESC);

ALTER TABLE ttl_iis_authority_decisions_v2
    DROP CONSTRAINT IF EXISTS fk_iis_decision_mandate_case;
ALTER TABLE ttl_iis_authority_decisions_v2
    ADD CONSTRAINT fk_iis_decision_mandate_case
    FOREIGN KEY (workspace_id, investigation_id, mandate_id, mandate_version)
    REFERENCES ttl_iis_mandates_v2(workspace_id, investigation_id, mandate_id, mandate_version)
    ON DELETE RESTRICT;
ALTER TABLE ttl_iis_authority_decisions_v2
    DROP CONSTRAINT IF EXISTS fk_iis_decision_scope_case;
ALTER TABLE ttl_iis_authority_decisions_v2
    ADD CONSTRAINT fk_iis_decision_scope_case
    FOREIGN KEY (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
    REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
    ON DELETE RESTRICT;

-- Database guard: mandate/scope source payloads are immutable after creation;
-- workflow metadata may advance, but the submitted authority and scope content
-- cannot be silently edited in place. Amendments are new versions.
CREATE OR REPLACE FUNCTION ttl_iis_guard_mandate_payload_immutable()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.mandate_id IS DISTINCT FROM OLD.mandate_id
       OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.investigation_id IS DISTINCT FROM OLD.investigation_id
       OR NEW.mandate_version IS DISTINCT FROM OLD.mandate_version
       OR NEW.title IS DISTINCT FROM OLD.title
       OR NEW.authority_type IS DISTINCT FROM OLD.authority_type
       OR NEW.authority_basis_json IS DISTINCT FROM OLD.authority_basis_json
       OR NEW.purpose IS DISTINCT FROM OLD.purpose
       OR NEW.permitted_activities_json IS DISTINCT FROM OLD.permitted_activities_json
       OR NEW.limitations_json IS DISTINCT FROM OLD.limitations_json
       OR NEW.mandate_payload_json IS DISTINCT FROM OLD.mandate_payload_json
       OR NEW.mandate_hash IS DISTINCT FROM OLD.mandate_hash
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id THEN
        RAISE EXCEPTION 'IIS mandate payload is immutable; create a new mandate version';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ttl_iis_mandate_payload_immutable ON ttl_iis_mandates_v2;
CREATE TRIGGER trg_ttl_iis_mandate_payload_immutable
    BEFORE UPDATE ON ttl_iis_mandates_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis_guard_mandate_payload_immutable();

CREATE OR REPLACE FUNCTION ttl_iis_guard_scope_payload_immutable()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.scope_version_id IS DISTINCT FROM OLD.scope_version_id
       OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.investigation_id IS DISTINCT FROM OLD.investigation_id
       OR NEW.mandate_id IS DISTINCT FROM OLD.mandate_id
       OR NEW.mandate_version IS DISTINCT FROM OLD.mandate_version
       OR NEW.version_number IS DISTINCT FROM OLD.version_number
       OR NEW.base_scope_version_id IS DISTINCT FROM OLD.base_scope_version_id
       OR NEW.scope_payload_json IS DISTINCT FROM OLD.scope_payload_json
       OR NEW.scope_hash IS DISTINCT FROM OLD.scope_hash
       OR NEW.change_reason IS DISTINCT FROM OLD.change_reason
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id THEN
        RAISE EXCEPTION 'IIS scope payload is immutable; create a new scope version';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ttl_iis_scope_payload_immutable ON ttl_iis_scope_versions_v2;
CREATE TRIGGER trg_ttl_iis_scope_payload_immutable
    BEFORE UPDATE ON ttl_iis_scope_versions_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis_guard_scope_payload_immutable();

-- Jurisdiction assessments are version-bound source assertions and are
-- immutable. Corrected assessments require a new mandate version.
CREATE OR REPLACE FUNCTION ttl_iis_reject_jurisdiction_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS jurisdiction assessment records are immutable; create a new mandate version';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ttl_iis_jurisdiction_immutable ON ttl_iis_jurisdiction_assessments_v2;
CREATE TRIGGER trg_ttl_iis_jurisdiction_immutable
    BEFORE UPDATE OR DELETE ON ttl_iis_jurisdiction_assessments_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis_reject_jurisdiction_mutation();

-- Database guard: decision records cannot be edited or deleted after insertion.
CREATE OR REPLACE FUNCTION ttl_iis_reject_authority_decision_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS authority decision records are immutable';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ttl_iis_authority_decisions_immutable
    ON ttl_iis_authority_decisions_v2;
CREATE TRIGGER trg_ttl_iis_authority_decisions_immutable
    BEFORE UPDATE OR DELETE ON ttl_iis_authority_decisions_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis_reject_authority_decision_mutation();

COMMIT;
