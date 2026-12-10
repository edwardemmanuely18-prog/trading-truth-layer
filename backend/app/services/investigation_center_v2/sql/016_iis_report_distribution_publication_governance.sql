-- IIS-08-06 — Distribution and publication governance.
-- Additive migration 016. IIS records recipient grants and controlled hand-off evidence;
-- it never sends email, exposes a public URL or publishes through PTL.
BEGIN;
SET LOCAL search_path TO public;
DO $$
BEGIN
  IF to_regclass('public.ttl_iis_report_disclosures_v2') IS NULL
     OR to_regclass('public.ttl_iis_report_generation_runs_v2') IS NULL
     OR to_regclass('public.ttl_iis_report_versions_v2') IS NULL
     OR to_regclass('public.ttl_investigation_events_v2') IS NULL
     OR to_regclass('public.ttl_iis_case_access_v2') IS NULL THEN
    RAISE EXCEPTION 'IIS-08-06 requires migrations 012/013/014/015 and IIS-07 access guards';
  END IF;
  IF to_regclass('public.ttl_iis_report_distribution_events_v2') IS NOT NULL
     OR to_regclass('public.ttl_iis_report_recipient_grants_v2') IS NOT NULL THEN
    RAISE EXCEPTION 'IIS-08-06 target tables already exist; do not rerun migration 016';
  END IF;
END $$;

