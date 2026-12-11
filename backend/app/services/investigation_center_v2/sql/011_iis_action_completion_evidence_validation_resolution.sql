-- TTL IIS V2 — IIS-07 Batch 07-06: Action completion evidence, independent validation and issue resolution
-- PostgreSQL / Neon. Additive migration 011. Requires IIS-07 migration 010 and IIS-04 canonical evidence links.
-- Apply manually in Neon only after IIS07_0706_NEON_PREFLIGHT.sql returns READY_FOR_IIS07_0706_MIGRATION.
-- IIS stores Registry identity references, never canonical evidence payloads or artifacts.

BEGIN;
SET LOCAL search_path TO public;

DO $$
BEGIN
    IF to_regclass('public.ttl_investigation_cases_v2') IS NULL
       OR to_regclass('public.ttl_investigation_events_v2') IS NULL
       OR to_regclass('public.ttl_iis_case_access_v2') IS NULL
       OR to_regclass('public.ttl_iis_case_conflicts_v2') IS NULL
       OR to_regclass('public.ttl_iis_scope_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_evidence_links_v2') IS NULL
       OR to_regclass('public.ttl_iis_actions_v2') IS NULL
       OR to_regclass('public.ttl_iis_action_versions_v2') IS NULL THEN
        RAISE EXCEPTION 'IIS-07-06 prerequisites missing; require IIS-04 evidence links and IIS-07-01 through IIS-07-05 deployments';
    END IF;

    IF to_regclass('public.ttl_iis_action_completion_submissions_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_action_completion_evidence_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_action_completion_validations_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_action_resolution_assessments_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'One or more IIS-07-06 target tables already exist; inspect the 07-06 postcheck before considering any rerun';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_iis_actions_v2'::regclass
          AND conname='uq_iis07_action_case_identity' AND contype='u'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_iis_action_versions_v2'::regclass
          AND conname='uq_iis07_action_version_scope' AND contype='u'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_iis_evidence_links_v2'::regclass
          AND conname='uq_iis_evidence_link_case_identity' AND contype='u'
    ) THEN
        RAISE EXCEPTION 'Required exact case/action-version/evidence-link unique parent keys are missing';
    END IF;

    -- The case identity is supplied by IIS-01 as a standalone unique index,
    -- not as a UNIQUE constraint. It is the referenced key for this migration's
    -- composite case foreign keys. Validate exact ordered key columns and index health.
    IF NOT EXISTS (
        SELECT 1 FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid
        WHERE i.indrelid='public.ttl_investigation_cases_v2'::regclass
          AND idx.relname='uq_iis_cases_workspace_investigation'
          AND i.indisunique AND i.indisvalid AND i.indisready AND i.indislive
          AND i.indpred IS NULL AND i.indexprs IS NULL AND i.indnkeyatts=2
          AND i.indkey[0]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_investigation_cases_v2'::regclass AND attname='workspace_id')
          AND i.indkey[1]=(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_investigation_cases_v2'::regclass AND attname='investigation_id')
    ) THEN
        RAISE EXCEPTION 'Required IIS case identity unique index uq_iis_cases_workspace_investigation is missing, invalid or has different key order';
    END IF;

    IF to_regprocedure('public.ttl_iis07_assignment_eligible(integer,text,character varying,character varying,character varying,character varying,timestamp with time zone)') IS NULL
       OR to_regprocedure('public.ttl_iis07_has_active_conflict(integer,text,character varying)') IS NULL THEN
        RAISE EXCEPTION 'IIS-07-04 case-assignment and conflict validators are missing';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_actions_v2' AND column_name='completion_validation_status' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_actions_v2' AND column_name='issue_resolution_status' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_action_versions_v2' AND column_name='action_plan_json' AND data_type='jsonb')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_evidence_links_v2' AND column_name='canonical_evidence_id' AND data_type='text')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_evidence_links_v2' AND column_name='evidence_hash' AND data_type='character') THEN
        RAISE EXCEPTION 'IIS-07-06 prerequisite column/type contract differs from the reviewed IIS schema';
    END IF;
