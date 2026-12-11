-- TTL IIS V2 — IIS-08-02: Investigation report contracts, versions and approval records.
-- PostgreSQL / Neon. Additive, transaction-wrapped migration 012.
-- Execute manually in Neon only after IIS08_02_NEON_PREFLIGHT.sql returns READY_FOR_IIS08_02_MIGRATION.
-- IIS stores canonical source references and hashes, never copied source evidence payloads.

BEGIN;
SET LOCAL search_path TO public;

DO $$
BEGIN
    IF to_regclass('public.ttl_investigation_cases_v2') IS NULL
       OR to_regclass('public.ttl_investigation_events_v2') IS NULL
       OR to_regclass('public.ttl_iis_case_access_v2') IS NULL
       OR to_regclass('public.ttl_iis_scope_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_findings_v2') IS NULL
       OR to_regclass('public.ttl_iis_finding_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_conclusions_v2') IS NULL
       OR to_regclass('public.ttl_iis_conclusion_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_evidence_links_v2') IS NULL
       OR to_regclass('public.ttl_iis_analysis_workpapers_v2') IS NULL
       OR to_regclass('public.ttl_iis_temporal_reconstructions_v2') IS NULL
       OR to_regclass('public.ttl_iis_action_versions_v2') IS NULL THEN
        RAISE EXCEPTION 'IIS-08-02 prerequisites missing; require IIS-01 through IIS-07 completed migrations';
    END IF;

    IF to_regclass('public.ttl_iis_reports_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_report_versions_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_report_reviews_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_report_approvals_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'One or more IIS-08-02 target tables already exist; inspect IIS08_02_NEON_POSTCHECK.sql before taking further action';
    END IF;

    IF to_regclass('public.uq_iis_cases_workspace_investigation') IS NULL
       OR to_regclass('public.uq_iis_scope_reference') IS NULL THEN
        RAISE EXCEPTION 'Required IIS case/scope identity indexes are missing';
    END IF;

    IF to_regprocedure('public.ttl_iis07_assignment_eligible(integer,text,character varying,character varying,character varying,character varying,timestamp with time zone)') IS NULL
       OR to_regprocedure('public.ttl_iis07_has_active_conflict(integer,text,character varying)') IS NULL THEN
        RAISE EXCEPTION 'IIS-07 independent-review assignment/conflict guards are missing';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_investigation_cases_v2' AND column_name='authority_status' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_scope_versions_v2' AND column_name='scope_hash' AND data_type='character')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_finding_versions_v2' AND column_name='workflow_status' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_conclusion_versions_v2' AND column_name='workflow_status' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_evidence_links_v2' AND column_name='evidence_version' AND data_type='integer')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_action_versions_v2' AND column_name='plan_hash' AND data_type='character')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_investigation_events_v2' AND column_name='payload_json' AND data_type='jsonb')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_investigation_events_v2' AND column_name='actor_id' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_case_access_v2' AND column_name='actions_json' AND data_type='jsonb')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_case_access_v2' AND column_name='access_boundary_json' AND data_type='jsonb')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_analysis_workpapers_v2' AND column_name='workplan_version' AND data_type='integer')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_historical_replays_v2' AND column_name='snapshot_hash' AND data_type='character') THEN
        RAISE EXCEPTION 'IIS-08-02 source contract columns/types differ from the reviewed repository baseline';
    END IF;
END $$;

-- Exact scope identity is strengthened for report-version composite references.
CREATE UNIQUE INDEX uq_iis08_report_scope_case_identity
    ON ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, version_number);

-- Stable report identity. Report type is fixed for the identity; content/audience/method/snapshot are versioned.
CREATE TABLE ttl_iis_reports_v2 (
    report_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    report_type VARCHAR(64) NOT NULL,
    current_version INTEGER NOT NULL DEFAULT 1,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_by_assignment_id VARCHAR(256) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_iis08_report_case_identity UNIQUE (workspace_id, investigation_id, report_id),
    CONSTRAINT fk_iis08_report_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis08_report_creator_assignment FOREIGN KEY (created_by_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis08_report_type CHECK (report_type IN (
        'EXECUTIVE_INVESTIGATION_SUMMARY','DETAILED_INVESTIGATION_REPORT',
        'EVIDENCE_DISCREPANCY_REPORT','TEMPORAL_RECONSTRUCTION_REPORT',
        'FINANCIAL_RECONCILIATION_INVESTIGATION_REPORT','INSTITUTIONAL_EVENT_REPORT',
        'ACTION_FOLLOW_UP_REPORT')),
    CONSTRAINT ck_iis08_report_current_version CHECK (current_version > 0)
);
CREATE INDEX ix_iis08_reports_case_type_created
    ON ttl_iis_reports_v2(workspace_id, investigation_id, report_type, created_at DESC);

-- Report creation must be backed by an active, conflict-free case-operational assignment.
CREATE OR REPLACE FUNCTION ttl_iis08_validate_report_identity_insert() RETURNS TRIGGER AS $$
DECLARE v_case_status TEXT; v_authority_status TEXT; v_creator_eligible BOOLEAN;
BEGIN
    IF NEW.current_version <> 1 THEN
        RAISE EXCEPTION 'A new IIS report identity must begin at version 1';
    END IF;
    SELECT status, authority_status INTO v_case_status, v_authority_status
      FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    IF v_authority_status IS DISTINCT FROM 'AUTHORIZED'
       OR COALESCE(upper(v_case_status),'') IN ('CLOSED','RESOLVED','CANCELLED') THEN
        RAISE EXCEPTION 'IIS report creation requires an authorized, active investigation';
    END IF;
    v_creator_eligible :=
        ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'CASE_LEAD','MANAGE_REPORTS',NEW.created_at)
        OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'CASE_MANAGER','MANAGE_REPORTS',NEW.created_at)
        OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'INVESTIGATOR','MANAGE_REPORTS',NEW.created_at);
    IF NOT COALESCE(v_creator_eligible,FALSE) THEN
        RAISE EXCEPTION 'Report creator must hold an active case-operational assignment with MANAGE_REPORTS';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.created_by_user_id) THEN
        RAISE EXCEPTION 'Report creator has an active or unresolved case conflict';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_iis08_validate_report_identity_insert
    BEFORE INSERT ON ttl_iis_reports_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis08_validate_report_identity_insert();

