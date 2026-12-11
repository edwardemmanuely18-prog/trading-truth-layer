-- IIS V2 — IIS-01 Intake, Referral, Case Identity and Transactional Event Foundation
-- PostgreSQL / Neon. Additive and re-runnable. Does not drop or recreate existing tables.
-- Execute in the Neon SQL Editor for the intended branch before installing Python files.

BEGIN;

-- ---------------------------------------------------------------------------
-- 1. Extend the existing compatibility case table in place.
-- ---------------------------------------------------------------------------
ALTER TABLE ttl_investigation_cases_v2
    ALTER COLUMN claim_id TYPE BIGINT USING claim_id::BIGINT;

ALTER TABLE ttl_investigation_cases_v2
    ADD COLUMN IF NOT EXISTS case_classification VARCHAR(32) NOT NULL DEFAULT 'CONFIDENTIAL';
ALTER TABLE ttl_investigation_cases_v2
    ADD COLUMN IF NOT EXISTS case_purpose TEXT;
ALTER TABLE ttl_investigation_cases_v2
    ADD COLUMN IF NOT EXISTS initiated_by_user_id VARCHAR(128);
ALTER TABLE ttl_investigation_cases_v2
    ADD COLUMN IF NOT EXISTS subject_reference_json JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE ttl_investigation_cases_v2
    ADD COLUMN IF NOT EXISTS correlation_id VARCHAR(256);
ALTER TABLE ttl_investigation_cases_v2
    ADD COLUMN IF NOT EXISTS composite_snapshot_id VARCHAR(256);

CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_cases_workspace_investigation
    ON ttl_investigation_cases_v2(workspace_id, investigation_id);

-- Preserve all legacy states and admit the governed IIS V2 lifecycle vocabulary.
ALTER TABLE ttl_investigation_cases_v2
    DROP CONSTRAINT IF EXISTS ck_iis_case_status;
ALTER TABLE ttl_investigation_cases_v2
    ADD CONSTRAINT ck_iis_case_status CHECK (
        status IN (
            'OPEN', 'TRIAGE', 'IN_REVIEW', 'REMEDIATION', 'RESOLVED', 'CLOSED', 'REOPENED',
            'AUTHORIZATION_PENDING', 'AUTHORIZED', 'PLANNING', 'ACTIVE_INVESTIGATION',
            'ANALYSIS', 'INDEPENDENT_REVIEW', 'REPORTING'
        )
    );

ALTER TABLE ttl_investigation_cases_v2
    DROP CONSTRAINT IF EXISTS ck_iis_case_classification;
ALTER TABLE ttl_investigation_cases_v2
    ADD CONSTRAINT ck_iis_case_classification CHECK (
        case_classification IN ('INTERNAL', 'CONFIDENTIAL', 'RESTRICTED')
    );

-- ---------------------------------------------------------------------------
-- 2. Evolve the existing event ledger; never rewrite the historical payloads.
--    Historical rows receive deterministic aggregate sequence values but stay
--    unhashed (event_hash = NULL) because their original envelopes are unknown.
-- ---------------------------------------------------------------------------
ALTER TABLE ttl_investigation_events_v2
    ALTER COLUMN investigation_id DROP NOT NULL;
ALTER TABLE ttl_investigation_events_v2
    ADD COLUMN IF NOT EXISTS aggregate_type VARCHAR(32) NOT NULL DEFAULT 'CASE';
ALTER TABLE ttl_investigation_events_v2
    ADD COLUMN IF NOT EXISTS aggregate_id VARCHAR(256);
ALTER TABLE ttl_investigation_events_v2
    ADD COLUMN IF NOT EXISTS event_sequence BIGINT;
ALTER TABLE ttl_investigation_events_v2
    ADD COLUMN IF NOT EXISTS correlation_id VARCHAR(256);
ALTER TABLE ttl_investigation_events_v2
    ADD COLUMN IF NOT EXISTS causation_id VARCHAR(256);
ALTER TABLE ttl_investigation_events_v2
    ADD COLUMN IF NOT EXISTS actor_kind VARCHAR(32) NOT NULL DEFAULT 'INTERNAL_USER';
