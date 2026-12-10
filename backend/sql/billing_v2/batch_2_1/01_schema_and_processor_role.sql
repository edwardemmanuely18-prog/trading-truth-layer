-- TTL Batch 2.1 | Queue leases, idempotency metadata and dedicated processor login
-- Execute once as neondb_owner on production/neondb, after reviewing 00.
-- No commercial data, Paddle secrets, provider customers or grants are created.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '180s';
SET LOCAL search_path TO pg_catalog, public;

DO $ttl_batch_2_1_guard$
DECLARE
  v_table text;
  v_worker_exists boolean;
  v_worker_canlogin boolean;
  v_worker_super boolean;
  v_worker_createdb boolean;
  v_worker_createrole boolean;
  v_worker_inherit boolean;
  v_worker_replication boolean;
  v_worker_bypass boolean;
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'TTL Batch 2.1 requires database neondb and role neondb_owner';
  END IF;
  IF current_setting('server_version_num')::integer < 170000 THEN
    RAISE EXCEPTION 'TTL Batch 2.1 requires PostgreSQL 17 or newer';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolcanlogin
      AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole
      AND NOT rolreplication AND NOT rolbypassrls AND NOT rolinherit
  ) THEN
    RAISE EXCEPTION 'ttl_app_runtime role attributes are unsafe or unexpected';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname='ttl_billing_processor'
      AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb
      AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls
      AND NOT rolinherit
  ) THEN
    RAISE EXCEPTION 'ttl_billing_processor must remain a NOLOGIN, NOINHERIT, NOBYPASSRLS capability role';
  END IF;
  IF pg_has_role('ttl_app_runtime','ttl_billing_processor','MEMBER') THEN
    RAISE EXCEPTION 'ttl_app_runtime must never inherit or become a member of ttl_billing_processor';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_auth_members am
    JOIN pg_roles parent_role ON parent_role.oid=am.roleid
    JOIN pg_roles member_role ON member_role.oid=am.member
    WHERE parent_role.rolname='ttl_billing_processor'
      AND member_role.rolname NOT IN ('neondb_owner','ttl_billing_processor_worker')
  ) THEN
    RAISE EXCEPTION 'Unexpected member already exists in ttl_billing_processor';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_auth_members am
    JOIN pg_roles processor_role ON processor_role.oid=am.member
    WHERE processor_role.rolname='ttl_billing_processor'
  ) THEN
    RAISE EXCEPTION 'ttl_billing_processor must not inherit membership in another role';
  END IF;

  FOREACH v_table IN ARRAY ARRAY[
    'ttl_billing_accounts_v2','ttl_billing_account_workspaces_v2',
    'ttl_paddle_customers_v2','ttl_checkout_attempts_v2',
    'ttl_subscriptions_v2','ttl_billing_transactions_v2',
    'ttl_billing_invoices_v2','ttl_billing_commands_v2',
    'ttl_paddle_webhook_events_v2','ttl_paddle_webhook_attempts_v2',
    'ttl_billing_audit_events_v2','ttl_entitlement_definitions_v2',
    'ttl_plan_entitlement_values_v2','ttl_entitlement_resource_mappings_v2',
    'ttl_entitlement_grants_v2','ttl_entitlement_snapshots_v2'
  ] LOOP
    IF to_regclass('public.' || v_table) IS NULL THEN
      RAISE EXCEPTION 'Required Batch 1.2 table public.% is missing', v_table;
    END IF;
    IF NOT EXISTS (
      SELECT 1 FROM pg_class c
      WHERE c.oid=to_regclass('public.' || v_table)
        AND c.relrowsecurity AND c.relforcerowsecurity
    ) THEN
      RAISE EXCEPTION 'RLS and FORCE RLS must both be enabled on public.%', v_table;
    END IF;
  END LOOP;

  IF to_regprocedure('public.ttl_billing_v2_create_workspace_account()') IS NULL
     OR NOT EXISTS (
       SELECT 1 FROM pg_trigger
       WHERE tgrelid = 'public.workspaces'::regclass
         AND tgname = 'trg_ttl_billing_v2_workspace_account'
         AND NOT tgisinternal
     ) THEN
    RAISE EXCEPTION 'Batch 2.0 workspace billing-account bootstrap must complete before Batch 2.1';
  END IF;
  IF EXISTS (
    SELECT 1
    FROM public.workspaces w
    WHERE NOT EXISTS (
      SELECT 1
      FROM public.ttl_billing_account_workspaces_v2 m
      JOIN public.ttl_billing_accounts_v2 a ON a.billing_account_id = m.billing_account_id
      WHERE m.workspace_id = w.id
        AND m.mapping_status = 'active'
        AND m.effective_from <= now()
        AND (m.effective_until IS NULL OR m.effective_until > now())
        AND a.account_status = 'active'
    )
  ) THEN
    RAISE EXCEPTION 'Batch 2.0 bootstrap incomplete: every workspace must have an effective active billing account mapping';
  END IF;
  IF EXISTS (
    SELECT 1 FROM public.ttl_entitlement_grants_v2
    WHERE grant_source='plan_subscription' AND source_reference IS NOT NULL
    GROUP BY workspace_id, entitlement_key, grant_source, source_reference
    HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION 'Duplicate subscription entitlement grants exist; reconcile before creating the unique index';
  END IF;

  SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_billing_processor_worker')
    INTO v_worker_exists;
  IF v_worker_exists THEN
    SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole,
           rolinherit, rolreplication, rolbypassrls
    INTO v_worker_canlogin, v_worker_super, v_worker_createdb, v_worker_createrole,
         v_worker_inherit, v_worker_replication, v_worker_bypass
    FROM pg_roles WHERE rolname='ttl_billing_processor_worker';
    IF NOT v_worker_canlogin OR v_worker_super OR v_worker_createdb
       OR v_worker_createrole OR NOT v_worker_inherit OR v_worker_replication
       OR v_worker_bypass THEN
      RAISE EXCEPTION 'Existing ttl_billing_processor_worker role has unsafe attributes; do not auto-correct it';
    END IF;
    IF EXISTS (
      SELECT 1 FROM pg_auth_members am
      JOIN pg_roles parent_role ON parent_role.oid=am.roleid
      JOIN pg_roles member_role ON member_role.oid=am.member
      WHERE member_role.rolname='ttl_billing_processor_worker'
        AND parent_role.rolname <> 'ttl_billing_processor'
    ) THEN
      RAISE EXCEPTION 'Existing billing processor worker is a member of an unexpected role';
    END IF;
    IF EXISTS (
      SELECT 1 FROM pg_auth_members am
      JOIN pg_roles parent_role ON parent_role.oid=am.roleid
      JOIN pg_roles member_role ON member_role.oid=am.member
      WHERE member_role.rolname='ttl_billing_processor_worker'
        AND parent_role.rolname='ttl_billing_processor'
        AND am.admin_option
    ) THEN
      RAISE EXCEPTION 'Existing billing processor worker membership has ADMIN OPTION; revoke and review it manually before migration';
    END IF;
  END IF;
END
$ttl_batch_2_1_guard$;

ALTER TABLE public.ttl_checkout_attempts_v2
  ADD COLUMN IF NOT EXISTS processor_status text NOT NULL DEFAULT 'queued',
  ADD COLUMN IF NOT EXISTS processor_attempts integer NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS processor_next_attempt_at timestamptz,
  ADD COLUMN IF NOT EXISTS processor_lease_owner text,
  ADD COLUMN IF NOT EXISTS processor_lease_token uuid,
  ADD COLUMN IF NOT EXISTS processor_lease_expires_at timestamptz,
  ADD COLUMN IF NOT EXISTS provider_request_started_at timestamptz,
  ADD COLUMN IF NOT EXISTS last_processor_error_code text;

ALTER TABLE public.ttl_billing_accounts_v2
  ADD COLUMN IF NOT EXISTS paddle_customer_create_started_at timestamptz;

ALTER TABLE public.ttl_billing_commands_v2
  ADD COLUMN IF NOT EXISTS processor_status text NOT NULL DEFAULT 'queued',
  ADD COLUMN IF NOT EXISTS processor_attempts integer NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS processor_next_attempt_at timestamptz,
  ADD COLUMN IF NOT EXISTS processor_lease_owner text,
  ADD COLUMN IF NOT EXISTS processor_lease_token uuid,
  ADD COLUMN IF NOT EXISTS processor_lease_expires_at timestamptz,
  ADD COLUMN IF NOT EXISTS last_processor_error_code text;

DO $ttl_batch_2_1_constraints$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_ttl_checkout_processor_status_v21' AND conrelid='public.ttl_checkout_attempts_v2'::regclass) THEN
    ALTER TABLE public.ttl_checkout_attempts_v2
      ADD CONSTRAINT ck_ttl_checkout_processor_status_v21
      CHECK (processor_status IN ('queued','processing','completed','retry','review_required','failed'));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_ttl_checkout_processor_attempts_v21' AND conrelid='public.ttl_checkout_attempts_v2'::regclass) THEN
    ALTER TABLE public.ttl_checkout_attempts_v2
      ADD CONSTRAINT ck_ttl_checkout_processor_attempts_v21 CHECK (processor_attempts >= 0);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_ttl_commands_processor_status_v21' AND conrelid='public.ttl_billing_commands_v2'::regclass) THEN
    ALTER TABLE public.ttl_billing_commands_v2
      ADD CONSTRAINT ck_ttl_commands_processor_status_v21
      CHECK (processor_status IN ('queued','processing','completed','retry','review_required','failed'));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_ttl_commands_processor_attempts_v21' AND conrelid='public.ttl_billing_commands_v2'::regclass) THEN
    ALTER TABLE public.ttl_billing_commands_v2
      ADD CONSTRAINT ck_ttl_commands_processor_attempts_v21 CHECK (processor_attempts >= 0);
  END IF;
END
$ttl_batch_2_1_constraints$;

CREATE INDEX IF NOT EXISTS ix_ttl_checkout_processor_queue_v21
  ON public.ttl_checkout_attempts_v2 (processor_status, processor_next_attempt_at, created_at)
  WHERE checkout_status='created';
CREATE INDEX IF NOT EXISTS ix_ttl_checkout_processor_lease_v21
  ON public.ttl_checkout_attempts_v2 (processor_lease_expires_at)
  WHERE processor_status='processing';
CREATE INDEX IF NOT EXISTS ix_ttl_commands_processor_queue_v21
  ON public.ttl_billing_commands_v2 (processor_status, processor_next_attempt_at, requested_at)
  WHERE command_status IN ('requested','processing');
CREATE INDEX IF NOT EXISTS ix_ttl_commands_processor_lease_v21
  ON public.ttl_billing_commands_v2 (processor_lease_expires_at)
  WHERE processor_status='processing';
CREATE UNIQUE INDEX IF NOT EXISTS uq_ttl_plan_subscription_entitlement_grant_v21
  ON public.ttl_entitlement_grants_v2
     (workspace_id, entitlement_key, grant_source, source_reference)
  WHERE grant_source='plan_subscription' AND source_reference IS NOT NULL;

DO $ttl_batch_2_1_worker_role$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_billing_processor_worker') THEN
    EXECUTE 'CREATE ROLE ttl_billing_processor_worker LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 3';
  END IF;
END
$ttl_batch_2_1_worker_role$;

-- PostgreSQL 17 membership options are explicit: inherit the capability and
-- permit SET ROLE for operator diagnostics. No ADMIN option is granted here.
GRANT ttl_billing_processor TO ttl_billing_processor_worker
  WITH INHERIT TRUE, SET TRUE;
ALTER ROLE ttl_billing_processor_worker SET search_path = pg_catalog, public;
ALTER ROLE ttl_billing_processor_worker SET statement_timeout = '30s';

DO $ttl_batch_2_1_final_guard$
BEGIN
  IF pg_has_role('ttl_app_runtime','ttl_billing_processor','MEMBER') THEN
    RAISE EXCEPTION 'Post-migration assertion failed: ttl_app_runtime acquired processor membership';
  END IF;
  IF has_table_privilege('ttl_app_runtime','public.ttl_billing_accounts_v2','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_paddle_customers_v2','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_subscriptions_v2','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_billing_transactions_v2','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_entitlement_grants_v2','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_entitlement_snapshots_v2','INSERT') THEN
    RAISE EXCEPTION 'Post-migration assertion failed: API runtime has authoritative billing/entitlement write privileges';
  END IF;
  IF NOT pg_has_role('ttl_billing_processor_worker','ttl_billing_processor','USAGE') THEN
    RAISE EXCEPTION 'Post-migration assertion failed: worker does not inherit processor capabilities';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname='ttl_billing_processor_worker'
      AND (NOT rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR NOT rolinherit)
  ) THEN
    RAISE EXCEPTION 'Post-migration assertion failed: processor worker role is unsafe';
  END IF;
END
$ttl_batch_2_1_final_guard$;

COMMIT;
