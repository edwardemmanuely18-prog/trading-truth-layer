-- IIS-08-07 additive, transaction-wrapped migration 017.
-- Governed closure, immutable final snapshots, approved reopening and reassessment.
-- Canonical evidence remains owned by its source domains; snapshots store exact references/hashes.
BEGIN;
SET LOCAL search_path TO public;

-- Extend the existing case lifecycle vocabulary without removing any accepted state.
ALTER TABLE ttl_investigation_cases_v2 DROP CONSTRAINT IF EXISTS ck_iis_case_status;
ALTER TABLE ttl_investigation_cases_v2 ADD CONSTRAINT ck_iis_case_status CHECK (
    status IN (
      'OPEN','TRIAGE','IN_REVIEW','REMEDIATION','RESOLVED','CLOSED','REOPENED',
      'AUTHORIZATION_PENDING','AUTHORIZED','PLANNING','ACTIVE_INVESTIGATION',
      'ANALYSIS','INDEPENDENT_REVIEW','REPORTING','REFERRED','DEFERRED','CANCELLED'
    )
);

-- Immutable final state. One row per approved closure cycle; a reopened case receives
-- a new snapshot sequence only when it is closed again. Earlier snapshots never change.
CREATE TABLE ttl_iis_case_final_snapshots_v2 (
    snapshot_id TEXT NOT NULL,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    closure_id TEXT NOT NULL,
    snapshot_sequence INTEGER NOT NULL,
    disposition VARCHAR(40) NOT NULL,
    case_status_before VARCHAR(40) NOT NULL,
    case_status_after VARCHAR(40) NOT NULL,
    snapshot_json JSONB NOT NULL,
    snapshot_sha256 CHAR(64) NOT NULL,
    source_event_high_watermark BIGINT NOT NULL,
    source_event_head_hash CHAR(64),
    report_id TEXT NOT NULL,
    report_version_number INTEGER NOT NULL,
    report_contract_hash CHAR(64) NOT NULL,
    report_source_snapshot_sha256 CHAR(64) NOT NULL,
    generation_run_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    document_sha256 CHAR(64) NOT NULL,
    artifact_id TEXT NOT NULL,
    artifact_sha256 CHAR(64) NOT NULL,
    requested_by_user_id VARCHAR(128) NOT NULL,
    requested_by_assignment_id VARCHAR(256) NOT NULL,
    approved_by_user_id VARCHAR(128) NOT NULL,
    approved_by_assignment_id VARCHAR(256) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_iis0807_final_snapshot PRIMARY KEY (workspace_id, investigation_id, snapshot_id),
    CONSTRAINT uq_iis0807_snapshot_closure UNIQUE (workspace_id, investigation_id, closure_id),
    CONSTRAINT uq_iis0807_snapshot_sequence UNIQUE (workspace_id, investigation_id, snapshot_sequence),
    CONSTRAINT fk_iis0807_snapshot_case FOREIGN KEY (workspace_id, investigation_id)
      REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0807_snapshot_report_version FOREIGN KEY
      (workspace_id, investigation_id, report_id, report_version_number)
      REFERENCES ttl_iis_report_versions_v2(workspace_id, investigation_id, report_id, version_number) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0807_snapshot_generation FOREIGN KEY (generation_run_id)
      REFERENCES ttl_iis_report_generation_runs_v2(generation_run_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0807_snapshot_artifact FOREIGN KEY (artifact_id)
      REFERENCES ttl_iis_report_artifacts_v2(artifact_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0807_snapshot_requester_assignment FOREIGN KEY (requested_by_assignment_id)
      REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0807_snapshot_approver_assignment FOREIGN KEY (approved_by_assignment_id)
      REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis0807_snapshot_id CHECK (snapshot_id LIKE 'IIS-CASE-SNAPSHOT-%' AND closure_id LIKE 'IIS-CASE-CLOSE-%'),
    CONSTRAINT ck_iis0807_snapshot_sequence CHECK (snapshot_sequence > 0 AND source_event_high_watermark >= 0),
    CONSTRAINT ck_iis0807_snapshot_disposition CHECK
      (disposition IN ('RESOLVED','CLOSED_WITH_OUTSTANDING_ACTIONS','REFERRED','DEFERRED','CANCELLED')),
    CONSTRAINT ck_iis0807_snapshot_status CHECK
      (case_status_after IN ('RESOLVED','CLOSED','REFERRED','DEFERRED','CANCELLED')),
    CONSTRAINT ck_iis0807_snapshot_json CHECK
      (jsonb_typeof(snapshot_json)='object' AND snapshot_json->>'schema_version'='1.0'
       AND snapshot_json->>'snapshot_id'=snapshot_id AND snapshot_json->>'closure_id'=closure_id
       AND (snapshot_json->>'snapshot_sequence')::integer=snapshot_sequence
       AND snapshot_json->>'disposition'=disposition
       AND snapshot_json->'closure_readiness'->>'ready'='true'
       AND (snapshot_json->'case'->>'status_before_close') IS NOT NULL
       AND jsonb_typeof(snapshot_json->'report_distribution_history'->'events')='array'
       AND jsonb_typeof(snapshot_json->'report_distribution_history'->'recipient_grants')='array'
       AND snapshot_json->'report_distribution_history'->>'history_sha256' ~ '^[0-9a-f]{64}$'
       AND (snapshot_json->>'canonical_evidence_payloads_copied')::boolean IS FALSE
       AND (snapshot_json->>'external_delivery_or_publication_authorized')::boolean IS FALSE),
    CONSTRAINT ck_iis0807_snapshot_hashes CHECK
      (snapshot_sha256 ~ '^[0-9a-f]{64}$' AND report_contract_hash ~ '^[0-9a-f]{64}$'
       AND report_source_snapshot_sha256 ~ '^[0-9a-f]{64}$' AND document_sha256 ~ '^[0-9a-f]{64}$'
       AND artifact_sha256 ~ '^[0-9a-f]{64}$'
       AND (source_event_head_hash IS NULL OR source_event_head_hash ~ '^[0-9a-f]{64}$')),
    CONSTRAINT ck_iis0807_snapshot_report_refs CHECK
      (report_version_number > 0 AND document_id <> '' AND generation_run_id LIKE 'IIS-RPT-GEN-%' AND artifact_id <> ''),
    CONSTRAINT ck_iis0807_snapshot_actors CHECK
      (requested_by_user_id <> '' AND approved_by_user_id <> '' AND requested_by_user_id <> approved_by_user_id)
);

CREATE INDEX ix_iis0807_snapshots_case_time
  ON ttl_iis_case_final_snapshots_v2(workspace_id, investigation_id, created_at DESC);
CREATE INDEX ix_iis0807_snapshots_report_version
  ON ttl_iis_case_final_snapshots_v2(workspace_id, investigation_id, report_id, report_version_number);

-- One immutable event chain covers each closure request or reopening request.
-- Every lifecycle event is paired with the existing append-only IIS case event ledger.
CREATE TABLE ttl_iis_case_lifecycle_events_v2 (
    lifecycle_event_id TEXT NOT NULL,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    lifecycle_id TEXT NOT NULL,
    lifecycle_type VARCHAR(24) NOT NULL,
    event_sequence INTEGER NOT NULL,
    event_type VARCHAR(40) NOT NULL,
    snapshot_id TEXT,
    disposition VARCHAR(40),
    requester_user_id VARCHAR(128) NOT NULL,
    requester_assignment_id VARCHAR(256) NOT NULL,
    actor_user_id VARCHAR(128) NOT NULL,
    actor_assignment_id VARCHAR(256) NOT NULL,
    event_payload_json JSONB NOT NULL,
    event_sha256 CHAR(64) NOT NULL,
    previous_event_sha256 CHAR(64),
    idempotency_key VARCHAR(256) NOT NULL,
    case_event_id TEXT NOT NULL,
    case_event_hash CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_iis0807_lifecycle_event PRIMARY KEY (workspace_id, investigation_id, lifecycle_event_id),
    CONSTRAINT uq_iis0807_lifecycle_sequence UNIQUE (workspace_id, investigation_id, lifecycle_id, event_sequence),
    CONSTRAINT uq_iis0807_lifecycle_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT uq_iis0807_lifecycle_case_event UNIQUE (case_event_id),
    CONSTRAINT fk_iis0807_lifecycle_case FOREIGN KEY (workspace_id, investigation_id)
      REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0807_lifecycle_snapshot FOREIGN KEY (workspace_id, investigation_id, snapshot_id)
      REFERENCES ttl_iis_case_final_snapshots_v2(workspace_id, investigation_id, snapshot_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0807_lifecycle_requester_assignment FOREIGN KEY (requester_assignment_id)
      REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis0807_lifecycle_actor_assignment FOREIGN KEY (actor_assignment_id)
      REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis0807_lifecycle_event_id CHECK (lifecycle_event_id LIKE 'IIS-CASE-LC-EVT-%'),
    CONSTRAINT ck_iis0807_lifecycle_identity CHECK
      ((lifecycle_type='CLOSURE' AND lifecycle_id LIKE 'IIS-CASE-CLOSE-%')
       OR (lifecycle_type='REOPENING' AND lifecycle_id LIKE 'IIS-CASE-REOPEN-%')),
    CONSTRAINT ck_iis0807_lifecycle_event_type CHECK
      (event_type IN ('CLOSURE_REQUESTED','CLOSURE_APPROVAL_RECORDED','CLOSURE_REJECTED','CASE_CLOSED',
                      'REOPEN_REQUESTED','REOPEN_APPROVAL_RECORDED','REOPEN_REJECTED','CASE_REOPENED','REASSESSMENT_STARTED')),
    CONSTRAINT ck_iis0807_lifecycle_sequence CHECK (event_sequence BETWEEN 1 AND 10),
    CONSTRAINT ck_iis0807_lifecycle_hashes CHECK
      (event_sha256 ~ '^[0-9a-f]{64}$' AND case_event_hash ~ '^[0-9a-f]{64}$'
       AND (previous_event_sha256 IS NULL OR previous_event_sha256 ~ '^[0-9a-f]{64}$')),
    CONSTRAINT ck_iis0807_lifecycle_idempotency CHECK (char_length(idempotency_key) BETWEEN 8 AND 256),
    CONSTRAINT ck_iis0807_lifecycle_payload CHECK (jsonb_typeof(event_payload_json)='object'),
    CONSTRAINT ck_iis0807_lifecycle_actors CHECK
      (requester_user_id <> '' AND actor_user_id <> '' AND requester_assignment_id <> '' AND actor_assignment_id <> ''),
    CONSTRAINT ck_iis0807_lifecycle_disposition CHECK
      (disposition IS NULL OR disposition IN ('RESOLVED','CLOSED_WITH_OUTSTANDING_ACTIONS','REFERRED','DEFERRED','CANCELLED'))
);

CREATE INDEX ix_iis0807_lifecycle_case_time
  ON ttl_iis_case_lifecycle_events_v2(workspace_id, investigation_id, created_at DESC);
CREATE INDEX ix_iis0807_lifecycle_id
  ON ttl_iis_case_lifecycle_events_v2(workspace_id, investigation_id, lifecycle_id, event_sequence);

CREATE OR REPLACE FUNCTION ttl_iis0807_snapshot_validate_insert() RETURNS TRIGGER AS $function$
DECLARE v_case_status TEXT; v_authority_status TEXT; v_report_status TEXT;
        v_contract_hash TEXT; v_source_hash TEXT; v_generation_run TEXT; v_doc_hash TEXT;
        v_artifact_hash TEXT; v_eligible BOOLEAN; v_head_sequence BIGINT; v_head_hash TEXT;
BEGIN
    SELECT status, authority_status INTO v_case_status, v_authority_status
      FROM ttl_investigation_cases_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id;
    IF v_authority_status IS DISTINCT FROM 'AUTHORIZED'
       OR v_case_status IS DISTINCT FROM 'REPORTING'
       OR v_case_status IS DISTINCT FROM NEW.case_status_before
       OR v_case_status IN ('CLOSED','RESOLVED','REFERRED','DEFERRED','CANCELLED') THEN
        RAISE EXCEPTION 'IIS-08-07 final snapshot requires the exact currently active authorized case state';
    END IF;
    SELECT workflow_status, contract_hash, source_snapshot_sha256
      INTO v_report_status, v_contract_hash, v_source_hash
      FROM ttl_iis_report_versions_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND report_id=NEW.report_id AND version_number=NEW.report_version_number;
    IF v_report_status IS DISTINCT FROM 'APPROVED'
       OR v_contract_hash IS DISTINCT FROM NEW.report_contract_hash
       OR v_source_hash IS DISTINCT FROM NEW.report_source_snapshot_sha256
       OR NOT EXISTS (
          SELECT 1 FROM ttl_iis_report_approvals_v2 a
           WHERE a.workspace_id=NEW.workspace_id AND a.investigation_id=NEW.investigation_id
             AND a.report_id=NEW.report_id AND a.version_number=NEW.report_version_number
             AND a.decision='APPROVE' AND a.report_contract_hash=NEW.report_contract_hash
       ) THEN
        RAISE EXCEPTION 'IIS-08-07 snapshot must bind to the exact internally approved report contract, approval and source snapshot';
    END IF;
    SELECT generation_run_id, document_sha256, artifact_sha256
      INTO v_generation_run, v_doc_hash, v_artifact_hash
      FROM ttl_iis_report_generation_runs_v2
     WHERE generation_run_id=NEW.generation_run_id AND workspace_id=NEW.workspace_id
       AND investigation_id=NEW.investigation_id AND report_id=NEW.report_id
       AND version_number=NEW.report_version_number AND document_id=NEW.document_id
       AND artifact_id=NEW.artifact_id AND report_contract_hash=NEW.report_contract_hash
       AND source_snapshot_sha256=NEW.report_source_snapshot_sha256;
    IF v_generation_run IS NULL OR v_doc_hash IS DISTINCT FROM NEW.document_sha256
       OR v_artifact_hash IS DISTINCT FROM NEW.artifact_sha256 THEN
        RAISE EXCEPTION 'IIS-08-07 snapshot must bind to the exact 08-04 report generation/document/PDF artifact';
    END IF;
    SELECT event_sequence, event_hash INTO v_head_sequence, v_head_hash
      FROM ttl_investigation_events_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND aggregate_type='CASE' AND aggregate_id=NEW.investigation_id
     ORDER BY event_sequence DESC LIMIT 1;
    IF COALESCE(v_head_sequence,0) IS DISTINCT FROM NEW.source_event_high_watermark
       OR v_head_hash IS DISTINCT FROM NEW.source_event_head_hash THEN
        RAISE EXCEPTION 'IIS-08-07 snapshot source event high-watermark does not match the immutable case event ledger head';
    END IF;
    v_eligible := ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,
       NEW.approved_by_assignment_id,NEW.approved_by_user_id,'APPROVER','APPROVE_REPORTS',NEW.created_at);
    IF NOT COALESCE(v_eligible,FALSE) OR NEW.approved_by_user_id=NEW.requested_by_user_id THEN
       RAISE EXCEPTION 'IIS-08-07 final snapshot approver must be an independent eligible case approver';
    END IF;
    RETURN NEW;
END;
$function$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis0807_snapshot_append_only() RETURNS TRIGGER AS $function$
BEGIN
    RAISE EXCEPTION 'IIS-08-07 final snapshots are immutable; preserve prior state and create a new snapshot';
END;
$function$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis0807_event_validate_insert() RETURNS TRIGGER AS $function$
DECLARE v_previous_type TEXT; v_previous_hash TEXT; v_previous_lifecycle_type TEXT; v_eligible BOOLEAN;
BEGIN
    SELECT event_type, event_sha256, lifecycle_type INTO v_previous_type, v_previous_hash, v_previous_lifecycle_type
      FROM ttl_iis_case_lifecycle_events_v2
     WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id
       AND lifecycle_id=NEW.lifecycle_id AND event_sequence=NEW.event_sequence-1;
    IF NEW.event_sequence=1 THEN
       IF NEW.previous_event_sha256 IS NOT NULL OR NEW.event_type NOT IN ('CLOSURE_REQUESTED','REOPEN_REQUESTED') THEN
          RAISE EXCEPTION 'IIS-08-07 lifecycle chain must begin with a closure or reopening request';
       END IF;
    ELSE
       IF v_previous_type IS NULL OR v_previous_lifecycle_type IS DISTINCT FROM NEW.lifecycle_type
          OR v_previous_hash IS DISTINCT FROM NEW.previous_event_sha256 THEN
          RAISE EXCEPTION 'IIS-08-07 lifecycle sequence or hash-chain predecessor is invalid';
       END IF;
       IF NOT (
          (NEW.lifecycle_type='CLOSURE' AND ((v_previous_type='CLOSURE_REQUESTED' AND NEW.event_type IN ('CLOSURE_APPROVAL_RECORDED','CLOSURE_REJECTED'))
            OR (v_previous_type='CLOSURE_APPROVAL_RECORDED' AND NEW.event_type='CASE_CLOSED')))
          OR (NEW.lifecycle_type='REOPENING' AND ((v_previous_type='REOPEN_REQUESTED' AND NEW.event_type IN ('REOPEN_APPROVAL_RECORDED','REOPEN_REJECTED'))
            OR (v_previous_type='REOPEN_APPROVAL_RECORDED' AND NEW.event_type='CASE_REOPENED')
            OR (v_previous_type='CASE_REOPENED' AND NEW.event_type='REASSESSMENT_STARTED')))
       ) THEN RAISE EXCEPTION 'IIS-08-07 lifecycle event transition is invalid'; END IF;
    END IF;
    IF NEW.lifecycle_type='CLOSURE' AND NEW.event_type IN ('CLOSURE_REQUESTED') THEN
       IF NOT EXISTS (SELECT 1 FROM ttl_investigation_cases_v2 c WHERE c.workspace_id=NEW.workspace_id AND c.investigation_id=NEW.investigation_id AND c.status='REPORTING') THEN
          RAISE EXCEPTION 'Closure requests are only allowed after the case reaches REPORTING';
       END IF;
       v_eligible := ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.actor_assignment_id,
          NEW.actor_user_id,'CASE_LEAD','MANAGE_CASE',NEW.created_at)
          OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.actor_assignment_id,
          NEW.actor_user_id,'CASE_MANAGER','MANAGE_CASE',NEW.created_at)
          OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.actor_assignment_id,
          NEW.actor_user_id,'INVESTIGATOR','MANAGE_CASE',NEW.created_at);
       IF NOT COALESCE(v_eligible,FALSE) THEN RAISE EXCEPTION 'Closure requester lacks an eligible active case assignment'; END IF;
    ELSIF NEW.lifecycle_type='REOPENING' AND NEW.event_type='REOPEN_REQUESTED' THEN
       v_eligible := ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.actor_assignment_id,
          NEW.actor_user_id,'CASE_LEAD','MANAGE_CASE',NEW.created_at)
          OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.actor_assignment_id,
          NEW.actor_user_id,'CASE_MANAGER','MANAGE_CASE',NEW.created_at)
          OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.actor_assignment_id,
          NEW.actor_user_id,'INVESTIGATOR','MANAGE_CASE',NEW.created_at);
       IF NOT COALESCE(v_eligible,FALSE) THEN RAISE EXCEPTION 'Reopening requester lacks an eligible active case assignment'; END IF;
    ELSIF NEW.event_type IN ('CLOSURE_APPROVAL_RECORDED','CLOSURE_REJECTED','REOPEN_APPROVAL_RECORDED','REOPEN_REJECTED') THEN
       IF NEW.actor_user_id=NEW.requester_user_id THEN RAISE EXCEPTION 'Closure/reopening requester cannot approve or reject their own request'; END IF;
       v_eligible := ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.actor_assignment_id,
          NEW.actor_user_id,'APPROVER','APPROVE_REPORTS',NEW.created_at);
       IF NOT COALESCE(v_eligible,FALSE) THEN RAISE EXCEPTION 'Closure/reopening decision requires an eligible independent approver'; END IF;
    END IF;
    IF NEW.event_type IN ('CLOSURE_APPROVAL_RECORDED','CASE_CLOSED','REOPEN_REQUESTED','REOPEN_APPROVAL_RECORDED','REOPEN_REJECTED','CASE_REOPENED','REASSESSMENT_STARTED')
       AND NEW.snapshot_id IS NULL THEN RAISE EXCEPTION 'This IIS-08-07 event must reference a preserved final snapshot'; END IF;
    IF NEW.event_type IN ('CLOSURE_APPROVAL_RECORDED','CASE_CLOSED') AND NOT EXISTS (
       SELECT 1 FROM ttl_iis_case_final_snapshots_v2 s WHERE s.workspace_id=NEW.workspace_id
         AND s.investigation_id=NEW.investigation_id AND s.snapshot_id=NEW.snapshot_id
         AND s.closure_id=NEW.lifecycle_id AND s.disposition=NEW.disposition
         AND s.snapshot_sha256=NEW.event_payload_json->>'snapshot_sha256'
    ) THEN RAISE EXCEPTION 'Closure approval/decision must reference the exact immutable final snapshot'; END IF;
    IF NEW.event_type IN ('REOPEN_REQUESTED','REOPEN_APPROVAL_RECORDED','REOPEN_REJECTED','CASE_REOPENED','REASSESSMENT_STARTED') AND NOT EXISTS (
       SELECT 1 FROM ttl_iis_case_final_snapshots_v2 s
        WHERE s.workspace_id=NEW.workspace_id AND s.investigation_id=NEW.investigation_id
          AND s.snapshot_id=NEW.snapshot_id
          AND s.snapshot_sha256=COALESCE(NEW.event_payload_json->>'prior_snapshot_sha256',
                                         (SELECT e.event_payload_json->>'prior_snapshot_sha256'
                                            FROM ttl_iis_case_lifecycle_events_v2 e
                                           WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
                                             AND e.lifecycle_id=NEW.lifecycle_id AND e.event_sequence=1))
          AND (NEW.event_type<>'REOPEN_REQUESTED' OR EXISTS (
             SELECT 1 FROM ttl_investigation_cases_v2 c WHERE c.workspace_id=NEW.workspace_id
               AND c.investigation_id=NEW.investigation_id AND c.status=s.case_status_after
               AND NEW.event_payload_json->>'case_status_at_request'=c.status))
    ) THEN RAISE EXCEPTION 'Reopening event must retain the exact prior final snapshot and hash'; END IF;
    IF NEW.event_type='CASE_CLOSED' AND NOT EXISTS (
       SELECT 1 FROM ttl_investigation_cases_v2 c JOIN ttl_iis_case_final_snapshots_v2 s
         ON s.workspace_id=c.workspace_id AND s.investigation_id=c.investigation_id
        WHERE c.workspace_id=NEW.workspace_id AND c.investigation_id=NEW.investigation_id
          AND c.status=s.case_status_before AND s.snapshot_id=NEW.snapshot_id
          AND s.snapshot_sha256=NEW.event_payload_json->>'snapshot_sha256'
          AND NEW.event_payload_json->>'case_status_after'=s.case_status_after
    ) THEN RAISE EXCEPTION 'CASE_CLOSED must preserve the exact pre-close state and final snapshot'; END IF;
    IF NEW.event_type='CASE_REOPENED' AND NOT EXISTS (
       SELECT 1 FROM ttl_investigation_cases_v2 c JOIN ttl_iis_case_final_snapshots_v2 s
         ON s.workspace_id=c.workspace_id AND s.investigation_id=c.investigation_id
        WHERE c.workspace_id=NEW.workspace_id AND c.investigation_id=NEW.investigation_id
          AND c.status=NEW.event_payload_json->>'case_status_before'
          AND s.snapshot_id=NEW.snapshot_id AND s.snapshot_sha256=NEW.event_payload_json->>'prior_snapshot_sha256'
          AND NEW.event_payload_json->>'case_status_after'='REOPENED'
    ) THEN RAISE EXCEPTION 'CASE_REOPENED must preserve the exact previous status and final snapshot'; END IF;
    IF NEW.event_type='REASSESSMENT_STARTED' AND NEW.event_payload_json->>'previous_snapshot_mutated' IS DISTINCT FROM 'false' THEN
       RAISE EXCEPTION 'Reassessment must explicitly attest that the previous snapshot was not mutated';
    END IF;
    RETURN NEW;
