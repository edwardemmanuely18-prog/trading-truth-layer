-- TTL Task 1 / Corrective Batch 1 / B2-03
-- BATCH 3 ISOLATED ACCEPTANCE ONLY. Additive, preservation-first broker-account identity foundation.
-- Execute through the approved TTL Database Target Router with target br-tiny-night-aln5l5c9.
-- This file intentionally contains no DROP, TRUNCATE, DELETE, or production-target logic.

BEGIN;

DO $$
DECLARE
  v_missing_policy_count integer;
  v_policy_scope_issue_count integer;
BEGIN
  IF current_database() <> 'neondb' THEN
    RAISE EXCEPTION 'wrong_database_for_batch1_identity: expected neondb, got %', current_database();
  END IF;
  IF current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'wrong_database_role_for_batch1_identity: expected neondb_owner, got %', current_user;
  END IF;
  IF to_regclass('public.broker_accounts') IS NULL
     OR to_regclass('public.broker_connections') IS NULL
     OR to_regclass('public.broker_adapters') IS NULL
     OR to_regclass('public.workspaces') IS NULL THEN
    RAISE EXCEPTION 'required_broker_or_workspace_relation_missing';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') THEN
    RAISE EXCEPTION 'ttl_app_runtime_role_missing';
  END IF;
  IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.broker_accounts'::regclass)
     OR NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.broker_connections'::regclass)
     OR NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.broker_adapters'::regclass) THEN
    RAISE EXCEPTION 'existing_broker_rls_must_remain_enabled';
  END IF;
  IF (SELECT relforcerowsecurity FROM pg_class WHERE oid = 'public.broker_accounts'::regclass)
     OR (SELECT relforcerowsecurity FROM pg_class WHERE oid = 'public.broker_connections'::regclass)
     OR (SELECT relforcerowsecurity FROM pg_class WHERE oid = 'public.broker_adapters'::regclass) THEN
    RAISE EXCEPTION 'unexpected_existing_broker_force_rls_state';
  END IF;

  SELECT count(*) INTO v_missing_policy_count
  FROM (VALUES
    ('broker_accounts', 'ttl_app_runtime_parent_select', 'SELECT'),
    ('broker_accounts', 'ttl_c28_api_parent_i_e557d3723019', 'INSERT'),
    ('broker_accounts', 'ttl_c28_api_parent_u_e557d3723019', 'UPDATE'),
    ('broker_connections', 'ttl_app_runtime_workspace_select', 'SELECT'),
    ('broker_connections', 'ttl_c28_api_i_96110afedcb2', 'INSERT'),
    ('broker_connections', 'ttl_c28_api_u_96110afedcb2', 'UPDATE'),
    ('broker_adapters', 'ttl_c28_broker_adapters_api_s', 'SELECT')
  ) AS expected(tablename, policyname, cmd)
  WHERE NOT EXISTS (
    SELECT 1 FROM pg_policies p
    WHERE p.schemaname = 'public'
      AND p.tablename = expected.tablename
      AND p.policyname = expected.policyname
      AND p.cmd = expected.cmd
      AND 'ttl_app_runtime' = ANY(p.roles)
  );
  IF v_missing_policy_count <> 0 THEN
    RAISE EXCEPTION 'required_existing_workspace_scoped_broker_policies_missing: %', v_missing_policy_count;
  END IF;

  SELECT count(*) INTO v_policy_scope_issue_count
  FROM pg_policies p
  WHERE p.schemaname = 'public'
    AND p.roles @> ARRAY['ttl_app_runtime']::name[]
    AND (
      (p.tablename IN ('broker_accounts', 'broker_connections')
       AND position('ttl.workspace_id' IN coalesce(p.qual, '') || coalesce(p.with_check, '')) = 0)
      OR (p.tablename = 'broker_accounts'
          AND position('broker_connections' IN coalesce(p.qual, '') || coalesce(p.with_check, '')) = 0)
      OR (p.tablename = 'broker_adapters' AND p.qual IS DISTINCT FROM 'true')
    );
  IF v_policy_scope_issue_count <> 0 THEN
    RAISE EXCEPTION 'existing_broker_runtime_policy_scope_unexpected: %', v_policy_scope_issue_count;
  END IF;
END
$$;