CREATE TABLE ttl_iis_report_distribution_events_v2 (
  distribution_event_id TEXT NOT NULL,
  workspace_id INTEGER NOT NULL,
  investigation_id TEXT NOT NULL,
  distribution_id TEXT NOT NULL,
  event_sequence INTEGER NOT NULL,
  event_type VARCHAR(48) NOT NULL,
  report_id TEXT NOT NULL,
  version_number INTEGER NOT NULL,
  disclosure_id TEXT NOT NULL,
  disclosure_layer VARCHAR(40) NOT NULL,
  recipient_class VARCHAR(32) NOT NULL,
  recipient_type VARCHAR(40) NOT NULL,
  recipient_ref VARCHAR(256) NOT NULL,
  recipient_organization_ref VARCHAR(256),
  recipient_registry_ref VARCHAR(256),
  purpose_code VARCHAR(48) NOT NULL,
  purpose_statement TEXT NOT NULL,
  delivery_channel VARCHAR(40) NOT NULL,
  required_approvals INTEGER NOT NULL,
  requester_user_id VARCHAR(128) NOT NULL,
  requester_assignment_id VARCHAR(256) NOT NULL,
  actor_user_id VARCHAR(128) NOT NULL,
  actor_assignment_id VARCHAR(256) NOT NULL,
  distribution_snapshot_json JSONB NOT NULL,
  event_payload_json JSONB NOT NULL,
  event_sha256 CHAR(64) NOT NULL,
  previous_event_sha256 CHAR(64),
  idempotency_key VARCHAR(256) NOT NULL,
  case_event_id VARCHAR(256) NOT NULL,
  case_event_hash CHAR(64) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT pk_iis0806_distribution_event PRIMARY KEY (workspace_id, investigation_id, distribution_event_id),
  CONSTRAINT uq_iis0806_distribution_sequence UNIQUE (workspace_id, investigation_id, distribution_id, event_sequence),
  CONSTRAINT uq_iis0806_distribution_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
  CONSTRAINT uq_iis0806_case_event UNIQUE (case_event_id),
  CONSTRAINT fk_iis0806_event_case FOREIGN KEY (workspace_id, investigation_id) REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
  CONSTRAINT fk_iis0806_event_report_version FOREIGN KEY (workspace_id, investigation_id, report_id, version_number) REFERENCES ttl_iis_report_versions_v2(workspace_id, investigation_id, report_id, version_number) ON DELETE RESTRICT,
  CONSTRAINT fk_iis0806_event_disclosure FOREIGN KEY (workspace_id, investigation_id, disclosure_id) REFERENCES ttl_iis_report_disclosures_v2(workspace_id, investigation_id, disclosure_id) ON DELETE RESTRICT,
  CONSTRAINT fk_iis0806_event_actor_assignment FOREIGN KEY (actor_assignment_id) REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
  CONSTRAINT fk_iis0806_event_requester_assignment FOREIGN KEY (requester_assignment_id) REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
  CONSTRAINT ck_iis0806_event_sequence CHECK (event_sequence >= 1),
  CONSTRAINT ck_iis0806_event_type CHECK (event_type IN ('DISTRIBUTION_REQUESTED','DISTRIBUTION_APPROVAL_RECORDED','DISTRIBUTION_APPROVED','DISTRIBUTION_REJECTED','INTERNAL_PORTAL_ACKNOWLEDGEMENT_RECORDED','SECURE_ADAPTER_HANDOFF_RECORDED','PTL_HANDOFF_RECORDED','DISTRIBUTION_REVOKED')),
  CONSTRAINT ck_iis0806_event_snapshot CHECK (jsonb_typeof(distribution_snapshot_json)='object' AND distribution_snapshot_json->>'distribution_id'=distribution_id AND distribution_snapshot_json->>'report_id'=report_id AND (distribution_snapshot_json->>'version_number')::integer=version_number AND distribution_snapshot_json->>'disclosure_id'=disclosure_id AND distribution_snapshot_json->>'recipient_ref'=recipient_ref AND distribution_snapshot_json->>'purpose_code'=purpose_code AND distribution_snapshot_json->>'delivery_channel'=delivery_channel AND distribution_snapshot_json->>'publication_authorized'='false' AND distribution_snapshot_json->>'external_delivery_performed_by_iis'='false'),
  CONSTRAINT ck_iis0806_event_payload CHECK (jsonb_typeof(event_payload_json)='object'),
  CONSTRAINT ck_iis0806_event_hashes CHECK (event_sha256 ~ '^[0-9a-f]{64}$' AND case_event_hash ~ '^[0-9a-f]{64}$' AND (previous_event_sha256 IS NULL OR previous_event_sha256 ~ '^[0-9a-f]{64}$')),
  CONSTRAINT ck_iis0806_event_references CHECK (distribution_id LIKE 'IIS-RPT-DIST-%' AND disclosure_id LIKE 'IIS-RPT-DISC-%' AND distribution_event_id LIKE 'IIS-RPT-DIST-EVT-%' AND case_event_id LIKE 'iis-event:%'),
  CONSTRAINT ck_iis0806_event_quorum CHECK ((delivery_channel='INTERNAL_PORTAL' AND required_approvals=1) OR (delivery_channel IN ('SECURE_EXTERNAL_ADAPTER','PTL_PUBLICATION_HANDOFF') AND required_approvals=2)),
  CONSTRAINT ck_iis0806_event_recipient CHECK (
    recipient_type IN ('INTERNAL_USER','MANAGEMENT_REPRESENTATIVE','ALLOCATOR','AUTHORIZED_EXTERNAL','REGULATOR','INDEPENDENT_AUDITOR','PTL_PUBLICATION_AUTHORITY')
    AND ((recipient_type='INTERNAL_USER' AND recipient_class='INTERNAL_REVIEWER') OR (recipient_type='MANAGEMENT_REPRESENTATIVE' AND recipient_class='MANAGEMENT') OR (recipient_type IN ('ALLOCATOR','AUTHORIZED_EXTERNAL','REGULATOR','INDEPENDENT_AUDITOR','PTL_PUBLICATION_AUTHORITY') AND recipient_class='ALLOCATOR'))
    AND ((delivery_channel='INTERNAL_PORTAL' AND recipient_type IN ('INTERNAL_USER','MANAGEMENT_REPRESENTATIVE'))
      OR (delivery_channel='SECURE_EXTERNAL_ADAPTER' AND recipient_type IN ('ALLOCATOR','AUTHORIZED_EXTERNAL','REGULATOR','INDEPENDENT_AUDITOR'))
      OR (delivery_channel='PTL_PUBLICATION_HANDOFF' AND recipient_type='PTL_PUBLICATION_AUTHORITY'))
    AND ((recipient_type='ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS'))
      OR (recipient_type='REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS'))
      OR (recipient_type='INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS'))
      OR (recipient_type='AUTHORIZED_EXTERNAL' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','REGULATORY_REQUEST','INDEPENDENT_AUDIT','LEGAL_PROCESS'))
      OR (recipient_type='PTL_PUBLICATION_AUTHORITY' AND purpose_code='PUBLICATION_REVIEW')
      OR (recipient_type IN ('INTERNAL_USER','MANAGEMENT_REPRESENTATIVE') AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS')))
    AND ((delivery_channel IN ('SECURE_EXTERNAL_ADAPTER','PTL_PUBLICATION_HANDOFF') AND recipient_organization_ref IS NOT NULL AND recipient_registry_ref IS NOT NULL)
      OR delivery_channel='INTERNAL_PORTAL')
  ),
  CONSTRAINT ck_iis0806_event_identity CHECK (length(btrim(actor_user_id)) BETWEEN 1 AND 128 AND length(btrim(requester_user_id)) BETWEEN 1 AND 128 AND length(btrim(actor_assignment_id)) BETWEEN 1 AND 256 AND length(btrim(requester_assignment_id)) BETWEEN 1 AND 256),
  CONSTRAINT ck_iis0806_event_idempotency CHECK (length(idempotency_key) BETWEEN 8 AND 256),
  CONSTRAINT ck_iis0806_event_no_contact_data CHECK (length(btrim(recipient_ref)) BETWEEN 8 AND 256 AND recipient_ref !~ '@' AND recipient_ref !~* 'https?://' AND recipient_ref !~ '[[:space:]]' AND coalesce(recipient_organization_ref,'') !~ '@' AND coalesce(recipient_organization_ref,'') !~* 'https?://' AND coalesce(recipient_organization_ref,'') !~ '[[:space:]]' AND coalesce(recipient_registry_ref,'') !~ '@' AND coalesce(recipient_registry_ref,'') !~* 'https?://' AND coalesce(recipient_registry_ref,'') !~ '[[:space:]]'),
  CONSTRAINT ck_iis0806_event_purpose CHECK (length(btrim(purpose_statement)) BETWEEN 16 AND 2000 AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','ALLOCATOR_DUE_DILIGENCE','REGULATORY_REQUEST','INDEPENDENT_AUDIT','LEGAL_PROCESS','PUBLICATION_REVIEW'))
);

CREATE TABLE ttl_iis_report_recipient_grants_v2 (
  grant_id TEXT NOT NULL,
  workspace_id INTEGER NOT NULL,
  investigation_id TEXT NOT NULL,
  distribution_id TEXT NOT NULL,
  report_id TEXT NOT NULL,
  version_number INTEGER NOT NULL,
  disclosure_id TEXT NOT NULL,
  disclosure_layer VARCHAR(40) NOT NULL,
  recipient_class VARCHAR(32) NOT NULL,
  recipient_type VARCHAR(40) NOT NULL,
  recipient_ref VARCHAR(256) NOT NULL,
  recipient_organization_ref VARCHAR(256),
  recipient_registry_ref VARCHAR(256),
  purpose_code VARCHAR(48) NOT NULL,
  delivery_channel VARCHAR(40) NOT NULL,
  projection_sha256 CHAR(64) NOT NULL,
  redaction_manifest_sha256 CHAR(64) NOT NULL,
  policy_sha256 CHAR(64) NOT NULL,
  document_sha256 CHAR(64) NOT NULL,
  contract_hash CHAR(64) NOT NULL,
  source_snapshot_sha256 CHAR(64) NOT NULL,
  required_approvals INTEGER NOT NULL,
  approved_count INTEGER NOT NULL,
  approval_manifest_json JSONB NOT NULL,
  approval_manifest_sha256 CHAR(64) NOT NULL,
  approval_event_id VARCHAR(256) NOT NULL,
  approval_event_sha256 CHAR(64) NOT NULL,
  requester_user_id VARCHAR(128) NOT NULL,
  requester_assignment_id VARCHAR(256) NOT NULL,
  approved_by_user_id VARCHAR(128) NOT NULL,
  approved_by_assignment_id VARCHAR(256) NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT pk_iis0806_recipient_grant PRIMARY KEY (workspace_id, investigation_id, grant_id),
  CONSTRAINT uq_iis0806_grant_distribution UNIQUE (workspace_id, investigation_id, distribution_id),
  CONSTRAINT uq_iis0806_grant_approval_event UNIQUE (approval_event_id),
  CONSTRAINT fk_iis0806_grant_report_version FOREIGN KEY (workspace_id, investigation_id, report_id, version_number) REFERENCES ttl_iis_report_versions_v2(workspace_id, investigation_id, report_id, version_number) ON DELETE RESTRICT,
  CONSTRAINT fk_iis0806_grant_disclosure FOREIGN KEY (workspace_id, investigation_id, disclosure_id) REFERENCES ttl_iis_report_disclosures_v2(workspace_id, investigation_id, disclosure_id) ON DELETE RESTRICT,
  CONSTRAINT fk_iis0806_grant_approval_event FOREIGN KEY (workspace_id, investigation_id, approval_event_id) REFERENCES ttl_iis_report_distribution_events_v2(workspace_id, investigation_id, distribution_event_id) ON DELETE RESTRICT,
  CONSTRAINT fk_iis0806_grant_requester_assignment FOREIGN KEY (requester_assignment_id) REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
  CONSTRAINT fk_iis0806_grant_approver_assignment FOREIGN KEY (approved_by_assignment_id) REFERENCES ttl_iis_case_access_v2(assignment_id) ON DELETE RESTRICT,
  CONSTRAINT ck_iis0806_grant_channel CHECK (delivery_channel IN ('INTERNAL_PORTAL','SECURE_EXTERNAL_ADAPTER','PTL_PUBLICATION_HANDOFF')),
  CONSTRAINT ck_iis0806_grant_recipient CHECK (
    recipient_type IN ('INTERNAL_USER','MANAGEMENT_REPRESENTATIVE','ALLOCATOR','AUTHORIZED_EXTERNAL','REGULATOR','INDEPENDENT_AUDITOR','PTL_PUBLICATION_AUTHORITY')
    AND ((recipient_type='INTERNAL_USER' AND recipient_class='INTERNAL_REVIEWER') OR (recipient_type='MANAGEMENT_REPRESENTATIVE' AND recipient_class='MANAGEMENT') OR (recipient_type IN ('ALLOCATOR','AUTHORIZED_EXTERNAL','REGULATOR','INDEPENDENT_AUDITOR','PTL_PUBLICATION_AUTHORITY') AND recipient_class='ALLOCATOR'))
    AND ((delivery_channel='INTERNAL_PORTAL' AND recipient_type IN ('INTERNAL_USER','MANAGEMENT_REPRESENTATIVE'))
      OR (delivery_channel='SECURE_EXTERNAL_ADAPTER' AND recipient_type IN ('ALLOCATOR','AUTHORIZED_EXTERNAL','REGULATOR','INDEPENDENT_AUDITOR'))
      OR (delivery_channel='PTL_PUBLICATION_HANDOFF' AND recipient_type='PTL_PUBLICATION_AUTHORITY'))
  ),
  CONSTRAINT ck_iis0806_grant_references CHECK (grant_id LIKE 'IIS-RPT-GRANT-%' AND distribution_id LIKE 'IIS-RPT-DIST-%' AND disclosure_id LIKE 'IIS-RPT-DISC-%' AND recipient_ref !~ '@' AND recipient_ref !~* 'https?://'),
  CONSTRAINT ck_iis0806_grant_hashes CHECK (projection_sha256 ~ '^[0-9a-f]{64}$' AND redaction_manifest_sha256 ~ '^[0-9a-f]{64}$' AND policy_sha256 ~ '^[0-9a-f]{64}$' AND document_sha256 ~ '^[0-9a-f]{64}$' AND contract_hash ~ '^[0-9a-f]{64}$' AND source_snapshot_sha256 ~ '^[0-9a-f]{64}$' AND approval_manifest_sha256 ~ '^[0-9a-f]{64}$' AND approval_event_sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_iis0806_grant_quorum CHECK ((delivery_channel='INTERNAL_PORTAL' AND required_approvals=1 AND approved_count>=1) OR (delivery_channel IN ('SECURE_EXTERNAL_ADAPTER','PTL_PUBLICATION_HANDOFF') AND required_approvals=2 AND approved_count>=2)),
  CONSTRAINT ck_iis0806_grant_purpose CHECK ((recipient_type='ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS')) OR (recipient_type='REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS')) OR (recipient_type='INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR (recipient_type='AUTHORIZED_EXTERNAL' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','REGULATORY_REQUEST','INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR (recipient_type='PTL_PUBLICATION_AUTHORITY' AND purpose_code='PUBLICATION_REVIEW') OR (recipient_type IN ('INTERNAL_USER','MANAGEMENT_REPRESENTATIVE') AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS'))),
  CONSTRAINT ck_iis0806_grant_manifest CHECK (jsonb_typeof(approval_manifest_json)='array' AND jsonb_array_length(approval_manifest_json)>=required_approvals),
  CONSTRAINT ck_iis0806_grant_expiry CHECK (expires_at > created_at AND expires_at <= created_at + interval '365 days'),
  CONSTRAINT ck_iis0806_grant_identity CHECK (approved_by_user_id <> requester_user_id AND length(btrim(requester_user_id))>0 AND length(btrim(approved_by_user_id))>0)
);

