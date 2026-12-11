-- TTL IIS V2 — IIS-07 Batch 07-05: Recommendations and Action Lifecycle
-- PostgreSQL / Neon. Additive migration 010. Requires SQL 001-009 and approved IIS-02 scope.
-- Apply manually in the intended Neon branch only after IIS07_0705_NEON_PREFLIGHT.sql passes.
-- This is the sole IIS-07-05 migration. Do not execute an earlier unintegrated 010 prototype.

BEGIN;
SET LOCAL search_path TO public;

DO $$
BEGIN
    IF to_regclass('public.ttl_investigation_cases_v2') IS NULL
       OR to_regclass('public.ttl_investigation_events_v2') IS NULL
       OR to_regclass('public.ttl_iis_case_access_v2') IS NULL
       OR to_regclass('public.ttl_iis_case_conflicts_v2') IS NULL
       OR to_regclass('public.ttl_iis_scope_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_workplans_v2') IS NULL
       OR to_regclass('public.ttl_iis_findings_v2') IS NULL
       OR to_regclass('public.ttl_iis_finding_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_finding_reviews_v2') IS NULL
       OR to_regclass('public.ttl_iis_finding_decisions_v2') IS NULL
       OR to_regclass('public.ttl_iis_conclusion_reviews_v2') IS NULL
       OR to_regclass('public.ttl_iis_conclusion_decisions_v2') IS NULL THEN
        RAISE EXCEPTION 'IIS-07-05 prerequisites are incomplete; run IIS07_0705_NEON_PREFLIGHT.sql';
    END IF;

    -- The repository contains an unintegrated earlier action prototype. Its
    -- SQL uses overlapping target names. Never silently adopt or overwrite it.
    IF to_regclass('public.ttl_iis_recommendations_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_recommendation_versions_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_management_responses_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_actions_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_action_versions_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_action_events_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_action_milestones_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'An IIS recommendation/action prototype or partial 07-05 schema already exists; do not run this migration. Preserve legacy files and inspect all existing target tables before consolidation.';
    END IF;

    IF to_regclass('public.uq_iis_cases_workspace_investigation') IS NULL
       OR to_regclass('public.uq_iis07_scope_version_ref') IS NULL
       OR to_regclass('public.uq_iis_workplan_reference') IS NULL
       OR to_regclass('public.uq_iis07_finding_version_scope') IS NULL THEN
        RAISE EXCEPTION 'Required IIS composite case/scope/workplan/finding identity indexes are missing';
    END IF;

    IF to_regprocedure('public.ttl_iis07_assignment_eligible(integer,text,character varying,character varying,character varying,character varying,timestamp with time zone)') IS NULL
       OR to_regprocedure('public.ttl_iis07_has_active_conflict(integer,text,character varying)') IS NULL THEN
        RAISE EXCEPTION 'IIS-07-04 case-assignment eligibility/conflict validator functions are missing';
    END IF;

    -- Independently verify every unique parent key used by composite foreign keys.
    -- pg_index.indkey is an int2vector with zero-based subscripts; inspect each key position directly.
    IF NOT EXISTS (
        SELECT 1 FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid
        WHERE i.indrelid='public.ttl_investigation_cases_v2'::regclass
          AND idx.relname='uq_iis_cases_workspace_investigation'
          AND i.indisunique AND i.indisvalid AND i.indisready AND i.indislive
          AND i.indpred IS NULL AND i.indexprs IS NULL AND i.indnkeyatts=2
          AND i.indkey[0]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_investigation_cases_v2'::regclass AND attname='workspace_id')
          AND i.indkey[1]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_investigation_cases_v2'::regclass AND attname='investigation_id')
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid
        WHERE i.indrelid='public.ttl_iis_scope_versions_v2'::regclass
          AND idx.relname='uq_iis07_scope_version_ref'
          AND i.indisunique AND i.indisvalid AND i.indisready AND i.indislive
          AND i.indpred IS NULL AND i.indexprs IS NULL AND i.indnkeyatts=4
          AND i.indkey[0]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_scope_versions_v2'::regclass AND attname='workspace_id')
          AND i.indkey[1]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_scope_versions_v2'::regclass AND attname='investigation_id')
          AND i.indkey[2]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_scope_versions_v2'::regclass AND attname='scope_version_id')
          AND i.indkey[3]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_scope_versions_v2'::regclass AND attname='version_number')
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid
        WHERE i.indrelid='public.ttl_iis_workplans_v2'::regclass
          AND idx.relname='uq_iis_workplan_reference'
          AND i.indisunique AND i.indisvalid AND i.indisready AND i.indislive
          AND i.indpred IS NULL AND i.indexprs IS NULL AND i.indnkeyatts=4
          AND i.indkey[0]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_workplans_v2'::regclass AND attname='workspace_id')
          AND i.indkey[1]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_workplans_v2'::regclass AND attname='investigation_id')
          AND i.indkey[2]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_workplans_v2'::regclass AND attname='workplan_id')
          AND i.indkey[3]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_workplans_v2'::regclass AND attname='version_number')
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid
        WHERE i.indrelid='public.ttl_iis_finding_versions_v2'::regclass
          AND idx.relname='uq_iis07_finding_version_scope'
          AND i.indisunique AND i.indisvalid AND i.indisready AND i.indislive
          AND i.indpred IS NULL AND i.indexprs IS NULL AND i.indnkeyatts=6
          AND i.indkey[0]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_finding_versions_v2'::regclass AND attname='workspace_id')
          AND i.indkey[1]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_finding_versions_v2'::regclass AND attname='investigation_id')
          AND i.indkey[2]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_finding_versions_v2'::regclass AND attname='finding_id')
          AND i.indkey[3]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_finding_versions_v2'::regclass AND attname='finding_version')
          AND i.indkey[4]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_finding_versions_v2'::regclass AND attname='scope_version_id')
          AND i.indkey[5]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_finding_versions_v2'::regclass AND attname='scope_version_number')
    ) THEN
        RAISE EXCEPTION 'A required IIS case/scope/workplan/finding unique parent key is missing, invalid or has different key order';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_investigation_events_v2'
          AND column_name='idempotency_key' AND data_type='character varying'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_investigation_events_v2'
          AND column_name='aggregate_type' AND data_type='character varying'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_investigation_events_v2'
          AND column_name='payload_json' AND data_type='jsonb'
    ) THEN
        RAISE EXCEPTION 'The IIS case event ledger does not expose the reviewed event/idempotency contract';
    END IF;