-- Canonical environment normalization is shared by backfill, identity guards
-- and BrokerConnection mutation guards. Demo, Paper and Simulation remain
-- separate identities; Practice/Sandbox are Simulation aliases.
CREATE OR REPLACE FUNCTION public.ttl_broker_account_normalize_environment_v2(p_environment text)
RETURNS text
LANGUAGE sql
IMMUTABLE
PARALLEL SAFE
SET search_path = pg_catalog, public
AS $function$
  SELECT CASE lower(btrim(normalize(coalesce(p_environment, 'unknown'), NFC)))
    WHEN 'live' THEN 'live'
    WHEN 'demo' THEN 'demo'
    WHEN 'paper' THEN 'paper'
    WHEN 'simulation' THEN 'simulation'
    WHEN 'practice' THEN 'simulation'
    WHEN 'sandbox' THEN 'simulation'
    WHEN '' THEN 'unknown'
    WHEN 'unknown' THEN 'unknown'
    ELSE lower(btrim(normalize(coalesce(p_environment, 'unknown'), NFC)))
  END
$function$;

-- Add identity columns. Existing business identifiers and account rows are preserved.
ALTER TABLE public.broker_accounts
  ADD COLUMN IF NOT EXISTS workspace_id integer,
  ADD COLUMN IF NOT EXISTS identity_provider varchar(64),
  ADD COLUMN IF NOT EXISTS identity_server varchar(128),
  ADD COLUMN IF NOT EXISTS identity_account_id varchar(128),
  ADD COLUMN IF NOT EXISTS identity_environment varchar(32),
  ADD COLUMN IF NOT EXISTS lifecycle_revision integer;

ALTER TABLE public.broker_accounts
  ALTER COLUMN identity_server SET DEFAULT '',
  ALTER COLUMN identity_environment SET DEFAULT 'unknown',
  ALTER COLUMN lifecycle_revision SET DEFAULT 1;

-- Reject any pre-existing non-null identity metadata that disagrees with its
-- authoritative parent/source fields. Missing values are filled additively only.
DO $$
DECLARE
  v_identity_mismatch_count bigint;
BEGIN
  SELECT count(*) INTO v_identity_mismatch_count
  FROM public.broker_accounts ba
  JOIN public.broker_connections bc ON bc.id = ba.connection_id
  WHERE (ba.workspace_id IS NOT NULL AND ba.workspace_id IS DISTINCT FROM bc.workspace_id)
     OR (ba.identity_provider IS NOT NULL AND ba.identity_provider IS DISTINCT FROM lower(btrim(normalize(bc.provider, NFC))))
     OR (ba.identity_server IS NOT NULL AND ba.identity_server IS DISTINCT FROM lower(btrim(normalize(coalesce(bc.broker_server, ''), NFC))))
     OR (ba.identity_account_id IS NOT NULL AND ba.identity_account_id IS DISTINCT FROM btrim(normalize(ba.broker_account_id, NFC)))
     OR (ba.identity_environment IS NOT NULL AND ba.identity_environment IS DISTINCT FROM public.ttl_broker_account_normalize_environment_v2(coalesce(nullif(btrim(ba.environment), ''), nullif(btrim(bc.account_environment), ''), 'unknown')));
  IF v_identity_mismatch_count <> 0 THEN
    RAISE EXCEPTION 'preexisting_broker_account_identity_metadata_mismatch_requires_reconciliation: % rows', v_identity_mismatch_count;
  END IF;
END
$$;

-- Backfill only missing identity metadata from each row's owning connection.
-- Original business identifiers and account rows are never deleted or rewritten.
UPDATE public.broker_accounts AS ba
SET workspace_id = coalesce(ba.workspace_id, bc.workspace_id),
    identity_provider = coalesce(ba.identity_provider, lower(btrim(normalize(bc.provider, NFC)))),
    identity_server = coalesce(ba.identity_server, lower(btrim(normalize(coalesce(bc.broker_server, ''), NFC)))),
    identity_account_id = coalesce(ba.identity_account_id, btrim(normalize(ba.broker_account_id, NFC))),
    identity_environment = coalesce(ba.identity_environment, public.ttl_broker_account_normalize_environment_v2(coalesce(nullif(btrim(ba.environment), ''), nullif(btrim(bc.account_environment), ''), 'unknown'))),
    lifecycle_revision = coalesce(ba.lifecycle_revision, 1)
