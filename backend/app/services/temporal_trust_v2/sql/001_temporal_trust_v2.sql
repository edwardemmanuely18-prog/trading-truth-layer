CREATE TABLE IF NOT EXISTS ttl_temporal_change_event (
    event_id TEXT PRIMARY KEY,
    workspace_id BIGINT NOT NULL,
    event_type TEXT NOT NULL,
    source_type TEXT NOT NULL,
    dependency_key TEXT NOT NULL,
    source_reference TEXT,
    materiality TEXT NOT NULL,
    effective_at TIMESTAMPTZ NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    actor_id TEXT,
    before_state JSONB NOT NULL DEFAULT '{}'::jsonb,
    after_state JSONB NOT NULL DEFAULT '{}'::jsonb,
    payload_hash TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_ttl_temporal_event_workspace_time
    ON ttl_temporal_change_event (workspace_id, effective_at DESC);
CREATE INDEX IF NOT EXISTS idx_ttl_temporal_event_dependency
    ON ttl_temporal_change_event (workspace_id, dependency_key);

CREATE TABLE IF NOT EXISTS ttl_claim_temporal_dependency (
    workspace_id BIGINT NOT NULL,
    claim_id BIGINT NOT NULL,
    version_number INTEGER NOT NULL,
    dependency_type TEXT NOT NULL,
    dependency_key TEXT NOT NULL,
    calculation_run_id TEXT,
    snapshot_id TEXT,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (workspace_id, claim_id, version_number, dependency_type, dependency_key)
);
CREATE INDEX IF NOT EXISTS idx_ttl_claim_temporal_dependency_lookup
    ON ttl_claim_temporal_dependency (workspace_id, dependency_key, active);
CREATE INDEX IF NOT EXISTS idx_ttl_claim_temporal_dependency_claim
    ON ttl_claim_temporal_dependency (workspace_id, claim_id, version_number);

CREATE TABLE IF NOT EXISTS ttl_revalidation_request (
    request_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES ttl_temporal_change_event(event_id),
    workspace_id BIGINT NOT NULL,
    claim_id BIGINT NOT NULL,
    version_number INTEGER NOT NULL,
    scope TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    reasons JSONB NOT NULL DEFAULT '[]'::jsonb,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    scope_key TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_ttl_revalidation_event_claim_scope
    ON ttl_revalidation_request (event_id, claim_id, version_number, scope_key);
CREATE INDEX IF NOT EXISTS idx_ttl_revalidation_open
    ON ttl_revalidation_request (workspace_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ttl_revalidation_claim
    ON ttl_revalidation_request (workspace_id, claim_id, version_number, status);

CREATE TABLE IF NOT EXISTS ttl_claim_temporal_state (
    workspace_id BIGINT NOT NULL,
    claim_id BIGINT NOT NULL,
    version_number INTEGER NOT NULL,
    current_state TEXT NOT NULL DEFAULT 'CURRENT',
    revalidation_required BOOLEAN NOT NULL DEFAULT FALSE,
    stale_since TIMESTAMPTZ,
    last_event_id TEXT,
    reasons JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (workspace_id, claim_id, version_number)
);
CREATE INDEX IF NOT EXISTS idx_ttl_claim_temporal_state_revalidation
    ON ttl_claim_temporal_state (workspace_id, revalidation_required, updated_at DESC);
