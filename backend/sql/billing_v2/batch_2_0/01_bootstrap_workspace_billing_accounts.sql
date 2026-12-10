-- TTL Billing V2 | Batch 2.0 | Workspace Billing Account bootstrap
-- Run once as neondb_owner on production/neondb AFTER reviewing script 00.
-- Creates one workspace-type billing account for each existing workspace and
-- installs a SECURITY DEFINER trigger for future workspace creation.
-- Does NOT create Paddle customers, subscriptions, prices, payment records,
-- entitlement grants or effective entitlement snapshots.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '180s';
SET LOCAL search_path TO pg_catalog, public;

DO $ttl_billing_v2_bootstrap_guard$
DECLARE
  v_required text[] := ARRAY[
    'workspaces','ttl_billing_accounts_v2','ttl_billing_account_workspaces_v2','ttl_billing_audit_events_v2'
  ];
  v_table text;
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'TTL Billing V2 bootstrap requires database neondb and role neondb_owner';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolcanlogin
      AND NOT rolsuper AND NOT rolbypassrls AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolinherit
  ) THEN
    RAISE EXCEPTION 'ttl_app_runtime attributes are unsafe or unexpected';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname='ttl_billing_processor' AND NOT rolcanlogin
      AND NOT rolsuper AND NOT rolbypassrls AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolinherit
  ) THEN
    RAISE EXCEPTION 'ttl_billing_processor missing or unsafe';
  END IF;
  IF pg_has_role('ttl_app_runtime', 'ttl_billing_processor', 'MEMBER') THEN
    RAISE EXCEPTION 'ttl_app_runtime must not be a member of ttl_billing_processor';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_auth_members am
    JOIN pg_roles processor ON processor.oid=am.roleid
    JOIN pg_roles member ON member.oid=am.member
    WHERE processor.rolname='ttl_billing_processor'
      AND member.rolname <> current_user
  ) THEN
    RAISE EXCEPTION 'ttl_billing_processor has an unexpected member';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_auth_members am
    JOIN pg_roles processor ON processor.oid=am.member
    WHERE processor.rolname='ttl_billing_processor'
  ) THEN
    RAISE EXCEPTION 'ttl_billing_processor must not inherit membership in another role';
  END IF;
  FOREACH v_table IN ARRAY v_required LOOP
    IF to_regclass('public.' || v_table) IS NULL THEN
      RAISE EXCEPTION 'Required Batch 1.2 table public.% is missing', v_table;
    END IF;
  END LOOP;
  IF EXISTS (
    SELECT 1 FROM public.ttl_billing_account_workspaces_v2
    WHERE mapping_status='active' AND effective_until IS NOT NULL AND effective_until <= now()
  ) THEN
    RAISE EXCEPTION 'Expired rows still marked active exist; reconcile them before bootstrap';
  END IF;
  IF EXISTS (
    SELECT 1 FROM public.ttl_billing_account_workspaces_v2
    WHERE mapping_status='active' AND effective_from > now()
  ) THEN
    RAISE EXCEPTION 'Future-dated rows marked active exist; reconcile them before bootstrap';
  END IF;
  IF EXISTS (
    SELECT 1
    FROM public.ttl_billing_account_workspaces_v2 m
    JOIN public.ttl_billing_accounts_v2 ba ON ba.billing_account_id=m.billing_account_id
    WHERE m.mapping_status='active'
      AND m.effective_from <= now()
      AND (m.effective_until IS NULL OR m.effective_until > now())
      AND ba.account_status <> 'active'
  ) THEN
    RAISE EXCEPTION 'An effective active workspace mapping points to a non-active billing account';
  END IF;
  IF EXISTS (
    SELECT 1 FROM public.ttl_billing_accounts_v2 ba
    WHERE NOT EXISTS (
      SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
      WHERE m.billing_account_id=ba.billing_account_id
    )
  ) THEN
    RAISE EXCEPTION 'Orphan Billing V2 accounts exist; manual reconciliation is required';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public'
      AND tablename IN ('ttl_billing_accounts_v2','ttl_billing_account_workspaces_v2','ttl_billing_audit_events_v2')
      AND cmd IN ('ALL','INSERT')
      AND (roles::text ILIKE '%public%' OR roles::text ILIKE '%ttl_app_runtime%')
  ) THEN
    RAISE EXCEPTION 'Unexpected PUBLIC or ttl_app_runtime INSERT/ALL policy exists on Billing V2 bootstrap tables';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public'
      AND tablename IN ('ttl_billing_accounts_v2','ttl_billing_account_workspaces_v2','ttl_billing_audit_events_v2')
      AND policyname='ttl_neondb_owner_insert_v2'
      AND (cmd <> 'INSERT' OR roles::text <> '{neondb_owner}')
  ) THEN
    RAISE EXCEPTION 'Existing ttl_neondb_owner_insert_v2 policy has unexpected command or role scope';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgrelid='public.workspaces'::regclass
      AND NOT tgisinternal
      AND tgname='trg_ttl_billing_v2_workspace_account'
      AND (
        to_regprocedure('public.ttl_billing_v2_create_workspace_account()') IS NULL
        OR tgfoid <> to_regprocedure('public.ttl_billing_v2_create_workspace_account()')
      )
  ) THEN
    RAISE EXCEPTION 'Existing workspace billing trigger name is owned by an unexpected function';
  END IF;