FROM public.broker_connections AS bc
WHERE bc.id = ba.connection_id
  AND (
    ba.workspace_id IS NULL
    OR ba.identity_provider IS NULL
    OR ba.identity_server IS NULL
    OR ba.identity_account_id IS NULL
    OR ba.identity_environment IS NULL
    OR ba.lifecycle_revision IS NULL
  );

DO $$
DECLARE
  v_unbackfilled bigint;
  v_duplicates bigint;
  v_out_of_bounds bigint;
BEGIN
  SELECT count(*) INTO v_unbackfilled
  FROM public.broker_accounts
  WHERE workspace_id IS NULL
     OR identity_provider IS NULL OR identity_provider = ''
     OR identity_server IS NULL
     OR identity_account_id IS NULL OR identity_account_id = ''
     OR identity_environment IS NULL OR identity_environment = ''
     OR lifecycle_revision IS NULL OR lifecycle_revision < 1;
  IF v_unbackfilled <> 0 THEN
    RAISE EXCEPTION 'broker_account_identity_backfill_incomplete: % rows', v_unbackfilled;
  END IF;

  SELECT count(*) INTO v_out_of_bounds
  FROM public.broker_accounts
  WHERE length(identity_provider) > 64
     OR length(identity_server) > 128
     OR length(identity_account_id) > 128
     OR length(identity_environment) > 32;
  IF v_out_of_bounds <> 0 THEN
    RAISE EXCEPTION 'broker_account_identity_value_exceeds_supported_length: % rows', v_out_of_bounds;
  END IF;

  SELECT count(*) INTO v_duplicates
  FROM (
    SELECT workspace_id, identity_provider, identity_server,
           identity_account_id, identity_environment
    FROM public.broker_accounts
    GROUP BY workspace_id, identity_provider, identity_server,
             identity_account_id, identity_environment
    HAVING count(*) > 1
  ) d;
  IF v_duplicates <> 0 THEN
    RAISE EXCEPTION 'canonical_identity_collision_requires_explicit_reconciliation: % duplicate groups', v_duplicates;
  END IF;
END
$$;

ALTER TABLE public.broker_accounts
  ALTER COLUMN workspace_id SET NOT NULL,
  ALTER COLUMN identity_provider SET NOT NULL,
  ALTER COLUMN identity_server SET NOT NULL,
  ALTER COLUMN identity_account_id SET NOT NULL,
  ALTER COLUMN identity_environment SET NOT NULL,
  ALTER COLUMN lifecycle_revision SET NOT NULL;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.broker_accounts'::regclass
      AND conname = 'broker_accounts_workspace_id_v2_fkey'
  ) THEN
    ALTER TABLE public.broker_accounts
      ADD CONSTRAINT broker_accounts_workspace_id_v2_fkey
      FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT;
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.broker_accounts'::regclass
      AND conname = 'ck_broker_accounts_lifecycle_revision_v2'
  ) THEN
    ALTER TABLE public.broker_accounts
      ADD CONSTRAINT ck_broker_accounts_lifecycle_revision_v2 CHECK (lifecycle_revision >= 1);
  END IF;
END
$$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_broker_accounts_canonical_identity_v2
  ON public.broker_accounts (
    workspace_id,
    identity_provider,
    identity_server,
    identity_account_id,
    identity_environment
  );

