-- TTL IIS V2 — IIS-03 Case Access, Assignments and Planning
-- PostgreSQL / Neon. Additive migration. Requires IIS-01 SQL 002 and IIS-02 SQL 003.
-- Execute only after IIS03_NEON_PREFLIGHT.sql reports every prerequisite PRESENT/OK.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.ttl_investigation_cases_v2') IS NULL
       OR to_regclass('public.ttl_investigation_events_v2') IS NULL
       OR to_regclass('public.ttl_iis_case_access_v2') IS NULL
       OR to_regclass('public.ttl_iis_case_conflicts_v2') IS NULL
       OR to_regclass('public.ttl_iis_access_decisions_v2') IS NULL
       OR to_regclass('public.ttl_iis_authority_decisions_v2') IS NULL
       OR to_regclass('public.ttl_iis_mandates_v2') IS NULL
       OR to_regclass('public.ttl_iis_scope_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_idempotency_v2') IS NULL THEN
        RAISE EXCEPTION 'IIS-03 prerequisites are incomplete; run IIS03_NEON_PREFLIGHT.sql';
    END IF;
END $$;

-- Keep the formal case lifecycle and planning state as separate dimensions.
ALTER TABLE ttl_investigation_cases_v2
    ADD COLUMN IF NOT EXISTS current_workplan_version INTEGER;

-- Only one lead may hold an active CASE_LEAD assignment on a case.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM ttl_iis_case_access_v2
        WHERE role='CASE_LEAD' AND revoked_at IS NULL
        GROUP BY workspace_id, investigation_id HAVING COUNT(*) > 1
    ) THEN
        RAISE EXCEPTION 'Multiple unrevoked CASE_LEAD assignments exist; explicitly revoke obsolete assignments before IIS-03 migration';
    END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_case_one_active_lead
    ON ttl_iis_case_access_v2(workspace_id, investigation_id)
    WHERE role='CASE_LEAD' AND revoked_at IS NULL;

-- RECUSAL_ACCEPTED is still an active access restriction; do not restore access.
DROP INDEX IF EXISTS ix_iis_case_conflicts_active;
CREATE INDEX IF NOT EXISTS ix_iis_case_conflicts_active
    ON ttl_iis_case_conflicts_v2(workspace_id, investigation_id, principal_type, principal_id)
    WHERE conflict_status IN ('DECLARED', 'UNDER_REVIEW', 'RECUSAL_REQUIRED', 'RECUSAL_ACCEPTED');