ALTER TABLE ttl_investigation_events_v2
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(256);
ALTER TABLE ttl_investigation_events_v2
    ADD COLUMN IF NOT EXISTS event_hash CHAR(64);
ALTER TABLE ttl_investigation_events_v2
    ADD COLUMN IF NOT EXISTS previous_event_id TEXT;
ALTER TABLE ttl_investigation_events_v2
    ADD COLUMN IF NOT EXISTS previous_event_hash CHAR(64);
ALTER TABLE ttl_investigation_events_v2
    ADD COLUMN IF NOT EXISTS recorded_at TIMESTAMPTZ;

UPDATE ttl_investigation_events_v2
SET aggregate_type = COALESCE(aggregate_type, 'CASE'),
    aggregate_id = COALESCE(aggregate_id, investigation_id),
    recorded_at = COALESCE(recorded_at, occurred_at)
WHERE aggregate_id IS NULL OR recorded_at IS NULL;

WITH ranked AS (
    SELECT event_id,
           ROW_NUMBER() OVER (
               PARTITION BY workspace_id, COALESCE(aggregate_type, 'CASE'), COALESCE(aggregate_id, investigation_id)
               ORDER BY occurred_at, event_id
           ) AS sequence_number
    FROM ttl_investigation_events_v2
    WHERE event_sequence IS NULL
)
UPDATE ttl_investigation_events_v2 AS target
SET event_sequence = ranked.sequence_number
FROM ranked
WHERE target.event_id = ranked.event_id;

ALTER TABLE ttl_investigation_events_v2
    ALTER COLUMN aggregate_type SET NOT NULL;
ALTER TABLE ttl_investigation_events_v2
    ALTER COLUMN aggregate_id SET NOT NULL;
ALTER TABLE ttl_investigation_events_v2
    ALTER COLUMN event_sequence SET NOT NULL;
ALTER TABLE ttl_investigation_events_v2
    ALTER COLUMN recorded_at SET DEFAULT NOW();
ALTER TABLE ttl_investigation_events_v2
    ALTER COLUMN recorded_at SET NOT NULL;

ALTER TABLE ttl_investigation_events_v2
    DROP CONSTRAINT IF EXISTS ck_iis_event_aggregate_type;
ALTER TABLE ttl_investigation_events_v2
    ADD CONSTRAINT ck_iis_event_aggregate_type CHECK (aggregate_type IN ('CASE', 'REFERRAL', 'INTAKE'));

CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_event_aggregate_sequence
    ON ttl_investigation_events_v2(workspace_id, aggregate_type, aggregate_id, event_sequence);