-- A database guard ensures every writer keeps the canonical workspace aligned
-- with the primary BrokerConnection and prevents mutation of the identity key.
CREATE OR REPLACE FUNCTION public.ttl_broker_account_workspace_guard_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $function$
DECLARE
  v_parent_workspace_id integer;
  v_parent_provider text;
  v_connection_server text;
  v_connection_environment text;
  v_account_environment text;
  v_context_workspace_id integer;
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'canonical_broker_account_record_deletion_prohibited';
  END IF;

  SELECT
    bc.workspace_id,
    lower(btrim(normalize(bc.provider, NFC))),
    lower(btrim(normalize(coalesce(bc.broker_server, ''), NFC))),
    public.ttl_broker_account_normalize_environment_v2(bc.account_environment),
    public.ttl_broker_account_normalize_environment_v2(coalesce(nullif(btrim(NEW.environment), ''), nullif(btrim(bc.account_environment), ''), 'unknown'))
    INTO v_parent_workspace_id, v_parent_provider, v_connection_server,
         v_connection_environment, v_account_environment
  FROM public.broker_connections bc
  WHERE bc.id = NEW.connection_id;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'broker_account_parent_connection_not_visible_or_missing';
  END IF;

  IF NEW.workspace_id IS DISTINCT FROM v_parent_workspace_id THEN
    RAISE EXCEPTION 'broker_account_workspace_must_match_primary_connection';
  END IF;
  IF NEW.identity_provider IS DISTINCT FROM v_parent_provider THEN
    RAISE EXCEPTION 'broker_account_provider_must_match_primary_connection';
  END IF;

  -- A provider-discovered account may supply a more precise server than the
  -- connection metadata. A populated connection server is a consistency check;
  -- an empty connection server is not treated as an identity value.
  IF v_connection_server <> ''
     AND NEW.identity_server IS DISTINCT FROM v_connection_server THEN
    RAISE EXCEPTION 'broker_account_configured_connection_server_mismatch';
  END IF;

  -- The provider account environment is authoritative when present. An explicit
  -- connection environment must agree after distinct LIVE/DEMO/PAPER/SIMULATION normalization;
  -- UNKNOWN connection metadata does not erase provider-discovered classification.
  IF v_connection_environment <> 'unknown'
     AND v_account_environment IS DISTINCT FROM v_connection_environment THEN
    RAISE EXCEPTION 'broker_account_configured_connection_environment_mismatch';
  END IF;
  IF NEW.identity_environment IS DISTINCT FROM v_account_environment THEN
    RAISE EXCEPTION 'broker_account_environment_must_match_provider_discovery';
  END IF;

  IF NEW.identity_provider IS DISTINCT FROM lower(btrim(normalize(NEW.identity_provider, NFC)))
     OR NEW.identity_server IS DISTINCT FROM lower(btrim(normalize(NEW.identity_server, NFC)))
     OR NEW.identity_account_id IS DISTINCT FROM btrim(normalize(NEW.identity_account_id, NFC))
     OR NEW.identity_account_id IS DISTINCT FROM btrim(normalize(NEW.broker_account_id, NFC))
      OR NEW.identity_environment IS DISTINCT FROM public.ttl_broker_account_normalize_environment_v2(NEW.identity_environment) THEN
    RAISE EXCEPTION 'broker_account_identity_fields_must_be_canonical';
  END IF;

  v_context_workspace_id := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
  IF v_context_workspace_id IS NOT NULL
     AND v_parent_workspace_id IS DISTINCT FROM v_context_workspace_id THEN
    RAISE EXCEPTION 'broker_account_workspace_context_mismatch';
  END IF;

  IF TG_OP = 'UPDATE' THEN
    IF NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.connection_id IS DISTINCT FROM OLD.connection_id
       OR NEW.identity_provider IS DISTINCT FROM OLD.identity_provider
       OR NEW.identity_server IS DISTINCT FROM OLD.identity_server
       OR NEW.identity_account_id IS DISTINCT FROM OLD.identity_account_id
       OR NEW.identity_environment IS DISTINCT FROM OLD.identity_environment
       OR NEW.broker_account_id IS DISTINCT FROM OLD.broker_account_id THEN
      RAISE EXCEPTION 'broker_account_canonical_identity_is_immutable';
    END IF;
  END IF;

  RETURN NEW;
END;
$function$;
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgrelid='public.broker_accounts'::regclass
      AND tgname='trg_broker_accounts_workspace_guard_v2'
      AND NOT tgisinternal
  ) THEN
    CREATE TRIGGER trg_broker_accounts_workspace_guard_v2
      BEFORE INSERT OR UPDATE OF connection_id, workspace_id,
        identity_provider, identity_server, identity_account_id,
        identity_environment, broker_account_id
      ON public.broker_accounts
      FOR EACH ROW EXECUTE FUNCTION public.ttl_broker_account_workspace_guard_v2();
  END IF;
END
$$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgrelid='public.broker_accounts'::regclass
      AND tgname='trg_broker_accounts_preserve_delete_v2'
      AND NOT tgisinternal
  ) THEN
    CREATE TRIGGER trg_broker_accounts_preserve_delete_v2
      BEFORE DELETE ON public.broker_accounts
      FOR EACH ROW EXECUTE FUNCTION public.ttl_broker_account_workspace_guard_v2();
  END IF;
END
$$;

