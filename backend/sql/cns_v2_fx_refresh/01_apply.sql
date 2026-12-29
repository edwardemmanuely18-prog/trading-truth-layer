-- CNS V2 durable ECB refresh run ledger.
-- Apply only to Neon branch cns-fx-refresh-acceptance-20261229 after preflight.
-- Additive only. Does not modify currency_rates rows, grants or policies.
BEGIN;

DO $$
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'CNS_FX_MIGRATION_WRONG_DATABASE: expected neondb';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') THEN
        RAISE EXCEPTION 'CNS_FX_MIGRATION_ROLE_MISSING: ttl_app_runtime';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_currency_writer') THEN
        RAISE EXCEPTION 'CNS_FX_MIGRATION_ROLE_MISSING: ttl_currency_writer';
    END IF;
    IF to_regclass('public.currency_rates') IS NULL THEN
        RAISE EXCEPTION 'CNS_FX_MIGRATION_CURRENCY_RATES_MISSING';
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS public.currency_sync_runs (
    run_id VARCHAR(36) PRIMARY KEY,
    provider VARCHAR(32) NOT NULL,
    source_url VARCHAR(512) NOT NULL,
    status VARCHAR(16) NOT NULL
        CHECK (status IN ('RUNNING', 'SUCCESS', 'FAILED')),
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ NULL,
    expected_publication_date DATE NULL,
    latest_publication_date DATE NULL,
    publication_dates_seen INTEGER NOT NULL DEFAULT 0 CHECK (publication_dates_seen >= 0),
    rows_received INTEGER NOT NULL DEFAULT 0 CHECK (rows_received >= 0),
    rows_inserted INTEGER NOT NULL DEFAULT 0 CHECK (rows_inserted >= 0),
    rows_updated INTEGER NOT NULL DEFAULT 0 CHECK (rows_updated >= 0),
    rows_unchanged INTEGER NOT NULL DEFAULT 0 CHECK (rows_unchanged >= 0),
    error_code VARCHAR(100) NULL,
    error_message TEXT NULL,
    duration_ms INTEGER NULL CHECK (duration_ms IS NULL OR duration_ms >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_currency_sync_runs_provider_started
    ON public.currency_sync_runs (provider, started_at DESC);
CREATE INDEX IF NOT EXISTS ix_currency_sync_runs_status_started
    ON public.currency_sync_runs (status, started_at DESC);
CREATE INDEX IF NOT EXISTS ix_currency_sync_runs_publication
    ON public.currency_sync_runs (latest_publication_date DESC);

ALTER TABLE public.currency_sync_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.currency_sync_runs FORCE ROW LEVEL SECURITY;

GRANT SELECT ON public.currency_sync_runs TO ttl_app_runtime;
GRANT SELECT, INSERT, UPDATE ON public.currency_sync_runs TO ttl_currency_writer;

DROP POLICY IF EXISTS ttl_cns_currency_sync_runs_api_select
    ON public.currency_sync_runs;
CREATE POLICY ttl_cns_currency_sync_runs_api_select
    ON public.currency_sync_runs
    FOR SELECT TO ttl_app_runtime
    USING (true);

DROP POLICY IF EXISTS ttl_cns_currency_sync_runs_writer_select
    ON public.currency_sync_runs;
CREATE POLICY ttl_cns_currency_sync_runs_writer_select
    ON public.currency_sync_runs
    FOR SELECT TO ttl_currency_writer
    USING (
        current_setting('ttl.currency_sync_access', true) = 'true'
    );

DROP POLICY IF EXISTS ttl_cns_currency_sync_runs_writer_insert
    ON public.currency_sync_runs;
CREATE POLICY ttl_cns_currency_sync_runs_writer_insert
    ON public.currency_sync_runs
    FOR INSERT TO ttl_currency_writer
    WITH CHECK (
        current_setting('ttl.currency_sync_access', true) = 'true'
        AND provider = 'ECB'
    );

DROP POLICY IF EXISTS ttl_cns_currency_sync_runs_writer_update
    ON public.currency_sync_runs;
CREATE POLICY ttl_cns_currency_sync_runs_writer_update
    ON public.currency_sync_runs
    FOR UPDATE TO ttl_currency_writer
    USING (
        current_setting('ttl.currency_sync_access', true) = 'true'
        AND provider = 'ECB'
    )
    WITH CHECK (
        current_setting('ttl.currency_sync_access', true) = 'true'
        AND provider = 'ECB'
    );

REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER
    ON public.currency_sync_runs FROM ttl_app_runtime;
REVOKE DELETE, TRUNCATE, REFERENCES, TRIGGER
    ON public.currency_sync_runs FROM ttl_currency_writer;

COMMIT;