END;
$function$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis0807_event_append_only() RETURNS TRIGGER AS $function$
BEGIN
    RAISE EXCEPTION 'IIS-08-07 lifecycle events are append-only; record a new event instead';
END;
$function$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis0807_event_pair_guard() RETURNS TRIGGER AS $function$
BEGIN
    IF NOT EXISTS (
       SELECT 1 FROM ttl_investigation_events_v2 e
        WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
          AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
          AND e.event_type='INVESTIGATION_'||NEW.event_type
          AND e.actor_id=NEW.actor_user_id
          AND e.event_id=NEW.case_event_id AND e.event_hash=NEW.case_event_hash
          AND e.payload_json->>'lifecycle_id'=NEW.lifecycle_id
          AND e.payload_json->>'lifecycle_event_id'=NEW.lifecycle_event_id
          AND e.payload_json->>'lifecycle_event_sha256'=NEW.event_sha256
          AND (e.payload_json->>'event_sequence')::integer=NEW.event_sequence
          AND e.payload_json->>'event_type'=NEW.event_type
          AND COALESCE(e.payload_json->>'snapshot_id','')=COALESCE(NEW.snapshot_id,'')
    ) THEN RAISE EXCEPTION 'IIS-08-07 lifecycle event must be paired with its exact append-only IIS case event'; END IF;
    RETURN NULL;