CREATE INDEX IF NOT EXISTS ix_broker_accounts_workspace_status_v2
  ON public.broker_accounts (workspace_id, status);

-- One canonical BrokerAccount can be exposed through multiple BrokerConnections.
-- Ended link rows are retained; rediscovery creates a new association row.
CREATE TABLE IF NOT EXISTS public.broker_account_connection_links_v2 (
  id serial PRIMARY KEY,
  broker_account_id integer NOT NULL
    REFERENCES public.broker_accounts(id) ON DELETE RESTRICT,
  connection_id integer NOT NULL
    REFERENCES public.broker_connections(id) ON DELETE RESTRICT,
  linked_at timestamptz NOT NULL DEFAULT now(),
  ended_at timestamptz NULL,
  link_source varchar(48) NOT NULL DEFAULT 'account_discovery',
  CONSTRAINT ck_broker_account_connection_link_period_v2
    CHECK (ended_at IS NULL OR ended_at >= linked_at)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_broker_account_connection_active_v2
  ON public.broker_account_connection_links_v2 (broker_account_id, connection_id)
  WHERE ended_at IS NULL;

CREATE INDEX IF NOT EXISTS ix_broker_account_connection_links_connection_v2
  ON public.broker_account_connection_links_v2 (connection_id, broker_account_id)
  WHERE ended_at IS NULL;

CREATE INDEX IF NOT EXISTS ix_broker_account_connection_links_account_v2
  ON public.broker_account_connection_links_v2 (broker_account_id, connection_id);

-- Link rows are historical records. The only permitted update is a one-way
-- active -> ended transition; identifiers and prior end timestamps are immutable.
CREATE OR REPLACE FUNCTION public.ttl_broker_account_connection_link_guard_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $function$
DECLARE
  v_account_workspace_id integer;
  v_account_provider text;
  v_account_server text;
  v_account_environment text;
  v_connection_workspace_id integer;
  v_connection_provider text;
  v_connection_server text;
  v_connection_environment text;
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'broker_account_connection_link_deletion_prohibited';
  END IF;

  IF TG_OP = 'UPDATE' THEN
    IF OLD.ended_at IS NOT NULL
       OR NEW.ended_at IS NULL
       OR NEW.id IS DISTINCT FROM OLD.id
       OR NEW.broker_account_id IS DISTINCT FROM OLD.broker_account_id
       OR NEW.connection_id IS DISTINCT FROM OLD.connection_id
       OR NEW.linked_at IS DISTINCT FROM OLD.linked_at
       OR NEW.link_source IS DISTINCT FROM OLD.link_source THEN
      RAISE EXCEPTION 'broker_account_connection_link_history_is_immutable';
    END IF;
  END IF;

  SELECT ba.workspace_id, ba.identity_provider, ba.identity_server, ba.identity_environment
    INTO v_account_workspace_id, v_account_provider, v_account_server, v_account_environment
  FROM public.broker_accounts ba
  WHERE ba.id = NEW.broker_account_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'broker_account_connection_link_account_not_visible_or_missing';
  END IF;

  SELECT
    bc.workspace_id,
    lower(btrim(normalize(bc.provider, NFC))),
    lower(btrim(normalize(coalesce(bc.broker_server, ''), NFC))),
    public.ttl_broker_account_normalize_environment_v2(bc.account_environment)
    INTO v_connection_workspace_id, v_connection_provider, v_connection_server, v_connection_environment
  FROM public.broker_connections bc
  WHERE bc.id = NEW.connection_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'broker_account_connection_link_connection_not_visible_or_missing';
  END IF;

  IF v_account_workspace_id IS DISTINCT FROM v_connection_workspace_id THEN
    RAISE EXCEPTION 'broker_account_connection_link_cross_workspace_forbidden';
  END IF;
  IF v_account_provider IS DISTINCT FROM v_connection_provider THEN
    RAISE EXCEPTION 'broker_account_connection_link_provider_mismatch';
  END IF;

  -- The discovery route canonicalizes the server supplied by each provider
  -- response. Validate against connection metadata only when it is populated.
  IF v_connection_server <> '' AND v_account_server IS DISTINCT FROM v_connection_server THEN
    RAISE EXCEPTION 'broker_account_connection_link_server_mismatch';
  END IF;

  -- UNKNOWN on a connection means the connector did not classify the environment;
  -- it is not a conflicting identity. Metered UNKNOWN activation is rejected by
  -- the service boundary. Explicit LIVE/DEMO/PAPER/SIMULATION metadata must agree.
  IF v_connection_environment <> 'unknown'
     AND v_account_environment IS DISTINCT FROM v_connection_environment THEN
    RAISE EXCEPTION 'broker_account_connection_link_environment_mismatch';
  END IF;

  RETURN NEW;
END;
$function$;
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgrelid='public.broker_account_connection_links_v2'::regclass
      AND tgname='trg_broker_account_connection_link_history_guard_v2'
      AND NOT tgisinternal
  ) THEN
    CREATE TRIGGER trg_broker_account_connection_link_history_guard_v2
      BEFORE INSERT OR UPDATE OR DELETE ON public.broker_account_connection_links_v2
      FOR EACH ROW EXECUTE FUNCTION public.ttl_broker_account_connection_link_guard_v2();
  END IF;
