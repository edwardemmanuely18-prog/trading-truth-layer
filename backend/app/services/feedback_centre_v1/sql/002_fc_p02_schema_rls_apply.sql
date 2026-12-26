-- FC-P02 / 002 — ADDITIVE SCHEMA, RLS AND SEED APPLY
-- PostgreSQL 17 / Neon. Run only after 001 read-only preflight passes.
-- Attachments are metadata-only; no storage upload endpoint is enabled.
-- AI assessments are schema-only and have no runtime grants in FC-P02.
BEGIN;

CREATE SEQUENCE IF NOT EXISTS public.ttl_feedback_reference_seq_v1
  AS bigint START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;

CREATE TABLE IF NOT EXISTS public.ttl_feedback_categories_v1 (
  category_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  category_kind varchar(24) NOT NULL,
  code varchar(64) NOT NULL,
  display_name varchar(120) NOT NULL,
  description varchar(500) NOT NULL DEFAULT '',
  is_active boolean NOT NULL DEFAULT true,
  sort_order integer NOT NULL DEFAULT 100,
  effective_from timestamptz NOT NULL DEFAULT now(),
  effective_to timestamptz NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_ttl_feedback_category_kind_code_v1 UNIQUE(category_kind,code),
  CONSTRAINT ck_ttl_feedback_category_kind_v1 CHECK(category_kind IN ('TYPE','SENTIMENT','PRODUCT_AREA','FREQUENCY')),
  CONSTRAINT ck_ttl_feedback_category_code_v1 CHECK(code ~ '^[a-z][a-z0-9_]{0,63}$'),
  CONSTRAINT ck_ttl_feedback_category_effective_v1 CHECK(effective_to IS NULL OR effective_to > effective_from)
);

CREATE TABLE IF NOT EXISTS public.ttl_feedback_items_v1 (
  feedback_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id integer NOT NULL REFERENCES public.workspaces(id),
  submitter_user_id integer NOT NULL,
  public_reference varchar(32) NOT NULL UNIQUE,
  idempotency_key varchar(128) NOT NULL,
  feedback_type_code varchar(64) NOT NULL,
  sentiment_code varchar(32) NOT NULL DEFAULT 'unspecified',
  product_area_code varchar(64) NOT NULL,
  title varchar(160) NOT NULL,
  description text NOT NULL,
  expected_outcome text NULL,
  actual_outcome text NULL,
  reproduction_steps text NULL,
  frequency_code varchar(32) NULL,
  user_impact text NULL,
  visibility varchar(24) NOT NULL DEFAULT 'PRIVATE',
  workflow_status varchar(32) NOT NULL DEFAULT 'RECEIVED',
  user_reported_impact varchar(24) NULL,
  internal_severity varchar(8) NULL,
  internal_priority varchar(8) NULL,
  assigned_team_code varchar(64) NULL,
  customer_status_label varchar(40) NOT NULL DEFAULT 'Received',
  customer_status_summary varchar(500) NULL,
  customer_decision_code varchar(32) NULL,
  customer_decision_rationale varchar(1000) NULL,
  decision_visibility varchar(24) NOT NULL DEFAULT 'HIDDEN',
  allow_contact boolean NOT NULL DEFAULT true,
  contact_channel varchar(16) NOT NULL DEFAULT 'IN_APP',
  route_key varchar(160) NULL,
  release_identifier varchar(80) NULL,
  safe_context_json jsonb NOT NULL DEFAULT '{}'::jsonb,
  row_version integer NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz NULL,
  closed_at timestamptz NULL,
  CONSTRAINT uq_ttl_feedback_item_workspace_identity_v1 UNIQUE(feedback_id,workspace_id),
  CONSTRAINT uq_ttl_feedback_item_idempotency_v1 UNIQUE(workspace_id,submitter_user_id,idempotency_key),
  CONSTRAINT fk_ttl_feedback_item_submitter_membership_v1
    FOREIGN KEY(workspace_id,submitter_user_id)
    REFERENCES public.workspace_memberships(workspace_id,user_id),
  CONSTRAINT ck_ttl_feedback_item_sentiment_v1 CHECK(sentiment_code IN ('positive','negative','neutral','mixed','unspecified')),
  CONSTRAINT ck_ttl_feedback_item_visibility_v1 CHECK(visibility IN ('PRIVATE','WORKSPACE_SHARED')),
  CONSTRAINT ck_ttl_feedback_item_status_v1 CHECK(workflow_status IN ('RECEIVED','TRIAGE','UNDER_REVIEW','INVESTIGATION','AWAITING_SUBMITTER','ACTION_TRACKING','RESOLVED','DUPLICATE','CLOSED')),
  CONSTRAINT ck_ttl_feedback_item_impact_v1 CHECK(user_reported_impact IS NULL OR user_reported_impact IN ('LOW','MEDIUM','HIGH','CRITICAL')),
  CONSTRAINT ck_ttl_feedback_item_severity_v1 CHECK(internal_severity IS NULL OR internal_severity IN ('P0','P1','P2','P3')),
  CONSTRAINT ck_ttl_feedback_item_priority_v1 CHECK(internal_priority IS NULL OR internal_priority IN ('P0','P1','P2','P3')),
  CONSTRAINT ck_ttl_feedback_item_decision_visibility_v1 CHECK(decision_visibility IN ('HIDDEN','SUMMARY_ONLY','FULL_APPROVED')),
  CONSTRAINT ck_ttl_feedback_item_contact_channel_v1 CHECK(contact_channel IN ('IN_APP','EMAIL_OPT_IN')),
  CONSTRAINT ck_ttl_feedback_item_version_v1 CHECK(row_version >= 1),
  CONSTRAINT ck_ttl_feedback_item_title_v1 CHECK(length(btrim(title)) BETWEEN 1 AND 160),
  CONSTRAINT ck_ttl_feedback_item_description_v1 CHECK(length(btrim(description)) BETWEEN 1 AND 10000),
  CONSTRAINT ck_ttl_feedback_item_safe_context_v1 CHECK(jsonb_typeof(safe_context_json)='object' AND octet_length(safe_context_json::text) <= 8192)
);

CREATE TABLE IF NOT EXISTS public.ttl_feedback_messages_v1 (
  message_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  feedback_id uuid NOT NULL,
  workspace_id integer NOT NULL,
  author_user_id integer NOT NULL REFERENCES public.users(id),
  author_kind varchar(24) NOT NULL,
  visibility_class varchar(24) NOT NULL,
  body_text text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT fk_ttl_feedback_message_item_v1 FOREIGN KEY(feedback_id,workspace_id)
    REFERENCES public.ttl_feedback_items_v1(feedback_id,workspace_id),
  CONSTRAINT ck_ttl_feedback_message_author_kind_v1 CHECK(author_kind IN ('CUSTOMER','TTL_STAFF','SYSTEM')),
  CONSTRAINT ck_ttl_feedback_message_visibility_v1 CHECK(visibility_class IN ('CUSTOMER_VISIBLE','INTERNAL_ONLY')),
  CONSTRAINT ck_ttl_feedback_message_body_v1 CHECK(length(btrim(body_text)) BETWEEN 1 AND 10000)
);