END;
$function$ LANGUAGE plpgsql;


-- Case terminal-state mutation is only permitted when the matching governed event
-- has already been appended in the same transaction. Reopening is equally gated.
CREATE OR REPLACE FUNCTION ttl_iis0807_case_status_transition_guard() RETURNS TRIGGER AS $function$
BEGIN
    IF NEW.status IS NOT DISTINCT FROM OLD.status THEN
       RETURN NEW;
    END IF;
    IF NEW.status IN ('CLOSED','RESOLVED','REFERRED','DEFERRED','CANCELLED') THEN
       IF NOT EXISTS (
          SELECT 1 FROM ttl_iis_case_lifecycle_events_v2 e
          JOIN ttl_iis_case_final_snapshots_v2 s
            ON s.workspace_id=e.workspace_id AND s.investigation_id=e.investigation_id AND s.snapshot_id=e.snapshot_id
           WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
             AND e.event_type='CASE_CLOSED' AND e.event_payload_json->>'case_status_before'=OLD.status
             AND e.event_payload_json->>'case_status_after'=NEW.status
             AND e.disposition=CASE WHEN NEW.status='CLOSED' THEN 'CLOSED_WITH_OUTSTANDING_ACTIONS' ELSE NEW.status END
             AND s.snapshot_sha256=e.event_payload_json->>'snapshot_sha256'
             AND NOT EXISTS (SELECT 1 FROM ttl_iis_case_final_snapshots_v2 newer
                              WHERE newer.workspace_id=s.workspace_id AND newer.investigation_id=s.investigation_id
                                AND newer.snapshot_sequence>s.snapshot_sequence)
             AND e.event_sequence=(SELECT max(last_event.event_sequence) FROM ttl_iis_case_lifecycle_events_v2 last_event
                                    WHERE last_event.workspace_id=e.workspace_id AND last_event.investigation_id=e.investigation_id
                                      AND last_event.lifecycle_id=e.lifecycle_id)
       ) THEN
          RAISE EXCEPTION 'IIS-08-07 terminal case status requires the latest approved immutable closure event and final snapshot';
       END IF;
    ELSIF OLD.status IN ('CLOSED','RESOLVED','REFERRED','DEFERRED','CANCELLED') AND NEW.status='REOPENED' THEN
       IF NOT EXISTS (
          SELECT 1 FROM ttl_iis_case_lifecycle_events_v2 e
          JOIN ttl_iis_case_final_snapshots_v2 s
            ON s.workspace_id=e.workspace_id AND s.investigation_id=e.investigation_id AND s.snapshot_id=e.snapshot_id
           WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id
             AND e.event_type='CASE_REOPENED' AND e.event_payload_json->>'case_status_before'=OLD.status
             AND e.event_payload_json->>'case_status_after'='REOPENED'
             AND s.snapshot_sha256=e.event_payload_json->>'prior_snapshot_sha256'
             AND NOT EXISTS (SELECT 1 FROM ttl_iis_case_final_snapshots_v2 newer
                              WHERE newer.workspace_id=s.workspace_id AND newer.investigation_id=s.investigation_id
                                AND newer.snapshot_sequence>s.snapshot_sequence)
             AND EXISTS (SELECT 1 FROM ttl_iis_case_lifecycle_events_v2 reassessment
                          WHERE reassessment.workspace_id=e.workspace_id AND reassessment.investigation_id=e.investigation_id
                            AND reassessment.lifecycle_id=e.lifecycle_id AND reassessment.event_type='REASSESSMENT_STARTED'
                            AND reassessment.event_payload_json->>'previous_snapshot_mutated'='false')
       ) THEN
          RAISE EXCEPTION 'IIS-08-07 reopening requires an approved reopening decision, preserved latest snapshot and reassessment event';
       END IF;
    ELSIF NEW.status='REOPENED' THEN
       RAISE EXCEPTION 'IIS-08-07 REOPENED status can only follow an approved reopening from a preserved closed snapshot';
    ELSIF OLD.status IN ('CLOSED','RESOLVED','REFERRED','DEFERRED','CANCELLED') THEN
       RAISE EXCEPTION 'IIS-08-07 closed case status is immutable except through approved reopening';
    END IF;
    RETURN NEW;