END $$;

-- ---------------------------------------------------------------------------
-- 1. Recommendation identity and immutable version snapshots.
-- ---------------------------------------------------------------------------
CREATE TABLE ttl_iis_recommendations_v2 (
    recommendation_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    current_version INTEGER NOT NULL DEFAULT 1,
    current_status VARCHAR(24) NOT NULL DEFAULT 'DRAFT',
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_iis07_recommendation_case_identity UNIQUE (workspace_id, investigation_id, recommendation_id),
    CONSTRAINT fk_iis07_recommendation_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis07_recommendation_current_version CHECK (current_version > 0),
    CONSTRAINT ck_iis07_recommendation_current_status CHECK
        (current_status IN ('DRAFT','SUBMITTED','RESPONDED','WITHDRAWN','SUPERSEDED'))
);
CREATE INDEX ix_iis07_recommendations_case_status
    ON ttl_iis_recommendations_v2(workspace_id, investigation_id, current_status, created_at DESC);

CREATE TABLE ttl_iis_recommendation_versions_v2 (
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    recommendation_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    supersedes_version INTEGER,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    recommendation_type VARCHAR(64) NOT NULL,
    title VARCHAR(240) NOT NULL,
    rationale TEXT NOT NULL,
    expected_outcome TEXT NOT NULL,
    priority VARCHAR(16) NOT NULL,
    finding_id TEXT,
    finding_version INTEGER,
    workplan_id TEXT,
    workplan_version INTEGER,
    objective_text TEXT,
    action_plan_json JSONB NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_iis07_recommendation_version PRIMARY KEY
        (workspace_id, investigation_id, recommendation_id, version_number),
    CONSTRAINT uq_iis07_recommendation_version_scope UNIQUE
        (workspace_id, investigation_id, recommendation_id, version_number, scope_version_id, scope_version_number),
    CONSTRAINT uq_iis07_recommendation_version_idempotency UNIQUE
        (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis07_recommendation_version_anchor FOREIGN KEY
        (workspace_id, investigation_id, recommendation_id)
        REFERENCES ttl_iis_recommendations_v2(workspace_id, investigation_id, recommendation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_recommendation_version_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, scope_version_number)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_recommendation_version_finding FOREIGN KEY
        (workspace_id, investigation_id, finding_id, finding_version, scope_version_id, scope_version_number)
        REFERENCES ttl_iis_finding_versions_v2
        (workspace_id, investigation_id, finding_id, finding_version, scope_version_id, scope_version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_recommendation_version_workplan FOREIGN KEY
        (workspace_id, investigation_id, workplan_id, workplan_version)
        REFERENCES ttl_iis_workplans_v2(workspace_id, investigation_id, workplan_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_recommendation_version_supersedes FOREIGN KEY
        (workspace_id, investigation_id, recommendation_id, supersedes_version)
        REFERENCES ttl_iis_recommendation_versions_v2(workspace_id, investigation_id, recommendation_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT ck_iis07_recommendation_version_chain CHECK
        (version_number > 0 AND ((version_number=1 AND supersedes_version IS NULL)
          OR (version_number>1 AND supersedes_version=version_number-1))),
    CONSTRAINT ck_iis07_recommendation_type CHECK (recommendation_type ~ '^[A-Z][A-Z0-9_]{1,63}$'),
    CONSTRAINT ck_iis07_recommendation_content CHECK
        (char_length(btrim(title)) BETWEEN 5 AND 240
         AND char_length(btrim(rationale)) BETWEEN 16 AND 5000
         AND char_length(btrim(expected_outcome)) BETWEEN 8 AND 2000),
    CONSTRAINT ck_iis07_recommendation_priority CHECK (priority IN ('CRITICAL','HIGH','MEDIUM','LOW')),
    CONSTRAINT ck_iis07_recommendation_reference_pairs CHECK
        ((finding_id IS NULL AND finding_version IS NULL) OR (finding_id IS NOT NULL AND finding_version IS NOT NULL AND finding_version>0)),
    CONSTRAINT ck_iis07_recommendation_objective_pair CHECK
        ((workplan_id IS NULL AND workplan_version IS NULL AND objective_text IS NULL)
         OR (workplan_id IS NOT NULL AND workplan_version IS NOT NULL AND workplan_version>0
             AND NULLIF(btrim(objective_text),'') IS NOT NULL)),
    CONSTRAINT ck_iis07_recommendation_minimum_link CHECK
        (finding_id IS NOT NULL OR (workplan_id IS NOT NULL AND objective_text IS NOT NULL)),
    CONSTRAINT ck_iis07_recommendation_action_plan_json CHECK
        (jsonb_typeof(action_plan_json)='object'
         AND jsonb_typeof(action_plan_json->'milestones')='array'
         AND jsonb_array_length(action_plan_json->'milestones') BETWEEN 1 AND 100
         AND jsonb_typeof(action_plan_json->'acceptance_criteria')='array'
         AND jsonb_array_length(action_plan_json->'acceptance_criteria') BETWEEN 1 AND 50
         AND jsonb_typeof(action_plan_json->'dependency_action_ids')='array'),
    CONSTRAINT ck_iis07_recommendation_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis07_recommendation_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis07_recommendation_versions_case_status
    ON ttl_iis_recommendation_versions_v2(workspace_id, investigation_id, priority, created_at DESC);
CREATE INDEX ix_iis07_recommendation_versions_finding
    ON ttl_iis_recommendation_versions_v2(workspace_id, investigation_id, finding_id, finding_version)
    WHERE finding_id IS NOT NULL;
CREATE INDEX ix_iis07_recommendation_versions_workplan
    ON ttl_iis_recommendation_versions_v2(workspace_id, investigation_id, workplan_id, workplan_version)
    WHERE workplan_id IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 2. Append-only management response. A response is bound to one exact
--    recommendation version and one active CASE_MANAGER assignment.
-- ---------------------------------------------------------------------------
CREATE TABLE ttl_iis_management_responses_v2 (
    response_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    recommendation_id TEXT NOT NULL,
    recommendation_version INTEGER NOT NULL,
    decision VARCHAR(16) NOT NULL,
    response_rationale TEXT NOT NULL,
    responding_party_type VARCHAR(32) NOT NULL,
    responding_party_id VARCHAR(256) NOT NULL,
    responding_party_name VARCHAR(200) NOT NULL,
    authorization_reference VARCHAR(256) NOT NULL,
    modified_action_plan_json JSONB,
    deferred_until TIMESTAMPTZ,
    referred_to VARCHAR(200),
    responded_by_user_id VARCHAR(128) NOT NULL,
    responding_assignment_id VARCHAR(256) NOT NULL,
    record_payload_hash CHAR(64) NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    responded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_iis07_management_response_exact UNIQUE
        (workspace_id, investigation_id, recommendation_id, recommendation_version, response_id),
    CONSTRAINT uq_iis07_management_response_per_version UNIQUE
        (workspace_id, investigation_id, recommendation_id, recommendation_version),
    CONSTRAINT uq_iis07_management_response_idempotency UNIQUE
        (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis07_management_response_recommendation FOREIGN KEY
        (workspace_id, investigation_id, recommendation_id, recommendation_version)
        REFERENCES ttl_iis_recommendation_versions_v2
        (workspace_id, investigation_id, recommendation_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_management_response_assignment FOREIGN KEY (responding_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis07_management_response_decision CHECK (decision IN ('ACCEPT','REJECT','MODIFY','DEFER','REFER')),
    CONSTRAINT ck_iis07_management_response_rationale CHECK (char_length(btrim(response_rationale)) BETWEEN 16 AND 5000),
    CONSTRAINT ck_iis07_management_response_party CHECK
        (responding_party_type IN ('INTERNAL_USER','EXTERNAL_PARTY','ORGANIZATION','FUNCTION')
         AND char_length(btrim(responding_party_id)) BETWEEN 1 AND 256
         AND char_length(btrim(responding_party_name)) BETWEEN 2 AND 200),
    CONSTRAINT ck_iis07_management_response_authority CHECK (char_length(btrim(authorization_reference)) BETWEEN 8 AND 256),
    CONSTRAINT ck_iis07_management_response_decision_payload CHECK
        ((decision='MODIFY' AND jsonb_typeof(modified_action_plan_json)='object')
         OR (decision<>'MODIFY' AND modified_action_plan_json IS NULL)),
    CONSTRAINT ck_iis07_management_response_deferral CHECK
        ((decision='DEFER' AND deferred_until IS NOT NULL) OR (decision<>'DEFER' AND deferred_until IS NULL)),
    CONSTRAINT ck_iis07_management_response_referral CHECK
        ((decision='REFER' AND NULLIF(btrim(referred_to),'') IS NOT NULL) OR (decision<>'REFER' AND referred_to IS NULL)),
    CONSTRAINT ck_iis07_management_response_hashes CHECK
        (record_payload_hash ~ '^[0-9a-f]{64}$' AND payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis07_management_response_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis07_management_responses_case_time
    ON ttl_iis_management_responses_v2(workspace_id, investigation_id, responded_at DESC);
CREATE INDEX ix_iis07_management_responses_party
    ON ttl_iis_management_responses_v2(workspace_id, investigation_id, responding_party_type, responding_party_id);

-- ---------------------------------------------------------------------------
-- 3. Corrective-action identity and immutable action-plan versions. Completion
--    is an owner report only; evidence, independent validation and issue
--    resolution are separate later controls owned by IIS-07-06.
-- ---------------------------------------------------------------------------
CREATE TABLE ttl_iis_actions_v2 (
    action_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    recommendation_id TEXT NOT NULL,
    recommendation_version INTEGER NOT NULL,
    response_id TEXT NOT NULL,
    current_version INTEGER NOT NULL DEFAULT 1,
    current_status VARCHAR(24) NOT NULL,
    completion_validation_status VARCHAR(32) NOT NULL DEFAULT 'NOT_STARTED',
    issue_resolution_status VARCHAR(24) NOT NULL DEFAULT 'NOT_ASSESSED',
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_iis07_action_case_identity UNIQUE (workspace_id, investigation_id, action_id),
    CONSTRAINT uq_iis07_action_per_recommendation UNIQUE
        (workspace_id, investigation_id, recommendation_id, recommendation_version),
    CONSTRAINT fk_iis07_action_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_action_recommendation FOREIGN KEY
        (workspace_id, investigation_id, recommendation_id, recommendation_version)
        REFERENCES ttl_iis_recommendation_versions_v2
        (workspace_id, investigation_id, recommendation_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_action_response FOREIGN KEY
        (workspace_id, investigation_id, recommendation_id, recommendation_version, response_id)
        REFERENCES ttl_iis_management_responses_v2
        (workspace_id, investigation_id, recommendation_id, recommendation_version, response_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis07_action_current_version CHECK (current_version > 0),
    CONSTRAINT ck_iis07_action_status CHECK
        (current_status IN ('OUTSTANDING','IN_PROGRESS','OVERDUE','COMPLETED','REJECTED','DISPUTED','ESCALATED','DEFERRED','REFERRED','CANCELLED')),
    CONSTRAINT ck_iis07_action_completion_validation CHECK
        (completion_validation_status IN ('NOT_STARTED','EVIDENCE_PENDING','AWAITING_VALIDATION','VALIDATED','VALIDATION_REJECTED','NOT_APPLICABLE')),
    CONSTRAINT ck_iis07_action_issue_resolution CHECK
        (issue_resolution_status IN ('NOT_ASSESSED','UNRESOLVED','RESOLVED','NOT_APPLICABLE'))
);
CREATE INDEX ix_iis07_actions_case_status
    ON ttl_iis_actions_v2(workspace_id, investigation_id, current_status, updated_at DESC);
CREATE INDEX ix_iis07_actions_due_status
    ON ttl_iis_actions_v2(workspace_id, investigation_id, current_status)
    WHERE current_status IN ('OUTSTANDING','IN_PROGRESS','OVERDUE','DISPUTED','ESCALATED','DEFERRED','REFERRED');
CREATE INDEX ix_iis07_actions_recommendation
    ON ttl_iis_actions_v2(workspace_id, investigation_id, recommendation_id, recommendation_version);

CREATE TABLE ttl_iis_action_versions_v2 (
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    action_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    supersedes_version INTEGER,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    action_plan_json JSONB NOT NULL,
    plan_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_iis07_action_version PRIMARY KEY (workspace_id, investigation_id, action_id, version_number),
    CONSTRAINT uq_iis07_action_version_scope UNIQUE
        (workspace_id, investigation_id, action_id, version_number, scope_version_id, scope_version_number),
    CONSTRAINT uq_iis07_action_version_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis07_action_version_anchor FOREIGN KEY (workspace_id, investigation_id, action_id)
        REFERENCES ttl_iis_actions_v2(workspace_id, investigation_id, action_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_action_version_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, scope_version_number)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_action_version_supersedes FOREIGN KEY
        (workspace_id, investigation_id, action_id, supersedes_version)
        REFERENCES ttl_iis_action_versions_v2(workspace_id, investigation_id, action_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT ck_iis07_action_version_chain CHECK
        (version_number>0 AND ((version_number=1 AND supersedes_version IS NULL)
          OR (version_number>1 AND supersedes_version=version_number-1))),
    CONSTRAINT ck_iis07_action_plan_object CHECK
        (jsonb_typeof(action_plan_json)='object'
         AND char_length(btrim(action_plan_json->>'action_rationale')) BETWEEN 12 AND 4000
         AND char_length(btrim(action_plan_json->>'required_outcome')) BETWEEN 8 AND 2000
         AND jsonb_typeof(action_plan_json->'responsible_party')='object'
         AND jsonb_typeof(action_plan_json->'acceptance_criteria')='array'
         AND jsonb_array_length(action_plan_json->'acceptance_criteria') BETWEEN 1 AND 50
         AND jsonb_typeof(action_plan_json->'milestones')='array'
         AND jsonb_array_length(action_plan_json->'milestones') BETWEEN 1 AND 100
         AND jsonb_typeof(action_plan_json->'dependency_action_ids')='array'),
    CONSTRAINT ck_iis07_action_plan_due CHECK (NULLIF(action_plan_json->>'due_at','') IS NOT NULL),
    CONSTRAINT ck_iis07_action_plan_hash CHECK (plan_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis07_action_plan_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis07_action_versions_scope_time
    ON ttl_iis_action_versions_v2(workspace_id, investigation_id, scope_version_id, scope_version_number, created_at DESC);

-- ---------------------------------------------------------------------------
-- 4. Database-enforced invariants. Record payloads, management responses and
--    action plans are append-only. Mutable anchors carry current state only;
--    every change must have a matching case-ledger event in the same transaction.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION ttl_iis07_05_append_only_guard() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS-07-05 immutable history cannot be updated or deleted';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_05_recommendation_version_guard() RETURNS TRIGGER AS $$
DECLARE v_finding_status TEXT; v_workplan_status TEXT; v_workplan_scope TEXT; v_objectives JSONB;
        v_owner_type TEXT; v_owner_id TEXT; v_assignment_id TEXT; v_owner_role TEXT; v_dep TEXT;
BEGIN
    IF NEW.version_number=1 THEN
        IF NEW.supersedes_version IS NOT NULL THEN RAISE EXCEPTION 'First recommendation version cannot supersede'; END IF;
    ELSE
        IF NEW.supersedes_version<>NEW.version_number-1 OR NOT EXISTS (
            SELECT 1 FROM ttl_iis_recommendation_versions_v2 p
            WHERE p.workspace_id=NEW.workspace_id AND p.investigation_id=NEW.investigation_id
              AND p.recommendation_id=NEW.recommendation_id AND p.version_number=NEW.supersedes_version
        ) THEN RAISE EXCEPTION 'Recommendation version chain must reference its immediate predecessor'; END IF;
    END IF;
    IF NEW.finding_id IS NOT NULL THEN
        SELECT workflow_status INTO v_finding_status FROM ttl_iis_finding_versions_v2
        WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
          AND finding_id=NEW.finding_id AND finding_version=NEW.finding_version
          AND scope_version_id=NEW.scope_version_id AND scope_version_number=NEW.scope_version_number;
        IF v_finding_status IS DISTINCT FROM 'APPROVED' THEN
            RAISE EXCEPTION 'Recommendation must reference the exact approved finding version within the same scope';
        END IF;
    END IF;
    IF NEW.workplan_id IS NOT NULL THEN
        SELECT status, scope_version_id, workplan_payload_json->'objectives'
          INTO v_workplan_status, v_workplan_scope, v_objectives
        FROM ttl_iis_workplans_v2
        WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
          AND workplan_id=NEW.workplan_id AND version_number=NEW.workplan_version;
        IF v_workplan_status IS DISTINCT FROM 'APPROVED'
           OR v_workplan_scope IS DISTINCT FROM NEW.scope_version_id
           OR NOT COALESCE(v_objectives @> jsonb_build_array(NEW.objective_text), FALSE) THEN
            RAISE EXCEPTION 'Recommendation objective must match the exact approved workplan and scope';
        END IF;
    END IF;
    v_owner_type := NEW.action_plan_json #>> '{responsible_party,party_type}';
    v_owner_id := NEW.action_plan_json #>> '{responsible_party,party_id}';
    v_assignment_id := NEW.action_plan_json->>'owner_assignment_id';
    SELECT a.role INTO v_owner_role FROM ttl_iis_case_access_v2 a
    WHERE a.assignment_id=v_assignment_id AND a.workspace_id=NEW.workspace_id
      AND a.investigation_id=NEW.investigation_id AND a.principal_type='INTERNAL_USER'
      AND a.principal_id=v_owner_id;
    IF v_owner_type='INTERNAL_USER' AND (v_owner_role IS NULL OR NOT ttl_iis07_assignment_eligible(
        NEW.workspace_id, NEW.investigation_id, v_assignment_id, v_owner_id,
        v_owner_role, 'UPDATE', NEW.created_at
    )) THEN RAISE EXCEPTION 'Internal action owner must have the exact active, scoped and cleared case assignment with UPDATE ceiling'; END IF;
    FOR v_dep IN SELECT jsonb_array_elements_text(NEW.action_plan_json->'dependency_action_ids') LOOP
        IF NOT EXISTS (SELECT 1 FROM ttl_iis_actions_v2 a
                       WHERE a.workspace_id=NEW.workspace_id AND a.investigation_id=NEW.investigation_id
                         AND a.action_id=v_dep) THEN
            RAISE EXCEPTION 'Action dependency % must exist in the same investigation', v_dep;
        END IF;
    END LOOP;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_05_management_response_guard() RETURNS TRIGGER AS $$
DECLARE v_case_status TEXT;
BEGIN
    SELECT r.current_status INTO v_case_status
    FROM ttl_iis_recommendations_v2 r
    WHERE r.workspace_id=NEW.workspace_id AND r.investigation_id=NEW.investigation_id
      AND r.recommendation_id=NEW.recommendation_id AND r.current_version=NEW.recommendation_version
    FOR UPDATE;
    IF v_case_status IS DISTINCT FROM 'SUBMITTED' THEN
        RAISE EXCEPTION 'Management response requires the exact submitted recommendation version';
    END IF;
    IF NOT ttl_iis07_assignment_eligible(
        NEW.workspace_id, NEW.investigation_id, NEW.responding_assignment_id,
        NEW.responded_by_user_id, 'CASE_MANAGER', 'UPDATE', NEW.responded_at
    ) THEN RAISE EXCEPTION 'Management response requires an active, scoped and cleared CASE_MANAGER assignment with UPDATE ceiling'; END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id, NEW.investigation_id, NEW.responded_by_user_id) THEN
        RAISE EXCEPTION 'A management responder with an active case conflict must be recused';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_05_action_version_guard() RETURNS TRIGGER AS $$
DECLARE v_owner_type TEXT; v_owner_id TEXT; v_assignment_id TEXT; v_owner_role TEXT; v_dep TEXT; v_cycle BOOLEAN;
BEGIN
    IF NEW.version_number=1 THEN
        IF NEW.supersedes_version IS NOT NULL THEN RAISE EXCEPTION 'First action plan version cannot supersede'; END IF;
    ELSE
        IF NEW.supersedes_version<>NEW.version_number-1 OR NOT EXISTS (
            SELECT 1 FROM ttl_iis_action_versions_v2 p
            WHERE p.workspace_id=NEW.workspace_id AND p.investigation_id=NEW.investigation_id
              AND p.action_id=NEW.action_id AND p.version_number=NEW.supersedes_version
        ) THEN RAISE EXCEPTION 'Action plan versions must reference their immediate predecessor'; END IF;
    END IF;
    v_owner_type := NEW.action_plan_json #>> '{responsible_party,party_type}';
    v_owner_id := NEW.action_plan_json #>> '{responsible_party,party_id}';
    v_assignment_id := NEW.action_plan_json->>'owner_assignment_id';
    SELECT a.role INTO v_owner_role FROM ttl_iis_case_access_v2 a
    WHERE a.assignment_id=v_assignment_id AND a.workspace_id=NEW.workspace_id
      AND a.investigation_id=NEW.investigation_id AND a.principal_type='INTERNAL_USER'
      AND a.principal_id=v_owner_id;
    IF v_owner_type='INTERNAL_USER' AND (v_owner_role IS NULL OR NOT ttl_iis07_assignment_eligible(
        NEW.workspace_id, NEW.investigation_id, v_assignment_id, v_owner_id,
        v_owner_role, 'UPDATE', NEW.created_at
    )) THEN RAISE EXCEPTION 'Internal action owner must have the exact active, scoped and cleared case assignment with UPDATE ceiling'; END IF;
    FOR v_dep IN SELECT jsonb_array_elements_text(NEW.action_plan_json->'dependency_action_ids') LOOP
        IF v_dep=NEW.action_id OR NOT EXISTS (
            SELECT 1 FROM ttl_iis_actions_v2 a
            WHERE a.workspace_id=NEW.workspace_id AND a.investigation_id=NEW.investigation_id
              AND a.action_id=v_dep
        ) THEN RAISE EXCEPTION 'Action dependency % must be an existing different action in the same investigation', v_dep; END IF;
    END LOOP;
    WITH RECURSIVE dependency_walk(node, path, cycle) AS (
        SELECT dep.value, ARRAY[NEW.action_id, dep.value]::text[], dep.value=NEW.action_id
        FROM jsonb_array_elements_text(NEW.action_plan_json->'dependency_action_ids') AS dep(value)
        UNION ALL
        SELECT next_dep.value, w.path || next_dep.value, next_dep.value=ANY(w.path)
        FROM dependency_walk w
        JOIN ttl_iis_actions_v2 a ON a.workspace_id=NEW.workspace_id
          AND a.investigation_id=NEW.investigation_id AND a.action_id=w.node
        JOIN ttl_iis_action_versions_v2 av ON av.workspace_id=a.workspace_id
          AND av.investigation_id=a.investigation_id AND av.action_id=a.action_id
          AND av.version_number=a.current_version
        CROSS JOIN LATERAL jsonb_array_elements_text(av.action_plan_json->'dependency_action_ids') AS next_dep(value)
        WHERE NOT w.cycle AND cardinality(w.path)<100
    ) SELECT COALESCE(bool_or(cycle),FALSE) INTO v_cycle FROM dependency_walk;
    IF v_cycle THEN RAISE EXCEPTION 'Corrective action dependency graph cannot contain cycles'; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_05_recommendation_anchor_guard() RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP='UPDATE' THEN
        IF NEW.workspace_id<>OLD.workspace_id OR NEW.investigation_id<>OLD.investigation_id
           OR NEW.recommendation_id<>OLD.recommendation_id OR NEW.created_by_user_id<>OLD.created_by_user_id
           OR NEW.created_at<>OLD.created_at THEN
            RAISE EXCEPTION 'Recommendation identity is immutable';
        END IF;
        IF NEW.current_version=OLD.current_version AND NEW.current_status<>OLD.current_status THEN
            IF NOT ((OLD.current_status='DRAFT' AND NEW.current_status='SUBMITTED')
                    OR (OLD.current_status='SUBMITTED' AND NEW.current_status='RESPONDED')
                    OR (OLD.current_status IN ('DRAFT','SUBMITTED') AND NEW.current_status='WITHDRAWN')) THEN
                RAISE EXCEPTION 'Invalid recommendation status transition';
            END IF;
        ELSIF NEW.current_version=OLD.current_version+1 AND NEW.current_status='DRAFT'
              AND OLD.current_status IN ('DRAFT','SUBMITTED') THEN
            NULL;
        ELSIF NEW.current_version<>OLD.current_version OR NEW.current_status<>OLD.current_status THEN
            RAISE EXCEPTION 'Recommendation version/status transition is not permitted';
        END IF;
    END IF;
    IF TG_OP='UPDATE' AND NOT EXISTS (
        SELECT 1 FROM ttl_iis_recommendation_versions_v2 v
        WHERE v.workspace_id=NEW.workspace_id AND v.investigation_id=NEW.investigation_id
          AND v.recommendation_id=NEW.recommendation_id AND v.version_number=NEW.current_version
    ) THEN RAISE EXCEPTION 'Recommendation anchor must point to an existing immutable version'; END IF;
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_05_action_anchor_guard() RETURNS TRIGGER AS $$
DECLARE v_allowed BOOLEAN := FALSE;
BEGIN
    IF TG_OP='UPDATE' THEN
        IF NEW.workspace_id<>OLD.workspace_id OR NEW.investigation_id<>OLD.investigation_id
           OR NEW.action_id<>OLD.action_id OR NEW.recommendation_id<>OLD.recommendation_id
           OR NEW.recommendation_version<>OLD.recommendation_version OR NEW.response_id<>OLD.response_id
           OR NEW.created_by_user_id<>OLD.created_by_user_id OR NEW.created_at<>OLD.created_at THEN
            RAISE EXCEPTION 'Corrective-action identity is immutable';
        END IF;
        IF NEW.current_status<>OLD.current_status THEN
            v_allowed := CASE OLD.current_status
                WHEN 'OUTSTANDING' THEN NEW.current_status IN ('IN_PROGRESS','OVERDUE','DISPUTED','ESCALATED','COMPLETED','CANCELLED')
                WHEN 'IN_PROGRESS' THEN NEW.current_status IN ('OUTSTANDING','OVERDUE','DISPUTED','ESCALATED','COMPLETED','CANCELLED')
                WHEN 'OVERDUE' THEN NEW.current_status IN ('OUTSTANDING','IN_PROGRESS','DISPUTED','ESCALATED','COMPLETED','CANCELLED')
                WHEN 'DISPUTED' THEN NEW.current_status IN ('OUTSTANDING','IN_PROGRESS','ESCALATED','COMPLETED','CANCELLED')
                WHEN 'ESCALATED' THEN NEW.current_status IN ('OUTSTANDING','IN_PROGRESS','DISPUTED','COMPLETED','CANCELLED')
                WHEN 'DEFERRED' THEN NEW.current_status IN ('OUTSTANDING','CANCELLED')
                WHEN 'REFERRED' THEN NEW.current_status IN ('OUTSTANDING','CANCELLED')
                ELSE FALSE END;
            IF NOT v_allowed THEN RAISE EXCEPTION 'Invalid corrective-action status transition'; END IF;
        END IF;
        IF NEW.current_version NOT IN (OLD.current_version, OLD.current_version+1) THEN
            RAISE EXCEPTION 'Action plan version must remain unchanged or advance by exactly one';
        END IF;
        IF NEW.completion_validation_status<>OLD.completion_validation_status THEN
            IF NOT ((OLD.completion_validation_status='NOT_STARTED' AND NEW.completion_validation_status='EVIDENCE_PENDING')
                    OR (OLD.completion_validation_status='EVIDENCE_PENDING' AND NEW.completion_validation_status IN ('AWAITING_VALIDATION','VALIDATED','VALIDATION_REJECTED','NOT_APPLICABLE'))
                    OR (OLD.completion_validation_status='AWAITING_VALIDATION' AND NEW.completion_validation_status IN ('VALIDATED','VALIDATION_REJECTED'))
                    OR (OLD.completion_validation_status='VALIDATION_REJECTED' AND NEW.completion_validation_status IN ('EVIDENCE_PENDING','AWAITING_VALIDATION'))
                    ) THEN RAISE EXCEPTION 'Invalid completion validation lifecycle transition'; END IF;
        END IF;
        IF NEW.current_status='COMPLETED' AND NEW.completion_validation_status NOT IN ('EVIDENCE_PENDING','AWAITING_VALIDATION','VALIDATED','VALIDATION_REJECTED') THEN
            RAISE EXCEPTION 'Owner-reported completion must remain pending evidence/validation';
        END IF;
    END IF;
    IF TG_OP='UPDATE' AND NOT EXISTS (
        SELECT 1 FROM ttl_iis_action_versions_v2 v
        WHERE v.workspace_id=NEW.workspace_id AND v.investigation_id=NEW.investigation_id
          AND v.action_id=NEW.action_id AND v.version_number=NEW.current_version
    ) THEN RAISE EXCEPTION 'Action anchor must point to an existing immutable plan version'; END IF;
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_05_recommendation_event_pair_guard() RETURNS TRIGGER AS $$
DECLARE v_event_type TEXT; v_version INTEGER;
BEGIN
    v_event_type := CASE
        WHEN TG_OP='INSERT' THEN 'RECOMMENDATION_CREATED'
        WHEN NEW.current_version>OLD.current_version THEN 'RECOMMENDATION_REVISED'
        WHEN NEW.current_status='SUBMITTED' THEN 'RECOMMENDATION_SUBMITTED'
        WHEN NEW.current_status='RESPONDED' THEN 'MANAGEMENT_RESPONSE_RECORDED'
        WHEN NEW.current_status='WITHDRAWN' THEN 'RECOMMENDATION_WITHDRAWN'
        ELSE NULL END;
    v_version := NEW.current_version;
    IF NOT EXISTS (
        SELECT 1 FROM ttl_iis_recommendation_versions_v2 v
        WHERE v.workspace_id=NEW.workspace_id AND v.investigation_id=NEW.investigation_id
          AND v.recommendation_id=NEW.recommendation_id AND v.version_number=NEW.current_version
    ) THEN RAISE EXCEPTION 'Recommendation anchor must reference an existing immutable version'; END IF;
    IF v_event_type IS NULL OR NOT EXISTS (
        SELECT 1 FROM ttl_investigation_events_v2 e
        WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
          AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
          AND e.event_type=v_event_type
          AND e.payload_json->>'recommendation_id'=NEW.recommendation_id
          AND (e.payload_json->>'recommendation_version')::integer=v_version
          AND e.payload_json->>'to_status'=NEW.current_status
    ) THEN RAISE EXCEPTION 'Recommendation state change requires its exact case event in the same transaction'; END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_05_action_event_pair_guard() RETURNS TRIGGER AS $$
DECLARE v_event_type TEXT;
BEGIN
    v_event_type := CASE
        WHEN TG_OP='INSERT' THEN 'ACTION_CREATED'
        WHEN NEW.current_version>OLD.current_version THEN 'ACTION_PLAN_REVISED'
        WHEN NEW.current_status<>OLD.current_status OR NEW.completion_validation_status<>OLD.completion_validation_status THEN 'ACTION_STATUS_CHANGED'
        ELSE NULL END;
    IF NOT EXISTS (
        SELECT 1 FROM ttl_iis_action_versions_v2 v
        WHERE v.workspace_id=NEW.workspace_id AND v.investigation_id=NEW.investigation_id
          AND v.action_id=NEW.action_id AND v.version_number=NEW.current_version
    ) THEN RAISE EXCEPTION 'Action anchor must reference an existing immutable plan version'; END IF;
    IF v_event_type IS NULL OR NOT EXISTS (
        SELECT 1 FROM ttl_investigation_events_v2 e
        WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
          AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
          AND e.event_type=v_event_type
          AND e.payload_json->>'action_id'=NEW.action_id
          AND (e.payload_json->>'action_version')::integer=NEW.current_version
          AND e.payload_json->>'to_status'=NEW.current_status
    ) THEN RAISE EXCEPTION 'Corrective-action state/version change requires its exact case event in the same transaction'; END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis07_05_recommendation_version_validate
BEFORE INSERT ON ttl_iis_recommendation_versions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_05_recommendation_version_guard();
CREATE TRIGGER trg_iis07_05_recommendation_version_immutable
BEFORE UPDATE OR DELETE ON ttl_iis_recommendation_versions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_05_append_only_guard();
CREATE TRIGGER trg_iis07_05_management_response_validate
BEFORE INSERT ON ttl_iis_management_responses_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_05_management_response_guard();
CREATE TRIGGER trg_iis07_05_management_response_immutable
BEFORE UPDATE OR DELETE ON ttl_iis_management_responses_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_05_append_only_guard();
CREATE TRIGGER trg_iis07_05_action_version_validate
BEFORE INSERT ON ttl_iis_action_versions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_05_action_version_guard();
CREATE TRIGGER trg_iis07_05_action_version_immutable
BEFORE UPDATE OR DELETE ON ttl_iis_action_versions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_05_append_only_guard();
CREATE TRIGGER trg_iis07_05_recommendation_anchor_guard
BEFORE INSERT OR UPDATE ON ttl_iis_recommendations_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_05_recommendation_anchor_guard();
CREATE TRIGGER trg_iis07_05_action_anchor_guard
BEFORE INSERT OR UPDATE ON ttl_iis_actions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_05_action_anchor_guard();
CREATE CONSTRAINT TRIGGER trg_iis07_05_recommendation_event_pair
AFTER INSERT OR UPDATE ON ttl_iis_recommendations_v2
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ttl_iis07_05_recommendation_event_pair_guard();
CREATE CONSTRAINT TRIGGER trg_iis07_05_action_event_pair
AFTER INSERT OR UPDATE ON ttl_iis_actions_v2
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ttl_iis07_05_action_event_pair_guard();

COMMIT;