END
$ttl_billing_v2_bootstrap_guard$;

-- Prevent concurrent workspace creation or mapping changes during the one-time backfill.
LOCK TABLE public.workspaces IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE public.ttl_billing_account_workspaces_v2 IN SHARE ROW EXCLUSIVE MODE;

-- The owner-only INSERT policies are deliberately limited to the three rows
-- written by this bootstrap function/script. No application or processor role
-- receives these policies from this migration.
DO $ttl_owner_insert_policies$
DECLARE
  v_table text;
BEGIN
  FOREACH v_table IN ARRAY ARRAY[
    'ttl_billing_accounts_v2','ttl_billing_account_workspaces_v2','ttl_billing_audit_events_v2'
  ] LOOP
    IF NOT EXISTS (
      SELECT 1 FROM pg_policies
      WHERE schemaname='public' AND tablename=v_table
        AND policyname='ttl_neondb_owner_insert_v2' AND cmd='INSERT'
    ) THEN
      EXECUTE format(
        'CREATE POLICY ttl_neondb_owner_insert_v2 ON public.%I FOR INSERT TO neondb_owner WITH CHECK (true)',
        v_table
      );
    END IF;
  END LOOP;
END
$ttl_owner_insert_policies$;

CREATE OR REPLACE FUNCTION public.ttl_billing_v2_create_workspace_account()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ttl_workspace_account_trigger$
DECLARE
  v_billing_account_id uuid;
  v_label text;
BEGIN
  -- Idempotent under a retried caller transaction. A workspace must have at
  -- most one current active billing-account mapping (enforced by Batch 1.2 index).
  SELECT m.billing_account_id INTO v_billing_account_id
  FROM public.ttl_billing_account_workspaces_v2 m
  WHERE m.workspace_id = NEW.id
    AND m.mapping_status = 'active'
    AND m.effective_from <= now()
    AND (m.effective_until IS NULL OR m.effective_until > now())
  ORDER BY m.effective_from DESC
  LIMIT 1;

  IF v_billing_account_id IS NOT NULL THEN
    RETURN NEW;
  END IF;

  v_label := COALESCE(NULLIF(btrim(NEW.name), ''), 'Workspace ' || NEW.id::text);
  INSERT INTO public.ttl_billing_accounts_v2 (account_type, account_label, account_status)
  VALUES ('workspace', v_label, 'active')
  RETURNING billing_account_id INTO v_billing_account_id;

  INSERT INTO public.ttl_billing_account_workspaces_v2 (
    billing_account_id, workspace_id, mapping_status, effective_from
  ) VALUES (v_billing_account_id, NEW.id, 'active', now());

  INSERT INTO public.ttl_billing_audit_events_v2 (
    billing_account_id, workspace_id, actor_user_id, event_key, event_source, event_details
  ) VALUES (
    v_billing_account_id, NEW.id, NULL, 'workspace_billing_account_created', 'system',
    jsonb_build_object('provisioning_source', 'workspace_insert_trigger', 'account_type', 'workspace')
  );

  RETURN NEW;