CREATE TABLE IF NOT EXISTS public.ttl_feedback_events_v1 (
  event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  feedback_id uuid NOT NULL,
  workspace_id integer NOT NULL,
  event_code varchar(64) NOT NULL,
  actor_user_id integer NULL REFERENCES public.users(id),
  actor_kind varchar(24) NOT NULL,
  from_status varchar(32) NULL,
  to_status varchar(32) NULL,
  visibility_class varchar(24) NOT NULL DEFAULT 'INTERNAL_ONLY',
  safe_metadata_json jsonb NOT NULL DEFAULT '{}'::jsonb,
  correlation_id varchar(128) NULL,
  occurred_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT fk_ttl_feedback_event_item_v1 FOREIGN KEY(feedback_id,workspace_id)
    REFERENCES public.ttl_feedback_items_v1(feedback_id,workspace_id),
  CONSTRAINT ck_ttl_feedback_event_actor_v1 CHECK(actor_kind IN ('CUSTOMER','TTL_STAFF','SYSTEM')),
  CONSTRAINT ck_ttl_feedback_event_visibility_v1 CHECK(visibility_class IN ('CUSTOMER_VISIBLE','INTERNAL_ONLY')),
  CONSTRAINT ck_ttl_feedback_event_metadata_v1 CHECK(jsonb_typeof(safe_metadata_json)='object' AND octet_length(safe_metadata_json::text) <= 4096)
);

CREATE TABLE IF NOT EXISTS public.ttl_feedback_assignments_v1 (
  assignment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  feedback_id uuid NOT NULL,
  workspace_id integer NOT NULL,
  assigned_user_id integer NULL REFERENCES public.users(id),
  assigned_team_code varchar(64) NULL,
  assigned_by_user_id integer NOT NULL REFERENCES public.users(id),
  assignment_reason varchar(1000) NOT NULL,
  effective_from timestamptz NOT NULL DEFAULT now(),
  effective_to timestamptz NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT fk_ttl_feedback_assignment_item_v1 FOREIGN KEY(feedback_id,workspace_id)
    REFERENCES public.ttl_feedback_items_v1(feedback_id,workspace_id),
  CONSTRAINT ck_ttl_feedback_assignment_owner_v1 CHECK(assigned_user_id IS NOT NULL OR assigned_team_code IS NOT NULL),
  CONSTRAINT ck_ttl_feedback_assignment_interval_v1 CHECK(effective_to IS NULL OR effective_to > effective_from)
);

CREATE TABLE IF NOT EXISTS public.ttl_feedback_decisions_v1 (
  decision_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  feedback_id uuid NOT NULL,
  workspace_id integer NOT NULL,
  decision_code varchar(32) NOT NULL,
  internal_rationale text NOT NULL,
  customer_rationale varchar(1000) NULL,
  customer_visible boolean NOT NULL DEFAULT false,
  decided_by_user_id integer NOT NULL REFERENCES public.users(id),
  supersedes_decision_id uuid NULL REFERENCES public.ttl_feedback_decisions_v1(decision_id),
  decision_version integer NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT fk_ttl_feedback_decision_item_v1 FOREIGN KEY(feedback_id,workspace_id)
    REFERENCES public.ttl_feedback_items_v1(feedback_id,workspace_id),
  CONSTRAINT ck_ttl_feedback_decision_code_v1 CHECK(decision_code IN ('UNDECIDED','ACCEPTED','PLANNED','DEFERRED','DECLINED','CANNOT_REPRODUCE','OUT_OF_SCOPE','DUPLICATE')),
  CONSTRAINT ck_ttl_feedback_decision_version_v1 CHECK(decision_version >= 1),
  CONSTRAINT uq_ttl_feedback_decision_item_version_v1 UNIQUE(feedback_id,decision_version)
);