CREATE INDEX ix_iis0806_distribution_case_time ON ttl_iis_report_distribution_events_v2(workspace_id,investigation_id,created_at DESC);
CREATE INDEX ix_iis0806_distribution_chain ON ttl_iis_report_distribution_events_v2(workspace_id,investigation_id,distribution_id,event_sequence);
CREATE INDEX ix_iis0806_distribution_recipient ON ttl_iis_report_distribution_events_v2(workspace_id,investigation_id,recipient_ref,created_at DESC);
CREATE INDEX ix_iis0806_distribution_disclosure ON ttl_iis_report_distribution_events_v2(workspace_id,investigation_id,disclosure_id,created_at DESC);
CREATE INDEX ix_iis0806_grant_expiry ON ttl_iis_report_recipient_grants_v2(workspace_id,investigation_id,expires_at);
CREATE UNIQUE INDEX ix_iis0806_approver_decision ON ttl_iis_report_distribution_events_v2(workspace_id,investigation_id,distribution_id,actor_user_id) WHERE event_type='DISTRIBUTION_APPROVAL_RECORDED';

CREATE OR REPLACE FUNCTION ttl_iis0806_validate_distribution_event_insert() RETURNS TRIGGER AS $$
DECLARE v_last_seq INTEGER; v_last_hash TEXT; v_last_snapshot JSONB; v_eligible BOOLEAN; v_required_role TEXT; v_required_action TEXT; v_disclosure RECORD; v_report_status TEXT;
BEGIN
  SELECT event_sequence,event_sha256,distribution_snapshot_json INTO v_last_seq,v_last_hash,v_last_snapshot
    FROM ttl_iis_report_distribution_events_v2 WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND distribution_id=NEW.distribution_id
    ORDER BY event_sequence DESC LIMIT 1;
  IF v_last_seq IS NULL THEN
    IF NEW.event_sequence<>1 OR NEW.event_type<>'DISTRIBUTION_REQUESTED' OR NEW.previous_event_sha256 IS NOT NULL THEN
      RAISE EXCEPTION 'Distribution chain must begin with sequence 1 DISTRIBUTION_REQUESTED and no previous hash';
    END IF;
  ELSE
    IF NEW.event_sequence<>v_last_seq+1 OR NEW.previous_event_sha256 IS DISTINCT FROM v_last_hash OR NEW.distribution_snapshot_json IS DISTINCT FROM v_last_snapshot THEN
      RAISE EXCEPTION 'Distribution event sequence, previous hash or immutable snapshot changed';
    END IF;
  END IF;
  IF NEW.event_type='DISTRIBUTION_REQUESTED' THEN
    SELECT report_id,version_number,disclosure_layer,recipient_class,projection_status,projection_sha256,
           redaction_manifest_sha256,policy_sha256,document_sha256,contract_hash,source_snapshot_sha256,
           policy_snapshot_json,projection_json
      INTO v_disclosure FROM ttl_iis_report_disclosures_v2
      WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND disclosure_id=NEW.disclosure_id;
    IF v_disclosure.report_id IS DISTINCT FROM NEW.report_id OR v_disclosure.version_number IS DISTINCT FROM NEW.version_number
       OR v_disclosure.disclosure_layer IS DISTINCT FROM NEW.disclosure_layer OR v_disclosure.recipient_class IS DISTINCT FROM NEW.recipient_class
       OR v_disclosure.projection_status IS DISTINCT FROM 'PROJECTION_CREATED_NOT_PUBLISHED'
       OR v_disclosure.projection_sha256 IS DISTINCT FROM NEW.distribution_snapshot_json->>'projection_sha256'
       OR v_disclosure.redaction_manifest_sha256 IS DISTINCT FROM NEW.distribution_snapshot_json->>'redaction_manifest_sha256'
       OR v_disclosure.policy_sha256 IS DISTINCT FROM NEW.distribution_snapshot_json->>'policy_sha256'
       OR v_disclosure.document_sha256 IS DISTINCT FROM NEW.distribution_snapshot_json->>'document_sha256'
       OR v_disclosure.contract_hash IS DISTINCT FROM NEW.distribution_snapshot_json->>'contract_hash'
       OR v_disclosure.source_snapshot_sha256 IS DISTINCT FROM NEW.distribution_snapshot_json->>'source_snapshot_sha256'
       OR v_disclosure.policy_snapshot_json->>'publication_authorized' IS DISTINCT FROM 'false'
       OR v_disclosure.policy_snapshot_json->>'external_distribution_supported' IS DISTINCT FROM 'false'
       OR v_disclosure.projection_json->>'publication_authorized' IS DISTINCT FROM 'false' THEN
      RAISE EXCEPTION 'Distribution request must bind to the exact immutable unpublished IIS-08-05 disclosure projection';
    END IF;
    SELECT workflow_status INTO v_report_status FROM ttl_iis_report_versions_v2
      WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND report_id=NEW.report_id AND version_number=NEW.version_number;
    IF v_report_status IS DISTINCT FROM 'APPROVED' THEN RAISE EXCEPTION 'Distribution request requires an internally approved report version'; END IF;
  END IF;
  IF NEW.event_type IN ('DISTRIBUTION_APPROVAL_RECORDED','DISTRIBUTION_APPROVED','DISTRIBUTION_REJECTED','DISTRIBUTION_REVOKED') THEN
    v_required_role:='APPROVER'; v_required_action:='APPROVE_REPORTS';
  ELSE
    v_required_role:='CASE_LEAD'; v_required_action:='MANAGE_REPORTS';
  END IF;
  v_eligible:=ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.actor_assignment_id,NEW.actor_user_id,v_required_role,v_required_action,NEW.created_at);
  IF NOT COALESCE(v_eligible,FALSE) AND v_required_role='CASE_LEAD' THEN
    v_eligible:=ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.actor_assignment_id,NEW.actor_user_id,'CASE_MANAGER',v_required_action,NEW.created_at)
      OR ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.actor_assignment_id,NEW.actor_user_id,'INVESTIGATOR',v_required_action,NEW.created_at);
  END IF;
  IF NOT COALESCE(v_eligible,FALSE) THEN RAISE EXCEPTION 'Distribution event actor lacks the required case assignment/action'; END IF;
  IF ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.actor_user_id) THEN RAISE EXCEPTION 'Distribution actor has an active or unresolved case conflict'; END IF;
  IF NEW.event_type IN ('DISTRIBUTION_APPROVAL_RECORDED','DISTRIBUTION_APPROVED','DISTRIBUTION_REJECTED','DISTRIBUTION_REVOKED') AND NEW.actor_user_id=NEW.requester_user_id THEN
    RAISE EXCEPTION 'Distribution requester cannot approve, reject or revoke their own request';
  END IF;
  IF NEW.event_type='DISTRIBUTION_APPROVED' THEN
    IF (SELECT count(DISTINCT actor_user_id) FROM ttl_iis_report_distribution_events_v2
        WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND distribution_id=NEW.distribution_id
          AND event_type='DISTRIBUTION_APPROVAL_RECORDED' AND event_payload_json->>'decision'='APPROVE') < NEW.required_approvals THEN
      RAISE EXCEPTION 'Distribution approval quorum is not satisfied';
    END IF;
  END IF;
  IF NEW.event_type IN ('INTERNAL_PORTAL_ACKNOWLEDGEMENT_RECORDED','SECURE_ADAPTER_HANDOFF_RECORDED','PTL_HANDOFF_RECORDED') THEN
    IF NOT EXISTS (SELECT 1 FROM ttl_iis_report_recipient_grants_v2 g WHERE g.workspace_id=NEW.workspace_id AND g.investigation_id=NEW.investigation_id AND g.distribution_id=NEW.distribution_id AND g.expires_at>clock_timestamp())
      OR EXISTS (SELECT 1 FROM ttl_iis_report_distribution_events_v2 e WHERE e.workspace_id=NEW.workspace_id AND e.investigation_id=NEW.investigation_id AND e.distribution_id=NEW.distribution_id AND e.event_type='DISTRIBUTION_REVOKED') THEN
      RAISE EXCEPTION 'Distribution hand-off requires an active, non-revoked recipient grant';
    END IF;
  END IF;
  IF NEW.event_type='DISTRIBUTION_REVOKED' AND NOT EXISTS (SELECT 1 FROM ttl_iis_report_recipient_grants_v2 g WHERE g.workspace_id=NEW.workspace_id AND g.investigation_id=NEW.investigation_id AND g.distribution_id=NEW.distribution_id) THEN
    RAISE EXCEPTION 'Only a granted distribution can be revoked';
  END IF;
  IF (NEW.event_type='INTERNAL_PORTAL_ACKNOWLEDGEMENT_RECORDED' AND NEW.delivery_channel<>'INTERNAL_PORTAL')
     OR (NEW.event_type='SECURE_ADAPTER_HANDOFF_RECORDED' AND NEW.delivery_channel<>'SECURE_EXTERNAL_ADAPTER')
     OR (NEW.event_type='PTL_HANDOFF_RECORDED' AND NEW.delivery_channel<>'PTL_PUBLICATION_HANDOFF') THEN
    RAISE EXCEPTION 'Distribution hand-off event type does not match the authorized delivery channel';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis0806_distribution_event_append_only() RETURNS TRIGGER AS $$
