-- TTL IIS V2 — IIS-06 Investigative Analysis
-- Additive migration 007. Requires migrations 002 through 006.
BEGIN;
DO $$
BEGIN
  IF to_regclass('public.ttl_investigation_cases_v2') IS NULL
     OR to_regclass('public.ttl_investigation_events_v2') IS NULL
     OR to_regclass('public.ttl_iis_scope_versions_v2') IS NULL
     OR to_regclass('public.ttl_iis_workplans_v2') IS NULL
     OR to_regclass('public.ttl_iis_questions_v2') IS NULL
     OR to_regclass('public.ttl_iis_hypotheses_v2') IS NULL
     OR to_regclass('public.ttl_iis_evidence_links_v2') IS NULL
     OR to_regclass('public.ttl_iis_temporal_records_v2') IS NULL
     OR to_regclass('public.ttl_iis_temporal_reconstructions_v2') IS NULL
     OR to_regclass('public.ttl_iis_historical_replays_v2') IS NULL THEN
    RAISE EXCEPTION 'IIS-06 prerequisites missing; execute IIS06_NEON_PREFLIGHT.sql and ensure IIS-01 through IIS-05 are installed';
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS ttl_iis_analysis_workpapers_v2 (
  workpaper_id TEXT PRIMARY KEY,
  workspace_id INTEGER NOT NULL,
  investigation_id TEXT NOT NULL,
  mandate_id TEXT NOT NULL,
  mandate_version INTEGER NOT NULL,
  scope_version_id TEXT NOT NULL,
  scope_version_number INTEGER NOT NULL,
  workplan_id TEXT NOT NULL,
  workplan_version INTEGER NOT NULL,
  analysis_code VARCHAR(64) NOT NULL,
  view_code VARCHAR(48) NOT NULL,
  title VARCHAR(240) NOT NULL,
  objective TEXT NOT NULL,
  question_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  hypothesis_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  input_manifest_json JSONB NOT NULL,
  methodology_name VARCHAR(200) NOT NULL,
  methodology_version VARCHAR(96) NOT NULL,
  status VARCHAR(24) NOT NULL DEFAULT 'DRAFT',
  payload_hash CHAR(64) NOT NULL,
  idempotency_key VARCHAR(256) NOT NULL,
  created_by_user_id VARCHAR(128) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  submitted_by_user_id VARCHAR(128),
  submitted_at TIMESTAMPTZ,
  reviewed_by_user_id VARCHAR(128),
  reviewed_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT uq_iis_analysis_workpaper_case UNIQUE (workspace_id, investigation_id, workpaper_id),
  CONSTRAINT uq_iis_analysis_workpaper_version UNIQUE (workspace_id, investigation_id, workpaper_id, workplan_version),
  CONSTRAINT uq_iis_analysis_workpaper_code UNIQUE (workspace_id, investigation_id, scope_version_id, analysis_code),
  CONSTRAINT uq_iis_analysis_workpaper_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
  CONSTRAINT fk_iis_analysis_workpaper_case FOREIGN KEY (workspace_id, investigation_id)
    REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
  CONSTRAINT fk_iis_analysis_workpaper_scope FOREIGN KEY (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
    REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version) ON DELETE RESTRICT,
  CONSTRAINT fk_iis_analysis_workpaper_plan FOREIGN KEY (workspace_id, investigation_id, workplan_id, workplan_version)
    REFERENCES ttl_iis_workplans_v2(workspace_id, investigation_id, workplan_id, version_number) ON DELETE RESTRICT,
  CONSTRAINT ck_iis_analysis_workpaper_view CHECK (view_code IN ('MARKET_ENVIRONMENT','STRATEGY_PORTFOLIO_EXPOSURES','FINANCING_LIQUIDITY','OBSERVED_EVENTS','OUTCOMES','EVIDENCE_CLAIM_CONTEXT')),
  CONSTRAINT ck_iis_analysis_workpaper_status CHECK (status IN ('DRAFT','SUBMITTED','REVIEWED','RETURNED','SUPERSEDED')),
  CONSTRAINT ck_iis_analysis_workpaper_versions CHECK (mandate_version > 0 AND scope_version_number > 0 AND workplan_version > 0),
  CONSTRAINT ck_iis_analysis_workpaper_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_iis_analysis_workpaper_json CHECK (jsonb_typeof(question_ids_json)='array' AND jsonb_typeof(hypothesis_ids_json)='array' AND jsonb_typeof(input_manifest_json)='object')
);
CREATE INDEX IF NOT EXISTS ix_iis_analysis_workpapers_case_view ON ttl_iis_analysis_workpapers_v2(workspace_id, investigation_id, view_code, status, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_iis_analysis_workpapers_case_status ON ttl_iis_analysis_workpapers_v2(workspace_id, investigation_id, status, created_at DESC);

CREATE TABLE IF NOT EXISTS ttl_iis_analysis_input_refs_v2 (
  input_ref_id TEXT PRIMARY KEY,
  workspace_id INTEGER NOT NULL,
  investigation_id TEXT NOT NULL,
  workpaper_id TEXT NOT NULL,
  reference_type VARCHAR(40) NOT NULL,
  reference_id TEXT NOT NULL,
  reference_version VARCHAR(128),
  reference_hash CHAR(64),
  reference_metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT uq_iis_analysis_input_ref_case UNIQUE (workspace_id, investigation_id, input_ref_id),
  CONSTRAINT uq_iis_analysis_input_ref_identity UNIQUE (workspace_id, investigation_id, workpaper_id, reference_type, reference_id),
  CONSTRAINT fk_iis_analysis_input_ref_workpaper FOREIGN KEY (workspace_id, investigation_id, workpaper_id)
    REFERENCES ttl_iis_analysis_workpapers_v2(workspace_id, investigation_id, workpaper_id) ON DELETE RESTRICT,
  CONSTRAINT ck_iis_analysis_input_ref_type CHECK (reference_type IN ('QUESTION','HYPOTHESIS','EVIDENCE_LINK','TEMPORAL_RECORD','TEMPORAL_RECONSTRUCTION','HISTORICAL_REPLAY','UCS_SNAPSHOT')),
  CONSTRAINT ck_iis_analysis_input_ref_hash CHECK (reference_hash IS NULL OR reference_hash ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_iis_analysis_input_ref_json CHECK (jsonb_typeof(reference_metadata_json)='object')
);
CREATE INDEX IF NOT EXISTS ix_iis_analysis_input_refs_workpaper ON ttl_iis_analysis_input_refs_v2(workspace_id, investigation_id, workpaper_id, reference_type);

CREATE TABLE IF NOT EXISTS ttl_iis_analysis_discrepancies_v2 (
  discrepancy_id TEXT PRIMARY KEY,
  workspace_id INTEGER NOT NULL,
  investigation_id TEXT NOT NULL,
  workpaper_id TEXT NOT NULL,
  discrepancy_type VARCHAR(48) NOT NULL,
  statement TEXT NOT NULL,
  observed_difference TEXT NOT NULL,
  alternative_explanations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  materiality_context TEXT NOT NULL,
  limitations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  source_reference_ids_json JSONB NOT NULL,
  payload_hash CHAR(64) NOT NULL,
  idempotency_key VARCHAR(256) NOT NULL,
  created_by_user_id VARCHAR(128) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT uq_iis_analysis_discrepancy_case UNIQUE (workspace_id, investigation_id, discrepancy_id),
  CONSTRAINT uq_iis_analysis_discrepancy_idempotency UNIQUE (workspace_id, investigation_id, workpaper_id, idempotency_key),
  CONSTRAINT fk_iis_analysis_discrepancy_workpaper FOREIGN KEY (workspace_id, investigation_id, workpaper_id)
    REFERENCES ttl_iis_analysis_workpapers_v2(workspace_id, investigation_id, workpaper_id) ON DELETE RESTRICT,
  CONSTRAINT ck_iis_analysis_discrepancy_type CHECK (discrepancy_type IN ('VALUE_MISMATCH','TIMESTAMP_MISMATCH','SCOPE_MISMATCH','CLASSIFICATION_MISMATCH','RECONCILIATION_BREAK','MISSING_RECORD','DUPLICATE_RECORD','METHODOLOGY_DIVERGENCE','OTHER')),
  CONSTRAINT ck_iis_analysis_discrepancy_json CHECK (jsonb_typeof(alternative_explanations_json)='array' AND jsonb_typeof(limitations_json)='array' AND jsonb_typeof(source_reference_ids_json)='array' AND jsonb_array_length(source_reference_ids_json)>=2),
  CONSTRAINT ck_iis_analysis_discrepancy_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_iis_analysis_discrepancies_workpaper ON ttl_iis_analysis_discrepancies_v2(workspace_id, investigation_id, workpaper_id, created_at);

CREATE TABLE IF NOT EXISTS ttl_iis_hypothesis_examinations_v2 (
  examination_id TEXT PRIMARY KEY,
  workspace_id INTEGER NOT NULL,
  investigation_id TEXT NOT NULL,
  workpaper_id TEXT NOT NULL,
  hypothesis_id TEXT NOT NULL,
  support_assessment VARCHAR(24) NOT NULL,
  examination_basis TEXT NOT NULL,
  reasoning TEXT NOT NULL,
  source_reference_ids_json JSONB NOT NULL,
  limitations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  payload_hash CHAR(64) NOT NULL,
  idempotency_key VARCHAR(256) NOT NULL,
  created_by_user_id VARCHAR(128) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT uq_iis_hypothesis_examination_case UNIQUE (workspace_id, investigation_id, examination_id),
  CONSTRAINT uq_iis_hypothesis_examination_idempotency UNIQUE (workspace_id, investigation_id, workpaper_id, idempotency_key),
  CONSTRAINT fk_iis_hypothesis_examination_workpaper FOREIGN KEY (workspace_id, investigation_id, workpaper_id)
    REFERENCES ttl_iis_analysis_workpapers_v2(workspace_id, investigation_id, workpaper_id) ON DELETE RESTRICT,
  CONSTRAINT fk_iis_hypothesis_examination_hypothesis FOREIGN KEY (workspace_id, investigation_id, hypothesis_id)
    REFERENCES ttl_iis_hypotheses_v2(workspace_id, investigation_id, hypothesis_id) ON DELETE RESTRICT,
  CONSTRAINT ck_iis_hypothesis_examination_assessment CHECK (support_assessment IN ('SUPPORTS','CONTRADICTS','MIXED','INCONCLUSIVE','NOT_TESTED')),
  CONSTRAINT ck_iis_hypothesis_examination_json CHECK (jsonb_typeof(source_reference_ids_json)='array' AND jsonb_array_length(source_reference_ids_json)>=1 AND jsonb_typeof(limitations_json)='array'),
  CONSTRAINT ck_iis_hypothesis_examination_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_iis_hypothesis_examinations_case_hypothesis ON ttl_iis_hypothesis_examinations_v2(workspace_id, investigation_id, hypothesis_id, created_at);

CREATE TABLE IF NOT EXISTS ttl_iis_analysis_output_refs_v2 (
  output_reference_id TEXT PRIMARY KEY,
  workspace_id INTEGER NOT NULL,
  investigation_id TEXT NOT NULL,
  workpaper_id TEXT NOT NULL,
  output_owner VARCHAR(32) NOT NULL,
  output_type VARCHAR(48) NOT NULL,
  output_id TEXT NOT NULL,
  output_version VARCHAR(128) NOT NULL,
  snapshot_id TEXT,
  engine_version VARCHAR(96),
  methodology_version VARCHAR(96),
  calculated_at TIMESTAMPTZ,
  published_at TIMESTAMPTZ,
  reference_metadata_json JSONB NOT NULL,
  payload_hash CHAR(64) NOT NULL,
  idempotency_key VARCHAR(256) NOT NULL,
  created_by_user_id VARCHAR(128) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT uq_iis_analysis_output_ref_case UNIQUE (workspace_id, investigation_id, output_reference_id),
  CONSTRAINT uq_iis_analysis_output_ref_idempotency UNIQUE (workspace_id, investigation_id, workpaper_id, idempotency_key),
  CONSTRAINT fk_iis_analysis_output_ref_workpaper FOREIGN KEY (workspace_id, investigation_id, workpaper_id)
    REFERENCES ttl_iis_analysis_workpapers_v2(workspace_id, investigation_id, workpaper_id) ON DELETE RESTRICT,
  CONSTRAINT ck_iis_analysis_output_owner_type CHECK (
    (output_owner='TPS' AND output_type='PERFORMANCE_RESULT') OR
    (output_owner='DAS' AND output_type='DOMAIN_ANALYTICS_RESULT') OR
    (output_owner='TVS' AND output_type='VERIFICATION_CERTIFICATE') OR
    (output_owner='MARKET_ENVIRONMENT' AND output_type='MARKET_CONTEXT_SNAPSHOT') OR
    (output_owner='UCS' AND output_type='CLAIM_SNAPSHOT') OR
    (output_owner='EVIDENCE_REGISTRY' AND output_type='REGISTRY_SNAPSHOT')),
  CONSTRAINT ck_iis_analysis_output_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_iis_analysis_output_json CHECK (jsonb_typeof(reference_metadata_json)='object')
);
CREATE INDEX IF NOT EXISTS ix_iis_analysis_output_refs_case_owner ON ttl_iis_analysis_output_refs_v2(workspace_id, investigation_id, output_owner, output_type, created_at DESC);

CREATE TABLE IF NOT EXISTS ttl_iis_analysis_reviews_v2 (
  review_id TEXT PRIMARY KEY,
  workspace_id INTEGER NOT NULL,
  investigation_id TEXT NOT NULL,
  workpaper_id TEXT NOT NULL,
  decision VARCHAR(16) NOT NULL,
  rationale TEXT NOT NULL,
  reviewer_user_id VARCHAR(128) NOT NULL,
  reviewer_role VARCHAR(32) NOT NULL,
  payload_hash CHAR(64) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT uq_iis_analysis_review_case UNIQUE (workspace_id, investigation_id, review_id),
  CONSTRAINT fk_iis_analysis_review_workpaper FOREIGN KEY (workspace_id, investigation_id, workpaper_id)
    REFERENCES ttl_iis_analysis_workpapers_v2(workspace_id, investigation_id, workpaper_id) ON DELETE RESTRICT,
  CONSTRAINT ck_iis_analysis_review_decision CHECK (decision IN ('ACCEPTED','RETURNED')),
  CONSTRAINT ck_iis_analysis_review_role CHECK (reviewer_role IN ('REVIEWER','APPROVER')),
  CONSTRAINT ck_iis_analysis_review_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_iis_analysis_reviews_workpaper ON ttl_iis_analysis_reviews_v2(workspace_id, investigation_id, workpaper_id, created_at);

CREATE OR REPLACE FUNCTION ttl_iis_analysis_append_only() RETURNS TRIGGER AS $$
BEGIN
  RAISE EXCEPTION 'IIS-06 analytical evidence records are append-only; create a new workpaper/version or review event';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ttl_iis_analysis_workpaper_payload_guard() RETURNS TRIGGER AS $$
BEGIN
  IF OLD.status <> 'DRAFT' AND (
      NEW.title IS DISTINCT FROM OLD.title OR NEW.objective IS DISTINCT FROM OLD.objective OR
      NEW.question_ids_json IS DISTINCT FROM OLD.question_ids_json OR NEW.hypothesis_ids_json IS DISTINCT FROM OLD.hypothesis_ids_json OR
      NEW.input_manifest_json IS DISTINCT FROM OLD.input_manifest_json OR NEW.payload_hash IS DISTINCT FROM OLD.payload_hash OR
      NEW.methodology_name IS DISTINCT FROM OLD.methodology_name OR NEW.methodology_version IS DISTINCT FROM OLD.methodology_version
  ) THEN
    RAISE EXCEPTION 'Submitted IIS-06 workpaper content is immutable; create a superseding workpaper';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_iis06_workpaper_payload_guard ON ttl_iis_analysis_workpapers_v2;
CREATE TRIGGER trg_iis06_workpaper_payload_guard BEFORE UPDATE ON ttl_iis_analysis_workpapers_v2
FOR EACH ROW EXECUTE FUNCTION ttl_iis_analysis_workpaper_payload_guard();

DO $$
DECLARE t TEXT;
BEGIN
  FOREACH t IN ARRAY ARRAY['ttl_iis_analysis_input_refs_v2','ttl_iis_analysis_discrepancies_v2',
    'ttl_iis_hypothesis_examinations_v2','ttl_iis_analysis_output_refs_v2','ttl_iis_analysis_reviews_v2'] LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS %I ON %I', 'trg_iis06_' || t || '_upd', t);
    EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION ttl_iis_analysis_append_only()', 'trg_iis06_' || t || '_upd', t);
    EXECUTE format('DROP TRIGGER IF EXISTS %I ON %I', 'trg_iis06_' || t || '_del', t);
    EXECUTE format('CREATE TRIGGER %I BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION ttl_iis_analysis_append_only()', 'trg_iis06_' || t || '_del', t);
  END LOOP;
END $$;
COMMIT;