END;
$function$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis0807_case_status_transition_guard
  BEFORE UPDATE OF status ON ttl_investigation_cases_v2 FOR EACH ROW EXECUTE FUNCTION ttl_iis0807_case_status_transition_guard();

CREATE TRIGGER trg_iis0807_snapshot_validate_insert
  BEFORE INSERT ON ttl_iis_case_final_snapshots_v2 FOR EACH ROW EXECUTE FUNCTION ttl_iis0807_snapshot_validate_insert();
CREATE TRIGGER trg_iis0807_snapshot_append_only
  BEFORE UPDATE OR DELETE ON ttl_iis_case_final_snapshots_v2 FOR EACH ROW EXECUTE FUNCTION ttl_iis0807_snapshot_append_only();
CREATE TRIGGER trg_iis0807_event_validate_insert
  BEFORE INSERT ON ttl_iis_case_lifecycle_events_v2 FOR EACH ROW EXECUTE FUNCTION ttl_iis0807_event_validate_insert();
CREATE TRIGGER trg_iis0807_event_append_only
  BEFORE UPDATE OR DELETE ON ttl_iis_case_lifecycle_events_v2 FOR EACH ROW EXECUTE FUNCTION ttl_iis0807_event_append_only();
CREATE CONSTRAINT TRIGGER trg_iis0807_event_pair_guard
  AFTER INSERT ON ttl_iis_case_lifecycle_events_v2 DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION ttl_iis0807_event_pair_guard();

COMMIT;