CREATE TABLE IF NOT EXISTS public.ttl_feedback_links_v1 (
  link_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  feedback_id uuid NOT NULL,
  workspace_id integer NOT NULL,
  link_kind varchar(24) NOT NULL,
  target_system varchar(64) NOT NULL,
  target_reference varchar(256) NOT NULL,
  target_uri text NULL,
  link_status varchar(16) NOT NULL DEFAULT 'ACTIVE',
  created_by_user_id integer NOT NULL REFERENCES public.users(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  retired_at timestamptz NULL,
  CONSTRAINT fk_ttl_feedback_link_item_v1 FOREIGN KEY(feedback_id,workspace_id)
    REFERENCES public.ttl_feedback_items_v1(feedback_id,workspace_id),
  CONSTRAINT ck_ttl_feedback_link_kind_v1 CHECK(link_kind IN ('ENGINEERING','INCIDENT','ROADMAP','RELEASE','PULL_REQUEST','DEPLOYMENT','DOCUMENTATION')),
  CONSTRAINT ck_ttl_feedback_link_status_v1 CHECK(link_status IN ('ACTIVE','RETIRED')),
  CONSTRAINT ck_ttl_feedback_link_retired_v1 CHECK((link_status='ACTIVE' AND retired_at IS NULL) OR (link_status='RETIRED' AND retired_at IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS public.ttl_feedback_attachments_v1 (
  attachment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  feedback_id uuid NOT NULL,
  workspace_id integer NOT NULL,
  uploaded_by_user_id integer NOT NULL REFERENCES public.users(id),
  opaque_storage_key varchar(512) NOT NULL UNIQUE,
  original_filename varchar(255) NOT NULL,
  media_type varchar(160) NOT NULL,
  byte_length bigint NOT NULL,
  sha256_hex varchar(64) NOT NULL,
  scan_status varchar(16) NOT NULL DEFAULT 'PENDING',
  visibility_class varchar(24) NOT NULL DEFAULT 'CUSTOMER_VISIBLE',
  created_at timestamptz NOT NULL DEFAULT now(),
  upload_expires_at timestamptz NOT NULL,
  uploaded_at timestamptz NULL,
  storage_version_id varchar(512) NULL,
  scanned_at timestamptz NULL,
  retention_policy_code varchar(64) NULL,
  retention_duration_days integer NULL,
  retention_expires_at timestamptz NULL,
  retention_state varchar(24) NOT NULL DEFAULT 'UNSET',
  CONSTRAINT fk_ttl_feedback_attachment_item_v1 FOREIGN KEY(feedback_id,workspace_id)
    REFERENCES public.ttl_feedback_items_v1(feedback_id,workspace_id),
  CONSTRAINT ck_ttl_feedback_attachment_bytes_v1 CHECK(byte_length BETWEEN 1 AND 10485760),
  CONSTRAINT ck_ttl_feedback_attachment_hash_v1 CHECK(sha256_hex ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_ttl_feedback_attachment_scan_v1 CHECK(scan_status IN ('PENDING','QUARANTINED','CLEAN','REJECTED','ERROR','EXPIRED','PURGED')),
  CONSTRAINT ck_ttl_feedback_attachment_visibility_v1 CHECK(visibility_class IN ('CUSTOMER_VISIBLE','INTERNAL_ONLY','SECURITY_RESTRICTED')),
  CONSTRAINT ck_ttl_feedback_attachment_media_type_v1 CHECK(media_type IN ('image/png','image/jpeg','image/webp','application/pdf','text/plain','text/csv')),
  CONSTRAINT ck_ttl_feedback_attachment_retention_v1 CHECK(retention_state IN ('UNSET','ACTIVE','PURGE_PENDING','PURGED','LEGAL_HOLD')),
  CONSTRAINT ck_ttl_feedback_attachment_clean_retention_v1 CHECK(
    scan_status <> 'CLEAN'
    OR (retention_policy_code IS NOT NULL AND retention_duration_days BETWEEN 1 AND 36500 AND retention_state IN ('ACTIVE','PURGE_PENDING','PURGED','LEGAL_HOLD'))
  ),
  CONSTRAINT ck_ttl_feedback_attachment_uploaded_version_v1 CHECK(
    (scan_status IN ('QUARANTINED','CLEAN') AND uploaded_at IS NOT NULL AND storage_version_id IS NOT NULL)
    OR scan_status NOT IN ('QUARANTINED','CLEAN')
  ),
  CONSTRAINT ck_ttl_feedback_attachment_storage_class_v1 CHECK(
    (scan_status='QUARANTINED' AND opaque_storage_key LIKE 'feedback/quarantine/%')
    OR (scan_status IN ('CLEAN','PURGED') AND opaque_storage_key LIKE 'feedback/clean/%')
    OR scan_status NOT IN ('QUARANTINED','CLEAN','PURGED')
  ),
  CONSTRAINT ck_ttl_feedback_attachment_opaque_key_v1 CHECK(
    opaque_storage_key = 'feedback/quarantine/' || workspace_id::text || '/' || feedback_id::text || '/' || attachment_id::text
    OR opaque_storage_key = 'feedback/clean/' || workspace_id::text || '/' || feedback_id::text || '/' || attachment_id::text
  ),
  CONSTRAINT ck_ttl_feedback_attachment_upload_expiry_v1 CHECK(upload_expires_at > created_at)
);
CREATE INDEX IF NOT EXISTS ix_ttl_feedback_attachment_item_created_v1
  ON public.ttl_feedback_attachments_v1(workspace_id,feedback_id,created_at);
CREATE INDEX IF NOT EXISTS ix_ttl_feedback_attachment_retention_v1
  ON public.ttl_feedback_attachments_v1(retention_state,retention_expires_at);

CREATE TABLE IF NOT EXISTS public.ttl_feedback_platform_access_grants_v1 (
  grant_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id integer NOT NULL REFERENCES public.users(id),
  capability_code varchar(64) NOT NULL,
  grant_status varchar(16) NOT NULL DEFAULT 'PENDING',
  requested_by_user_id integer NOT NULL REFERENCES public.users(id),
  approved_by_user_id integer NULL REFERENCES public.users(id),
  reason varchar(1000) NOT NULL,
  effective_from timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NULL,
  revoked_at timestamptz NULL,
  revoked_by_user_id integer NULL REFERENCES public.users(id),
  row_version integer NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ck_ttl_feedback_platform_capability_v1 CHECK(capability_code IN (
    'feedback.triage','feedback.assign','feedback.investigate','feedback.decide','feedback.respond',
    'feedback.manage','feedback.analytics.read','feedback.security.read','feedback.security.manage','feedback.access.manage'
  )),
  CONSTRAINT ck_ttl_feedback_platform_status_v1 CHECK(grant_status IN ('PENDING','ACTIVE','REVOKED','EXPIRED','REJECTED')),
  CONSTRAINT ck_ttl_feedback_platform_dual_control_v1 CHECK(
    capability_code NOT IN ('feedback.security.read','feedback.security.manage','feedback.access.manage')
    OR grant_status <> 'ACTIVE'
    OR (approved_by_user_id IS NOT NULL AND approved_by_user_id <> requested_by_user_id)
  ),
  CONSTRAINT ck_ttl_feedback_platform_expiry_v1 CHECK(expires_at IS NULL OR expires_at > effective_from),
  CONSTRAINT ck_ttl_feedback_platform_revocation_v1 CHECK((grant_status='REVOKED' AND revoked_at IS NOT NULL AND revoked_by_user_id IS NOT NULL) OR grant_status<>'REVOKED'),
  CONSTRAINT ck_ttl_feedback_platform_version_v1 CHECK(row_version >= 1)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_ttl_feedback_platform_active_grant_v1
  ON public.ttl_feedback_platform_access_grants_v1(user_id,capability_code) WHERE grant_status='ACTIVE';

CREATE TABLE IF NOT EXISTS public.ttl_feedback_security_payloads_v1 (
  feedback_id uuid PRIMARY KEY,
  workspace_id integer NOT NULL,
  payload_ciphertext bytea NOT NULL,
  encryption_key_reference varchar(128) NOT NULL,
  created_by_user_id integer NOT NULL REFERENCES public.users(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT fk_ttl_feedback_security_item_v1 FOREIGN KEY(feedback_id,workspace_id)
    REFERENCES public.ttl_feedback_items_v1(feedback_id,workspace_id),
  CONSTRAINT ck_ttl_feedback_security_ciphertext_v1 CHECK(octet_length(payload_ciphertext) BETWEEN 1 AND 1048576),
  CONSTRAINT ck_ttl_feedback_security_keyref_v1 CHECK(length(btrim(encryption_key_reference)) BETWEEN 1 AND 128)
);

CREATE TABLE IF NOT EXISTS public.ttl_feedback_ai_assessments_v1 (
  assessment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  feedback_id uuid NOT NULL,
  workspace_id integer NOT NULL,
  model_identifier varchar(128) NOT NULL,
  prompt_version varchar(64) NOT NULL,
  suggested_type_code varchar(64) NULL,
  suggested_sentiment_code varchar(32) NULL,
  suggested_product_area_code varchar(64) NULL,
  confidence numeric(5,4) NULL,
  summary_text varchar(2000) NULL,
  similar_feedback_ids uuid[] NOT NULL DEFAULT '{}'::uuid[],
  assessment_payload_json jsonb NOT NULL DEFAULT '{}'::jsonb,
  review_state varchar(24) NOT NULL DEFAULT 'PENDING_HUMAN',
  reviewed_by_user_id integer NULL REFERENCES public.users(id),
  reviewed_at timestamptz NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT fk_ttl_feedback_ai_item_v1 FOREIGN KEY(feedback_id,workspace_id)
    REFERENCES public.ttl_feedback_items_v1(feedback_id,workspace_id),
  CONSTRAINT ck_ttl_feedback_ai_confidence_v1 CHECK(confidence IS NULL OR confidence BETWEEN 0 AND 1),
  CONSTRAINT ck_ttl_feedback_ai_review_state_v1 CHECK(review_state IN ('PENDING_HUMAN','CONFIRMED','REJECTED','SUPERSEDED')),
  CONSTRAINT ck_ttl_feedback_ai_payload_v1 CHECK(jsonb_typeof(assessment_payload_json)='object' AND octet_length(assessment_payload_json::text) <= 16384)
);

CREATE INDEX IF NOT EXISTS ix_ttl_feedback_items_submitter_created_v1
  ON public.ttl_feedback_items_v1(workspace_id,submitter_user_id,created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ttl_feedback_items_queue_v1
  ON public.ttl_feedback_items_v1(workflow_status,internal_priority,updated_at DESC);
CREATE INDEX IF NOT EXISTS ix_ttl_feedback_items_product_area_v1
  ON public.ttl_feedback_items_v1(workspace_id,product_area_code,created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ttl_feedback_messages_item_created_v1
  ON public.ttl_feedback_messages_v1(workspace_id,feedback_id,created_at);
CREATE INDEX IF NOT EXISTS ix_ttl_feedback_events_item_created_v1
  ON public.ttl_feedback_events_v1(workspace_id,feedback_id,occurred_at);
CREATE UNIQUE INDEX IF NOT EXISTS uq_ttl_feedback_assignment_active_v1
  ON public.ttl_feedback_assignments_v1(feedback_id) WHERE effective_to IS NULL;
CREATE INDEX IF NOT EXISTS ix_ttl_feedback_grants_user_capability_v1
  ON public.ttl_feedback_platform_access_grants_v1(user_id,capability_code,grant_status);
CREATE INDEX IF NOT EXISTS ix_ttl_feedback_security_workspace_v1
  ON public.ttl_feedback_security_payloads_v1(workspace_id,created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ttl_feedback_ai_item_created_v1
  ON public.ttl_feedback_ai_assessments_v1(workspace_id,feedback_id,created_at DESC);

-- Controlled, versioned starter taxonomy. Product labels are not authorization data.
INSERT INTO public.ttl_feedback_categories_v1(category_kind,code,display_name,description,sort_order)
VALUES
 ('TYPE','positive_feedback','Positive feedback','Appreciation and successful user experiences.',10),
 ('TYPE','negative_experience','Negative experience','Dissatisfaction or a poor experience.',20),
 ('TYPE','improvement_suggestion','Improvement suggestion','A recommendation to improve existing functionality.',30),
 ('TYPE','feature_request','Feature request','A request for a new capability.',40),
 ('TYPE','bug_report','Bug or defect report','Unexpected behaviour or a broken operation.',50),
 ('TYPE','performance','Performance feedback','Latency, slowness or responsiveness.',60),
 ('TYPE','reliability','Reliability feedback','Downtime, interruption or failed operation.',70),
 ('TYPE','data_quality','Data quality feedback','Missing, inaccurate or inconsistent information.',80),
 ('TYPE','integration','Integration feedback','Provider connectivity and synchronization.',90),
 ('TYPE','usability','Usability feedback','Navigation and workflow experience.',100),
 ('TYPE','documentation','Documentation feedback','Guidebooks and missing instructions.',110),
 ('TYPE','billing','Billing feedback','Pricing, checkout and subscriptions.',120),
 ('TYPE','security_privacy','Security and privacy concern','Confidentiality or security concern.',130),
 ('TYPE','accessibility','Accessibility feedback','Accessibility and inclusive interaction.',140),
 ('TYPE','customer_support','Customer support feedback','Support quality and communication.',150),
 ('TYPE','other','Other feedback','Other feedback not covered above.',160),
 ('SENTIMENT','positive','Positive','Positive experience.',10),
 ('SENTIMENT','negative','Negative','Negative experience.',20),
 ('SENTIMENT','neutral','Neutral','Neutral experience.',30),
 ('SENTIMENT','mixed','Mixed','Positive and negative aspects.',40),
 ('SENTIMENT','unspecified','Not specified','Sentiment not provided.',50),
 ('PRODUCT_AREA','dashboard','Dashboard','Dashboard and navigation.',10),
 ('PRODUCT_AREA','evidence_acquisition','Evidence Acquisition','Provider ingestion and acquisition.',20),
 ('PRODUCT_AREA','evidence_registry','Evidence Registry','Canonical evidence and lineage.',30),
 ('PRODUCT_AREA','claim_operations','Claim Operations','Claim lifecycle and verification workflow.',40),
 ('PRODUCT_AREA','market_environment','Market Environment','Market context and data.',50),
 ('PRODUCT_AREA','trust_intelligence','Trust Intelligence','TVS and analytical signals.',60),
 ('PRODUCT_AREA','iis','Investigation Centre','Investigation cases and workpapers.',70),
 ('PRODUCT_AREA','public_trust_layer','Public Trust Layer','Public profiles, claims and verification.',80),
 ('PRODUCT_AREA','administration','Administration','Workspace access, settings and billing.',90),
 ('PRODUCT_AREA','onboarding','Onboarding','Account setup and orientation.',100),
 ('PRODUCT_AREA','guidebooks','Guidebooks','Product documentation.',110),
 ('PRODUCT_AREA','windows_agent','Windows Agent','Desktop agent and provider connectivity.',120),
 ('PRODUCT_AREA','platform_general','Platform general','Cross-cutting platform experience.',130),
 ('FREQUENCY','once','Once','Occurred once.',10),
 ('FREQUENCY','intermittent','Intermittent','Occurs occasionally.',20),
 ('FREQUENCY','frequent','Frequent','Occurs frequently.',30),
 ('FREQUENCY','every_attempt','Every attempt','Occurs on every attempt.',40),
 ('FREQUENCY','unknown','Unknown','Frequency not known.',50)
ON CONFLICT(category_kind,code) DO NOTHING;

CREATE OR REPLACE FUNCTION public.ttl_feedback_assert_categories_v1()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM public.ttl_feedback_categories_v1 WHERE category_kind='TYPE' AND code=NEW.feedback_type_code AND is_active
   AND effective_from <= now() AND (effective_to IS NULL OR effective_to > now())) THEN
   RAISE EXCEPTION 'FEEDBACK_TYPE_CODE_INVALID';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM public.ttl_feedback_categories_v1 WHERE category_kind='PRODUCT_AREA' AND code=NEW.product_area_code AND is_active
   AND effective_from <= now() AND (effective_to IS NULL OR effective_to > now())) THEN
   RAISE EXCEPTION 'FEEDBACK_PRODUCT_AREA_CODE_INVALID';
 END IF;
 IF NEW.frequency_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.ttl_feedback_categories_v1 WHERE category_kind='FREQUENCY' AND code=NEW.frequency_code AND is_active
   AND effective_from <= now() AND (effective_to IS NULL OR effective_to > now())) THEN
   RAISE EXCEPTION 'FEEDBACK_FREQUENCY_CODE_INVALID';
 END IF;
 IF NEW.feedback_type_code='security_privacy' THEN
   IF COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false') <> 'true' THEN
     RAISE EXCEPTION 'FEEDBACK_SECURITY_RESTRICTED_INTAKE_REQUIRED';
   END IF;
   IF NEW.visibility <> 'PRIVATE' THEN
     RAISE EXCEPTION 'FEEDBACK_SECURITY_SUBMISSION_MUST_REMAIN_PRIVATE';
   END IF;
 END IF;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS trg_ttl_feedback_assert_categories_v1 ON public.ttl_feedback_items_v1;
CREATE TRIGGER trg_ttl_feedback_assert_categories_v1
BEFORE INSERT OR UPDATE OF feedback_type_code,product_area_code,frequency_code,visibility
ON public.ttl_feedback_items_v1 FOR EACH ROW EXECUTE FUNCTION public.ttl_feedback_assert_categories_v1();

CREATE OR REPLACE FUNCTION public.ttl_feedback_protect_item_identity_v1()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.feedback_id <> OLD.feedback_id
    OR NEW.workspace_id <> OLD.workspace_id
    OR NEW.submitter_user_id <> OLD.submitter_user_id
    OR NEW.public_reference <> OLD.public_reference
    OR NEW.idempotency_key <> OLD.idempotency_key
    OR NEW.feedback_type_code <> OLD.feedback_type_code
    OR NEW.sentiment_code <> OLD.sentiment_code
    OR NEW.product_area_code <> OLD.product_area_code
    OR NEW.title <> OLD.title
    OR NEW.description <> OLD.description
    OR NEW.expected_outcome IS DISTINCT FROM OLD.expected_outcome
    OR NEW.actual_outcome IS DISTINCT FROM OLD.actual_outcome
    OR NEW.reproduction_steps IS DISTINCT FROM OLD.reproduction_steps
    OR NEW.frequency_code IS DISTINCT FROM OLD.frequency_code
    OR NEW.user_impact IS DISTINCT FROM OLD.user_impact
    OR NEW.user_reported_impact IS DISTINCT FROM OLD.user_reported_impact
    OR NEW.allow_contact IS DISTINCT FROM OLD.allow_contact
    OR NEW.contact_channel IS DISTINCT FROM OLD.contact_channel
    OR NEW.route_key IS DISTINCT FROM OLD.route_key
    OR NEW.release_identifier IS DISTINCT FROM OLD.release_identifier
    OR NEW.created_at <> OLD.created_at THEN
   RAISE EXCEPTION 'FEEDBACK_ORIGINAL_SUBMISSION_FIELDS_IMMUTABLE';
 END IF;
 NEW.row_version := OLD.row_version + 1;
 NEW.updated_at := now();
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS trg_ttl_feedback_protect_item_identity_v1 ON public.ttl_feedback_items_v1;
CREATE TRIGGER trg_ttl_feedback_protect_item_identity_v1
BEFORE UPDATE ON public.ttl_feedback_items_v1
FOR EACH ROW EXECUTE FUNCTION public.ttl_feedback_protect_item_identity_v1();

-- All customer and platform feedback tables use forced RLS.
CREATE OR REPLACE FUNCTION public.ttl_feedback_attachment_guard_v1()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  v_scan boolean := COALESCE(NULLIF(current_setting('ttl.feedback_attachment_scan_access',true),''),'false')='true';
  v_manage boolean := COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true';
  v_purge boolean := COALESCE(NULLIF(current_setting('ttl.feedback_attachment_purge_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true';
  v_closed_at timestamptz;
BEGIN
  IF NEW.attachment_id <> OLD.attachment_id
     OR NEW.feedback_id <> OLD.feedback_id
     OR NEW.workspace_id <> OLD.workspace_id
     OR NEW.uploaded_by_user_id <> OLD.uploaded_by_user_id
     OR NEW.original_filename <> OLD.original_filename
     OR NEW.media_type <> OLD.media_type
     OR NEW.byte_length <> OLD.byte_length
     OR NEW.sha256_hex <> OLD.sha256_hex
     OR NEW.visibility_class <> OLD.visibility_class
     OR NEW.created_at <> OLD.created_at
     OR NEW.upload_expires_at <> OLD.upload_expires_at THEN
    RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_DECLARED_METADATA_IMMUTABLE';
  END IF;

  IF v_scan THEN
    IF OLD.scan_status='PENDING' AND NEW.scan_status='QUARANTINED' AND NOT EXISTS (SELECT 1 FROM public.ttl_feedback_items_v1 i WHERE i.feedback_id=OLD.feedback_id AND i.workspace_id=OLD.workspace_id AND i.submitter_user_id=OLD.uploaded_by_user_id AND i.workflow_status NOT IN ('CLOSED','DUPLICATE')) THEN RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_PARENT_CLOSED'; END IF;
    IF (OLD.scan_status='PENDING' AND NEW.scan_status NOT IN ('QUARANTINED','REJECTED','ERROR','EXPIRED'))
       OR (OLD.scan_status='QUARANTINED' AND NEW.scan_status NOT IN ('CLEAN','REJECTED','ERROR'))
       OR OLD.scan_status NOT IN ('PENDING','QUARANTINED') THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_SCAN_TRANSITION_INVALID';
    END IF;
    IF NEW.scan_status='QUARANTINED'
       AND (NEW.opaque_storage_key NOT LIKE 'feedback/quarantine/%'
         OR NEW.storage_version_id IS NULL OR NEW.uploaded_at IS NULL) THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_QUARANTINE_METADATA_REQUIRED';
    END IF;
    IF NEW.scan_status='EXPIRED'
       AND (OLD.upload_expires_at > now()
         OR NEW.storage_version_id IS NOT NULL
         OR NEW.retention_state <> 'UNSET') THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_INTENT_EXPIRY_TRANSITION_INVALID';
    END IF;
    IF NEW.scan_status='CLEAN'
       AND (NEW.retention_policy_code IS NULL
         OR NEW.retention_duration_days NOT BETWEEN 1 AND 36500
         OR NEW.retention_state <> 'ACTIVE'
         OR NEW.scanned_at IS NULL OR NEW.uploaded_at IS NULL
         OR NEW.storage_version_id IS NULL OR NEW.retention_expires_at IS NOT NULL
         OR NEW.opaque_storage_key NOT LIKE 'feedback/clean/%') THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_CLEAN_REQUIRES_SCAN_AND_RETENTION_POLICY';
    END IF;
    IF OLD.scan_status='QUARANTINED' AND NEW.scan_status='CLEAN'
       AND NEW.retention_duration_days IS DISTINCT FROM OLD.retention_duration_days
       AND NEW.retention_duration_days NOT BETWEEN 1 AND 36500 THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_RETENTION_DURATION_INVALID';
    END IF;
    RETURN NEW;
  END IF;

  IF v_manage AND NOT v_purge THEN
    IF NEW.scan_status <> OLD.scan_status
       OR NEW.opaque_storage_key <> OLD.opaque_storage_key
       OR NEW.storage_version_id IS DISTINCT FROM OLD.storage_version_id
       OR NEW.uploaded_at IS DISTINCT FROM OLD.uploaded_at
       OR NEW.scanned_at IS DISTINCT FROM OLD.scanned_at
       OR NEW.retention_policy_code IS DISTINCT FROM OLD.retention_policy_code
       OR NEW.retention_duration_days IS DISTINCT FROM OLD.retention_duration_days THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_GOVERNED_UPDATE_CANNOT_CHANGE_SCAN_METADATA';
    END IF;
    IF OLD.scan_status <> 'CLEAN'
       OR OLD.retention_state <> 'ACTIVE'
       OR OLD.retention_expires_at IS NOT NULL
       OR NEW.retention_state <> 'ACTIVE'
       OR NEW.retention_expires_at IS NULL THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_RETENTION_START_TRANSITION_INVALID';
    END IF;
    SELECT i.closed_at INTO v_closed_at
    FROM public.ttl_feedback_items_v1 i
    WHERE i.feedback_id=OLD.feedback_id
      AND i.workspace_id=OLD.workspace_id
      AND i.workflow_status IN ('CLOSED','DUPLICATE');
    IF v_closed_at IS NULL
       OR NEW.retention_expires_at IS DISTINCT FROM
          (v_closed_at + make_interval(days => OLD.retention_duration_days)) THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_RETENTION_MUST_START_AT_PARENT_CLOSURE';
    END IF;
    RETURN NEW;
  END IF;

  IF v_purge THEN
    IF OLD.scan_status='CLEAN' AND NEW.scan_status='CLEAN'
       AND OLD.retention_state IN ('ACTIVE','PURGE_PENDING')
       AND NEW.retention_state='PURGE_PENDING'
       AND OLD.retention_expires_at IS NOT NULL
       AND OLD.retention_expires_at <= now()
       AND NEW.retention_expires_at IS NOT DISTINCT FROM OLD.retention_expires_at
       AND NEW.retention_policy_code IS NOT DISTINCT FROM OLD.retention_policy_code
       AND NEW.retention_duration_days IS NOT DISTINCT FROM OLD.retention_duration_days
       AND NEW.opaque_storage_key IS NOT DISTINCT FROM OLD.opaque_storage_key
       AND NEW.storage_version_id IS NOT DISTINCT FROM OLD.storage_version_id
       AND NEW.uploaded_at IS NOT DISTINCT FROM OLD.uploaded_at
       AND NEW.scanned_at IS NOT DISTINCT FROM OLD.scanned_at THEN
      RETURN NEW;
    END IF;

    IF OLD.scan_status='CLEAN' AND NEW.scan_status='PURGED' THEN
      IF OLD.retention_state NOT IN ('ACTIVE','PURGE_PENDING')
         OR OLD.retention_expires_at IS NULL OR OLD.retention_expires_at > now()
         OR NEW.retention_state <> 'PURGED'
         OR NEW.retention_expires_at IS DISTINCT FROM OLD.retention_expires_at
         OR NEW.retention_policy_code IS DISTINCT FROM OLD.retention_policy_code
         OR NEW.retention_duration_days IS DISTINCT FROM OLD.retention_duration_days
         OR NEW.opaque_storage_key IS DISTINCT FROM OLD.opaque_storage_key
         OR NEW.uploaded_at IS DISTINCT FROM OLD.uploaded_at
         OR NEW.scanned_at IS DISTINCT FROM OLD.scanned_at
         OR NEW.storage_version_id IS NOT NULL THEN
        RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_RETENTION_PURGE_TRANSITION_INVALID';
      END IF;
      RETURN NEW;
    END IF;

    IF OLD.scan_status IN ('PENDING','QUARANTINED','ERROR','REJECTED','EXPIRED')
       AND NEW.scan_status='EXPIRED' THEN
      IF OLD.upload_expires_at > now()
         OR NEW.opaque_storage_key IS DISTINCT FROM OLD.opaque_storage_key
         OR NEW.storage_version_id IS NOT NULL
         OR NEW.retention_state <> 'UNSET' THEN
        RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_INTENT_EXPIRY_TRANSITION_INVALID';
      END IF;
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_PURGE_TRANSITION_INVALID';
  END IF;

  RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_UPDATE_SCOPE_REQUIRED';
END;
$$;
DROP TRIGGER IF EXISTS trg_ttl_feedback_attachment_guard_v1 ON public.ttl_feedback_attachments_v1;
CREATE TRIGGER trg_ttl_feedback_attachment_guard_v1
BEFORE UPDATE ON public.ttl_feedback_attachments_v1
FOR EACH ROW EXECUTE FUNCTION public.ttl_feedback_attachment_guard_v1();

CREATE OR REPLACE FUNCTION public.ttl_feedback_start_attachment_retention_on_close_v1()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.workflow_status IN ('CLOSED','DUPLICATE')
     AND (
       OLD.workflow_status IS DISTINCT FROM NEW.workflow_status
       OR OLD.closed_at IS DISTINCT FROM NEW.closed_at
     ) THEN
    IF NEW.closed_at IS NULL THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_CLOSURE_TIMESTAMP_REQUIRED';
    END IF;

    UPDATE public.ttl_feedback_attachments_v1
    SET retention_expires_at =
      NEW.closed_at + make_interval(days => retention_duration_days)
    WHERE feedback_id=NEW.feedback_id
      AND workspace_id=NEW.workspace_id
      AND scan_status='CLEAN'
      AND retention_state='ACTIVE'
      AND retention_expires_at IS NULL
      AND retention_duration_days BETWEEN 1 AND 36500;
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_ttl_feedback_start_attachment_retention_on_close_v1
  ON public.ttl_feedback_items_v1;
CREATE TRIGGER trg_ttl_feedback_start_attachment_retention_on_close_v1
AFTER UPDATE OF workflow_status,closed_at ON public.ttl_feedback_items_v1
FOR EACH ROW EXECUTE FUNCTION public.ttl_feedback_start_attachment_retention_on_close_v1();

ALTER TABLE public.ttl_feedback_categories_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_categories_v1 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_items_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_items_v1 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_messages_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_messages_v1 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_events_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_events_v1 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_assignments_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_assignments_v1 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_decisions_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_decisions_v1 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_links_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_links_v1 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_attachments_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_attachments_v1 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_platform_access_grants_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_platform_access_grants_v1 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_security_payloads_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_security_payloads_v1 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_ai_assessments_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_ai_assessments_v1 FORCE ROW LEVEL SECURITY;

DO $fc_policies$
BEGIN
  DROP POLICY IF EXISTS ttl_feedback_categories_read_v1 ON public.ttl_feedback_categories_v1;
  CREATE POLICY ttl_feedback_categories_read_v1 ON public.ttl_feedback_categories_v1
    FOR SELECT TO ttl_app_runtime USING (
      is_active AND COALESCE(NULLIF(current_setting('ttl.user_id',true),''),'') <> ''
    );
  DROP POLICY IF EXISTS ttl_feedback_categories_platform_v1 ON public.ttl_feedback_categories_v1;
  CREATE POLICY ttl_feedback_categories_platform_v1 ON public.ttl_feedback_categories_v1
    FOR ALL TO ttl_app_runtime
    USING (COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true')
    WITH CHECK (COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true');

  DROP POLICY IF EXISTS ttl_feedback_items_select_v1 ON public.ttl_feedback_items_v1;
  CREATE POLICY ttl_feedback_items_select_v1 ON public.ttl_feedback_items_v1
    FOR SELECT TO ttl_app_runtime USING (
      (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND (
        feedback_type_code <> 'security_privacy'
        OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
      )
    )
    OR (
      workspace_id = NULLIF(current_setting('ttl.workspace_id',true),'')::integer
      AND (
        submitter_user_id = NULLIF(current_setting('ttl.user_id',true),'')::integer
        OR (
          feedback_type_code <> 'security_privacy'
          AND visibility='WORKSPACE_SHARED'
          AND COALESCE(NULLIF(current_setting('ttl.feedback_shared_read',true),''),'false')='true'
        )
      )
    )
    );
  DROP POLICY IF EXISTS ttl_feedback_items_insert_v1 ON public.ttl_feedback_items_v1;
  CREATE POLICY ttl_feedback_items_insert_v1 ON public.ttl_feedback_items_v1
    FOR INSERT TO ttl_app_runtime WITH CHECK (
      workspace_id = NULLIF(current_setting('ttl.workspace_id',true),'')::integer
      AND submitter_user_id = NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false') <> 'true'
      AND (
        visibility='PRIVATE'
        OR COALESCE(NULLIF(current_setting('ttl.feedback_shared_read',true),''),'false')='true'
      )
      AND EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id=ttl_feedback_items_v1.workspace_id
          AND wm.user_id=ttl_feedback_items_v1.submitter_user_id
          AND wm.membership_status='active'
      )
    );
  DROP POLICY IF EXISTS ttl_feedback_items_update_v1 ON public.ttl_feedback_items_v1;
  CREATE POLICY ttl_feedback_items_update_v1 ON public.ttl_feedback_items_v1
    FOR UPDATE TO ttl_app_runtime
    USING (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND (
        feedback_type_code <> 'security_privacy'
        OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
      )
    )
    WITH CHECK (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND (
        feedback_type_code <> 'security_privacy'
        OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
      )
    );

  DROP POLICY IF EXISTS ttl_feedback_messages_select_v1 ON public.ttl_feedback_messages_v1;
  CREATE POLICY ttl_feedback_messages_select_v1 ON public.ttl_feedback_messages_v1
    FOR SELECT TO ttl_app_runtime USING (
      EXISTS (SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_messages_v1.feedback_id
          AND i.workspace_id=ttl_feedback_messages_v1.workspace_id
          AND (
            (
              COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
              AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
              AND (
                i.feedback_type_code <> 'security_privacy'
                OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
              )
            )
            OR (
              visibility_class='CUSTOMER_VISIBLE'
              AND (
                i.submitter_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
                OR (
                  i.feedback_type_code <> 'security_privacy'
                  AND i.visibility='WORKSPACE_SHARED'
                  AND COALESCE(NULLIF(current_setting('ttl.feedback_shared_read',true),''),'false')='true'
                )
              )
            )
          )
      )
    );
  DROP POLICY IF EXISTS ttl_feedback_messages_insert_v1 ON public.ttl_feedback_messages_v1;
  CREATE POLICY ttl_feedback_messages_insert_v1 ON public.ttl_feedback_messages_v1
    FOR INSERT TO ttl_app_runtime WITH CHECK (
      (
        COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
        AND COALESCE(NULLIF(current_setting('ttl.feedback_respond_access',true),''),'false')='true'
        AND author_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
        AND author_kind='TTL_STAFF'
        AND visibility_class='CUSTOMER_VISIBLE'
        AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
        AND EXISTS (SELECT 1 FROM public.ttl_feedback_items_v1 i
          WHERE i.feedback_id=ttl_feedback_messages_v1.feedback_id
            AND i.workspace_id=ttl_feedback_messages_v1.workspace_id
            AND (
              i.feedback_type_code <> 'security_privacy'
              OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
            )
            AND i.workflow_status NOT IN ('RESOLVED','CLOSED','DUPLICATE')
        )
      )
      OR (
        workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
        AND author_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
        AND author_kind='CUSTOMER' AND visibility_class='CUSTOMER_VISIBLE'
        AND EXISTS (SELECT 1 FROM public.ttl_feedback_items_v1 i
          WHERE i.feedback_id=ttl_feedback_messages_v1.feedback_id
            AND i.workspace_id=ttl_feedback_messages_v1.workspace_id
            AND i.submitter_user_id=author_user_id
            AND i.feedback_type_code <> 'security_privacy'
            AND i.workflow_status NOT IN ('RESOLVED','CLOSED','DUPLICATE'))
      )
      OR (
        COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
        AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
        AND author_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
        AND author_kind='TTL_STAFF'
        AND visibility_class='INTERNAL_ONLY'
        AND EXISTS (SELECT 1 FROM public.ttl_feedback_items_v1 i
          WHERE i.feedback_id=ttl_feedback_messages_v1.feedback_id
            AND i.workspace_id=ttl_feedback_messages_v1.workspace_id
            AND (
              i.feedback_type_code <> 'security_privacy'
              OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
            )
        )
      )
    );

  DROP POLICY IF EXISTS ttl_feedback_events_select_v1 ON public.ttl_feedback_events_v1;
  CREATE POLICY ttl_feedback_events_select_v1 ON public.ttl_feedback_events_v1
    FOR SELECT TO ttl_app_runtime USING (
      EXISTS (SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_events_v1.feedback_id
          AND i.workspace_id=ttl_feedback_events_v1.workspace_id
          AND (
            (
              COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
              AND (
                i.feedback_type_code <> 'security_privacy'
                OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
              )
            )
            OR (
              visibility_class='CUSTOMER_VISIBLE'
              AND workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
              AND (
                i.submitter_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
                OR (
                  i.feedback_type_code <> 'security_privacy'
                  AND i.visibility='WORKSPACE_SHARED'
                  AND COALESCE(NULLIF(current_setting('ttl.feedback_shared_read',true),''),'false')='true'
                )
              )
            )
          )
      )
    );
  DROP POLICY IF EXISTS ttl_feedback_events_insert_v1 ON public.ttl_feedback_events_v1;
  CREATE POLICY ttl_feedback_events_insert_v1 ON public.ttl_feedback_events_v1
    FOR INSERT TO ttl_app_runtime WITH CHECK (
      (
        COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
        AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
        AND actor_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
        AND actor_kind='TTL_STAFF'
        AND visibility_class='INTERNAL_ONLY'
        AND EXISTS (SELECT 1 FROM public.ttl_feedback_items_v1 i
          WHERE i.feedback_id=ttl_feedback_events_v1.feedback_id
            AND i.workspace_id=ttl_feedback_events_v1.workspace_id
            AND (
              i.feedback_type_code <> 'security_privacy'
              OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
            )
        )
      )
      OR (
        workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
        AND actor_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
        AND actor_kind='CUSTOMER'
        AND visibility_class='CUSTOMER_VISIBLE'
        AND EXISTS (
          SELECT 1 FROM public.ttl_feedback_items_v1 i
          WHERE i.feedback_id=ttl_feedback_events_v1.feedback_id
            AND i.workspace_id=ttl_feedback_events_v1.workspace_id
            AND i.submitter_user_id=actor_user_id
            AND i.feedback_type_code <> 'security_privacy'
            AND (
              (
                event_code='SUBMITTED'
                AND from_status IS NULL
                AND to_status='RECEIVED'
                AND i.workflow_status='RECEIVED'
              )
              OR (
                event_code='WITHDRAWAL_REQUESTED'
                AND from_status=to_status
                AND from_status IN (
                  'RECEIVED','TRIAGE','UNDER_REVIEW','INVESTIGATION',
                  'AWAITING_SUBMITTER','ACTION_TRACKING','RESOLVED'
                )
                AND i.workflow_status=from_status
              )
            )
        )
      )
    );

  DROP POLICY IF EXISTS ttl_feedback_assignment_platform_v1 ON public.ttl_feedback_assignments_v1;
  CREATE POLICY ttl_feedback_assignment_platform_v1 ON public.ttl_feedback_assignments_v1
    FOR ALL TO ttl_app_runtime
    USING (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_assignments_v1.feedback_id
          AND i.workspace_id=ttl_feedback_assignments_v1.workspace_id
          AND (i.feedback_type_code <> 'security_privacy'
            OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
      )
    )
    WITH CHECK (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_assignments_v1.feedback_id
          AND i.workspace_id=ttl_feedback_assignments_v1.workspace_id
          AND (i.feedback_type_code <> 'security_privacy'
            OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
      )
    );
  DROP POLICY IF EXISTS ttl_feedback_decision_platform_v1 ON public.ttl_feedback_decisions_v1;
  CREATE POLICY ttl_feedback_decision_platform_v1 ON public.ttl_feedback_decisions_v1
    FOR ALL TO ttl_app_runtime
    USING (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_decisions_v1.feedback_id
          AND i.workspace_id=ttl_feedback_decisions_v1.workspace_id
          AND (i.feedback_type_code <> 'security_privacy'
            OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
      )
    )
    WITH CHECK (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_decisions_v1.feedback_id
          AND i.workspace_id=ttl_feedback_decisions_v1.workspace_id
          AND (i.feedback_type_code <> 'security_privacy'
            OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
      )
    );
  DROP POLICY IF EXISTS ttl_feedback_links_platform_v1 ON public.ttl_feedback_links_v1;
  CREATE POLICY ttl_feedback_links_platform_v1 ON public.ttl_feedback_links_v1
    FOR ALL TO ttl_app_runtime
    USING (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_links_v1.feedback_id
          AND i.workspace_id=ttl_feedback_links_v1.workspace_id
          AND (i.feedback_type_code <> 'security_privacy'
            OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
      )
    )
    WITH CHECK (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_links_v1.feedback_id
          AND i.workspace_id=ttl_feedback_links_v1.workspace_id
          AND (i.feedback_type_code <> 'security_privacy'
            OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
      )
    );

  DROP POLICY IF EXISTS ttl_feedback_attachments_customer_read_v1 ON public.ttl_feedback_attachments_v1;
  CREATE POLICY ttl_feedback_attachments_customer_read_v1 ON public.ttl_feedback_attachments_v1
    FOR SELECT TO ttl_app_runtime USING (
      (
        (
          scan_status='CLEAN'
          AND visibility_class='CUSTOMER_VISIBLE'
          AND retention_state='ACTIVE'
          AND (retention_expires_at IS NULL OR retention_expires_at > now())
        )
        OR (
          scan_status IN ('PENDING','QUARANTINED','REJECTED','ERROR','EXPIRED')
          AND uploaded_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
        )
      )
      AND EXISTS (SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_attachments_v1.feedback_id
          AND i.workspace_id=ttl_feedback_attachments_v1.workspace_id
          AND i.feedback_type_code <> 'security_privacy'
          AND (
            i.submitter_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
            OR (
              scan_status='CLEAN'
              AND i.visibility='WORKSPACE_SHARED'
              AND COALESCE(NULLIF(current_setting('ttl.feedback_shared_read',true),''),'false')='true'
            )
          )
      )
    );

  DROP POLICY IF EXISTS ttl_feedback_attachments_platform_read_v1 ON public.ttl_feedback_attachments_v1;
  CREATE POLICY ttl_feedback_attachments_platform_read_v1 ON public.ttl_feedback_attachments_v1
    FOR SELECT TO ttl_app_runtime USING (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND (
        visibility_class <> 'SECURITY_RESTRICTED'
        OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
      )
      AND EXISTS (SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_attachments_v1.feedback_id
          AND i.workspace_id=ttl_feedback_attachments_v1.workspace_id
          AND (
            i.feedback_type_code <> 'security_privacy'
            OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
          )
      )
    );

  DROP POLICY IF EXISTS ttl_feedback_attachments_customer_insert_v1 ON public.ttl_feedback_attachments_v1;
  CREATE POLICY ttl_feedback_attachments_customer_insert_v1 ON public.ttl_feedback_attachments_v1
    FOR INSERT TO ttl_app_runtime WITH CHECK (
      scan_status='PENDING'
      AND visibility_class='CUSTOMER_VISIBLE'
      AND uploaded_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
      AND retention_state='UNSET'
      AND uploaded_at IS NULL
      AND storage_version_id IS NULL
      AND retention_policy_code IS NULL
      AND retention_expires_at IS NULL
      AND opaque_storage_key='feedback/quarantine/' || workspace_id::text || '/' || feedback_id::text || '/' || attachment_id::text
      AND upload_expires_at > now()
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_attachments_v1.feedback_id
          AND i.workspace_id=ttl_feedback_attachments_v1.workspace_id
          AND i.submitter_user_id=uploaded_by_user_id
          AND i.feedback_type_code <> 'security_privacy'
          AND i.workflow_status NOT IN ('CLOSED','DUPLICATE')
      )
    );

  DROP POLICY IF EXISTS ttl_feedback_attachments_controlled_update_v1 ON public.ttl_feedback_attachments_v1;
  CREATE POLICY ttl_feedback_attachments_controlled_update_v1 ON public.ttl_feedback_attachments_v1
    FOR UPDATE TO ttl_app_runtime
    USING (
      (
        COALESCE(NULLIF(current_setting('ttl.feedback_attachment_scan_access',true),''),'false')='true'
        AND uploaded_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
        AND workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
      )
      OR (
        COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
        AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      )
      OR (
        COALESCE(NULLIF(current_setting('ttl.feedback_attachment_purge_access',true),''),'false')='true'
        AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
        AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      )
    )
    WITH CHECK (
      (
        COALESCE(NULLIF(current_setting('ttl.feedback_attachment_scan_access',true),''),'false')='true'
        AND uploaded_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
        AND workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
      )
      OR (
        COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
        AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      )
      OR (
        COALESCE(NULLIF(current_setting('ttl.feedback_attachment_purge_access',true),''),'false')='true'
        AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
        AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      )
    );

  DROP POLICY IF EXISTS ttl_feedback_grants_self_read_v1 ON public.ttl_feedback_platform_access_grants_v1;
  CREATE POLICY ttl_feedback_grants_self_read_v1 ON public.ttl_feedback_platform_access_grants_v1
    FOR SELECT TO ttl_app_runtime USING (
      user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      OR COALESCE(NULLIF(current_setting('ttl.feedback_access_manage',true),''),'false')='true'
    );
  DROP POLICY IF EXISTS ttl_feedback_grants_manage_v1 ON public.ttl_feedback_platform_access_grants_v1;
  CREATE POLICY ttl_feedback_grants_manage_v1 ON public.ttl_feedback_platform_access_grants_v1
    FOR ALL TO ttl_app_runtime
    USING (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_access_manage',true),''),'false')='true'
    )
    WITH CHECK (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_access_manage',true),''),'false')='true'
    );

  DROP POLICY IF EXISTS ttl_feedback_security_platform_v1 ON public.ttl_feedback_security_payloads_v1;
  CREATE POLICY ttl_feedback_security_platform_v1 ON public.ttl_feedback_security_payloads_v1
    FOR ALL TO ttl_app_runtime USING (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
    )
    WITH CHECK (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
    );

  DROP POLICY IF EXISTS ttl_feedback_ai_platform_v1 ON public.ttl_feedback_ai_assessments_v1;
  CREATE POLICY ttl_feedback_ai_platform_v1 ON public.ttl_feedback_ai_assessments_v1
    FOR ALL TO ttl_app_runtime USING (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    )
    WITH CHECK (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    );
END;
$fc_policies$;

-- Start from an explicit deny-all privilege baseline on these new objects.
-- This also neutralizes permissive default ACLs or PUBLIC grants.
REVOKE ALL PRIVILEGES ON TABLE
  public.ttl_feedback_categories_v1,
  public.ttl_feedback_items_v1,
  public.ttl_feedback_messages_v1,
  public.ttl_feedback_events_v1,
  public.ttl_feedback_assignments_v1,
  public.ttl_feedback_decisions_v1,
  public.ttl_feedback_links_v1,
  public.ttl_feedback_attachments_v1,
  public.ttl_feedback_platform_access_grants_v1,
  public.ttl_feedback_security_payloads_v1,
  public.ttl_feedback_ai_assessments_v1
FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON SEQUENCE public.ttl_feedback_reference_seq_v1
FROM PUBLIC, ttl_app_runtime;

-- Runtime surface includes customer intake/read/reply and FC-P04 operational
-- assignment, workflow, decision, and product-link records under forced RLS.
GRANT SELECT ON public.ttl_feedback_categories_v1 TO ttl_app_runtime;
GRANT SELECT,INSERT ON public.ttl_feedback_items_v1 TO ttl_app_runtime;
GRANT SELECT,INSERT ON public.ttl_feedback_messages_v1 TO ttl_app_runtime;
GRANT SELECT,INSERT ON public.ttl_feedback_events_v1 TO ttl_app_runtime;
GRANT SELECT ON public.ttl_feedback_platform_access_grants_v1 TO ttl_app_runtime;
GRANT UPDATE ON public.ttl_feedback_items_v1 TO ttl_app_runtime;
GRANT SELECT,INSERT,UPDATE ON public.ttl_feedback_assignments_v1 TO ttl_app_runtime;
GRANT SELECT,INSERT,UPDATE ON public.ttl_feedback_decisions_v1 TO ttl_app_runtime;
GRANT SELECT,INSERT,UPDATE ON public.ttl_feedback_links_v1 TO ttl_app_runtime;
GRANT SELECT,INSERT,UPDATE ON public.ttl_feedback_attachments_v1 TO ttl_app_runtime;
GRANT USAGE,SELECT ON SEQUENCE public.ttl_feedback_reference_seq_v1 TO ttl_app_runtime;

COMMIT;