-- Investigation questions are version-bound to an approved mandate/scope.
CREATE TABLE IF NOT EXISTS ttl_iis_questions_v2 (
    question_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    question_code VARCHAR(48) NOT NULL,
    question_text TEXT NOT NULL,
    objective TEXT NOT NULL,
    criteria_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    assumptions_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    exclusions_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    record_status VARCHAR(24) NOT NULL DEFAULT 'ACTIVE',
    record_hash CHAR(64) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_question_case_identity UNIQUE (workspace_id, investigation_id, question_id),
    CONSTRAINT uq_iis_question_scope_identity UNIQUE (workspace_id, investigation_id, scope_version_id, question_id),
    CONSTRAINT uq_iis_question_code UNIQUE (workspace_id, investigation_id, scope_version_id, question_code),
    CONSTRAINT fk_iis_question_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_question_scope FOREIGN KEY (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_question_status CHECK (record_status IN ('ACTIVE', 'WITHDRAWN', 'SUPERSEDED')),
    CONSTRAINT ck_iis_question_hash CHECK (record_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_question_json CHECK (
        jsonb_typeof(criteria_json)='array' AND jsonb_typeof(assumptions_json)='array'
        AND jsonb_typeof(exclusions_json)='array'
    )
);
CREATE INDEX IF NOT EXISTS ix_iis_questions_case_scope
    ON ttl_iis_questions_v2(workspace_id, investigation_id, scope_version_id, record_status, created_at);

-- Hypotheses are separate from findings, case states and claim verification.
CREATE TABLE IF NOT EXISTS ttl_iis_hypotheses_v2 (
    hypothesis_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    question_id TEXT NOT NULL,
    hypothesis_code VARCHAR(48) NOT NULL,
    title VARCHAR(240) NOT NULL,
    hypothesis_text TEXT NOT NULL,
    alternative_explanation TEXT NOT NULL,
    assumptions_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    testability VARCHAR(48) NOT NULL DEFAULT 'TESTABLE',
    hypothesis_state VARCHAR(48) NOT NULL DEFAULT 'PROPOSED',
    record_hash CHAR(64) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_hypothesis_case_identity UNIQUE (workspace_id, investigation_id, hypothesis_id),
    CONSTRAINT uq_iis_hypothesis_scope_identity UNIQUE (workspace_id, investigation_id, scope_version_id, hypothesis_id),
    CONSTRAINT uq_iis_hypothesis_code UNIQUE (workspace_id, investigation_id, scope_version_id, hypothesis_code),
    CONSTRAINT fk_iis_hypothesis_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_hypothesis_scope FOREIGN KEY (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_hypothesis_question FOREIGN KEY (workspace_id, investigation_id, scope_version_id, question_id)
        REFERENCES ttl_iis_questions_v2(workspace_id, investigation_id, scope_version_id, question_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_hypothesis_testability CHECK (testability IN ('TESTABLE', 'PARTIALLY_TESTABLE', 'NOT_TESTABLE_WITH_AVAILABLE_EVIDENCE')),
    CONSTRAINT ck_iis_hypothesis_state CHECK (hypothesis_state IN (
        'PROPOSED', 'UNDER_EXAMINATION', 'SUPPORTED', 'PARTIALLY_SUPPORTED',
        'CONTRADICTED', 'INCONCLUSIVE', 'NOT_TESTABLE_WITH_AVAILABLE_EVIDENCE'
    )),
    CONSTRAINT ck_iis_hypothesis_hash CHECK (record_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_hypothesis_assumptions CHECK (jsonb_typeof(assumptions_json)='array')
);
CREATE INDEX IF NOT EXISTS ix_iis_hypotheses_question
    ON ttl_iis_hypotheses_v2(workspace_id, investigation_id, question_id, hypothesis_state);

-- A workplan is an immutable, versioned snapshot of objectives, questions,
-- hypotheses, methods/procedures, evidence needs, ownership and milestones.
CREATE TABLE IF NOT EXISTS ttl_iis_workplans_v2 (
    workplan_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    supersedes_workplan_id TEXT,
    status VARCHAR(24) NOT NULL DEFAULT 'DRAFT',
    workplan_payload_json JSONB NOT NULL,
    plan_hash CHAR(64) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    submitted_by_user_id VARCHAR(128),
    submitted_at TIMESTAMPTZ,
    reviewed_by_user_id VARCHAR(128),
    reviewed_at TIMESTAMPTZ,
    review_rationale TEXT,
    decided_by_user_id VARCHAR(128),
    decided_at TIMESTAMPTZ,
    decision_rationale TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_workplan_case_version UNIQUE (workspace_id, investigation_id, version_number),
    CONSTRAINT uq_iis_workplan_case_identity UNIQUE (workspace_id, investigation_id, workplan_id),
    CONSTRAINT uq_iis_workplan_reference UNIQUE (workspace_id, investigation_id, workplan_id, version_number),
    CONSTRAINT fk_iis_workplan_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_workplan_scope FOREIGN KEY (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_workplan_supersedes FOREIGN KEY (workspace_id, investigation_id, supersedes_workplan_id)
        REFERENCES ttl_iis_workplans_v2(workspace_id, investigation_id, workplan_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_workplan_version CHECK (version_number > 0 AND mandate_version > 0),
    CONSTRAINT ck_iis_workplan_status CHECK (status IN ('DRAFT', 'SUBMITTED', 'REVIEWED', 'RETURNED', 'APPROVED', 'REJECTED', 'SUPERSEDED')),
    CONSTRAINT ck_iis_workplan_hash CHECK (plan_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_workplan_payload CHECK (jsonb_typeof(workplan_payload_json)='object')
);
CREATE INDEX IF NOT EXISTS ix_iis_workplan_case_status
    ON ttl_iis_workplans_v2(workspace_id, investigation_id, status, version_number DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_workplan_one_approved
    ON ttl_iis_workplans_v2(workspace_id, investigation_id) WHERE status='APPROVED';
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_workplan_one_open_submission
    ON ttl_iis_workplans_v2(workspace_id, investigation_id) WHERE status IN ('DRAFT', 'SUBMITTED', 'REVIEWED');

ALTER TABLE ttl_investigation_cases_v2
    DROP CONSTRAINT IF EXISTS fk_iis_case_current_workplan;
ALTER TABLE ttl_investigation_cases_v2
    ADD CONSTRAINT fk_iis_case_current_workplan
    FOREIGN KEY (workspace_id, investigation_id, current_workplan_version)
    REFERENCES ttl_iis_workplans_v2(workspace_id, investigation_id, version_number) ON DELETE RESTRICT;

-- Immutable independent-review records. A recommendation is not a final approval.
CREATE TABLE IF NOT EXISTS ttl_iis_workplan_reviews_v2 (
    review_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    workplan_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    reviewer_user_id VARCHAR(128) NOT NULL,
    review_decision VARCHAR(24) NOT NULL,
    rationale TEXT NOT NULL,
    plan_hash CHAR(64) NOT NULL,
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_iis_workplan_review_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_workplan_review_plan FOREIGN KEY (workspace_id, investigation_id, workplan_id, version_number)
        REFERENCES ttl_iis_workplans_v2(workspace_id, investigation_id, workplan_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_workplan_review_decision CHECK (review_decision IN ('RECOMMEND', 'RETURN')),
    CONSTRAINT ck_iis_workplan_review_hash CHECK (plan_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_iis_workplan_reviews_plan
    ON ttl_iis_workplan_reviews_v2(workspace_id, investigation_id, workplan_id, reviewed_at DESC);

-- Immutable final workplan decisions; only an independent APPROVER can decide.
CREATE TABLE IF NOT EXISTS ttl_iis_workplan_decisions_v2 (
    decision_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    workplan_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    approver_user_id VARCHAR(128) NOT NULL,
    decision VARCHAR(16) NOT NULL,
    rationale TEXT NOT NULL,
    plan_hash CHAR(64) NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_iis_workplan_decision_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_workplan_decision_plan FOREIGN KEY (workspace_id, investigation_id, workplan_id, version_number)
        REFERENCES ttl_iis_workplans_v2(workspace_id, investigation_id, workplan_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_workplan_decision CHECK (decision IN ('APPROVE', 'REJECT')),
    CONSTRAINT ck_iis_workplan_decision_hash CHECK (plan_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_iis_workplan_decisions_case_time
    ON ttl_iis_workplan_decisions_v2(workspace_id, investigation_id, decided_at DESC);

-- Record payloads are immutable; only controlled lifecycle metadata can change.
CREATE OR REPLACE FUNCTION ttl_iis_guard_question_payload_immutable()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.question_id IS DISTINCT FROM OLD.question_id
       OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.investigation_id IS DISTINCT FROM OLD.investigation_id
       OR NEW.mandate_id IS DISTINCT FROM OLD.mandate_id
       OR NEW.mandate_version IS DISTINCT FROM OLD.mandate_version
       OR NEW.scope_version_id IS DISTINCT FROM OLD.scope_version_id
       OR NEW.question_code IS DISTINCT FROM OLD.question_code
       OR NEW.question_text IS DISTINCT FROM OLD.question_text
       OR NEW.objective IS DISTINCT FROM OLD.objective
       OR NEW.criteria_json IS DISTINCT FROM OLD.criteria_json
       OR NEW.assumptions_json IS DISTINCT FROM OLD.assumptions_json
       OR NEW.exclusions_json IS DISTINCT FROM OLD.exclusions_json
       OR NEW.record_hash IS DISTINCT FROM OLD.record_hash
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id THEN
        RAISE EXCEPTION 'IIS investigation question content is immutable; create a new scope-bound question record';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_iis_question_payload_immutable ON ttl_iis_questions_v2;
CREATE TRIGGER trg_iis_question_payload_immutable BEFORE UPDATE ON ttl_iis_questions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis_guard_question_payload_immutable();

CREATE OR REPLACE FUNCTION ttl_iis_guard_hypothesis_payload_immutable()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.hypothesis_id IS DISTINCT FROM OLD.hypothesis_id
       OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.investigation_id IS DISTINCT FROM OLD.investigation_id
       OR NEW.mandate_id IS DISTINCT FROM OLD.mandate_id
       OR NEW.mandate_version IS DISTINCT FROM OLD.mandate_version
       OR NEW.scope_version_id IS DISTINCT FROM OLD.scope_version_id
       OR NEW.question_id IS DISTINCT FROM OLD.question_id
       OR NEW.hypothesis_code IS DISTINCT FROM OLD.hypothesis_code
       OR NEW.title IS DISTINCT FROM OLD.title
       OR NEW.hypothesis_text IS DISTINCT FROM OLD.hypothesis_text
       OR NEW.alternative_explanation IS DISTINCT FROM OLD.alternative_explanation
       OR NEW.assumptions_json IS DISTINCT FROM OLD.assumptions_json
       OR NEW.testability IS DISTINCT FROM OLD.testability
       OR NEW.record_hash IS DISTINCT FROM OLD.record_hash
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id THEN
        RAISE EXCEPTION 'IIS hypothesis content is immutable; create a new scope-bound hypothesis record';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_iis_hypothesis_payload_immutable ON ttl_iis_hypotheses_v2;
CREATE TRIGGER trg_iis_hypothesis_payload_immutable BEFORE UPDATE ON ttl_iis_hypotheses_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis_guard_hypothesis_payload_immutable();

CREATE OR REPLACE FUNCTION ttl_iis_guard_workplan_payload_immutable()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.workplan_id IS DISTINCT FROM OLD.workplan_id
       OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.investigation_id IS DISTINCT FROM OLD.investigation_id
       OR NEW.mandate_id IS DISTINCT FROM OLD.mandate_id
       OR NEW.mandate_version IS DISTINCT FROM OLD.mandate_version
       OR NEW.scope_version_id IS DISTINCT FROM OLD.scope_version_id
       OR NEW.version_number IS DISTINCT FROM OLD.version_number
       OR NEW.supersedes_workplan_id IS DISTINCT FROM OLD.supersedes_workplan_id
       OR NEW.workplan_payload_json IS DISTINCT FROM OLD.workplan_payload_json
       OR NEW.plan_hash IS DISTINCT FROM OLD.plan_hash
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id THEN
        RAISE EXCEPTION 'IIS workplan payload is immutable; create a new workplan version';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_iis_workplan_payload_immutable ON ttl_iis_workplans_v2;
CREATE TRIGGER trg_iis_workplan_payload_immutable BEFORE UPDATE ON ttl_iis_workplans_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis_guard_workplan_payload_immutable();

CREATE OR REPLACE FUNCTION ttl_iis_reject_ledger_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS decision and review history is append-only';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_iis_workplan_review_append_only ON ttl_iis_workplan_reviews_v2;
CREATE TRIGGER trg_iis_workplan_review_append_only BEFORE UPDATE OR DELETE ON ttl_iis_workplan_reviews_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis_reject_ledger_mutation();
DROP TRIGGER IF EXISTS trg_iis_workplan_decision_append_only ON ttl_iis_workplan_decisions_v2;
CREATE TRIGGER trg_iis_workplan_decision_append_only BEFORE UPDATE OR DELETE ON ttl_iis_workplan_decisions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis_reject_ledger_mutation();

COMMIT;