END $$;

-- One immutable submission envelope may contain multiple exact canonical Registry evidence links.
CREATE TABLE ttl_iis_action_completion_submissions_v2 (
    submission_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    action_id TEXT NOT NULL,
    action_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    submission_rationale TEXT NOT NULL,
    submitted_by_user_id VARCHAR(128) NOT NULL,
    submitted_assignment_id VARCHAR(256) NOT NULL,
    submission_payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    submitted_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_iis07_06_submission_case_identity UNIQUE (workspace_id, investigation_id, submission_id),
    CONSTRAINT uq_iis07_06_submission_action_identity UNIQUE (workspace_id, investigation_id, action_id, submission_id),
    CONSTRAINT uq_iis07_06_submission_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis07_06_submission_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_06_submission_action_scope FOREIGN KEY
        (workspace_id, investigation_id, action_id, action_version, scope_version_id, scope_version_number)
        REFERENCES ttl_iis_action_versions_v2
        (workspace_id, investigation_id, action_id, version_number, scope_version_id, scope_version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_06_submission_assignment FOREIGN KEY (submitted_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis07_06_submission_rationale CHECK (char_length(btrim(submission_rationale)) BETWEEN 16 AND 4000),
    CONSTRAINT ck_iis07_06_submission_hash CHECK (submission_payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis07_06_submission_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis07_06_submissions_action_time
    ON ttl_iis_action_completion_submissions_v2(workspace_id, investigation_id, action_id, submitted_at DESC);

-- Evidence payloads remain canonical in Evidence Registry. This table is a version/hash-bound reference projection only.
CREATE TABLE ttl_iis_action_completion_evidence_v2 (
    completion_evidence_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    submission_id TEXT NOT NULL,
    evidence_link_id TEXT NOT NULL,
    canonical_evidence_id TEXT NOT NULL,
    evidence_version INTEGER NOT NULL,
    evidence_type VARCHAR(96) NOT NULL,
    evidence_hash CHAR(64) NOT NULL,
    registry_lifecycle VARCHAR(48) NOT NULL,
    evidence_identity_snapshot_json JSONB NOT NULL,
    linked_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_iis07_06_completion_evidence_link UNIQUE
        (workspace_id, investigation_id, submission_id, evidence_link_id),
    CONSTRAINT fk_iis07_06_completion_evidence_submission FOREIGN KEY
        (workspace_id, investigation_id, submission_id)
        REFERENCES ttl_iis_action_completion_submissions_v2(workspace_id, investigation_id, submission_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_06_completion_evidence_registry_link FOREIGN KEY
        (workspace_id, investigation_id, evidence_link_id)
        REFERENCES ttl_iis_evidence_links_v2(workspace_id, investigation_id, evidence_link_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis07_06_completion_evidence_identity CHECK
        (evidence_version > 0 AND evidence_hash ~ '^[0-9a-f]{64}$'
         AND char_length(btrim(canonical_evidence_id)) BETWEEN 3 AND 256
         AND char_length(btrim(evidence_type)) BETWEEN 2 AND 96),
    CONSTRAINT ck_iis07_06_completion_evidence_snapshot CHECK (jsonb_typeof(evidence_identity_snapshot_json)='object')
);
CREATE INDEX ix_iis07_06_completion_evidence_canonical
    ON ttl_iis_action_completion_evidence_v2(workspace_id, canonical_evidence_id, evidence_version);

-- A single independent decision is recorded for each exact submission package.
CREATE TABLE ttl_iis_action_completion_validations_v2 (
    validation_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    action_id TEXT NOT NULL,
    submission_id TEXT NOT NULL,
    validator_user_id VARCHAR(128) NOT NULL,
    validator_assignment_id VARCHAR(256) NOT NULL,
    decision VARCHAR(16) NOT NULL,
    validation_rationale TEXT NOT NULL,
    validation_payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    validated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_iis07_06_validation_case_submission UNIQUE (workspace_id, investigation_id, submission_id),
    CONSTRAINT uq_iis07_06_validation_case_identity UNIQUE (workspace_id, investigation_id, action_id, validation_id),
    CONSTRAINT uq_iis07_06_validation_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis07_06_validation_submission FOREIGN KEY
        (workspace_id, investigation_id, action_id, submission_id)
        REFERENCES ttl_iis_action_completion_submissions_v2(workspace_id, investigation_id, action_id, submission_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_06_validation_assignment FOREIGN KEY (validator_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis07_06_validation_decision CHECK (decision IN ('ACCEPT','REJECT')),
    CONSTRAINT ck_iis07_06_validation_rationale CHECK (char_length(btrim(validation_rationale)) BETWEEN 16 AND 4000),
    CONSTRAINT ck_iis07_06_validation_hash CHECK (validation_payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis07_06_validation_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis07_06_validations_action_time
    ON ttl_iis_action_completion_validations_v2(workspace_id, investigation_id, action_id, validated_at DESC);

-- Issue resolution is a separate append-only assessment; validated action completion does not automatically resolve the issue.
CREATE TABLE ttl_iis_action_resolution_assessments_v2 (
    resolution_assessment_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    action_id TEXT NOT NULL,
    action_version INTEGER NOT NULL,
    assessment_version INTEGER NOT NULL,
    supersedes_version INTEGER,
    validation_id TEXT,
    resolution_status VARCHAR(24) NOT NULL,
    resolution_rationale TEXT NOT NULL,
    assessed_by_user_id VARCHAR(128) NOT NULL,
    assessor_assignment_id VARCHAR(256) NOT NULL,
    assessment_payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    assessed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_iis07_06_resolution_case_identity UNIQUE (workspace_id, investigation_id, action_id, assessment_version),
    CONSTRAINT uq_iis07_06_resolution_identity UNIQUE (workspace_id, investigation_id, resolution_assessment_id),
    CONSTRAINT uq_iis07_06_resolution_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis07_06_resolution_action_version FOREIGN KEY
        (workspace_id, investigation_id, action_id, action_version)
        REFERENCES ttl_iis_action_versions_v2(workspace_id, investigation_id, action_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_06_resolution_supersedes FOREIGN KEY
        (workspace_id, investigation_id, action_id, supersedes_version)
        REFERENCES ttl_iis_action_resolution_assessments_v2(workspace_id, investigation_id, action_id, assessment_version) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_06_resolution_validation FOREIGN KEY
        (workspace_id, investigation_id, action_id, validation_id)
        REFERENCES ttl_iis_action_completion_validations_v2(workspace_id, investigation_id, action_id, validation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_06_resolution_assignment FOREIGN KEY (assessor_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis07_06_resolution_chain CHECK
        (assessment_version > 0 AND ((assessment_version=1 AND supersedes_version IS NULL)
          OR (assessment_version>1 AND supersedes_version=assessment_version-1))),
    CONSTRAINT ck_iis07_06_resolution_status CHECK (resolution_status IN ('RESOLVED','UNRESOLVED','NOT_APPLICABLE')),
    CONSTRAINT ck_iis07_06_resolution_rationale CHECK (char_length(btrim(resolution_rationale)) BETWEEN 16 AND 4000),
    CONSTRAINT ck_iis07_06_resolution_basis CHECK (resolution_status <> 'RESOLVED' OR validation_id IS NOT NULL),
    CONSTRAINT ck_iis07_06_resolution_hash CHECK (assessment_payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis07_06_resolution_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis07_06_resolution_action_time
    ON ttl_iis_action_resolution_assessments_v2(workspace_id, investigation_id, action_id, assessment_version DESC);

-- Shared append-only guard for the four completion/validation/resolution history tables.
CREATE OR REPLACE FUNCTION ttl_iis07_06_append_only_guard() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS-07-06 completion evidence, validation and resolution history is append-only';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_06_submission_guard() RETURNS TRIGGER AS $$
DECLARE v_action ttl_iis_actions_v2%ROWTYPE; v_plan JSONB; v_owner_type TEXT; v_owner_id TEXT;
        v_owner_assignment TEXT; v_role TEXT; v_initiator TEXT;
BEGIN
    SELECT * INTO v_action FROM ttl_iis_actions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND action_id=NEW.action_id;
    IF NOT FOUND OR v_action.current_version<>NEW.action_version OR v_action.current_status<>'COMPLETED'
       OR v_action.completion_validation_status NOT IN ('EVIDENCE_PENDING','VALIDATION_REJECTED') THEN
        RAISE EXCEPTION 'Completion evidence submission must reference the current owner-reported completed action awaiting evidence or resubmission';
    END IF;
    SELECT action_plan_json INTO v_plan FROM ttl_iis_action_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND action_id=NEW.action_id AND version_number=NEW.action_version
       AND scope_version_id=NEW.scope_version_id AND scope_version_number=NEW.scope_version_number;
    IF v_plan IS NULL THEN RAISE EXCEPTION 'Completion evidence submission must match the exact action-plan scope version'; END IF;
    v_owner_type := v_plan #>> '{responsible_party,party_type}';
    v_owner_id := v_plan #>> '{responsible_party,party_id}';
    v_owner_assignment := v_plan->>'owner_assignment_id';
    SELECT role INTO v_role FROM ttl_iis_case_access_v2
     WHERE assignment_id=NEW.submitted_assignment_id AND workspace_id=NEW.workspace_id
       AND investigation_id=NEW.investigation_id AND principal_type='INTERNAL_USER'
       AND principal_id=NEW.submitted_by_user_id;
    IF v_role IS NULL OR NOT ttl_iis07_assignment_eligible(
        NEW.workspace_id,NEW.investigation_id,NEW.submitted_assignment_id,NEW.submitted_by_user_id,
        v_role,'UPDATE',NEW.submitted_at
    ) THEN RAISE EXCEPTION 'Completion evidence submitter assignment must be active, scoped, cleared and UPDATE-authorized'; END IF;
    IF v_owner_type='INTERNAL_USER' THEN
        IF NEW.submitted_by_user_id<>v_owner_id OR NEW.submitted_assignment_id<>v_owner_assignment THEN
            RAISE EXCEPTION 'Only the exact assigned internal action owner may submit owner completion evidence';
        END IF;
    ELSIF v_role NOT IN ('CASE_MANAGER','CASE_LEAD') THEN
        RAISE EXCEPTION 'Evidence for an external or organizational action owner must be submitted by a CASE_MANAGER or CASE_LEAD';
    END IF;
    SELECT initiated_by_user_id INTO v_initiator FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    IF NEW.submitted_by_user_id=v_initiator OR ttl_iis07_has_active_conflict(
        NEW.workspace_id,NEW.investigation_id,NEW.submitted_by_user_id
    ) THEN RAISE EXCEPTION 'Case initiator or conflicted principal cannot submit action completion evidence'; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_06_completion_evidence_guard() RETURNS TRIGGER AS $$
DECLARE v_link ttl_iis_evidence_links_v2%ROWTYPE;
BEGIN
    SELECT * INTO v_link FROM ttl_iis_evidence_links_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND evidence_link_id=NEW.evidence_link_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'Completion evidence must reference an existing case-linked canonical Registry record'; END IF;
    IF NEW.canonical_evidence_id IS DISTINCT FROM v_link.canonical_evidence_id
       OR NEW.evidence_version IS DISTINCT FROM v_link.evidence_version
       OR NEW.evidence_type IS DISTINCT FROM v_link.evidence_type
       OR lower(NEW.evidence_hash) IS DISTINCT FROM lower(v_link.evidence_hash)
       OR NEW.registry_lifecycle IS DISTINCT FROM v_link.registry_lifecycle THEN
        RAISE EXCEPTION 'Completion evidence Registry ID/version/type/hash/lifecycle must exactly match the canonical case evidence link';
    END IF;
    IF NEW.registry_lifecycle IN ('DELETED','PURGED','QUARANTINED','REJECTED','UNAVAILABLE') THEN
        RAISE EXCEPTION 'Unavailable or rejected Registry evidence cannot demonstrate action completion';
    END IF;
    IF NEW.evidence_identity_snapshot_json->>'canonical_evidence_id' IS DISTINCT FROM NEW.canonical_evidence_id
       OR (NEW.evidence_identity_snapshot_json->>'workspace_id')::integer IS DISTINCT FROM NEW.workspace_id
       OR (NEW.evidence_identity_snapshot_json->>'evidence_version')::integer IS DISTINCT FROM NEW.evidence_version
       OR lower(NEW.evidence_identity_snapshot_json->>'evidence_hash') IS DISTINCT FROM lower(NEW.evidence_hash) THEN
        RAISE EXCEPTION 'Completion evidence identity snapshot must preserve exact canonical Registry identity';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_06_validation_guard() RETURNS TRIGGER AS $$
DECLARE v_submission ttl_iis_action_completion_submissions_v2%ROWTYPE;
        v_action ttl_iis_actions_v2%ROWTYPE; v_plan JSONB; v_owner TEXT; v_initiator TEXT;
BEGIN
    SELECT * INTO v_submission FROM ttl_iis_action_completion_submissions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND action_id=NEW.action_id AND submission_id=NEW.submission_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'Independent validation requires the exact completion-evidence submission'; END IF;
    SELECT * INTO v_action FROM ttl_iis_actions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND action_id=NEW.action_id;
    IF NOT FOUND OR v_action.current_version<>v_submission.action_version
       OR v_action.completion_validation_status<>'AWAITING_VALIDATION' THEN
        RAISE EXCEPTION 'Action must still be awaiting validation for the submitted current plan version';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM ttl_iis_action_completion_evidence_v2 e
        WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
          AND e.submission_id=NEW.submission_id) THEN
        RAISE EXCEPTION 'Independent validation requires at least one canonical Registry evidence reference';
    END IF;
    IF NOT ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,
        NEW.validator_assignment_id,NEW.validator_user_id,'REVIEWER','REVIEW',NEW.validated_at) THEN
        RAISE EXCEPTION 'Completion validator must hold an active, scoped, cleared REVIEWER assignment';
    END IF;
    SELECT initiated_by_user_id INTO v_initiator FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    SELECT action_plan_json INTO v_plan FROM ttl_iis_action_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND action_id=NEW.action_id AND version_number=v_submission.action_version;
    v_owner := CASE WHEN v_plan #>> '{responsible_party,party_type}'='INTERNAL_USER'
                    THEN v_plan #>> '{responsible_party,party_id}'
                    ELSE NULL END;
    IF NEW.validator_user_id IN (COALESCE(v_initiator,''),COALESCE(v_action.created_by_user_id,''),
                                 COALESCE(v_owner,''),COALESCE(v_submission.submitted_by_user_id,'')) THEN
        RAISE EXCEPTION 'Validator must be independent of case initiator, action creator, owner and evidence submitter';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.validator_user_id) THEN
        RAISE EXCEPTION 'A principal with an active or unresolved case conflict cannot validate action completion';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_06_resolution_guard() RETURNS TRIGGER AS $$
DECLARE v_action ttl_iis_actions_v2%ROWTYPE; v_plan JSONB; v_owner TEXT;
        v_role TEXT; v_case_initiator TEXT;
BEGIN
    SELECT * INTO v_action FROM ttl_iis_actions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND action_id=NEW.action_id;
    IF NOT FOUND OR v_action.current_version<>NEW.action_version THEN
        RAISE EXCEPTION 'Issue resolution assessment must reference the current exact action-plan version';
    END IF;
    SELECT action_plan_json INTO v_plan FROM ttl_iis_action_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND action_id=NEW.action_id AND version_number=NEW.action_version;
    v_owner := CASE WHEN v_plan #>> '{responsible_party,party_type}'='INTERNAL_USER'
                    THEN v_plan #>> '{responsible_party,party_id}' ELSE NULL END;
    SELECT initiated_by_user_id INTO v_case_initiator FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    IF NEW.assessed_by_user_id IN (COALESCE(v_case_initiator,''),COALESCE(v_action.created_by_user_id,''),COALESCE(v_owner,'')) THEN
        RAISE EXCEPTION 'Case initiator, action creator or internal responsible owner cannot independently assess issue resolution';
    END IF;
    SELECT role INTO v_role FROM ttl_iis_case_access_v2
     WHERE assignment_id=NEW.assessor_assignment_id AND workspace_id=NEW.workspace_id
       AND investigation_id=NEW.investigation_id AND principal_type='INTERNAL_USER'
       AND principal_id=NEW.assessed_by_user_id;
    IF v_role NOT IN ('CASE_LEAD','CASE_MANAGER') OR NOT ttl_iis07_assignment_eligible(
        NEW.workspace_id,NEW.investigation_id,NEW.assessor_assignment_id,NEW.assessed_by_user_id,
        v_role,'UPDATE',NEW.assessed_at
    ) THEN RAISE EXCEPTION 'Issue resolution assessor must hold an active scoped CASE_LEAD or CASE_MANAGER assignment'; END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.assessed_by_user_id) THEN
        RAISE EXCEPTION 'A principal with an active or unresolved case conflict cannot assess issue resolution';
    END IF;
    IF NEW.resolution_status='RESOLVED' THEN
        IF v_action.completion_validation_status<>'VALIDATED' OR v_action.current_status<>'COMPLETED'
           OR NOT EXISTS (
               SELECT 1 FROM ttl_iis_action_completion_validations_v2 v
               JOIN ttl_iis_action_completion_submissions_v2 s
                 ON s.workspace_id=v.workspace_id AND s.investigation_id=v.investigation_id
                AND s.action_id=v.action_id AND s.submission_id=v.submission_id
               WHERE v.workspace_id=NEW.workspace_id AND v.investigation_id=NEW.investigation_id
                 AND v.action_id=NEW.action_id AND v.validation_id=NEW.validation_id
                 AND v.decision='ACCEPT' AND s.action_version=NEW.action_version
           ) THEN RAISE EXCEPTION 'RESOLVED requires owner-reported completion plus exact independently accepted evidence validation'; END IF;
    END IF;
    IF NEW.resolution_status='NOT_APPLICABLE' AND v_action.current_status NOT IN ('COMPLETED','REJECTED','REFERRED','CANCELLED') THEN
        RAISE EXCEPTION 'NOT_APPLICABLE requires a completed, rejected, referred or cancelled action';
    END IF;
    IF NEW.assessment_version>1 AND NOT EXISTS (
        SELECT 1 FROM ttl_iis_action_resolution_assessments_v2 p
        WHERE p.workspace_id=NEW.workspace_id AND p.investigation_id=NEW.investigation_id
          AND p.action_id=NEW.action_id AND p.assessment_version=NEW.assessment_version-1
          AND p.resolution_assessment_id IS NOT NULL
    ) THEN RAISE EXCEPTION 'Issue resolution assessment must supersede its immediate predecessor'; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Enforce allowed resolution-state changes on the mutable action anchor.
CREATE OR REPLACE FUNCTION ttl_iis07_06_action_state_guard() RETURNS TRIGGER AS $$
BEGIN
    IF NEW.completion_validation_status IS DISTINCT FROM OLD.completion_validation_status THEN
        IF NOT ((OLD.completion_validation_status='NOT_STARTED' AND NEW.completion_validation_status IN ('EVIDENCE_PENDING','NOT_APPLICABLE'))
             OR (OLD.completion_validation_status='EVIDENCE_PENDING' AND NEW.completion_validation_status IN ('AWAITING_VALIDATION','NOT_APPLICABLE'))
             OR (OLD.completion_validation_status='AWAITING_VALIDATION' AND NEW.completion_validation_status IN ('VALIDATED','VALIDATION_REJECTED','NOT_APPLICABLE'))
             OR (OLD.completion_validation_status='VALIDATION_REJECTED' AND NEW.completion_validation_status IN ('AWAITING_VALIDATION','NOT_APPLICABLE'))) THEN
            RAISE EXCEPTION 'Invalid completion-evidence validation-state transition';
        END IF;
        IF NEW.completion_validation_status IN ('EVIDENCE_PENDING','AWAITING_VALIDATION','VALIDATED','VALIDATION_REJECTED')
           AND NEW.current_status<>'COMPLETED' THEN
            RAISE EXCEPTION 'Completion evidence workflow states require owner-reported COMPLETED action status';
        END IF;
    END IF;
    IF NEW.issue_resolution_status IS DISTINCT FROM OLD.issue_resolution_status THEN
        IF NOT ((OLD.issue_resolution_status='NOT_ASSESSED' AND NEW.issue_resolution_status IN ('RESOLVED','UNRESOLVED','NOT_APPLICABLE'))
             OR (OLD.issue_resolution_status='UNRESOLVED' AND NEW.issue_resolution_status IN ('RESOLVED','NOT_APPLICABLE'))
             OR (OLD.issue_resolution_status='RESOLVED' AND NEW.issue_resolution_status IN ('UNRESOLVED','NOT_APPLICABLE'))
             OR (OLD.issue_resolution_status='NOT_APPLICABLE' AND NEW.issue_resolution_status IN ('UNRESOLVED','RESOLVED'))) THEN
            RAISE EXCEPTION 'Invalid issue-resolution reassessment transition';
        END IF;
        IF NEW.issue_resolution_status='RESOLVED'
           AND (NEW.completion_validation_status<>'VALIDATED' OR NEW.current_status<>'COMPLETED') THEN
            RAISE EXCEPTION 'Action issue cannot be marked RESOLVED before independent completion validation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Extend the 07-05 deferred event-pair validator to cover completion-validation
-- and issue-resolution anchor changes while preserving all prior creation/revision/status event requirements.
CREATE OR REPLACE FUNCTION ttl_iis07_05_action_event_pair_guard() RETURNS TRIGGER AS $$
DECLARE v_event_type TEXT; v_status_changed BOOLEAN; v_validation_changed BOOLEAN; v_resolution_changed BOOLEAN;
        v_event_payload JSONB; v_validation_id TEXT; v_submission_id TEXT; v_resolution_id TEXT;
BEGIN
    v_status_changed := TG_OP='INSERT' OR NEW.current_status IS DISTINCT FROM OLD.current_status;
    v_validation_changed := TG_OP='UPDATE' AND NEW.completion_validation_status IS DISTINCT FROM OLD.completion_validation_status;
    v_resolution_changed := TG_OP='UPDATE' AND NEW.issue_resolution_status IS DISTINCT FROM OLD.issue_resolution_status;
    v_event_type := CASE
        WHEN TG_OP='INSERT' THEN 'ACTION_CREATED'
        WHEN NEW.current_version>OLD.current_version THEN 'ACTION_PLAN_REVISED'
        WHEN v_status_changed OR v_validation_changed OR v_resolution_changed THEN 'ACTION_STATUS_CHANGED'
        ELSE NULL END;
    IF NOT EXISTS (
        SELECT 1 FROM ttl_iis_action_versions_v2 v
        WHERE v.workspace_id=NEW.workspace_id AND v.investigation_id=NEW.investigation_id
          AND v.action_id=NEW.action_id AND v.version_number=NEW.current_version
    ) THEN RAISE EXCEPTION 'Action anchor must reference an existing immutable plan version'; END IF;
    SELECT e.payload_json INTO v_event_payload FROM ttl_investigation_events_v2 e
     WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
       AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
       AND e.event_type=v_event_type AND e.payload_json->>'action_id'=NEW.action_id
       AND (e.payload_json->>'action_version')::integer=NEW.current_version
       AND e.payload_json->>'to_status'=NEW.current_status
       AND (NOT v_validation_changed OR e.payload_json->>'completion_validation_status'=NEW.completion_validation_status)
       AND (NOT v_resolution_changed OR e.payload_json->>'issue_resolution_status'=NEW.issue_resolution_status)
     ORDER BY e.occurred_at DESC LIMIT 1;
    IF v_event_payload IS NULL THEN
        RAISE EXCEPTION 'Action state/version/resolution change requires its exact case event in the same transaction';
    END IF;
    IF v_validation_changed THEN
        IF NEW.completion_validation_status='AWAITING_VALIDATION' THEN
            v_submission_id := v_event_payload->>'completion_submission_id';
            IF v_submission_id IS NULL OR NOT EXISTS (
                SELECT 1 FROM ttl_iis_action_completion_submissions_v2 s
                WHERE s.workspace_id=NEW.workspace_id AND s.investigation_id=NEW.investigation_id
                  AND s.action_id=NEW.action_id AND s.submission_id=v_submission_id
                  AND s.action_version=NEW.current_version
            ) THEN RAISE EXCEPTION 'AWAITING_VALIDATION requires the exact completion-evidence submission paired to the action event'; END IF;
        ELSIF NEW.completion_validation_status IN ('VALIDATED','VALIDATION_REJECTED') THEN
            v_validation_id := v_event_payload->>'validation_id';
            IF v_validation_id IS NULL OR NOT EXISTS (
                SELECT 1 FROM ttl_iis_action_completion_validations_v2 v
                JOIN ttl_iis_action_completion_submissions_v2 s
                  ON s.workspace_id=v.workspace_id AND s.investigation_id=v.investigation_id
                 AND s.action_id=v.action_id AND s.submission_id=v.submission_id
                WHERE v.workspace_id=NEW.workspace_id AND v.investigation_id=NEW.investigation_id
                  AND v.action_id=NEW.action_id AND v.validation_id=v_validation_id
                  AND s.action_version=NEW.current_version
                  AND ((NEW.completion_validation_status='VALIDATED' AND v.decision='ACCEPT')
                    OR (NEW.completion_validation_status='VALIDATION_REJECTED' AND v.decision='REJECT'))
            ) THEN RAISE EXCEPTION 'Completion validation state requires the exact independent decision record paired to the action event'; END IF;
        END IF;
    END IF;
    IF v_resolution_changed THEN
        v_resolution_id := v_event_payload->>'resolution_assessment_id';
        IF v_resolution_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM ttl_iis_action_resolution_assessments_v2 r
            WHERE r.workspace_id=NEW.workspace_id AND r.investigation_id=NEW.investigation_id
              AND r.action_id=NEW.action_id AND r.resolution_assessment_id=v_resolution_id
              AND r.action_version=NEW.current_version AND r.resolution_status=NEW.issue_resolution_status
        ) THEN RAISE EXCEPTION 'Issue-resolution state requires the exact append-only assessment paired to the action event'; END IF;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis07_06_submission_validate
BEFORE INSERT ON ttl_iis_action_completion_submissions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_06_submission_guard();
CREATE TRIGGER trg_iis07_06_submission_immutable
BEFORE UPDATE OR DELETE ON ttl_iis_action_completion_submissions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_06_append_only_guard();
CREATE TRIGGER trg_iis07_06_completion_evidence_validate
BEFORE INSERT ON ttl_iis_action_completion_evidence_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_06_completion_evidence_guard();
CREATE TRIGGER trg_iis07_06_completion_evidence_immutable
BEFORE UPDATE OR DELETE ON ttl_iis_action_completion_evidence_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_06_append_only_guard();
CREATE TRIGGER trg_iis07_06_validation_validate
BEFORE INSERT ON ttl_iis_action_completion_validations_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_06_validation_guard();
CREATE TRIGGER trg_iis07_06_validation_immutable
BEFORE UPDATE OR DELETE ON ttl_iis_action_completion_validations_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_06_append_only_guard();
CREATE TRIGGER trg_iis07_06_resolution_validate
BEFORE INSERT ON ttl_iis_action_resolution_assessments_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_06_resolution_guard();
CREATE TRIGGER trg_iis07_06_resolution_immutable
BEFORE UPDATE OR DELETE ON ttl_iis_action_resolution_assessments_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_06_append_only_guard();
CREATE TRIGGER trg_iis07_06_action_state_guard
BEFORE UPDATE ON ttl_iis_actions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_06_action_state_guard();

COMMIT;
