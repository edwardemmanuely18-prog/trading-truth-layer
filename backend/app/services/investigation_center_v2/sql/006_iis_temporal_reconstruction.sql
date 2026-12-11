-- TTL IIS V2 — IIS-05 Temporal Reconstruction
-- PostgreSQL / Neon. Additive migration. Requires IIS-01 through IIS-04 (SQL 002-005).
-- This migration stores case-owned temporal references/reconstruction artifacts only.
-- Canonical Market Environment, Evidence Registry and IEC source records remain authoritative.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.ttl_investigation_cases_v2') IS NULL
       OR to_regclass('public.ttl_investigation_events_v2') IS NULL
       OR to_regclass('public.ttl_iis_mandates_v2') IS NULL
       OR to_regclass('public.ttl_iis_scope_versions_v2') IS NULL
       OR to_regclass('public.ttl_iis_evidence_links_v2') IS NULL
       OR to_regclass('public.ttl_iis_evidence_acquisition_requests_v2') IS NULL
       OR to_regclass('public.ttl_iis_preservation_records_v2') IS NULL
       OR to_regclass('public.ttl_iis_derived_artifact_requests_v2') IS NULL
       OR to_regclass('public.market_environment_claim_context_snapshots') IS NULL
       OR to_regclass('public.market_environment_observations') IS NULL
       OR to_regclass('public.market_environment_releases') IS NULL
       OR to_regclass('public.market_environment_states') IS NULL
       OR to_regclass('public.market_environment_analytics_batches') IS NULL
       OR to_regclass('public.market_environment_analytics_results') IS NULL THEN
        RAISE EXCEPTION 'IIS-05 prerequisites are incomplete; run IIS05_NEON_PREFLIGHT.sql';
    END IF;
END $$;