BEGIN RAISE EXCEPTION 'IIS distribution event history is immutable and append-only'; END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis0806_distribution_event_pair_guard() RETURNS TRIGGER AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM ttl_investigation_events_v2 e WHERE e.workspace_id=NEW.workspace_id
    AND e.investigation_id=NEW.investigation_id AND e.aggregate_type='CASE' AND e.aggregate_id=NEW.investigation_id
    AND e.event_id=NEW.case_event_id AND e.event_hash=NEW.case_event_hash AND e.actor_id=NEW.actor_user_id
    AND e.event_type='INVESTIGATION_REPORT_'||NEW.event_type
    AND e.payload_json->>'distribution_id'=NEW.distribution_id
    AND e.payload_json->>'distribution_event_id'=NEW.distribution_event_id
    AND e.payload_json->>'distribution_event_sha256'=NEW.event_sha256
    AND e.payload_json->>'event_type'=NEW.event_type
    AND e.payload_json->>'report_id'=NEW.report_id
    AND (e.payload_json->>'version_number')::integer=NEW.version_number
    AND e.payload_json->>'disclosure_id'=NEW.disclosure_id
    AND e.payload_json->>'recipient_ref'=NEW.recipient_ref
    AND e.payload_json->>'purpose_code'=NEW.purpose_code
    AND e.payload_json->>'delivery_channel'=NEW.delivery_channel) THEN
    RAISE EXCEPTION 'Distribution event must be paired with its exact append-only case audit event';
  END IF;
  RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis0806_validate_recipient_grant_insert() RETURNS TRIGGER AS $$
