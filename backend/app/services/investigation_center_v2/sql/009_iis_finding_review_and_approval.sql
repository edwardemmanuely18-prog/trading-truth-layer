-- TTL IIS V2 — IIS-07 Batch 07-04: Independent finding/conclusion review and approval
-- PostgreSQL / Neon. Additive migration 009. Requires IIS-07 migration 008 and IIS-02 case assignments.
-- Apply manually in the intended Neon branch after IIS07_0704_NEON_PREFLIGHT.sql passes.
-- Review/decision ledgers are append-only.

BEGIN;
SET LOCAL search_path TO public;

DO $$
BEGIN
    IF to_regclass('public.ttl_iis_findings_v2') IS NULL
       OR to_regclass('public.ttl_iis_finding_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_conclusions_v2') IS NULL
       OR to_regclass('public.ttl_iis_conclusion_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_case_access_v2') IS NULL
       OR to_regclass('public.ttl_iis_case_conflicts_v2') IS NULL
       OR to_regclass('public.ttl_investigation_events_v2') IS NULL THEN
        RAISE EXCEPTION 'IIS-07-04 prerequisites are incomplete; run IIS07_0704_NEON_PREFLIGHT.sql and verify IIS-07-01 through IIS-07-03 first';
    END IF;

    IF to_regclass('public.ttl_iis_finding_reviews_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_finding_decisions_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_conclusion_reviews_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_conclusion_decisions_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'One or more IIS-07-04 target tables already exist; stop and inspect IIS07_0704_NEON_POSTCHECK.sql before applying or rerunning this migration';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_iis_case_access_v2'::regclass AND contype='p' AND conkey=ARRAY[(SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_iis_case_access_v2'::regclass AND attname='assignment_id')]::smallint[]) THEN
        RAISE EXCEPTION 'Case assignment_id primary-key prerequisite is missing';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid
        WHERE i.indrelid='public.ttl_investigation_cases_v2'::regclass
          AND idx.relname='uq_iis_cases_workspace_investigation'
          AND i.indisunique AND i.indisvalid AND i.indisready AND i.indislive AND i.indpred IS NULL
          -- indkey is zero-based int2vector; validate the two key positions
          -- without comparing its array bounds to a one-based ARRAY literal.
          AND i.indnkeyatts = 2
          AND i.indkey[0] = (SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_investigation_cases_v2'::regclass AND attname='workspace_id')
          AND i.indkey[1] = (SELECT attnum FROM pg_attribute WHERE attrelid='public.ttl_investigation_cases_v2'::regclass AND attname='investigation_id')
    ) THEN
        RAISE EXCEPTION 'Case composite unique index on (workspace_id, investigation_id) is missing or invalid';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_finding_versions_v2' AND column_name='workflow_status' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_finding_versions_v2' AND column_name='payload_hash' AND data_type='character')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_conclusion_versions_v2' AND column_name='workflow_status' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_case_access_v2' AND column_name='assignment_id' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_case_access_v2' AND column_name='principal_id' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_case_access_v2' AND column_name='actions_json' AND data_type='jsonb')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_case_access_v2' AND column_name='clearance_level' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_case_access_v2' AND column_name='access_boundary_json' AND data_type='jsonb')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_case_conflicts_v2' AND column_name='conflict_status' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_investigation_events_v2' AND column_name='payload_json' AND data_type='jsonb') THEN
        RAISE EXCEPTION 'IIS-07-04 prerequisite columns/types differ from the reviewed IIS-07-01 through IIS-07-03 schema';
    END IF;
END $$;