-- Immutable report-version content. Only workflow_status/updated_at can transition in place.
CREATE TABLE ttl_iis_report_versions_v2 (
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    report_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    supersedes_version INTEGER,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    title VARCHAR(300) NOT NULL,
    purpose TEXT NOT NULL,
    audience VARCHAR(32) NOT NULL,
    disclosure_layer VARCHAR(40) NOT NULL,
    classification VARCHAR(24) NOT NULL,
    layout_id VARCHAR(64) NOT NULL,
    layout_version VARCHAR(32) NOT NULL,
    methodology_json JSONB NOT NULL,
    source_snapshot_json JSONB NOT NULL,
    source_snapshot_sha256 CHAR(64) NOT NULL,
    contract_json JSONB NOT NULL,
    contract_hash CHAR(64) NOT NULL,
    workflow_status VARCHAR(32) NOT NULL DEFAULT 'DRAFT',
    idempotency_key VARCHAR(256) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_by_assignment_id VARCHAR(256) NOT NULL,
    submitted_by_user_id VARCHAR(128),
    submitted_by_assignment_id VARCHAR(256),
    submitted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_iis08_report_version PRIMARY KEY (workspace_id, investigation_id, report_id, version_number),
    CONSTRAINT uq_iis08_report_version_scope UNIQUE
        (workspace_id, investigation_id, report_id, version_number, scope_version_id, scope_version_number),
    CONSTRAINT uq_iis08_report_version_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis08_report_version_anchor FOREIGN KEY (workspace_id, investigation_id, report_id)
        REFERENCES ttl_iis_reports_v2(workspace_id, investigation_id, report_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis08_report_version_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, scope_version_number)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis08_report_version_supersedes FOREIGN KEY
        (workspace_id, investigation_id, report_id, supersedes_version)
        REFERENCES ttl_iis_report_versions_v2(workspace_id, investigation_id, report_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis08_report_version_author_assignment FOREIGN KEY (created_by_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis08_report_version_submitter_assignment FOREIGN KEY (submitted_by_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis08_report_version_chain CHECK
        (version_number > 0 AND ((version_number=1 AND supersedes_version IS NULL)
          OR (version_number>1 AND supersedes_version=version_number-1))),
    CONSTRAINT ck_iis08_report_version_scope CHECK (scope_version_number > 0),
    CONSTRAINT ck_iis08_report_version_title CHECK (char_length(btrim(title)) BETWEEN 5 AND 300),
    CONSTRAINT ck_iis08_report_version_purpose CHECK (char_length(btrim(purpose)) BETWEEN 12 AND 2000),
    CONSTRAINT ck_iis08_report_version_audience CHECK (audience IN ('INTERNAL_REVIEWER','MANAGEMENT','ALLOCATOR','AUTHORIZED_EXTERNAL','PUBLIC')),
    CONSTRAINT ck_iis08_report_version_layer CHECK (disclosure_layer IN ('EXECUTIVE_SUMMARY','INVESTIGATIVE_ASSESSMENT','DETAILED_WORKPAPERS')),
    CONSTRAINT ck_iis08_report_version_audience_layer CHECK
        (NOT (audience IN ('ALLOCATOR','AUTHORIZED_EXTERNAL') AND disclosure_layer='DETAILED_WORKPAPERS')
         AND NOT (audience='PUBLIC' AND disclosure_layer<>'EXECUTIVE_SUMMARY')),
    CONSTRAINT ck_iis08_report_version_classification CHECK (classification IN ('INTERNAL','CONFIDENTIAL','RESTRICTED')),
    CONSTRAINT ck_iis08_report_version_layout CHECK (layout_id IN ('institutional_standard','executive_brief','technical_report','evidence_report')),
    CONSTRAINT ck_iis08_report_version_methodology CHECK
        (jsonb_typeof(methodology_json)='object'
         AND NULLIF(methodology_json->>'methodology_ref','') IS NOT NULL
         AND NULLIF(methodology_json->>'methodology_name','') IS NOT NULL
         AND NULLIF(methodology_json->>'methodology_version','') IS NOT NULL
         AND jsonb_typeof(methodology_json->'criteria')='array'
         AND jsonb_array_length(methodology_json->'criteria') BETWEEN 1 AND 50),
    CONSTRAINT ck_iis08_report_version_snapshot CHECK
        (jsonb_typeof(source_snapshot_json)='object'
         AND NULLIF(source_snapshot_json->>'snapshot_id','') IS NOT NULL
         AND jsonb_typeof(source_snapshot_json->'references')='array'
         AND jsonb_array_length(source_snapshot_json->'references') BETWEEN 3 AND 502),
    CONSTRAINT ck_iis08_report_version_contract CHECK (jsonb_typeof(contract_json)='object'),
    CONSTRAINT ck_iis08_report_version_hashes CHECK
        (source_snapshot_sha256 ~ '^[0-9a-f]{64}$' AND contract_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis08_report_version_status CHECK
        (workflow_status IN ('DRAFT','SUBMITTED','REVIEW_RECOMMENDED','RETURNED','APPROVED','REJECTED')),
    CONSTRAINT ck_iis08_report_version_submitter_consistency CHECK
        ((submitted_by_user_id IS NULL AND submitted_by_assignment_id IS NULL AND submitted_at IS NULL)
         OR (submitted_by_user_id IS NOT NULL AND submitted_by_assignment_id IS NOT NULL AND submitted_at IS NOT NULL)),
    CONSTRAINT ck_iis08_report_version_submission_state CHECK
        ((workflow_status='DRAFT' AND submitted_at IS NULL)
         OR (workflow_status<>'DRAFT' AND submitted_at IS NOT NULL)),
    CONSTRAINT ck_iis08_report_version_idempotency CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis08_report_versions_case_status
    ON ttl_iis_report_versions_v2(workspace_id, investigation_id, workflow_status, created_at DESC);

-- The current-version pointer is deferred so a report identity and its first version are inserted atomically.
ALTER TABLE ttl_iis_reports_v2
    ADD CONSTRAINT fk_iis08_report_current_version FOREIGN KEY
        (workspace_id, investigation_id, report_id, current_version)
        REFERENCES ttl_iis_report_versions_v2(workspace_id, investigation_id, report_id, version_number)
        DEFERRABLE INITIALLY DEFERRED;

-- Independent reviewer recommendation. One immutable review decision per exact report version.
CREATE TABLE ttl_iis_report_reviews_v2 (
    report_review_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    report_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    reviewer_user_id VARCHAR(128) NOT NULL,
    reviewer_assignment_id VARCHAR(256) NOT NULL,
    decision VARCHAR(32) NOT NULL,
    rationale TEXT NOT NULL,
    report_contract_hash CHAR(64) NOT NULL,
    review_payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_iis08_report_review_version UNIQUE (workspace_id, investigation_id, report_id, version_number),
    CONSTRAINT uq_iis08_report_review_identity UNIQUE (workspace_id, investigation_id, report_review_id),
    CONSTRAINT uq_iis08_report_review_ref UNIQUE (workspace_id, investigation_id, report_id, version_number, report_review_id),
    CONSTRAINT uq_iis08_report_review_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis08_report_review_version FOREIGN KEY (workspace_id, investigation_id, report_id, version_number)
        REFERENCES ttl_iis_report_versions_v2(workspace_id, investigation_id, report_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis08_report_review_assignment FOREIGN KEY (reviewer_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis08_report_review_decision CHECK (decision IN ('RECOMMEND_APPROVAL','RETURN_FOR_REVISION','DECLINE')),
    CONSTRAINT ck_iis08_report_review_rationale CHECK (char_length(btrim(rationale)) BETWEEN 16 AND 4000),
    CONSTRAINT ck_iis08_report_review_hashes CHECK
        (report_contract_hash ~ '^[0-9a-f]{64}$' AND review_payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis08_report_review_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis08_report_reviews_case_time
    ON ttl_iis_report_reviews_v2(workspace_id, investigation_id, reviewed_at DESC);

-- Final internal approval. It is not a publication or distribution authorization.
CREATE TABLE ttl_iis_report_approvals_v2 (
    report_approval_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    report_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    report_review_id TEXT NOT NULL,
    approver_user_id VARCHAR(128) NOT NULL,
    approver_assignment_id VARCHAR(256) NOT NULL,
    decision VARCHAR(32) NOT NULL,
    rationale TEXT NOT NULL,
    report_contract_hash CHAR(64) NOT NULL,
    approval_payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_iis08_report_approval_version UNIQUE (workspace_id, investigation_id, report_id, version_number),
    CONSTRAINT uq_iis08_report_approval_identity UNIQUE (workspace_id, investigation_id, report_approval_id),
    CONSTRAINT uq_iis08_report_approval_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis08_report_approval_version FOREIGN KEY (workspace_id, investigation_id, report_id, version_number)
        REFERENCES ttl_iis_report_versions_v2(workspace_id, investigation_id, report_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis08_report_approval_review FOREIGN KEY
        (workspace_id, investigation_id, report_id, version_number, report_review_id)
        REFERENCES ttl_iis_report_reviews_v2(workspace_id, investigation_id, report_id, version_number, report_review_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis08_report_approval_assignment FOREIGN KEY (approver_assignment_id)
        REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis08_report_approval_decision CHECK (decision IN ('APPROVE','RETURN_FOR_REVISION','DECLINE_APPROVAL')),
    CONSTRAINT ck_iis08_report_approval_rationale CHECK (char_length(btrim(rationale)) BETWEEN 16 AND 4000),
    CONSTRAINT ck_iis08_report_approval_hashes CHECK
        (report_contract_hash ~ '^[0-9a-f]{64}$' AND approval_payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis08_report_approval_key CHECK (char_length(idempotency_key) BETWEEN 8 AND 256)
);
CREATE INDEX ix_iis08_report_approvals_case_time
    ON ttl_iis_report_approvals_v2(workspace_id, investigation_id, decided_at DESC);

-- Report identity may only advance its current-version pointer. Type and ownership stay immutable.
CREATE OR REPLACE FUNCTION ttl_iis08_report_identity_guard() RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP='DELETE' THEN RAISE EXCEPTION 'IIS report identity records cannot be deleted'; END IF;
    IF NEW.report_id IS DISTINCT FROM OLD.report_id
       OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.investigation_id IS DISTINCT FROM OLD.investigation_id
       OR NEW.report_type IS DISTINCT FROM OLD.report_type
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id
       OR NEW.created_by_assignment_id IS DISTINCT FROM OLD.created_by_assignment_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.current_version < OLD.current_version
       OR NEW.current_version > OLD.current_version + 1 THEN
        RAISE EXCEPTION 'IIS report identity is immutable except for a single monotonic current-version advance';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_iis08_report_identity_guard
    BEFORE UPDATE OR DELETE ON ttl_iis_reports_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis08_report_identity_guard();

-- Each immutable version must use the current approved scope and an eligible author assignment.
CREATE OR REPLACE FUNCTION ttl_iis08_validate_report_version_insert() RETURNS TRIGGER AS $$
DECLARE v_current_version INTEGER; v_previous_status TEXT; v_identity_author TEXT;
        v_identity_assignment VARCHAR(256); v_scope_status TEXT; v_latest_scope_version INTEGER;
        v_case_status TEXT; v_authority_status TEXT; v_author_eligible BOOLEAN;
BEGIN
    IF NEW.workflow_status <> 'DRAFT' OR NEW.submitted_by_user_id IS NOT NULL
       OR NEW.submitted_by_assignment_id IS NOT NULL OR NEW.submitted_at IS NOT NULL THEN
        RAISE EXCEPTION 'A new report version must enter as an unsubmitted DRAFT';
    END IF;
    SELECT current_version, created_by_user_id, created_by_assignment_id
      INTO v_current_version, v_identity_author, v_identity_assignment
      FROM ttl_iis_reports_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND report_id=NEW.report_id;
    IF v_current_version IS NULL THEN
        RAISE EXCEPTION 'Report identity must exist before its first version';
    END IF;
    IF NEW.version_number=1 THEN
        IF NEW.supersedes_version IS NOT NULL OR v_current_version <> 1
           OR NEW.created_by_user_id IS DISTINCT FROM v_identity_author
           OR NEW.created_by_assignment_id IS DISTINCT FROM v_identity_assignment THEN
            RAISE EXCEPTION 'The first version must match the report identity creator and begin at version 1';
        END IF;
    ELSE
        IF NEW.version_number <> v_current_version + 1 OR NEW.supersedes_version <> v_current_version THEN
            RAISE EXCEPTION 'A report revision must monotonically supersede the current version';
        END IF;
        SELECT workflow_status INTO v_previous_status
          FROM ttl_iis_report_versions_v2
         WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
           AND report_id=NEW.report_id AND version_number=v_current_version;
        IF v_previous_status NOT IN ('RETURNED','APPROVED') THEN
            RAISE EXCEPTION 'A report revision can only follow a returned or approved version';
        END IF;
    END IF;
    SELECT status INTO v_scope_status
      FROM ttl_iis_scope_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND scope_version_id=NEW.scope_version_id AND version_number=NEW.scope_version_number;
    SELECT max(version_number) INTO v_latest_scope_version
      FROM ttl_iis_scope_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND status='APPROVED';
    IF v_scope_status IS DISTINCT FROM 'APPROVED' OR NEW.scope_version_number IS DISTINCT FROM v_latest_scope_version THEN
        RAISE EXCEPTION 'Report versions must bind to the current approved scope version';
    END IF;
    SELECT status, authority_status INTO v_case_status, v_authority_status
      FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    IF v_authority_status IS DISTINCT FROM 'AUTHORIZED'
       OR COALESCE(upper(v_case_status),'') IN ('CLOSED','RESOLVED','CANCELLED') THEN
        RAISE EXCEPTION 'Report version creation requires an authorized, active investigation';
    END IF;
    v_author_eligible :=
        ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'CASE_LEAD','MANAGE_REPORTS',NEW.created_at)
        OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'CASE_MANAGER','MANAGE_REPORTS',NEW.created_at)
        OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.created_by_assignment_id,
            NEW.created_by_user_id,'INVESTIGATOR','MANAGE_REPORTS',NEW.created_at);
    IF NOT COALESCE(v_author_eligible,FALSE) THEN
        RAISE EXCEPTION 'Report-version author must hold an active case-operational assignment with MANAGE_REPORTS';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.created_by_user_id) THEN
        RAISE EXCEPTION 'Report-version author has an active or unresolved case conflict';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_iis08_validate_report_version_insert
    BEFORE INSERT ON ttl_iis_report_versions_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis08_validate_report_version_insert();

-- Version payload is immutable; controlled status transitions are the only allowed updates.
CREATE OR REPLACE FUNCTION ttl_iis08_report_version_guard() RETURNS TRIGGER AS $$
DECLARE v_transition TEXT; v_submitter_eligible BOOLEAN;
BEGIN
    IF TG_OP='DELETE' THEN RAISE EXCEPTION 'IIS report versions cannot be deleted'; END IF;
    IF NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.investigation_id IS DISTINCT FROM OLD.investigation_id
       OR NEW.report_id IS DISTINCT FROM OLD.report_id
       OR NEW.version_number IS DISTINCT FROM OLD.version_number
       OR NEW.supersedes_version IS DISTINCT FROM OLD.supersedes_version
       OR NEW.scope_version_id IS DISTINCT FROM OLD.scope_version_id
       OR NEW.scope_version_number IS DISTINCT FROM OLD.scope_version_number
       OR NEW.title IS DISTINCT FROM OLD.title
       OR NEW.purpose IS DISTINCT FROM OLD.purpose
       OR NEW.audience IS DISTINCT FROM OLD.audience
       OR NEW.disclosure_layer IS DISTINCT FROM OLD.disclosure_layer
       OR NEW.classification IS DISTINCT FROM OLD.classification
       OR NEW.layout_id IS DISTINCT FROM OLD.layout_id
       OR NEW.layout_version IS DISTINCT FROM OLD.layout_version
       OR NEW.methodology_json IS DISTINCT FROM OLD.methodology_json
       OR NEW.source_snapshot_json IS DISTINCT FROM OLD.source_snapshot_json
       OR NEW.source_snapshot_sha256 IS DISTINCT FROM OLD.source_snapshot_sha256
       OR NEW.contract_json IS DISTINCT FROM OLD.contract_json
       OR NEW.contract_hash IS DISTINCT FROM OLD.contract_hash
       OR NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id
       OR NEW.created_by_assignment_id IS DISTINCT FROM OLD.created_by_assignment_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'IIS report-version content is immutable; create a new report version';
    END IF;
    v_transition := OLD.workflow_status || ':' || NEW.workflow_status;
    IF NEW.workflow_status IS DISTINCT FROM OLD.workflow_status
       AND v_transition NOT IN ('DRAFT:SUBMITTED','SUBMITTED:REVIEW_RECOMMENDED',
          'SUBMITTED:RETURNED','SUBMITTED:REJECTED','REVIEW_RECOMMENDED:APPROVED',
          'REVIEW_RECOMMENDED:RETURNED','REVIEW_RECOMMENDED:REJECTED') THEN
        RAISE EXCEPTION 'Invalid IIS report-version workflow transition: %', v_transition;
    END IF;
    IF v_transition='DRAFT:SUBMITTED' THEN
        IF OLD.submitted_by_user_id IS NOT NULL OR OLD.submitted_by_assignment_id IS NOT NULL OR OLD.submitted_at IS NOT NULL
           OR NEW.submitted_by_user_id IS NULL OR NEW.submitted_by_assignment_id IS NULL OR NEW.submitted_at IS NULL
           OR NEW.submitted_at < NEW.created_at THEN
            RAISE EXCEPTION 'A report submission must capture one complete immutable submitter identity and timestamp';
        END IF;
        v_submitter_eligible :=
            ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.submitted_by_assignment_id,
                NEW.submitted_by_user_id,'CASE_LEAD','MANAGE_REPORTS',NEW.submitted_at)
            OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.submitted_by_assignment_id,
                NEW.submitted_by_user_id,'CASE_MANAGER','MANAGE_REPORTS',NEW.submitted_at)
            OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.submitted_by_assignment_id,
                NEW.submitted_by_user_id,'INVESTIGATOR','MANAGE_REPORTS',NEW.submitted_at);
        IF NOT COALESCE(v_submitter_eligible,FALSE) THEN
            RAISE EXCEPTION 'Report submitter assignment was not active, scoped, cleared and authorized';
        END IF;
        IF ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.submitted_by_user_id) THEN
            RAISE EXCEPTION 'Report submitter has an active or unresolved case conflict';
        END IF;
        IF EXISTS (SELECT 1 FROM ttl_iis_case_access_v2 a
            WHERE a.workspace_id=NEW.workspace_id AND a.investigation_id=NEW.investigation_id
              AND a.principal_type='INTERNAL_USER' AND a.principal_id=NEW.submitted_by_user_id
              AND a.role IN ('REVIEWER','APPROVER')
              AND a.effective_at <= NEW.submitted_at AND (a.expires_at IS NULL OR a.expires_at > NEW.submitted_at)
              AND (a.revoked_at IS NULL OR a.revoked_at > NEW.submitted_at)) THEN
            RAISE EXCEPTION 'Report submitter cannot hold an independent reviewer or approver assignment';
        END IF;
    ELSE
        IF NEW.submitted_by_user_id IS DISTINCT FROM OLD.submitted_by_user_id
           OR NEW.submitted_by_assignment_id IS DISTINCT FROM OLD.submitted_by_assignment_id
           OR NEW.submitted_at IS DISTINCT FROM OLD.submitted_at THEN
            RAISE EXCEPTION 'Report submitter identity is immutable after submission';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_iis08_report_version_guard
    BEFORE UPDATE OR DELETE ON ttl_iis_report_versions_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis08_report_version_guard();

-- Review/approval evidence is append-only.
CREATE OR REPLACE FUNCTION ttl_iis08_report_decision_append_only() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS report review and approval history is append-only';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_iis08_report_review_append_only
    BEFORE UPDATE OR DELETE ON ttl_iis_report_reviews_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis08_report_decision_append_only();
CREATE TRIGGER trg_iis08_report_approval_append_only
    BEFORE UPDATE OR DELETE ON ttl_iis_report_approvals_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis08_report_decision_append_only();

-- Review is valid only for the exact submitted immutable report version and an independent reviewer.
CREATE OR REPLACE FUNCTION ttl_iis08_validate_report_review() RETURNS TRIGGER AS $$
DECLARE v_status TEXT; v_hash TEXT; v_author TEXT; v_submitter TEXT; v_submitter_assignment TEXT; v_initiator TEXT;
BEGIN
    SELECT workflow_status, contract_hash, created_by_user_id, submitted_by_user_id, submitted_by_assignment_id
      INTO v_status, v_hash, v_author, v_submitter, v_submitter_assignment
      FROM ttl_iis_report_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND report_id=NEW.report_id AND version_number=NEW.version_number;
    SELECT initiated_by_user_id INTO v_initiator FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    IF v_status IS DISTINCT FROM 'SUBMITTED' THEN RAISE EXCEPTION 'Only a SUBMITTED report version may be reviewed'; END IF;
    IF v_hash IS DISTINCT FROM NEW.report_contract_hash THEN RAISE EXCEPTION 'Report review must bind to the exact immutable report contract hash'; END IF;
    IF v_submitter IS NULL OR v_submitter_assignment IS NULL THEN RAISE EXCEPTION 'A separately identified report submitter is required before independent review'; END IF;
    IF NEW.reviewer_user_id IN (COALESCE(v_author,''),COALESCE(v_submitter,''),COALESCE(v_initiator,'')) THEN
        RAISE EXCEPTION 'Report author, submitter or case initiator cannot perform independent review';
    END IF;
    IF NOT ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,
        NEW.reviewer_assignment_id,NEW.reviewer_user_id,'REVIEWER','REVIEW',NEW.reviewed_at) THEN
        RAISE EXCEPTION 'Report reviewer assignment is not active, scoped, cleared and authorized';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.reviewer_user_id) THEN
        RAISE EXCEPTION 'Report reviewer has an active or unresolved case conflict';
    END IF;
    IF EXISTS (SELECT 1 FROM ttl_iis_case_access_v2 a
        WHERE a.workspace_id=NEW.workspace_id AND a.investigation_id=NEW.investigation_id
          AND a.principal_type='INTERNAL_USER' AND a.principal_id=NEW.reviewer_user_id
          AND a.role IN ('CASE_LEAD','CASE_MANAGER','INVESTIGATOR','APPROVER')
          AND a.effective_at <= NEW.reviewed_at AND (a.expires_at IS NULL OR a.expires_at > NEW.reviewed_at)
          AND (a.revoked_at IS NULL OR a.revoked_at > NEW.reviewed_at)) THEN
        RAISE EXCEPTION 'Report reviewer has an incompatible operational or approver assignment';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_iis08_validate_report_review
    BEFORE INSERT ON ttl_iis_report_reviews_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis08_validate_report_review();

-- Final approval requires a recommendation and an approver independent of author, reviewer and initiator.
CREATE OR REPLACE FUNCTION ttl_iis08_validate_report_approval() RETURNS TRIGGER AS $$
DECLARE v_status TEXT; v_hash TEXT; v_author TEXT; v_submitter TEXT; v_initiator TEXT;
        v_reviewer TEXT; v_review_decision TEXT; v_review_hash CHAR(64);
BEGIN
    SELECT workflow_status, contract_hash, created_by_user_id, submitted_by_user_id
      INTO v_status, v_hash, v_author, v_submitter
      FROM ttl_iis_report_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND report_id=NEW.report_id AND version_number=NEW.version_number;
    SELECT reviewer_user_id, decision, review_payload_hash
      INTO v_reviewer, v_review_decision, v_review_hash
      FROM ttl_iis_report_reviews_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND report_id=NEW.report_id AND version_number=NEW.version_number
       AND report_review_id=NEW.report_review_id;
    SELECT initiated_by_user_id INTO v_initiator FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    IF v_status IS DISTINCT FROM 'REVIEW_RECOMMENDED' THEN RAISE EXCEPTION 'Final report approval requires REVIEW_RECOMMENDED state'; END IF;
    IF v_hash IS DISTINCT FROM NEW.report_contract_hash THEN RAISE EXCEPTION 'Report approval must bind to the exact immutable report contract hash'; END IF;
    IF v_review_decision IS DISTINCT FROM 'RECOMMEND_APPROVAL' THEN RAISE EXCEPTION 'Final approval requires a reviewer recommendation'; END IF;
    IF NEW.approver_user_id IN (COALESCE(v_author,''),COALESCE(v_submitter,''),COALESCE(v_reviewer,''),COALESCE(v_initiator,'')) THEN
        RAISE EXCEPTION 'Report approver must be independent of author, submitter, reviewer and case initiator';
    END IF;
    IF NEW.report_review_id IS NULL OR v_review_hash IS NULL THEN
        RAISE EXCEPTION 'Final report approval must reference the exact independent review record';
    END IF;
    IF NOT ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,
        NEW.approver_assignment_id,NEW.approver_user_id,'APPROVER','APPROVE',NEW.decided_at) THEN
        RAISE EXCEPTION 'Report approver assignment is not active, scoped, cleared and authorized';
    END IF;
    IF ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.approver_user_id) THEN
        RAISE EXCEPTION 'Report approver has an active or unresolved case conflict';
    END IF;
    IF EXISTS (SELECT 1 FROM ttl_iis_case_access_v2 a
        WHERE a.workspace_id=NEW.workspace_id AND a.investigation_id=NEW.investigation_id
          AND a.principal_type='INTERNAL_USER' AND a.principal_id=NEW.approver_user_id
          AND a.role IN ('CASE_LEAD','CASE_MANAGER','INVESTIGATOR','REVIEWER')
          AND a.effective_at <= NEW.decided_at AND (a.expires_at IS NULL OR a.expires_at > NEW.decided_at)
          AND (a.revoked_at IS NULL OR a.revoked_at > NEW.decided_at)) THEN
        RAISE EXCEPTION 'Report approver has an incompatible operational or reviewer assignment';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_iis08_validate_report_approval
    BEFORE INSERT ON ttl_iis_report_approvals_v2
    FOR EACH ROW EXECUTE FUNCTION ttl_iis08_validate_report_approval();