DECLARE v_snap JSONB; v_disclosure RECORD; v_report_status TEXT; v_approved_event RECORD; v_eligible BOOLEAN;
BEGIN
  SELECT distribution_snapshot_json INTO v_snap FROM ttl_iis_report_distribution_events_v2
    WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND distribution_id=NEW.distribution_id
      AND event_type='DISTRIBUTION_REQUESTED' AND event_sequence=1;
  IF v_snap IS NULL OR v_snap->>'report_id' IS DISTINCT FROM NEW.report_id OR (v_snap->>'version_number')::integer IS DISTINCT FROM NEW.version_number
     OR v_snap->>'disclosure_id' IS DISTINCT FROM NEW.disclosure_id OR v_snap->>'disclosure_layer' IS DISTINCT FROM NEW.disclosure_layer
     OR v_snap->>'recipient_class' IS DISTINCT FROM NEW.recipient_class OR v_snap->>'recipient_type' IS DISTINCT FROM NEW.recipient_type
     OR v_snap->>'recipient_ref' IS DISTINCT FROM NEW.recipient_ref
     OR v_snap->>'recipient_organization_ref' IS DISTINCT FROM NEW.recipient_organization_ref
     OR v_snap->>'recipient_registry_ref' IS DISTINCT FROM NEW.recipient_registry_ref
     OR v_snap->>'purpose_code' IS DISTINCT FROM NEW.purpose_code OR v_snap->>'delivery_channel' IS DISTINCT FROM NEW.delivery_channel
     OR (v_snap->>'required_approvals')::integer IS DISTINCT FROM NEW.required_approvals THEN
    RAISE EXCEPTION 'Recipient grant does not match exact immutable distribution request snapshot';
  END IF;
  SELECT workflow_status INTO v_report_status FROM ttl_iis_report_versions_v2
    WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND report_id=NEW.report_id AND version_number=NEW.version_number;
  IF v_report_status IS DISTINCT FROM 'APPROVED' THEN RAISE EXCEPTION 'Distribution grant requires an internally approved report version'; END IF;
  SELECT projection_sha256,redaction_manifest_sha256,policy_sha256,document_sha256,contract_hash,source_snapshot_sha256,
         projection_status,policy_snapshot_json,projection_json
    INTO v_disclosure FROM ttl_iis_report_disclosures_v2
    WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND disclosure_id=NEW.disclosure_id;
  IF v_disclosure.projection_sha256 IS DISTINCT FROM NEW.projection_sha256 OR v_disclosure.redaction_manifest_sha256 IS DISTINCT FROM NEW.redaction_manifest_sha256
     OR v_disclosure.policy_sha256 IS DISTINCT FROM NEW.policy_sha256 OR v_disclosure.document_sha256 IS DISTINCT FROM NEW.document_sha256
     OR v_disclosure.contract_hash IS DISTINCT FROM NEW.contract_hash OR v_disclosure.source_snapshot_sha256 IS DISTINCT FROM NEW.source_snapshot_sha256
     OR v_disclosure.projection_status IS DISTINCT FROM 'PROJECTION_CREATED_NOT_PUBLISHED'
     OR v_disclosure.policy_snapshot_json->>'publication_authorized' IS DISTINCT FROM 'false'
     OR v_disclosure.policy_snapshot_json->>'external_distribution_supported' IS DISTINCT FROM 'false'
     OR v_disclosure.projection_json->>'publication_authorized' IS DISTINCT FROM 'false' THEN
    RAISE EXCEPTION 'Recipient grant must bind to the exact verified, unpublished 08-05 disclosure projection';
  END IF;
  SELECT * INTO v_approved_event FROM ttl_iis_report_distribution_events_v2
    WHERE workspace_id=NEW.workspace_id AND investigation_id=NEW.investigation_id AND distribution_id=NEW.distribution_id
      AND distribution_event_id=NEW.approval_event_id AND event_type='DISTRIBUTION_APPROVED';
  IF v_approved_event.distribution_event_id IS NULL OR v_approved_event.event_sha256 IS DISTINCT FROM NEW.approval_event_sha256
     OR v_approved_event.event_payload_json->>'approval_manifest_sha256' IS DISTINCT FROM NEW.approval_manifest_sha256
     OR v_approved_event.event_payload_json->'approval_manifest' IS DISTINCT FROM NEW.approval_manifest_json
     OR (v_approved_event.event_payload_json->>'approved_count')::integer IS DISTINCT FROM NEW.approved_count THEN
    RAISE EXCEPTION 'Recipient grant must reference the exact final quorum approval event and manifest';
  END IF;
  IF NEW.approved_count < NEW.required_approvals OR jsonb_array_length(NEW.approval_manifest_json) < NEW.required_approvals
     OR (SELECT count(DISTINCT x->>'approver_user_id') FROM jsonb_array_elements(NEW.approval_manifest_json) x) < NEW.required_approvals
     OR NOT EXISTS (SELECT 1 FROM jsonb_array_elements(NEW.approval_manifest_json) x WHERE x->>'approver_user_id'=NEW.approved_by_user_id) THEN
    RAISE EXCEPTION 'Recipient grant approval manifest does not satisfy unique approver quorum or final approver membership';
  END IF;
  IF NEW.expires_at<=clock_timestamp() OR NEW.expires_at>clock_timestamp()+interval '365 days' THEN RAISE EXCEPTION 'Recipient grant expiry is invalid'; END IF;
  v_eligible:=ttl_iis07_assignment_eligible(NEW.workspace_id,NEW.investigation_id,NEW.approved_by_assignment_id,NEW.approved_by_user_id,'APPROVER','APPROVE_REPORTS',clock_timestamp());
  IF NOT COALESCE(v_eligible,FALSE) OR ttl_iis07_has_active_conflict(NEW.workspace_id,NEW.investigation_id,NEW.approved_by_user_id) THEN
    RAISE EXCEPTION 'Final distribution approver is not independently authorized or has an active conflict';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis0806_recipient_grant_append_only() RETURNS TRIGGER AS $$