-- Immutable, version-specific independent reviewer record for a finding.
CREATE TABLE ttl_iis_finding_reviews_v2 (
    review_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    finding_id TEXT NOT NULL,
    finding_version INTEGER NOT NULL,
    reviewer_assignment_id VARCHAR(256) NOT NULL,
    reviewer_user_id VARCHAR(128) NOT NULL,
    review_decision VARCHAR(24) NOT NULL,
    rationale TEXT NOT NULL,
    reviewer_comments_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    challenge_references_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    record_payload_hash CHAR(64) NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT fk_iis07_finding_review_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_finding_review_version FOREIGN KEY
        (workspace_id, investigation_id, finding_id, finding_version)
        REFERENCES ttl_iis_finding_versions_v2(workspace_id, investigation_id, finding_id, finding_version) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_finding_review_assignment FOREIGN KEY (reviewer_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT uq_iis07_finding_review_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT uq_iis07_finding_review_decision_ref UNIQUE
        (workspace_id, investigation_id, finding_id, finding_version, review_id, reviewer_user_id, reviewer_assignment_id, review_decision),
    CONSTRAINT ck_iis07_finding_review_decision CHECK (review_decision IN ('RECOMMEND','CHALLENGE','RETURN_FOR_REVISION')),
    CONSTRAINT ck_iis07_finding_review_rationale CHECK (char_length(btrim(rationale)) BETWEEN 16 AND 5000),
    CONSTRAINT ck_iis07_finding_review_json CHECK
        (jsonb_typeof(reviewer_comments_json)='array' AND jsonb_array_length(reviewer_comments_json) <= 50
         AND jsonb_typeof(challenge_references_json)='array' AND jsonb_array_length(challenge_references_json) <= 100
         AND (review_decision <> 'CHALLENGE' OR jsonb_array_length(challenge_references_json) > 0)),
    CONSTRAINT ck_iis07_finding_review_hashes CHECK
        (record_payload_hash ~ '^[0-9a-f]{64}$' AND payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis07_finding_review_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis07_finding_reviews_version_time
    ON ttl_iis_finding_reviews_v2(workspace_id, investigation_id, finding_id, finding_version, reviewed_at DESC, review_id DESC);
CREATE INDEX ix_iis07_finding_reviews_reviewer_time
    ON ttl_iis_finding_reviews_v2(workspace_id, investigation_id, reviewer_user_id, reviewed_at DESC);

-- A final decision references the exact recommending review and the independent approver assignment.
CREATE TABLE ttl_iis_finding_decisions_v2 (
    decision_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    finding_id TEXT NOT NULL,
    finding_version INTEGER NOT NULL,
    review_id TEXT NOT NULL,
    reviewer_assignment_id VARCHAR(256) NOT NULL,
    reviewer_user_id VARCHAR(128) NOT NULL,
    approver_assignment_id VARCHAR(256) NOT NULL,
    approver_user_id VARCHAR(128) NOT NULL,
    review_decision VARCHAR(24) NOT NULL DEFAULT 'RECOMMEND',
    decision VARCHAR(24) NOT NULL,
    rationale TEXT NOT NULL,
    record_payload_hash CHAR(64) NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT fk_iis07_finding_decision_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_finding_decision_version FOREIGN KEY
        (workspace_id, investigation_id, finding_id, finding_version)
        REFERENCES ttl_iis_finding_versions_v2(workspace_id, investigation_id, finding_id, finding_version) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_finding_decision_review FOREIGN KEY
        (workspace_id, investigation_id, finding_id, finding_version, review_id, reviewer_user_id, reviewer_assignment_id, review_decision)
        REFERENCES ttl_iis_finding_reviews_v2
        (workspace_id, investigation_id, finding_id, finding_version, review_id, reviewer_user_id, reviewer_assignment_id, review_decision) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_finding_decision_approver_assignment FOREIGN KEY (approver_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT uq_iis07_finding_decision_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT uq_iis07_finding_one_decision UNIQUE (workspace_id, investigation_id, finding_id, finding_version),
    CONSTRAINT ck_iis07_finding_decision_recommendation CHECK (review_decision='RECOMMEND'),
    CONSTRAINT ck_iis07_finding_decision_value CHECK (decision IN ('APPROVE','RETURN_FOR_REVISION','DECLINE_APPROVAL')),
    CONSTRAINT ck_iis07_finding_decision_rationale CHECK (char_length(btrim(rationale)) BETWEEN 16 AND 5000),
    CONSTRAINT ck_iis07_finding_decision_separation CHECK (reviewer_user_id <> approver_user_id),
    CONSTRAINT ck_iis07_finding_decision_hashes CHECK
        (record_payload_hash ~ '^[0-9a-f]{64}$' AND payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis07_finding_decision_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis07_finding_decisions_case_time
    ON ttl_iis_finding_decisions_v2(workspace_id, investigation_id, decided_at DESC, decision_id);

-- Immutable, version-specific independent reviewer record for a conclusion.
CREATE TABLE ttl_iis_conclusion_reviews_v2 (
    review_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    conclusion_id TEXT NOT NULL,
    conclusion_version INTEGER NOT NULL,
    reviewer_assignment_id VARCHAR(256) NOT NULL,
    reviewer_user_id VARCHAR(128) NOT NULL,
    review_decision VARCHAR(24) NOT NULL,
    rationale TEXT NOT NULL,
    reviewer_comments_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    challenge_references_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    record_payload_hash CHAR(64) NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT fk_iis07_conclusion_review_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_conclusion_review_version FOREIGN KEY
        (workspace_id, investigation_id, conclusion_id, conclusion_version)
        REFERENCES ttl_iis_conclusion_versions_v2(workspace_id, investigation_id, conclusion_id, conclusion_version) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_conclusion_review_assignment FOREIGN KEY (reviewer_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT uq_iis07_conclusion_review_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT uq_iis07_conclusion_review_decision_ref UNIQUE
        (workspace_id, investigation_id, conclusion_id, conclusion_version, review_id, reviewer_user_id, reviewer_assignment_id, review_decision),
    CONSTRAINT ck_iis07_conclusion_review_decision CHECK (review_decision IN ('RECOMMEND','CHALLENGE','RETURN_FOR_REVISION')),
    CONSTRAINT ck_iis07_conclusion_review_rationale CHECK (char_length(btrim(rationale)) BETWEEN 16 AND 5000),
    CONSTRAINT ck_iis07_conclusion_review_json CHECK
        (jsonb_typeof(reviewer_comments_json)='array' AND jsonb_array_length(reviewer_comments_json) <= 50
         AND jsonb_typeof(challenge_references_json)='array' AND jsonb_array_length(challenge_references_json) <= 100
         AND (review_decision <> 'CHALLENGE' OR jsonb_array_length(challenge_references_json) > 0)),
    CONSTRAINT ck_iis07_conclusion_review_hashes CHECK
        (record_payload_hash ~ '^[0-9a-f]{64}$' AND payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis07_conclusion_review_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis07_conclusion_reviews_version_time
    ON ttl_iis_conclusion_reviews_v2(workspace_id, investigation_id, conclusion_id, conclusion_version, reviewed_at DESC, review_id DESC);
CREATE INDEX ix_iis07_conclusion_reviews_reviewer_time
    ON ttl_iis_conclusion_reviews_v2(workspace_id, investigation_id, reviewer_user_id, reviewed_at DESC);

CREATE TABLE ttl_iis_conclusion_decisions_v2 (
    decision_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    conclusion_id TEXT NOT NULL,
    conclusion_version INTEGER NOT NULL,
    review_id TEXT NOT NULL,
    reviewer_assignment_id VARCHAR(256) NOT NULL,
    reviewer_user_id VARCHAR(128) NOT NULL,
    approver_assignment_id VARCHAR(256) NOT NULL,
    approver_user_id VARCHAR(128) NOT NULL,
    review_decision VARCHAR(24) NOT NULL DEFAULT 'RECOMMEND',
    decision VARCHAR(24) NOT NULL,
    rationale TEXT NOT NULL,
    record_payload_hash CHAR(64) NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT fk_iis07_conclusion_decision_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_conclusion_decision_version FOREIGN KEY
        (workspace_id, investigation_id, conclusion_id, conclusion_version)
        REFERENCES ttl_iis_conclusion_versions_v2(workspace_id, investigation_id, conclusion_id, conclusion_version) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_conclusion_decision_review FOREIGN KEY
        (workspace_id, investigation_id, conclusion_id, conclusion_version, review_id, reviewer_user_id, reviewer_assignment_id, review_decision)
        REFERENCES ttl_iis_conclusion_reviews_v2
        (workspace_id, investigation_id, conclusion_id, conclusion_version, review_id, reviewer_user_id, reviewer_assignment_id, review_decision) ON DELETE RESTRICT,
    CONSTRAINT fk_iis07_conclusion_decision_approver_assignment FOREIGN KEY (approver_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT uq_iis07_conclusion_decision_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT uq_iis07_conclusion_one_decision UNIQUE (workspace_id, investigation_id, conclusion_id, conclusion_version),
    CONSTRAINT ck_iis07_conclusion_decision_recommendation CHECK (review_decision='RECOMMEND'),
    CONSTRAINT ck_iis07_conclusion_decision_value CHECK (decision IN ('APPROVE','RETURN_FOR_REVISION','DECLINE_APPROVAL')),
    CONSTRAINT ck_iis07_conclusion_decision_rationale CHECK (char_length(btrim(rationale)) BETWEEN 16 AND 5000),
    CONSTRAINT ck_iis07_conclusion_decision_separation CHECK (reviewer_user_id <> approver_user_id),
    CONSTRAINT ck_iis07_conclusion_decision_hashes CHECK
        (record_payload_hash ~ '^[0-9a-f]{64}$' AND payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis07_conclusion_decision_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis07_conclusion_decisions_case_time
    ON ttl_iis_conclusion_decisions_v2(workspace_id, investigation_id, decided_at DESC, decision_id);

-- Revalidate case access at the exact review/decision timestamp, including
-- assignment action ceiling, clearance and the same subject/claim boundary used
-- by Authorization V2 + IIS case access policy.
CREATE OR REPLACE FUNCTION ttl_iis07_assignment_eligible(
    p_workspace_id INTEGER, p_investigation_id TEXT, p_assignment_id VARCHAR(256),
    p_principal_id VARCHAR(128), p_role VARCHAR(32), p_required_action VARCHAR(32), p_at TIMESTAMPTZ
) RETURNS BOOLEAN AS $$
DECLARE v_case ttl_investigation_cases_v2%ROWTYPE;
BEGIN
    SELECT * INTO v_case FROM ttl_investigation_cases_v2
     WHERE workspace_id=p_workspace_id AND investigation_id=p_investigation_id;
    IF NOT FOUND THEN RETURN FALSE; END IF;
    RETURN EXISTS (
        SELECT 1 FROM ttl_iis_case_access_v2 a
        WHERE a.assignment_id=p_assignment_id AND a.workspace_id=p_workspace_id
          AND a.investigation_id=p_investigation_id AND a.principal_type='INTERNAL_USER'
          AND a.principal_id=p_principal_id AND a.role=p_role
          AND a.actions_json ? p_required_action
          AND a.effective_at <= p_at AND (a.expires_at IS NULL OR a.expires_at > p_at)
          AND (a.revoked_at IS NULL OR a.revoked_at > p_at)
          AND (CASE a.clearance_level WHEN 'INTERNAL' THEN 1 WHEN 'CONFIDENTIAL' THEN 2 WHEN 'RESTRICTED' THEN 3 ELSE 0 END)
              >= (CASE v_case.case_classification WHEN 'INTERNAL' THEN 1 WHEN 'CONFIDENTIAL' THEN 2 WHEN 'RESTRICTED' THEN 3 ELSE 99 END)
          AND a.access_boundary_json->'subject_reference' = v_case.subject_reference_json
          AND a.access_boundary_json->'claim_id' IS NOT DISTINCT FROM
              (CASE WHEN v_case.claim_id IS NULL THEN 'null'::jsonb ELSE to_jsonb(v_case.claim_id) END)
          AND a.access_boundary_json->'claim_version' IS NOT DISTINCT FROM
              (CASE WHEN v_case.version_number IS NULL THEN 'null'::jsonb ELSE to_jsonb(v_case.version_number) END)
    );
END;
$$ LANGUAGE plpgsql STABLE;

CREATE OR REPLACE FUNCTION ttl_iis07_has_active_conflict(
    p_workspace_id INTEGER, p_investigation_id TEXT, p_principal_id VARCHAR(128)
) RETURNS BOOLEAN AS $$
    SELECT EXISTS (
        SELECT 1 FROM ttl_iis_case_conflicts_v2 c
        WHERE c.workspace_id=p_workspace_id AND c.investigation_id=p_investigation_id
          AND c.principal_type='INTERNAL_USER' AND c.principal_id=p_principal_id
          AND c.conflict_status IN ('DECLARED','UNDER_REVIEW','RECUSAL_REQUIRED','RECUSAL_ACCEPTED')
    );
$$ LANGUAGE SQL STABLE;

-- Append-only guard shared by all four review/decision ledgers.
CREATE OR REPLACE FUNCTION ttl_iis07_review_append_only_guard() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS-07 review and decision history is append-only';
END;
$$ LANGUAGE plpgsql;

-- Review insert validates the exact immutable record, last submission actor, role assignment and final workflow state.
CREATE OR REPLACE FUNCTION ttl_iis07_validate_finding_review() RETURNS TRIGGER AS $$
DECLARE v_status TEXT; v_hash TEXT; v_creator TEXT; v_initiator TEXT; v_submitter TEXT;
BEGIN
    SELECT workflow_status, payload_hash, created_by_user_id INTO v_status, v_hash, v_creator
      FROM ttl_iis_finding_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND finding_id=NEW.finding_id AND finding_version=NEW.finding_version;
    SELECT initiated_by_user_id INTO v_initiator FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    SELECT actor_id INTO v_submitter FROM ttl_investigation_events_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND aggregate_type='CASE' AND aggregate_id=NEW.investigation_id
       AND event_type='FINDING_SUBMITTED_FOR_REVIEW'
       AND payload_json->>'finding_id'=NEW.finding_id
       AND payload_json->>'finding_version'=NEW.finding_version::TEXT
     ORDER BY event_sequence DESC LIMIT 1;
    IF v_submitter IS NULL THEN
        RAISE EXCEPTION 'An exact version submission event is required before independent review or approval';
    END IF;
    IF v_hash IS DISTINCT FROM NEW.record_payload_hash THEN RAISE EXCEPTION 'Finding review payload hash is not the exact immutable version hash'; END IF;
    IF NEW.reviewer_user_id IN (COALESCE(v_creator,''), COALESCE(v_initiator,''), COALESCE(v_submitter,'')) THEN
        RAISE EXCEPTION 'Finding author, submitter or case initiator cannot independently review';
    END IF;
    IF NOT ttl_iis07_assignment_eligible(NEW.workspace_id, NEW.investigation_id,
        NEW.reviewer_assignment_id, NEW.reviewer_user_id, 'REVIEWER', 'REVIEW', NEW.reviewed_at) THEN
        RAISE EXCEPTION 'Finding reviewer assignment was not active, scoped, cleared and authorized at review time';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id, NEW.investigation_id, NEW.reviewer_user_id) THEN
        RAISE EXCEPTION 'Finding reviewer has an active or unresolved case conflict';
    END IF;
    IF (NEW.review_decision='RECOMMEND' AND v_status <> 'UNDER_REVIEW')
       OR (NEW.review_decision IN ('CHALLENGE','RETURN_FOR_REVISION') AND v_status <> 'DRAFT') THEN
        RAISE EXCEPTION 'Finding workflow state does not match its recorded review decision';
    END IF;
    IF EXISTS (SELECT 1 FROM ttl_iis_case_access_v2 a
        WHERE a.workspace_id=NEW.workspace_id AND a.investigation_id=NEW.investigation_id
          AND a.principal_type='INTERNAL_USER' AND a.principal_id=NEW.reviewer_user_id
          AND a.role IN ('CASE_LEAD','CASE_MANAGER','INVESTIGATOR','APPROVER')
          AND a.effective_at <= NEW.reviewed_at AND (a.expires_at IS NULL OR a.expires_at > NEW.reviewed_at)
          AND (a.revoked_at IS NULL OR a.revoked_at > NEW.reviewed_at)) THEN
        RAISE EXCEPTION 'Finding reviewer has an incompatible operational or approver assignment';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM ttl_investigation_events_v2 e
        WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
          AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
          AND e.event_type='FINDING_REVIEW_RECORDED' AND e.actor_id=NEW.reviewer_user_id
          AND e.payload_json->>'review_id'=NEW.review_id
          AND e.payload_json->>'record_payload_hash'=NEW.record_payload_hash) THEN
        RAISE EXCEPTION 'Finding review record must be paired with its case event in the same transaction';
    END IF;
    IF EXISTS (
        SELECT 1 FROM jsonb_array_elements(NEW.challenge_references_json) x
        WHERE COALESCE(x->>'reference_type','') <> 'EVIDENCE_RELATIONSHIP'
           OR NOT EXISTS (SELECT 1 FROM ttl_iis_finding_evidence_relationships_v2 r
             WHERE r.workspace_id=NEW.workspace_id AND r.investigation_id=NEW.investigation_id
               AND r.finding_id=NEW.finding_id AND r.finding_version=NEW.finding_version
               AND r.relationship_id=x->>'reference_id')
    ) THEN RAISE EXCEPTION 'Finding challenge reference is not an evidence relationship on this exact finding version'; END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_validate_conclusion_review() RETURNS TRIGGER AS $$
DECLARE v_status TEXT; v_hash TEXT; v_creator TEXT; v_initiator TEXT; v_submitter TEXT;
BEGIN
    SELECT workflow_status, payload_hash, created_by_user_id INTO v_status, v_hash, v_creator
      FROM ttl_iis_conclusion_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND conclusion_id=NEW.conclusion_id AND conclusion_version=NEW.conclusion_version;
    SELECT initiated_by_user_id INTO v_initiator FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    SELECT actor_id INTO v_submitter FROM ttl_investigation_events_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND aggregate_type='CASE' AND aggregate_id=NEW.investigation_id
       AND event_type='CONCLUSION_SUBMITTED_FOR_REVIEW'
       AND payload_json->>'conclusion_id'=NEW.conclusion_id
       AND payload_json->>'conclusion_version'=NEW.conclusion_version::TEXT
     ORDER BY event_sequence DESC LIMIT 1;
    IF v_submitter IS NULL THEN
        RAISE EXCEPTION 'An exact version submission event is required before independent review or approval';
    END IF;
    IF v_hash IS DISTINCT FROM NEW.record_payload_hash THEN RAISE EXCEPTION 'Conclusion review payload hash is not the exact immutable version hash'; END IF;
    IF NEW.reviewer_user_id IN (COALESCE(v_creator,''), COALESCE(v_initiator,''), COALESCE(v_submitter,'')) THEN
        RAISE EXCEPTION 'Conclusion author, submitter or case initiator cannot independently review';
    END IF;
    IF NOT ttl_iis07_assignment_eligible(NEW.workspace_id, NEW.investigation_id,
        NEW.reviewer_assignment_id, NEW.reviewer_user_id, 'REVIEWER', 'REVIEW', NEW.reviewed_at) THEN
        RAISE EXCEPTION 'Conclusion reviewer assignment was not active, scoped, cleared and authorized at review time';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id, NEW.investigation_id, NEW.reviewer_user_id) THEN
        RAISE EXCEPTION 'Conclusion reviewer has an active or unresolved case conflict';
    END IF;
    IF (NEW.review_decision='RECOMMEND' AND v_status <> 'UNDER_REVIEW')
       OR (NEW.review_decision IN ('CHALLENGE','RETURN_FOR_REVISION') AND v_status <> 'DRAFT') THEN
        RAISE EXCEPTION 'Conclusion workflow state does not match its recorded review decision';
    END IF;
    IF EXISTS (SELECT 1 FROM ttl_iis_case_access_v2 a
        WHERE a.workspace_id=NEW.workspace_id AND a.investigation_id=NEW.investigation_id
          AND a.principal_type='INTERNAL_USER' AND a.principal_id=NEW.reviewer_user_id
          AND a.role IN ('CASE_LEAD','CASE_MANAGER','INVESTIGATOR','APPROVER')
          AND a.effective_at <= NEW.reviewed_at AND (a.expires_at IS NULL OR a.expires_at > NEW.reviewed_at)
          AND (a.revoked_at IS NULL OR a.revoked_at > NEW.reviewed_at)) THEN
        RAISE EXCEPTION 'Conclusion reviewer has an incompatible operational or approver assignment';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM ttl_investigation_events_v2 e
        WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
          AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
          AND e.event_type='CONCLUSION_REVIEW_RECORDED' AND e.actor_id=NEW.reviewer_user_id
          AND e.payload_json->>'review_id'=NEW.review_id
          AND e.payload_json->>'record_payload_hash'=NEW.record_payload_hash) THEN
        RAISE EXCEPTION 'Conclusion review record must be paired with its case event in the same transaction';
    END IF;
    IF EXISTS (
        SELECT 1 FROM jsonb_array_elements(NEW.challenge_references_json) x
        WHERE COALESCE(x->>'reference_type','') <> 'FINDING_VERSION'
           OR NOT EXISTS (SELECT 1 FROM ttl_iis_conclusion_finding_refs_v2 r
             WHERE r.workspace_id=NEW.workspace_id AND r.investigation_id=NEW.investigation_id
               AND r.conclusion_id=NEW.conclusion_id AND r.conclusion_version=NEW.conclusion_version
               AND r.finding_id=x->>'reference_id'
               AND r.finding_version=(x->>'reference_version')::INTEGER)
    ) THEN RAISE EXCEPTION 'Conclusion challenge reference is not an exact finding version linked to this conclusion version'; END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_validate_finding_decision() RETURNS TRIGGER AS $$
DECLARE v_status TEXT; v_hash TEXT; v_creator TEXT; v_initiator TEXT; v_submitter TEXT;
        r_decision TEXT; r_hash TEXT; r_reviewer TEXT; r_assignment TEXT; r_time TIMESTAMPTZ;
BEGIN
    SELECT workflow_status, payload_hash, created_by_user_id INTO v_status, v_hash, v_creator
      FROM ttl_iis_finding_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND finding_id=NEW.finding_id AND finding_version=NEW.finding_version;
    SELECT initiated_by_user_id INTO v_initiator FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    SELECT actor_id INTO v_submitter FROM ttl_investigation_events_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND aggregate_type='CASE' AND aggregate_id=NEW.investigation_id
       AND event_type='FINDING_SUBMITTED_FOR_REVIEW'
       AND payload_json->>'finding_id'=NEW.finding_id
       AND payload_json->>'finding_version'=NEW.finding_version::TEXT
     ORDER BY event_sequence DESC LIMIT 1;
    IF v_submitter IS NULL THEN
        RAISE EXCEPTION 'An exact version submission event is required before independent review or approval';
    END IF;
    SELECT review_decision, record_payload_hash, reviewer_user_id, reviewer_assignment_id, reviewed_at
      INTO r_decision, r_hash, r_reviewer, r_assignment, r_time
      FROM ttl_iis_finding_reviews_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND finding_id=NEW.finding_id AND finding_version=NEW.finding_version AND review_id=NEW.review_id;
    IF r_decision IS DISTINCT FROM 'RECOMMEND' OR r_hash IS DISTINCT FROM v_hash OR NEW.record_payload_hash IS DISTINCT FROM v_hash THEN
        RAISE EXCEPTION 'Final finding decision requires the exact independent recommendation for this immutable record version';
    END IF;
    IF r_reviewer IS DISTINCT FROM NEW.reviewer_user_id OR r_assignment IS DISTINCT FROM NEW.reviewer_assignment_id THEN
        RAISE EXCEPTION 'Finding decision reviewer identity/assignment differs from the referenced review';
    END IF;
    IF EXISTS (SELECT 1 FROM ttl_iis_finding_reviews_v2 r WHERE r.workspace_id=NEW.workspace_id
        AND r.investigation_id=NEW.investigation_id AND r.finding_id=NEW.finding_id
        AND r.finding_version=NEW.finding_version AND (r.reviewed_at, r.review_id) > (r_time, NEW.review_id)) THEN
        RAISE EXCEPTION 'Final finding decision must cite the latest review round';
    END IF;
    IF NEW.approver_user_id IN (COALESCE(v_creator,''), COALESCE(v_initiator,''), COALESCE(v_submitter,''), COALESCE(r_reviewer,'')) THEN
        RAISE EXCEPTION 'Finding approver must be independent of author, submitter, initiator and reviewer';
    END IF;
    IF NOT ttl_iis07_assignment_eligible(NEW.workspace_id, NEW.investigation_id,
        NEW.approver_assignment_id, NEW.approver_user_id, 'APPROVER', 'APPROVE', NEW.decided_at) THEN
        RAISE EXCEPTION 'Finding approver assignment was not active, scoped, cleared and authorized at decision time';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id, NEW.investigation_id, NEW.approver_user_id) THEN
        RAISE EXCEPTION 'Finding approver has an active or unresolved case conflict';
    END IF;
    IF EXISTS (SELECT 1 FROM ttl_iis_case_access_v2 a
        WHERE a.workspace_id=NEW.workspace_id AND a.investigation_id=NEW.investigation_id
          AND a.principal_type='INTERNAL_USER' AND a.principal_id=NEW.approver_user_id
          AND a.role IN ('CASE_LEAD','CASE_MANAGER','INVESTIGATOR','REVIEWER')
          AND a.effective_at <= NEW.decided_at AND (a.expires_at IS NULL OR a.expires_at > NEW.decided_at)
          AND (a.revoked_at IS NULL OR a.revoked_at > NEW.decided_at)) THEN
        RAISE EXCEPTION 'Finding approver has an incompatible operational or reviewer assignment';
    END IF;
    IF (NEW.decision='APPROVE' AND v_status <> 'APPROVED')
       OR (NEW.decision IN ('RETURN_FOR_REVISION','DECLINE_APPROVAL') AND v_status <> 'DRAFT') THEN
        RAISE EXCEPTION 'Finding workflow state does not match its final approval decision';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM ttl_investigation_events_v2 e
        WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
          AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
          AND e.event_type='FINDING_DECIDED' AND e.actor_id=NEW.approver_user_id
          AND e.payload_json->>'decision_id'=NEW.decision_id
          AND e.payload_json->>'review_id'=NEW.review_id
          AND e.payload_json->>'record_payload_hash'=NEW.record_payload_hash) THEN
        RAISE EXCEPTION 'Finding final decision must be paired with its case event in the same transaction';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis07_validate_conclusion_decision() RETURNS TRIGGER AS $$
DECLARE v_status TEXT; v_hash TEXT; v_creator TEXT; v_initiator TEXT; v_submitter TEXT;
        r_decision TEXT; r_hash TEXT; r_reviewer TEXT; r_assignment TEXT; r_time TIMESTAMPTZ;
BEGIN
    SELECT workflow_status, payload_hash, created_by_user_id INTO v_status, v_hash, v_creator
      FROM ttl_iis_conclusion_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND conclusion_id=NEW.conclusion_id AND conclusion_version=NEW.conclusion_version;
    SELECT initiated_by_user_id INTO v_initiator FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    SELECT actor_id INTO v_submitter FROM ttl_investigation_events_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND aggregate_type='CASE' AND aggregate_id=NEW.investigation_id
       AND event_type='CONCLUSION_SUBMITTED_FOR_REVIEW'
       AND payload_json->>'conclusion_id'=NEW.conclusion_id
       AND payload_json->>'conclusion_version'=NEW.conclusion_version::TEXT
     ORDER BY event_sequence DESC LIMIT 1;
    IF v_submitter IS NULL THEN
        RAISE EXCEPTION 'An exact version submission event is required before independent review or approval';
    END IF;
    SELECT review_decision, record_payload_hash, reviewer_user_id, reviewer_assignment_id, reviewed_at
      INTO r_decision, r_hash, r_reviewer, r_assignment, r_time
      FROM ttl_iis_conclusion_reviews_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND conclusion_id=NEW.conclusion_id AND conclusion_version=NEW.conclusion_version AND review_id=NEW.review_id;
    IF r_decision IS DISTINCT FROM 'RECOMMEND' OR r_hash IS DISTINCT FROM v_hash OR NEW.record_payload_hash IS DISTINCT FROM v_hash THEN
        RAISE EXCEPTION 'Final conclusion decision requires the exact independent recommendation for this immutable record version';
    END IF;
    IF r_reviewer IS DISTINCT FROM NEW.reviewer_user_id OR r_assignment IS DISTINCT FROM NEW.reviewer_assignment_id THEN
        RAISE EXCEPTION 'Conclusion decision reviewer identity/assignment differs from the referenced review';
    END IF;
    IF EXISTS (SELECT 1 FROM ttl_iis_conclusion_reviews_v2 r WHERE r.workspace_id=NEW.workspace_id
        AND r.investigation_id=NEW.investigation_id AND r.conclusion_id=NEW.conclusion_id
        AND r.conclusion_version=NEW.conclusion_version AND (r.reviewed_at, r.review_id) > (r_time, NEW.review_id)) THEN
        RAISE EXCEPTION 'Final conclusion decision must cite the latest review round';
    END IF;
    IF NEW.approver_user_id IN (COALESCE(v_creator,''), COALESCE(v_initiator,''), COALESCE(v_submitter,''), COALESCE(r_reviewer,'')) THEN
        RAISE EXCEPTION 'Conclusion approver must be independent of author, submitter, initiator and reviewer';
    END IF;
    IF NOT ttl_iis07_assignment_eligible(NEW.workspace_id, NEW.investigation_id,
        NEW.approver_assignment_id, NEW.approver_user_id, 'APPROVER', 'APPROVE', NEW.decided_at) THEN
        RAISE EXCEPTION 'Conclusion approver assignment was not active, scoped, cleared and authorized at decision time';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id, NEW.investigation_id, NEW.approver_user_id) THEN
        RAISE EXCEPTION 'Conclusion approver has an active or unresolved case conflict';
    END IF;
    IF EXISTS (SELECT 1 FROM ttl_iis_case_access_v2 a
        WHERE a.workspace_id=NEW.workspace_id AND a.investigation_id=NEW.investigation_id
          AND a.principal_type='INTERNAL_USER' AND a.principal_id=NEW.approver_user_id
          AND a.role IN ('CASE_LEAD','CASE_MANAGER','INVESTIGATOR','REVIEWER')
          AND a.effective_at <= NEW.decided_at AND (a.expires_at IS NULL OR a.expires_at > NEW.decided_at)
          AND (a.revoked_at IS NULL OR a.revoked_at > NEW.decided_at)) THEN
        RAISE EXCEPTION 'Conclusion approver has an incompatible operational or reviewer assignment';
    END IF;
    IF (NEW.decision='APPROVE' AND v_status <> 'APPROVED')
       OR (NEW.decision IN ('RETURN_FOR_REVISION','DECLINE_APPROVAL') AND v_status <> 'DRAFT') THEN
        RAISE EXCEPTION 'Conclusion workflow state does not match its final approval decision';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM ttl_investigation_events_v2 e
        WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
          AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
          AND e.event_type='CONCLUSION_DECIDED' AND e.actor_id=NEW.approver_user_id
          AND e.payload_json->>'decision_id'=NEW.decision_id
          AND e.payload_json->>'review_id'=NEW.review_id
          AND e.payload_json->>'record_payload_hash'=NEW.record_payload_hash) THEN
        RAISE EXCEPTION 'Conclusion final decision must be paired with its case event in the same transaction';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

-- Review and approval history is append-only.
CREATE TRIGGER trg_iis07_finding_review_immutable BEFORE UPDATE OR DELETE ON ttl_iis_finding_reviews_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_review_append_only_guard();
CREATE TRIGGER trg_iis07_finding_decision_immutable BEFORE UPDATE OR DELETE ON ttl_iis_finding_decisions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_review_append_only_guard();
CREATE TRIGGER trg_iis07_conclusion_review_immutable BEFORE UPDATE OR DELETE ON ttl_iis_conclusion_reviews_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_review_append_only_guard();
CREATE TRIGGER trg_iis07_conclusion_decision_immutable BEFORE UPDATE OR DELETE ON ttl_iis_conclusion_decisions_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_review_append_only_guard();

-- Deferred validators see the final version workflow status after the complete transaction.
CREATE CONSTRAINT TRIGGER trg_iis07_finding_review_validate
AFTER INSERT ON ttl_iis_finding_reviews_v2 DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_validate_finding_review();
CREATE CONSTRAINT TRIGGER trg_iis07_finding_decision_validate
AFTER INSERT ON ttl_iis_finding_decisions_v2 DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_validate_finding_decision();
CREATE CONSTRAINT TRIGGER trg_iis07_conclusion_review_validate
AFTER INSERT ON ttl_iis_conclusion_reviews_v2 DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_validate_conclusion_review();
CREATE CONSTRAINT TRIGGER trg_iis07_conclusion_decision_validate
AFTER INSERT ON ttl_iis_conclusion_decisions_v2 DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION ttl_iis07_validate_conclusion_decision();

COMMIT;