-- Pair every report identity/version/submission/review/approval mutation with
-- its exact append-only case event in the same database transaction.
CREATE OR REPLACE FUNCTION ttl_iis08_report_event_pair_guard() RETURNS TRIGGER AS $$
DECLARE
    v_report_id TEXT;
    v_version INTEGER;
    v_contract_hash TEXT;
    v_snapshot_hash TEXT;
    v_event_type TEXT;
    v_actor TEXT;
    v_review_id TEXT;
    v_reviewer TEXT;
    v_review_decision TEXT;
    v_review_hash TEXT;
    v_approval_id TEXT;
    v_approver TEXT;
    v_approval_decision TEXT;
    v_approval_hash TEXT;
    v_transition TEXT;
BEGIN
    IF TG_TABLE_NAME='ttl_iis_reports_v2' THEN
        v_report_id := NEW.report_id;
        v_version := NEW.current_version;
        IF TG_OP='INSERT' THEN
            SELECT contract_hash, source_snapshot_sha256, created_by_user_id
              INTO v_contract_hash, v_snapshot_hash, v_actor
              FROM ttl_iis_report_versions_v2
             WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
               AND report_id=NEW.report_id AND version_number=1;
            IF NOT EXISTS (
                SELECT 1 FROM ttl_investigation_events_v2 e
                 WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
                   AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
                   AND e.event_type='INVESTIGATION_REPORT_DRAFT_CREATED' AND e.actor_id=v_actor
                   AND e.payload_json->>'report_id'=v_report_id
                   AND e.payload_json->>'version_number'='1'
                   AND e.payload_json->>'contract_hash'=v_contract_hash
                   AND e.payload_json->>'source_snapshot_sha256'=v_snapshot_hash
            ) THEN RAISE EXCEPTION 'Report identity creation must be paired with exact draft-created case event'; END IF;
        ELSIF NEW.current_version > OLD.current_version THEN
            SELECT contract_hash, source_snapshot_sha256, created_by_user_id
              INTO v_contract_hash, v_snapshot_hash, v_actor
              FROM ttl_iis_report_versions_v2
             WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
               AND report_id=NEW.report_id AND version_number=NEW.current_version;
            IF NOT EXISTS (
                SELECT 1 FROM ttl_investigation_events_v2 e
                 WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
                   AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
                   AND e.event_type='INVESTIGATION_REPORT_VERSION_CREATED' AND e.actor_id=v_actor
                   AND e.payload_json->>'report_id'=v_report_id
                   AND (e.payload_json->>'version_number')::integer=v_version
                   AND e.payload_json->>'contract_hash'=v_contract_hash
                   AND e.payload_json->>'source_snapshot_sha256'=v_snapshot_hash
            ) THEN RAISE EXCEPTION 'Report current-version advance must be paired with exact version-created case event'; END IF;
        END IF;
        RETURN NULL;
    ELSIF TG_TABLE_NAME='ttl_iis_report_versions_v2' THEN
        v_report_id := NEW.report_id;
        v_version := NEW.version_number;
        IF TG_OP='INSERT' THEN
            IF NEW.version_number=1 THEN
                v_event_type := 'INVESTIGATION_REPORT_DRAFT_CREATED';
            ELSE
                v_event_type := 'INVESTIGATION_REPORT_VERSION_CREATED';
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM ttl_investigation_events_v2 e
                 WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
                   AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
                   AND e.event_type=v_event_type AND e.actor_id=NEW.created_by_user_id
                   AND e.payload_json->>'report_id'=v_report_id
                   AND (e.payload_json->>'version_number')::integer=v_version
                   AND e.payload_json->>'contract_hash'=NEW.contract_hash
                   AND e.payload_json->>'source_snapshot_sha256'=NEW.source_snapshot_sha256
            ) THEN RAISE EXCEPTION 'Report version insertion must be paired with its exact case event'; END IF;
            RETURN NULL;
        END IF;
        IF NEW.workflow_status IS NOT DISTINCT FROM OLD.workflow_status THEN RETURN NULL; END IF;
        v_transition := OLD.workflow_status || ':' || NEW.workflow_status;
        IF v_transition='DRAFT:SUBMITTED' THEN
            IF NOT EXISTS (
                SELECT 1 FROM ttl_investigation_events_v2 e
                 WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
                   AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
                   AND e.event_type='INVESTIGATION_REPORT_SUBMITTED' AND e.actor_id=NEW.submitted_by_user_id
                   AND e.payload_json->>'report_id'=v_report_id
                   AND (e.payload_json->>'version_number')::integer=v_version
                   AND e.payload_json->>'contract_hash'=NEW.contract_hash
                   AND e.payload_json->>'submitted_by_user_id'=NEW.submitted_by_user_id
                   AND e.payload_json->>'submitted_by_assignment_id'=NEW.submitted_by_assignment_id
            ) THEN RAISE EXCEPTION 'Report submission must be paired with the exact submitter case event'; END IF;
        ELSIF v_transition IN ('SUBMITTED:REVIEW_RECOMMENDED','SUBMITTED:RETURNED','SUBMITTED:REJECTED') THEN
            SELECT report_review_id, reviewer_user_id, decision, review_payload_hash
              INTO v_review_id, v_reviewer, v_review_decision, v_review_hash
              FROM ttl_iis_report_reviews_v2
             WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
               AND report_id=v_report_id AND version_number=v_version;
            IF v_review_id IS NULL OR NOT EXISTS (
                SELECT 1 FROM ttl_investigation_events_v2 e
                 WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
                   AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
                   AND e.event_type='INVESTIGATION_REPORT_INDEPENDENT_REVIEW_RECORDED'
                   AND e.actor_id=v_reviewer
                   AND e.payload_json->>'report_id'=v_report_id
                   AND (e.payload_json->>'version_number')::integer=v_version
                   AND e.payload_json->>'review_id'=v_review_id
                   AND e.payload_json->>'decision'=v_review_decision
                   AND e.payload_json->>'review_payload_hash'=v_review_hash
            ) THEN RAISE EXCEPTION 'Report review/status change must be paired with its exact independent-review event'; END IF;
        ELSIF v_transition IN ('REVIEW_RECOMMENDED:APPROVED','REVIEW_RECOMMENDED:RETURNED','REVIEW_RECOMMENDED:REJECTED') THEN
            SELECT report_approval_id, approver_user_id, decision, approval_payload_hash
              INTO v_approval_id, v_approver, v_approval_decision, v_approval_hash
              FROM ttl_iis_report_approvals_v2
             WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
               AND report_id=v_report_id AND version_number=v_version;
            IF v_approval_id IS NULL OR NOT EXISTS (
                SELECT 1 FROM ttl_investigation_events_v2 e
                 WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
                   AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
                   AND e.event_type='INVESTIGATION_REPORT_APPROVAL_DECIDED'
                   AND e.actor_id=v_approver
                   AND e.payload_json->>'report_id'=v_report_id
                   AND (e.payload_json->>'version_number')::integer=v_version
                   AND e.payload_json->>'approval_id'=v_approval_id
                   AND e.payload_json->>'decision'=v_approval_decision
                   AND e.payload_json->>'approval_payload_hash'=v_approval_hash
                   AND e.payload_json->>'publication_authorized'='false'
            ) THEN RAISE EXCEPTION 'Report approval/status change must be paired with its exact approval event'; END IF;
        ELSE
            RAISE EXCEPTION 'Unsupported report version transition for event pairing: %', v_transition;
        END IF;
        RETURN NULL;
    ELSIF TG_TABLE_NAME='ttl_iis_report_reviews_v2' THEN
        IF NOT EXISTS (
            SELECT 1 FROM ttl_investigation_events_v2 e
             WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
               AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
               AND e.event_type='INVESTIGATION_REPORT_INDEPENDENT_REVIEW_RECORDED'
               AND e.actor_id=NEW.reviewer_user_id
               AND e.payload_json->>'report_id'=NEW.report_id
               AND (e.payload_json->>'version_number')::integer=NEW.version_number
               AND e.payload_json->>'review_id'=NEW.report_review_id
               AND e.payload_json->>'decision'=NEW.decision
               AND e.payload_json->>'review_payload_hash'=NEW.review_payload_hash
        ) THEN RAISE EXCEPTION 'Report review record must be paired with the exact case event in the same transaction'; END IF;
        RETURN NULL;
    ELSIF TG_TABLE_NAME='ttl_iis_report_approvals_v2' THEN
        IF NOT EXISTS (
            SELECT 1 FROM ttl_investigation_events_v2 e
             WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
               AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
               AND e.event_type='INVESTIGATION_REPORT_APPROVAL_DECIDED'
               AND e.actor_id=NEW.approver_user_id
               AND e.payload_json->>'report_id'=NEW.report_id
               AND (e.payload_json->>'version_number')::integer=NEW.version_number
               AND e.payload_json->>'approval_id'=NEW.report_approval_id
               AND e.payload_json->>'decision'=NEW.decision
               AND e.payload_json->>'approval_payload_hash'=NEW.approval_payload_hash
               AND e.payload_json->>'publication_authorized'='false'
        ) THEN RAISE EXCEPTION 'Report approval record must be paired with the exact case event in the same transaction'; END IF;
        RETURN NULL;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER trg_iis08_report_identity_event_pair
    AFTER INSERT OR UPDATE ON ttl_iis_reports_v2 DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION ttl_iis08_report_event_pair_guard();
CREATE CONSTRAINT TRIGGER trg_iis08_report_version_event_pair
    AFTER INSERT OR UPDATE ON ttl_iis_report_versions_v2 DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION ttl_iis08_report_event_pair_guard();
CREATE CONSTRAINT TRIGGER trg_iis08_report_review_event_pair
    AFTER INSERT ON ttl_iis_report_reviews_v2 DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION ttl_iis08_report_event_pair_guard();
CREATE CONSTRAINT TRIGGER trg_iis08_report_approval_event_pair
    AFTER INSERT ON ttl_iis_report_approvals_v2 DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION ttl_iis08_report_event_pair_guard();

COMMIT;