CREATE INDEX IF NOT EXISTS ix_iis_event_correlation
    ON ttl_investigation_events_v2(workspace_id, correlation_id)
    WHERE correlation_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_event_idempotency
    ON ttl_investigation_events_v2(workspace_id, aggregate_type, aggregate_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 3. Explicit source-domain referrals. A referral is not an investigation case.
--    Canonical objects are represented by references, never copied into IIS.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ttl_iis_referrals_v2 (
    referral_id VARCHAR(256) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    producer_domain VARCHAR(64) NOT NULL,
    producer_identity_status VARCHAR(24) NOT NULL DEFAULT 'UNVERIFIED',
    event_type VARCHAR(96) NOT NULL,
    source_event_id VARCHAR(256),
    reason TEXT NOT NULL,
    limitations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    canonical_references_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    scope_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    subject_reference_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    claim_id BIGINT,
    claim_version INTEGER,
    composite_snapshot_id VARCHAR(256),
    source_occurred_at TIMESTAMPTZ,
    source_detected_at TIMESTAMPTZ,
    source_published_at TIMESTAMPTZ,
    producer_context_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    referral_status VARCHAR(40) NOT NULL DEFAULT 'RECEIVED',
    idempotency_key VARCHAR(256) NOT NULL,
    correlation_id VARCHAR(256) NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    received_by_user_id VARCHAR(128) NOT NULL,
    intake_id VARCHAR(256),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_iis_referral_status CHECK (
        referral_status IN ('RECEIVED', 'UNDER_TRIAGE', 'ACCEPTED_INTO_INTAKE', 'DECLINED', 'DEFERRED')
    ),
    CONSTRAINT ck_iis_referral_producer_identity CHECK (
        producer_identity_status IN ('UNVERIFIED', 'AUTHENTICATED')
    ),
    CONSTRAINT ck_iis_referral_claim_pair CHECK (
        (claim_id IS NULL AND claim_version IS NULL) OR
        (claim_id IS NOT NULL AND claim_id > 0 AND claim_version IS NOT NULL AND claim_version > 0)
    ),
    CONSTRAINT ck_iis_referral_snapshot_pair CHECK (claim_id IS NULL OR composite_snapshot_id IS NOT NULL),
    CONSTRAINT ck_iis_referral_subject CHECK (
        jsonb_typeof(subject_reference_json) = 'object'
        AND jsonb_typeof(subject_reference_json->'type') = 'string'
        AND length(trim(subject_reference_json->>'type')) > 0
        AND jsonb_typeof(subject_reference_json->'id') = 'string'
        AND length(trim(subject_reference_json->>'id')) > 0
    ),
    CONSTRAINT uq_iis_referral_workspace_idempotency UNIQUE (workspace_id, idempotency_key)
);
ALTER TABLE ttl_iis_referrals_v2
    ADD COLUMN IF NOT EXISTS producer_identity_status VARCHAR(24) NOT NULL DEFAULT 'UNVERIFIED';
ALTER TABLE ttl_iis_referrals_v2
    DROP CONSTRAINT IF EXISTS ck_iis_referral_producer_identity;
ALTER TABLE ttl_iis_referrals_v2
    ADD CONSTRAINT ck_iis_referral_producer_identity CHECK (
        producer_identity_status IN ('UNVERIFIED', 'AUTHENTICATED')
    );
ALTER TABLE ttl_iis_referrals_v2
    DROP CONSTRAINT IF EXISTS ck_iis_referral_snapshot_pair;
ALTER TABLE ttl_iis_referrals_v2
    ADD CONSTRAINT ck_iis_referral_snapshot_pair CHECK (claim_id IS NULL OR composite_snapshot_id IS NOT NULL);
ALTER TABLE ttl_iis_referrals_v2
    DROP CONSTRAINT IF EXISTS ck_iis_referral_subject;
ALTER TABLE ttl_iis_referrals_v2
    ADD CONSTRAINT ck_iis_referral_subject CHECK (
        jsonb_typeof(subject_reference_json) = 'object'
        AND jsonb_typeof(subject_reference_json->'type') = 'string'
        AND length(trim(subject_reference_json->>'type')) > 0
        AND jsonb_typeof(subject_reference_json->'id') = 'string'
        AND length(trim(subject_reference_json->>'id')) > 0
    );
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_referrals_workspace_referral
    ON ttl_iis_referrals_v2(workspace_id, referral_id);
CREATE INDEX IF NOT EXISTS ix_iis_referrals_workspace_status_time
    ON ttl_iis_referrals_v2(workspace_id, referral_status, received_at DESC);
CREATE INDEX IF NOT EXISTS ix_iis_referrals_claim_version
    ON ttl_iis_referrals_v2(workspace_id, claim_id, claim_version);
CREATE INDEX IF NOT EXISTS ix_iis_referrals_correlation
    ON ttl_iis_referrals_v2(workspace_id, correlation_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_referral_source_event
    ON ttl_iis_referrals_v2(workspace_id, producer_domain, source_event_id)
    WHERE source_event_id IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 4. Intake and triage. A formal case is created only after an explicit
--    ACCEPTED_FOR_AUTHORITY disposition; the new case remains authorization-pending.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ttl_iis_intakes_v2 (
    intake_id VARCHAR(256) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    referral_id VARCHAR(256),
    intake_source VARCHAR(32) NOT NULL,
    case_type VARCHAR(64) NOT NULL,
    title VARCHAR(300) NOT NULL,
    summary TEXT NOT NULL,
    purpose TEXT NOT NULL,
    classification VARCHAR(32) NOT NULL DEFAULT 'CONFIDENTIAL',
    subject_reference_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    scope_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    claim_id BIGINT,
    claim_version INTEGER,
    composite_snapshot_id VARCHAR(256),
    initial_questions_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_limitations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    intake_status VARCHAR(40) NOT NULL DEFAULT 'UNDER_TRIAGE',
    preliminary_materiality VARCHAR(32) NOT NULL DEFAULT 'NOT_ASSESSED',
    triage_rationale TEXT,
    triaged_at TIMESTAMPTZ,
    triaged_by_user_id VARCHAR(128),
    idempotency_key VARCHAR(256) NOT NULL,
    correlation_id VARCHAR(256) NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    investigation_id VARCHAR(256),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by_user_id VARCHAR(128) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_iis_intake_source CHECK (intake_source IN ('DOMAIN_REFERRAL', 'INTERNAL_USER')),
    CONSTRAINT ck_iis_intake_status CHECK (
        intake_status IN ('UNDER_TRIAGE', 'ACCEPTED_FOR_AUTHORITY', 'DECLINED', 'DEFERRED')
    ),
    CONSTRAINT ck_iis_intake_materiality CHECK (
        preliminary_materiality IN ('NOT_ASSESSED', 'MATERIAL', 'NON_MATERIAL', 'UNKNOWN')
    ),
    CONSTRAINT ck_iis_intake_classification CHECK (
        classification IN ('INTERNAL', 'CONFIDENTIAL', 'RESTRICTED')
    ),
    CONSTRAINT ck_iis_intake_claim_pair CHECK (
        (claim_id IS NULL AND claim_version IS NULL) OR
        (claim_id IS NOT NULL AND claim_id > 0 AND claim_version IS NOT NULL AND claim_version > 0)
    ),
    CONSTRAINT ck_iis_intake_snapshot_pair CHECK (claim_id IS NULL OR composite_snapshot_id IS NOT NULL),
    CONSTRAINT ck_iis_intake_subject CHECK (
        jsonb_typeof(subject_reference_json) = 'object'
        AND jsonb_typeof(subject_reference_json->'type') = 'string'
        AND length(trim(subject_reference_json->>'type')) > 0
        AND jsonb_typeof(subject_reference_json->'id') = 'string'
        AND length(trim(subject_reference_json->>'id')) > 0
    ),
    CONSTRAINT uq_iis_intake_workspace_idempotency UNIQUE (workspace_id, idempotency_key)
);
ALTER TABLE ttl_iis_intakes_v2
    DROP CONSTRAINT IF EXISTS ck_iis_intake_source;
ALTER TABLE ttl_iis_intakes_v2
    ADD CONSTRAINT ck_iis_intake_source CHECK (intake_source IN ('DOMAIN_REFERRAL', 'INTERNAL_USER'));
ALTER TABLE ttl_iis_intakes_v2
    DROP CONSTRAINT IF EXISTS ck_iis_intake_snapshot_pair;
ALTER TABLE ttl_iis_intakes_v2
    ADD CONSTRAINT ck_iis_intake_snapshot_pair CHECK (claim_id IS NULL OR composite_snapshot_id IS NOT NULL);
ALTER TABLE ttl_iis_intakes_v2
    DROP CONSTRAINT IF EXISTS ck_iis_intake_subject;
ALTER TABLE ttl_iis_intakes_v2
    ADD CONSTRAINT ck_iis_intake_subject CHECK (
        jsonb_typeof(subject_reference_json) = 'object'
        AND jsonb_typeof(subject_reference_json->'type') = 'string'
        AND length(trim(subject_reference_json->>'type')) > 0
        AND jsonb_typeof(subject_reference_json->'id') = 'string'
        AND length(trim(subject_reference_json->>'id')) > 0
    );
ALTER TABLE ttl_iis_intakes_v2
    DROP CONSTRAINT IF EXISTS ttl_iis_intakes_v2_referral_id_fkey;
ALTER TABLE ttl_iis_intakes_v2
    DROP CONSTRAINT IF EXISTS ttl_iis_intakes_v2_investigation_id_fkey;
ALTER TABLE ttl_iis_intakes_v2
    DROP CONSTRAINT IF EXISTS fk_iis_intake_workspace_referral;
ALTER TABLE ttl_iis_intakes_v2
    ADD CONSTRAINT fk_iis_intake_workspace_referral
    FOREIGN KEY (workspace_id, referral_id)
    REFERENCES ttl_iis_referrals_v2(workspace_id, referral_id);
ALTER TABLE ttl_iis_intakes_v2
    DROP CONSTRAINT IF EXISTS fk_iis_intake_workspace_case;
ALTER TABLE ttl_iis_intakes_v2
    ADD CONSTRAINT fk_iis_intake_workspace_case
    FOREIGN KEY (workspace_id, investigation_id)
    REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id);
CREATE INDEX IF NOT EXISTS ix_iis_intakes_workspace_case
    ON ttl_iis_intakes_v2(workspace_id, investigation_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_intake_single_referral
    ON ttl_iis_intakes_v2(workspace_id, referral_id)
    WHERE referral_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_iis_intakes_workspace_status_time
    ON ttl_iis_intakes_v2(workspace_id, intake_status, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_iis_intakes_claim_version
    ON ttl_iis_intakes_v2(workspace_id, claim_id, claim_version);

-- ---------------------------------------------------------------------------
-- 5. Idempotency result store for referral, intake and triage operations.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ttl_iis_idempotency_v2 (
    idempotency_id VARCHAR(256) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    operation VARCHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    request_hash CHAR(64) NOT NULL,
    response_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_operation_idempotency UNIQUE (workspace_id, operation, idempotency_key)
);
CREATE INDEX IF NOT EXISTS ix_iis_idempotency_created
    ON ttl_iis_idempotency_v2(created_at);

-- ---------------------------------------------------------------------------
-- 6. Case-level access, explicit clearance and case-bound subject/claim scope.
--    Workspace capability is a prerequisite, never a substitute for this layer.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ttl_iis_case_access_v2 (
    assignment_id VARCHAR(256) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id VARCHAR(256) NOT NULL,
    principal_type VARCHAR(32) NOT NULL,
    principal_id VARCHAR(128) NOT NULL,
    role VARCHAR(32) NOT NULL,
    actions_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    clearance_level VARCHAR(32) NOT NULL DEFAULT 'INTERNAL',
    access_boundary_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    assignment_reason TEXT NOT NULL,
    assigned_by_user_id VARCHAR(128) NOT NULL,
    effective_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    revoked_by_user_id VARCHAR(128),
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_iis_case_access_principal CHECK (principal_type IN ('INTERNAL_USER', 'SERVICE_PRINCIPAL')),
    CONSTRAINT ck_iis_case_access_role CHECK (
        role IN ('CASE_LEAD', 'CASE_MANAGER', 'INVESTIGATOR', 'REVIEWER', 'APPROVER', 'OBSERVER')
    )
);
ALTER TABLE ttl_iis_case_access_v2
    DROP CONSTRAINT IF EXISTS ttl_iis_case_access_v2_investigation_id_fkey;
ALTER TABLE ttl_iis_case_access_v2
    DROP CONSTRAINT IF EXISTS fk_iis_case_access_workspace_case;
ALTER TABLE ttl_iis_case_access_v2
    ADD CONSTRAINT fk_iis_case_access_workspace_case
    FOREIGN KEY (workspace_id, investigation_id)
    REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id);
ALTER TABLE ttl_iis_case_access_v2
    ADD COLUMN IF NOT EXISTS clearance_level VARCHAR(32) NOT NULL DEFAULT 'INTERNAL';
ALTER TABLE ttl_iis_case_access_v2
    ADD COLUMN IF NOT EXISTS access_boundary_json JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE ttl_iis_case_access_v2
    DROP CONSTRAINT IF EXISTS ck_iis_case_access_clearance;
ALTER TABLE ttl_iis_case_access_v2
    ADD CONSTRAINT ck_iis_case_access_clearance CHECK (
        clearance_level IN ('INTERNAL', 'CONFIDENTIAL', 'RESTRICTED')
    );
ALTER TABLE ttl_iis_case_access_v2
    DROP CONSTRAINT IF EXISTS ck_iis_case_access_boundary;
ALTER TABLE ttl_iis_case_access_v2
    ADD CONSTRAINT ck_iis_case_access_boundary CHECK (
        jsonb_typeof(access_boundary_json) = 'object'
        AND jsonb_typeof(access_boundary_json->'subject_reference') = 'object'
        AND jsonb_typeof(access_boundary_json->'subject_reference'->'type') = 'string'
        AND length(trim(access_boundary_json->'subject_reference'->>'type')) > 0
        AND jsonb_typeof(access_boundary_json->'subject_reference'->'id') = 'string'
        AND length(trim(access_boundary_json->'subject_reference'->>'id')) > 0
    );

CREATE INDEX IF NOT EXISTS ix_iis_case_access_principal
    ON ttl_iis_case_access_v2(workspace_id, principal_type, principal_id, investigation_id)
    WHERE revoked_at IS NULL;
CREATE INDEX IF NOT EXISTS ix_iis_case_access_case
    ON ttl_iis_case_access_v2(workspace_id, investigation_id)
    WHERE revoked_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_active_case_principal_role
    ON ttl_iis_case_access_v2(workspace_id, investigation_id, principal_type, principal_id, role)
    WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS ttl_iis_case_conflicts_v2 (
    conflict_id VARCHAR(256) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id VARCHAR(256) NOT NULL,
    principal_type VARCHAR(32) NOT NULL,
    principal_id VARCHAR(128) NOT NULL,
    conflict_type VARCHAR(64) NOT NULL,
    declaration TEXT NOT NULL,
    conflict_status VARCHAR(32) NOT NULL DEFAULT 'DECLARED',
    declared_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_by_user_id VARCHAR(128),
    reviewed_at TIMESTAMPTZ,
    resolution_note TEXT,
    CONSTRAINT ck_iis_conflict_status CHECK (
        conflict_status IN ('DECLARED', 'UNDER_REVIEW', 'CLEARED', 'RECUSAL_REQUIRED', 'RECUSAL_ACCEPTED')
    )
);
ALTER TABLE ttl_iis_case_conflicts_v2
    DROP CONSTRAINT IF EXISTS ttl_iis_case_conflicts_v2_investigation_id_fkey;
ALTER TABLE ttl_iis_case_conflicts_v2
    DROP CONSTRAINT IF EXISTS fk_iis_case_conflicts_workspace_case;
ALTER TABLE ttl_iis_case_conflicts_v2
    ADD CONSTRAINT fk_iis_case_conflicts_workspace_case
    FOREIGN KEY (workspace_id, investigation_id)
    REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id);
CREATE INDEX IF NOT EXISTS ix_iis_case_conflicts_active
    ON ttl_iis_case_conflicts_v2(workspace_id, investigation_id, principal_type, principal_id)
    WHERE conflict_status IN ('DECLARED', 'UNDER_REVIEW', 'RECUSAL_REQUIRED');

CREATE TABLE IF NOT EXISTS ttl_iis_access_decisions_v2 (
    decision_id VARCHAR(256) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id VARCHAR(256) NOT NULL,
    principal_type VARCHAR(32) NOT NULL,
    principal_id VARCHAR(128) NOT NULL,
    action VARCHAR(64) NOT NULL,
    access_purpose TEXT NOT NULL,
    permitted BOOLEAN NOT NULL,
    decision_reason VARCHAR(96) NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE ttl_iis_access_decisions_v2
    DROP CONSTRAINT IF EXISTS ttl_iis_access_decisions_v2_investigation_id_fkey;
ALTER TABLE ttl_iis_access_decisions_v2
    DROP CONSTRAINT IF EXISTS fk_iis_access_decisions_workspace_case;
ALTER TABLE ttl_iis_access_decisions_v2
    ADD CONSTRAINT fk_iis_access_decisions_workspace_case
    FOREIGN KEY (workspace_id, investigation_id)
    REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id);
CREATE INDEX IF NOT EXISTS ix_iis_access_decisions_case_time
    ON ttl_iis_access_decisions_v2(workspace_id, investigation_id, decided_at DESC);
CREATE INDEX IF NOT EXISTS ix_iis_access_decisions_principal_time
    ON ttl_iis_access_decisions_v2(workspace_id, principal_id, decided_at DESC);

COMMIT;