-- Source-backed temporal records preserve each timestamp meaning independently.
CREATE TABLE IF NOT EXISTS ttl_iis_temporal_records_v2 (
    temporal_record_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    record_type VARCHAR(40) NOT NULL,
    title VARCHAR(240) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    source_domain VARCHAR(96) NOT NULL,
    source_event_id VARCHAR(256),
    canonical_reference_json JSONB NOT NULL,
    source_timezone VARCHAR(96) NOT NULL,
    event_time_precision VARCHAR(16) NOT NULL DEFAULT 'UNKNOWN',
    event_occurred_at TIMESTAMPTZ,
    effective_from TIMESTAMPTZ,
    effective_to TIMESTAMPTZ,
    observation_period_start DATE,
    observation_period_end DATE,
    source_published_at TIMESTAMPTZ,
    source_as_of_at TIMESTAMPTZ,
    source_vintage_date DATE,
    acquired_at TIMESTAMPTZ,
    registered_at TIMESTAMPTZ,
    processed_at TIMESTAMPTZ,
    analyzed_at TIMESTAMPTZ,
    epistemic_support VARCHAR(32) NOT NULL DEFAULT 'NOT_ESTABLISHED',
    evidence_condition VARCHAR(32) NOT NULL DEFAULT 'PARTIAL',
    processing_lifecycle VARCHAR(24) NOT NULL DEFAULT 'DETECTED',
    safe_context_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    supersedes_record_id TEXT,
    idempotency_key VARCHAR(256) NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_temporal_record_case_identity UNIQUE (workspace_id, investigation_id, temporal_record_id),
    CONSTRAINT uq_iis_temporal_record_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis_temporal_record_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_temporal_record_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_temporal_record_supersedes FOREIGN KEY
        (workspace_id, investigation_id, supersedes_record_id)
        REFERENCES ttl_iis_temporal_records_v2(workspace_id, investigation_id, temporal_record_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_temporal_record_type CHECK
        (record_type IN ('OBSERVED_EVENT','SOURCE_OBSERVATION','ACQUISITION_ACTIVITY','REGISTRY_ACTIVITY','CALCULATED_METRIC','FINDING_REFERENCE')),
    CONSTRAINT ck_iis_temporal_record_precision CHECK (event_time_precision IN ('EXACT','DATE_ONLY','ESTIMATED','UNKNOWN')),
    CONSTRAINT ck_iis_temporal_record_epistemic CHECK
        (epistemic_support IN ('OBSERVED_IN_SOURCE','CALCULATED','CORROBORATED','INFERRED','NOT_ESTABLISHED')),
    CONSTRAINT ck_iis_temporal_record_evidence CHECK
        (evidence_condition IN ('COMPLETE_FOR_SCOPE','PARTIAL','GAP','CONFLICT','STALE','REVISED_SUPERSEDED','UNAVAILABLE')),
    CONSTRAINT ck_iis_temporal_record_processing CHECK
        (processing_lifecycle IN ('DETECTED','ATTEMPTED','ACQUIRED','NORMALIZED','REGISTERED','ANALYZED','FAILED','SUPERSEDED')),
    CONSTRAINT ck_iis_temporal_record_times CHECK
        ((effective_from IS NULL OR effective_to IS NULL OR effective_from < effective_to)
         AND (observation_period_start IS NULL OR observation_period_end IS NULL OR observation_period_start <= observation_period_end)),
    CONSTRAINT ck_iis_temporal_record_reference_json CHECK (jsonb_typeof(canonical_reference_json)='object'),
    CONSTRAINT ck_iis_temporal_record_safe_context_json CHECK (jsonb_typeof(safe_context_json)='object'),
    CONSTRAINT ck_iis_temporal_record_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_temporal_record_version CHECK (mandate_version > 0 AND scope_version_number > 0)
);
CREATE INDEX IF NOT EXISTS ix_iis_temporal_records_case_event
    ON ttl_iis_temporal_records_v2(workspace_id, investigation_id, event_occurred_at, created_at);
CREATE INDEX IF NOT EXISTS ix_iis_temporal_records_case_publication
    ON ttl_iis_temporal_records_v2(workspace_id, investigation_id, source_published_at, source_vintage_date);
CREATE INDEX IF NOT EXISTS ix_iis_temporal_records_scope
    ON ttl_iis_temporal_records_v2(workspace_id, investigation_id, scope_version_number, record_type);

-- Episode windows are separate from strategy lifecycle states and evidence availability.
CREATE TABLE IF NOT EXISTS ttl_iis_temporal_windows_v2 (
    window_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    temporal_record_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    window_type VARCHAR(24) NOT NULL,
    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ NOT NULL,
    timezone VARCHAR(96) NOT NULL,
    calendar_code VARCHAR(48) NOT NULL,
    boundary_semantics VARCHAR(48) NOT NULL DEFAULT 'START_INCLUSIVE_END_EXCLUSIVE',
    methodology_name VARCHAR(200) NOT NULL,
    methodology_version VARCHAR(96) NOT NULL,
    allow_overlap BOOLEAN NOT NULL DEFAULT FALSE,
    overlap_reason TEXT,
    idempotency_key VARCHAR(256) NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_temporal_window_case_identity UNIQUE (workspace_id, investigation_id, window_id),
    CONSTRAINT uq_iis_temporal_window_type UNIQUE (workspace_id, investigation_id, temporal_record_id, window_type),
    CONSTRAINT uq_iis_temporal_window_idempotency UNIQUE (workspace_id, investigation_id, temporal_record_id, idempotency_key),
    CONSTRAINT fk_iis_temporal_window_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_temporal_window_record FOREIGN KEY (workspace_id, investigation_id, temporal_record_id)
        REFERENCES ttl_iis_temporal_records_v2(workspace_id, investigation_id, temporal_record_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_temporal_window_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_temporal_window_type CHECK (window_type IN ('PRE_EVENT','DURING_EVENT','POST_EVENT')),
    CONSTRAINT ck_iis_temporal_window_bounds CHECK (starts_at < ends_at),
    CONSTRAINT ck_iis_temporal_window_boundary CHECK (boundary_semantics='START_INCLUSIVE_END_EXCLUSIVE'),
    CONSTRAINT ck_iis_temporal_window_overlap CHECK (NOT allow_overlap OR length(COALESCE(overlap_reason,'')) >= 12),
    CONSTRAINT ck_iis_temporal_window_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_iis_temporal_windows_case_period
    ON ttl_iis_temporal_windows_v2(workspace_id, investigation_id, starts_at, ends_at, window_type);

-- Strategy lifecycle phases are not market event/episode windows.
CREATE TABLE IF NOT EXISTS ttl_iis_strategy_lifecycle_segments_v2 (
    segment_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    strategy_reference_json JSONB NOT NULL,
    strategy_reference_hash CHAR(64) NOT NULL,
    phase VARCHAR(24) NOT NULL,
    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ,
    timezone VARCHAR(96) NOT NULL,
    methodology_name VARCHAR(200) NOT NULL,
    methodology_version VARCHAR(96) NOT NULL,
    rationale TEXT NOT NULL,
    epistemic_support VARCHAR(32) NOT NULL DEFAULT 'NOT_ESTABLISHED',
    limitations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    idempotency_key VARCHAR(256) NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_strategy_segment_case_identity UNIQUE (workspace_id, investigation_id, segment_id),
    CONSTRAINT uq_iis_strategy_segment_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis_strategy_segment_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_strategy_segment_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_strategy_segment_phase CHECK (phase IN ('PRE_SURVIVAL','SURVIVAL','POST_SURVIVAL')),
    CONSTRAINT ck_iis_strategy_segment_bounds CHECK (ends_at IS NULL OR starts_at < ends_at),
    CONSTRAINT ck_iis_strategy_segment_reference CHECK (jsonb_typeof(strategy_reference_json)='object'),
    CONSTRAINT ck_iis_strategy_segment_limitations CHECK (jsonb_typeof(limitations_json)='array'),
    CONSTRAINT ck_iis_strategy_segment_epistemic CHECK
        (epistemic_support IN ('OBSERVED_IN_SOURCE','CALCULATED','CORROBORATED','INFERRED','NOT_ESTABLISHED')),
    CONSTRAINT ck_iis_strategy_segment_hashes CHECK
        (strategy_reference_hash ~ '^[0-9a-f]{64}$' AND payload_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_iis_strategy_lifecycle_case_phase
    ON ttl_iis_strategy_lifecycle_segments_v2(workspace_id, investigation_id, strategy_reference_hash, starts_at, phase);

-- Reconstruction artifacts preserve the method, assumptions, limitations and supporting temporal record IDs.
CREATE TABLE IF NOT EXISTS ttl_iis_temporal_reconstructions_v2 (
    reconstruction_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    temporal_record_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    reconstruction_type VARCHAR(24) NOT NULL,
    statement TEXT NOT NULL,
    methodology_name VARCHAR(200) NOT NULL,
    methodology_version VARCHAR(96) NOT NULL,
    assumptions_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    limitations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    uncertainty_statement TEXT NOT NULL DEFAULT '',
    supporting_temporal_record_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    epistemic_support VARCHAR(32) NOT NULL DEFAULT 'NOT_ESTABLISHED',
    evidence_condition VARCHAR(32) NOT NULL DEFAULT 'PARTIAL',
    payload_hash CHAR(64) NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_temporal_reconstruction_case_identity UNIQUE (workspace_id, investigation_id, reconstruction_id),
    CONSTRAINT uq_iis_temporal_reconstruction_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis_temporal_reconstruction_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_temporal_reconstruction_anchor FOREIGN KEY (workspace_id, investigation_id, temporal_record_id)
        REFERENCES ttl_iis_temporal_records_v2(workspace_id, investigation_id, temporal_record_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_temporal_reconstruction_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_temporal_reconstruction_type CHECK
        (reconstruction_type IN ('OBSERVED','INFERRED','ESTIMATED','RECONSTRUCTED','UNRESOLVED')),
    CONSTRAINT ck_iis_temporal_reconstruction_epistemic CHECK
        (epistemic_support IN ('OBSERVED_IN_SOURCE','CALCULATED','CORROBORATED','INFERRED','NOT_ESTABLISHED')),
    CONSTRAINT ck_iis_temporal_reconstruction_evidence CHECK
        (evidence_condition IN ('COMPLETE_FOR_SCOPE','PARTIAL','GAP','CONFLICT','STALE','REVISED_SUPERSEDED','UNAVAILABLE')),
    CONSTRAINT ck_iis_temporal_reconstruction_json CHECK
        (jsonb_typeof(assumptions_json)='array' AND jsonb_typeof(limitations_json)='array'
         AND jsonb_typeof(supporting_temporal_record_ids_json)='array'),
    CONSTRAINT ck_iis_temporal_reconstruction_hash CHECK (payload_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_iis_temporal_reconstructions_case_anchor
    ON ttl_iis_temporal_reconstructions_v2(workspace_id, investigation_id, temporal_record_id, created_at DESC);

-- A replay is a versioned, explicit selection snapshot. It does not re-run TPS/DAS/ME calculations.
CREATE TABLE IF NOT EXISTS ttl_iis_historical_replays_v2 (
    replay_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    mandate_id TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    scope_version_id TEXT NOT NULL,
    scope_version_number INTEGER NOT NULL,
    as_of_cutoff TIMESTAMPTZ NOT NULL,
    cutoff_timezone VARCHAR(96) NOT NULL,
    cutoff_granularity VARCHAR(8) NOT NULL,
    knowledge_basis VARCHAR(32) NOT NULL,
    methodology_name VARCHAR(200) NOT NULL,
    methodology_version VARCHAR(96) NOT NULL,
    market_context_snapshot_id VARCHAR(64),
    replay_status VARCHAR(40) NOT NULL,
    selected_input_count INTEGER NOT NULL,
    eligible_input_count INTEGER NOT NULL,
    excluded_input_count INTEGER NOT NULL,
    unresolved_input_count INTEGER NOT NULL,
    snapshot_hash CHAR(64) NOT NULL,
    request_hash CHAR(64) NOT NULL,
    replay_payload_json JSONB NOT NULL,
    idempotency_key VARCHAR(256) NOT NULL,
    created_by_user_id VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_historical_replay_case_identity UNIQUE (workspace_id, investigation_id, replay_id),
    CONSTRAINT uq_iis_historical_replay_idempotency UNIQUE (workspace_id, investigation_id, idempotency_key),
    CONSTRAINT fk_iis_historical_replay_case FOREIGN KEY (workspace_id, investigation_id)
        REFERENCES ttl_investigation_cases_v2(workspace_id, investigation_id) ON DELETE RESTRICT,
    CONSTRAINT fk_iis_historical_replay_scope FOREIGN KEY
        (workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version)
        REFERENCES ttl_iis_scope_versions_v2(workspace_id, investigation_id, scope_version_id, mandate_id, mandate_version) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_historical_replay_basis CHECK (knowledge_basis IN ('INSTITUTIONAL_ACQUISITION','PUBLIC_RELEASE')),
    CONSTRAINT ck_iis_historical_replay_granularity CHECK (cutoff_granularity IN ('INSTANT','DAY')),
    CONSTRAINT ck_iis_historical_replay_status CHECK
        (replay_status IN ('ELIGIBLE_FOR_SELECTED_INPUTS','PARTIAL_FOR_SELECTED_INPUTS','INDETERMINATE','NO_SELECTED_INPUTS_ELIGIBLE')),
    CONSTRAINT ck_iis_historical_replay_counts CHECK
        (selected_input_count >= 0 AND eligible_input_count >= 0 AND excluded_input_count >= 0
         AND unresolved_input_count >= 0 AND eligible_input_count + excluded_input_count + unresolved_input_count <= selected_input_count),
    CONSTRAINT ck_iis_historical_replay_hashes CHECK
        (snapshot_hash ~ '^[0-9a-f]{64}$' AND request_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_historical_replay_payload CHECK (jsonb_typeof(replay_payload_json)='object')
);
CREATE INDEX IF NOT EXISTS ix_iis_historical_replays_case_cutoff
    ON ttl_iis_historical_replays_v2(workspace_id, investigation_id, as_of_cutoff DESC, created_at DESC);

CREATE TABLE IF NOT EXISTS ttl_iis_historical_replay_items_v2 (
    replay_item_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL,
    replay_id TEXT NOT NULL,
    input_type VARCHAR(64) NOT NULL,
    source_id TEXT NOT NULL,
    source_version VARCHAR(128),
    source_hash CHAR(64),
    eligibility VARCHAR(48) NOT NULL,
    reason VARCHAR(160) NOT NULL,
    available_at TIMESTAMPTZ,
    precision VARCHAR(16) NOT NULL,
    item_payload_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_historical_replay_item_case_identity UNIQUE (workspace_id, investigation_id, replay_item_id),
    CONSTRAINT uq_iis_historical_replay_item_source UNIQUE (workspace_id, investigation_id, replay_id, input_type, source_id),
    CONSTRAINT fk_iis_historical_replay_item_replay FOREIGN KEY (workspace_id, investigation_id, replay_id)
        REFERENCES ttl_iis_historical_replays_v2(workspace_id, investigation_id, replay_id) ON DELETE RESTRICT,
    CONSTRAINT ck_iis_historical_replay_item_eligibility CHECK
        (eligibility IN ('ELIGIBLE','ELIGIBLE_DATE_PRECISION','NOT_YET_AVAILABLE','UNRESOLVED',
                         'NOT_POINT_IN_TIME_ELIGIBLE','SUPERSEDED_BY_LATER_ELIGIBLE_VINTAGE')),
    CONSTRAINT ck_iis_historical_replay_item_precision CHECK (precision IN ('EXACT','DATE_ONLY','UNKNOWN')),
    CONSTRAINT ck_iis_historical_replay_item_hash CHECK (source_hash IS NULL OR source_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_iis_historical_replay_item_payload CHECK (jsonb_typeof(item_payload_json)='object')
);
CREATE INDEX IF NOT EXISTS ix_iis_historical_replay_items_case_result
    ON ttl_iis_historical_replay_items_v2(workspace_id, investigation_id, replay_id, eligibility, input_type);

-- Payloads and replay snapshots are append-only. Corrections require new records/replay IDs.
CREATE OR REPLACE FUNCTION ttl_iis_temporal_append_only()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IIS temporal reconstruction records are append-only; create a superseding record or new replay';
END;
$$ LANGUAGE plpgsql;

DO $$
DECLARE tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'ttl_iis_temporal_records_v2',
        'ttl_iis_temporal_windows_v2',
        'ttl_iis_strategy_lifecycle_segments_v2',
        'ttl_iis_temporal_reconstructions_v2',
        'ttl_iis_historical_replays_v2',
        'ttl_iis_historical_replay_items_v2'
    ] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS %I ON %I', 'trg_iis05_' || replace(replace(tbl, 'ttl_iis_', ''), '_v2', '') || '_upd', tbl);
        EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION ttl_iis_temporal_append_only()',
                       'trg_iis05_' || replace(replace(tbl, 'ttl_iis_', ''), '_v2', '') || '_upd', tbl);
        EXECUTE format('DROP TRIGGER IF EXISTS %I ON %I', 'trg_iis05_' || replace(replace(tbl, 'ttl_iis_', ''), '_v2', '') || '_del', tbl);
        EXECUTE format('CREATE TRIGGER %I BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION ttl_iis_temporal_append_only()',
                       'trg_iis05_' || replace(replace(tbl, 'ttl_iis_', ''), '_v2', '') || '_del', tbl);
    END LOOP;
END $$;

COMMIT;