END
$ttl_workspace_account_trigger$;

REVOKE ALL ON FUNCTION public.ttl_billing_v2_create_workspace_account() FROM PUBLIC;
DROP TRIGGER IF EXISTS trg_ttl_billing_v2_workspace_account ON public.workspaces;
CREATE TRIGGER trg_ttl_billing_v2_workspace_account
AFTER INSERT ON public.workspaces
FOR EACH ROW
EXECUTE FUNCTION public.ttl_billing_v2_create_workspace_account();

-- Backfill existing workspaces. Existing active mappings are preserved.
DO $ttl_billing_v2_backfill$
DECLARE
  v_workspace record;
  v_billing_account_id uuid;
BEGIN
  FOR v_workspace IN
    SELECT w.id, w.name
    FROM public.workspaces w
    ORDER BY w.id
  LOOP
    SELECT m.billing_account_id INTO v_billing_account_id
    FROM public.ttl_billing_account_workspaces_v2 m
    WHERE m.workspace_id = v_workspace.id
      AND m.mapping_status = 'active'
      AND m.effective_from <= now()
      AND (m.effective_until IS NULL OR m.effective_until > now())
    ORDER BY m.effective_from DESC
    LIMIT 1;

    IF v_billing_account_id IS NOT NULL THEN
      CONTINUE;
    END IF;

    INSERT INTO public.ttl_billing_accounts_v2 (account_type, account_label, account_status)
    VALUES (
      'workspace',
      COALESCE(NULLIF(btrim(v_workspace.name), ''), 'Workspace ' || v_workspace.id::text),
      'active'
    )
    RETURNING billing_account_id INTO v_billing_account_id;

    INSERT INTO public.ttl_billing_account_workspaces_v2 (
      billing_account_id, workspace_id, mapping_status, effective_from
    ) VALUES (v_billing_account_id, v_workspace.id, 'active', now());

    INSERT INTO public.ttl_billing_audit_events_v2 (
      billing_account_id, workspace_id, actor_user_id, event_key, event_source, event_details
    ) VALUES (
      v_billing_account_id, v_workspace.id, NULL, 'workspace_billing_account_bootstrapped', 'migration',
      jsonb_build_object('migration', 'TTL_BATCH_2_0', 'account_type', 'workspace')
    );
  END LOOP;
END
$ttl_billing_v2_backfill$;

-- Final in-transaction safety assertion.
DO $ttl_billing_v2_bootstrap_assert$
BEGIN
  IF EXISTS (
    SELECT 1 FROM public.workspaces w
    WHERE NOT EXISTS (
      SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
      JOIN public.ttl_billing_accounts_v2 ba ON ba.billing_account_id=m.billing_account_id
      WHERE m.workspace_id=w.id AND m.mapping_status='active'
        AND m.effective_from <= now() AND (m.effective_until IS NULL OR m.effective_until > now())
        AND ba.account_status='active'
    )
  ) THEN
    RAISE EXCEPTION 'Billing V2 bootstrap did not produce one active account mapping for every workspace';
  END IF;
  IF EXISTS (
    SELECT workspace_id FROM public.ttl_billing_account_workspaces_v2
    WHERE mapping_status='active' GROUP BY workspace_id HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION 'More than one active billing-account mapping exists for a workspace';
  END IF;
END
$ttl_billing_v2_bootstrap_assert$;

COMMIT;