END
$$;

-- Preserve the original connection pointer as the first provenance link for every
-- existing account row. INSERT is idempotent and never removes prior link history.
INSERT INTO public.broker_account_connection_links_v2 (
  broker_account_id, connection_id, linked_at, link_source
)
SELECT ba.id, ba.connection_id, now(), 'legacy_primary_connection'
FROM public.broker_accounts ba
WHERE NOT EXISTS (
  SELECT 1
  FROM public.broker_account_connection_links_v2 l
  WHERE l.broker_account_id = ba.id
    AND l.connection_id = ba.connection_id
    AND l.ended_at IS NULL
);

ALTER TABLE public.broker_account_connection_links_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.broker_account_connection_links_v2 FORCE ROW LEVEL SECURITY;
REVOKE ALL PRIVILEGES ON TABLE public.broker_account_connection_links_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.broker_account_connection_links_v2 FROM ttl_app_runtime;

-- Once a connection has ever been linked to a canonical account, its provider
-- and workspace remain identity-stable. A provider or workspace move requires a
-- separately governed reconciliation, never a silent identity rewrite.
CREATE OR REPLACE FUNCTION public.ttl_broker_connection_identity_guard_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $function$
DECLARE
  v_new_provider text;
  v_old_provider text;
  v_new_server text;
  v_old_server text;
  v_new_environment text;
  v_old_environment text;
BEGIN
  v_new_provider := lower(btrim(normalize(NEW.provider, NFC)));
  v_old_provider := lower(btrim(normalize(OLD.provider, NFC)));
  v_new_server := lower(btrim(normalize(coalesce(NEW.broker_server, ''), NFC)));
  v_old_server := lower(btrim(normalize(coalesce(OLD.broker_server, ''), NFC)));
  v_new_environment := public.ttl_broker_account_normalize_environment_v2(NEW.account_environment);
  v_old_environment := public.ttl_broker_account_normalize_environment_v2(OLD.account_environment);

  IF NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
     OR v_new_provider IS DISTINCT FROM v_old_provider
     OR v_new_server IS DISTINCT FROM v_old_server
     OR v_new_environment IS DISTINCT FROM v_old_environment THEN
    IF EXISTS (
      SELECT 1
      FROM public.broker_accounts ba
      LEFT JOIN public.broker_account_connection_links_v2 l
        ON l.broker_account_id = ba.id
      WHERE (ba.connection_id = OLD.id OR l.connection_id = OLD.id)
        AND (
          ba.workspace_id IS DISTINCT FROM NEW.workspace_id
          OR ba.identity_provider IS DISTINCT FROM v_new_provider
          OR (v_new_server <> '' AND ba.identity_server IS DISTINCT FROM v_new_server)
          OR (v_new_environment <> 'unknown' AND ba.identity_environment IS DISTINCT FROM v_new_environment)
        )
    ) THEN
      RAISE EXCEPTION 'broker_connection_provider_workspace_server_or_environment_change_requires_identity_reconciliation';
    END IF;
    IF EXISTS (
      SELECT 1 FROM public.broker_account_connection_links_v2 l
      WHERE l.connection_id = OLD.id
    ) AND (
      (v_old_server <> '' AND v_new_server = '')
      OR (v_old_environment <> 'unknown' AND v_new_environment = 'unknown')
    ) THEN
      RAISE EXCEPTION 'broker_connection_identity_metadata_cannot_be_cleared_after_account_linking';
    END IF;
  END IF;

  RETURN NEW;