BEGIN RAISE EXCEPTION 'IIS recipient grants are immutable; revoke through an append-only distribution event'; END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_iis0806_validate_distribution_event BEFORE INSERT ON ttl_iis_report_distribution_events_v2 FOR EACH ROW EXECUTE FUNCTION ttl_iis0806_validate_distribution_event_insert();
CREATE TRIGGER trg_iis0806_distribution_event_no_update BEFORE UPDATE ON ttl_iis_report_distribution_events_v2 FOR EACH ROW EXECUTE FUNCTION ttl_iis0806_distribution_event_append_only();
CREATE TRIGGER trg_iis0806_distribution_event_no_delete BEFORE DELETE ON ttl_iis_report_distribution_events_v2 FOR EACH ROW EXECUTE FUNCTION ttl_iis0806_distribution_event_append_only();
CREATE CONSTRAINT TRIGGER trg_iis0806_distribution_event_pair AFTER INSERT ON ttl_iis_report_distribution_events_v2 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ttl_iis0806_distribution_event_pair_guard();
CREATE TRIGGER trg_iis0806_validate_recipient_grant BEFORE INSERT ON ttl_iis_report_recipient_grants_v2 FOR EACH ROW EXECUTE FUNCTION ttl_iis0806_validate_recipient_grant_insert();
CREATE TRIGGER trg_iis0806_recipient_grant_no_update BEFORE UPDATE ON ttl_iis_report_recipient_grants_v2 FOR EACH ROW EXECUTE FUNCTION ttl_iis0806_recipient_grant_append_only();
CREATE TRIGGER trg_iis0806_recipient_grant_no_delete BEFORE DELETE ON ttl_iis_report_recipient_grants_v2 FOR EACH ROW EXECUTE FUNCTION ttl_iis0806_recipient_grant_append_only();

COMMIT;
