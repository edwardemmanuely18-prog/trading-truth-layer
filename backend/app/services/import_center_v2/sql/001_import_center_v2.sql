BEGIN;

CREATE TABLE IF NOT EXISTS ttl_import_artifacts_v2 (
    artifact_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    psc_id TEXT NOT NULL REFERENCES provider_source_contexts(psc_id),
    profile_id TEXT NOT NULL REFERENCES provider_evidence_profiles(profile_id),
    claim_id INTEGER,
    report_family VARCHAR(128) NOT NULL,
    filename TEXT NOT NULL,
    content_type VARCHAR(255),
    byte_size BIGINT NOT NULL,
    sha256 CHAR(64) NOT NULL,
    storage_path TEXT NOT NULL,
    state VARCHAR(64) NOT NULL,
    authenticity_posture VARCHAR(64) NOT NULL DEFAULT 'UNESTABLISHED',
    integrity_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    parsing_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    context_match_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    canonicalization_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    registry_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by VARCHAR(128),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_import_state CHECK (
        state IN (
            'RECEIVED','FROZEN','PARSING_FAILED','EXTRACTED','ASSURED',
            'CANONICALIZED','REGISTERED','REGISTRATION_FAILED','QUARANTINED'
        )
    )
);
CREATE INDEX IF NOT EXISTS ix_import_workspace_created
    ON ttl_import_artifacts_v2(workspace_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_import_workspace_psc
    ON ttl_import_artifacts_v2(workspace_id, psc_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_import_sha256
    ON ttl_import_artifacts_v2(workspace_id, sha256);

CREATE TABLE IF NOT EXISTS ttl_import_events_v2 (
    event_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    artifact_id TEXT NOT NULL REFERENCES ttl_import_artifacts_v2(artifact_id) ON DELETE CASCADE,
    event_type VARCHAR(64) NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    actor_id VARCHAR(128),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_import_events_artifact_time
    ON ttl_import_events_v2(artifact_id, occurred_at DESC);

COMMIT;