END;
$function$;
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgrelid='public.broker_connections'::regclass
      AND tgname='trg_broker_connections_identity_guard_v2'
      AND NOT tgisinternal
  ) THEN
    CREATE TRIGGER trg_broker_connections_identity_guard_v2
      BEFORE UPDATE OF workspace_id, provider, broker_server, account_environment ON public.broker_connections
      FOR EACH ROW EXECUTE FUNCTION public.ttl_broker_connection_identity_guard_v2();
  END IF;
END
$$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname = 'public'
      AND tablename = 'broker_account_connection_links_v2'
      AND policyname = 'ttl_app_runtime_broker_account_links_select_v2'
  ) THEN
    CREATE POLICY ttl_app_runtime_broker_account_links_select_v2
      ON public.broker_account_connection_links_v2
      FOR SELECT TO ttl_app_runtime
      USING (
        EXISTS (
          SELECT 1
          FROM public.broker_accounts ba
          JOIN public.broker_connections bc ON bc.id = broker_account_connection_links_v2.connection_id
          WHERE ba.id = broker_account_connection_links_v2.broker_account_id
            AND ba.workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
            AND bc.workspace_id = ba.workspace_id
        )
      );
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname = 'public'
      AND tablename = 'broker_account_connection_links_v2'
      AND policyname = 'ttl_app_runtime_broker_account_links_insert_v2'
  ) THEN
    CREATE POLICY ttl_app_runtime_broker_account_links_insert_v2
      ON public.broker_account_connection_links_v2
      FOR INSERT TO ttl_app_runtime
      WITH CHECK (
        EXISTS (
          SELECT 1
          FROM public.broker_accounts ba
          JOIN public.broker_connections bc ON bc.id = broker_account_connection_links_v2.connection_id
          WHERE ba.id = broker_account_connection_links_v2.broker_account_id
            AND ba.workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
            AND bc.workspace_id = ba.workspace_id
        )
      );
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname = 'public'
      AND tablename = 'broker_account_connection_links_v2'
      AND policyname = 'ttl_app_runtime_broker_account_links_update_v2'
  ) THEN
    CREATE POLICY ttl_app_runtime_broker_account_links_update_v2
      ON public.broker_account_connection_links_v2
      FOR UPDATE TO ttl_app_runtime
      USING (
        EXISTS (
          SELECT 1
          FROM public.broker_accounts ba
          JOIN public.broker_connections bc ON bc.id = broker_account_connection_links_v2.connection_id
          WHERE ba.id = broker_account_connection_links_v2.broker_account_id
            AND ba.workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
            AND bc.workspace_id = ba.workspace_id
        )
      )
      WITH CHECK (
        EXISTS (
          SELECT 1
          FROM public.broker_accounts ba
          JOIN public.broker_connections bc ON bc.id = broker_account_connection_links_v2.connection_id
          WHERE ba.id = broker_account_connection_links_v2.broker_account_id
            AND ba.workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
            AND bc.workspace_id = ba.workspace_id
        )
      );
  END IF;
END
$$;

-- Least-privilege table grants. Existing RLS policies remain in force.
REVOKE DELETE ON TABLE public.broker_accounts FROM ttl_app_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.broker_accounts TO ttl_app_runtime;

REVOKE DELETE ON TABLE public.broker_connections FROM ttl_app_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.broker_connections TO ttl_app_runtime;

GRANT SELECT ON TABLE public.broker_adapters TO ttl_app_runtime;

GRANT SELECT, INSERT, UPDATE ON TABLE public.broker_account_connection_links_v2 TO ttl_app_runtime;
REVOKE DELETE ON TABLE public.broker_account_connection_links_v2 FROM ttl_app_runtime;
GRANT USAGE, SELECT ON SEQUENCE public.broker_account_connection_links_v2_id_seq TO ttl_app_runtime;

COMMENT ON TABLE public.broker_account_connection_links_v2 IS
  'Append-preserving links from canonical workspace-scoped BrokerAccount rows to one or more BrokerConnections; ended links are retained.';
COMMENT ON COLUMN public.broker_accounts.identity_account_id IS
  'NFC-normalized, trimmed, case-preserving provider-native account identifier used in canonical identity.';

COMMIT;
