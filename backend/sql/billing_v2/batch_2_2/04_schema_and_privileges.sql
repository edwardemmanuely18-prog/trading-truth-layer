-- TTL V2 | Batch 2.2 Entitlements & Usage Enforcement
-- Transactional schema extension. Run only after price correction and clean 03_preflight_read_only.sql.
-- Does not approve plan values, activate definitions, create grants, publish products or set secrets/flags.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '180s';
SET LOCAL search_path TO public;

DO $ttl_entitlements_v22_guard$
DECLARE
  v_workspaces integer;
  v_accounts integer;
  v_mapped integer;
  v_effective_mapping_rows integer;
  v_ambiguous_workspaces integer;
  v_orphan_accounts integer;
  v_price_rows integer;
  v_correct_prices integer;
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'TTL Batch 2.2 requires production neondb as neondb_owner';
  END IF;
  IF NOT pg_has_role(current_user, 'neon_superuser', 'MEMBER') THEN
    RAISE EXCEPTION 'TTL Batch 2.2 executor is not an authorized Neon administrative member';
  END IF;
  IF to_regclass('public.ttl_entitlement_definitions_v2') IS NULL
     OR to_regclass('public.ttl_entitlement_grants_v2') IS NULL
     OR to_regclass('public.ttl_entitlement_snapshots_v2') IS NULL
     OR to_regclass('public.ttl_usage_events_v2') IS NULL
     OR to_regclass('public.ttl_usage_reservations_v2') IS NULL
     OR to_regclass('public.ttl_usage_aggregates_v2') IS NULL THEN
    RAISE EXCEPTION 'TTL Batch 2.2 requires the Batch 1.2 entitlement and usage tables';
  END IF;
  IF to_regprocedure('public.ttl_billing_v2_create_workspace_account()') IS NULL
     OR NOT EXISTS (
       SELECT 1 FROM pg_trigger
       WHERE tgrelid='public.workspaces'::regclass AND NOT tgisinternal
         AND tgname='trg_ttl_billing_v2_workspace_account'
         AND tgfoid=to_regprocedure('public.ttl_billing_v2_create_workspace_account()')
     ) THEN
    RAISE EXCEPTION 'Batch 2.0 workspace billing-account trigger is missing';
  END IF;

  SELECT count(*) INTO v_workspaces FROM public.workspaces;
  SELECT count(*) INTO v_accounts FROM public.ttl_billing_accounts_v2;
  SELECT count(*) INTO v_mapped
  FROM public.workspaces w
  WHERE EXISTS (
    SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
    JOIN public.ttl_billing_accounts_v2 a ON a.billing_account_id=m.billing_account_id
    WHERE m.workspace_id=w.id AND m.mapping_status='active'
      AND m.effective_from<=now() AND (m.effective_until IS NULL OR m.effective_until>now())
      AND a.account_status='active'
  );
  SELECT count(*) INTO v_effective_mapping_rows
  FROM public.ttl_billing_account_workspaces_v2 m
  WHERE m.mapping_status='active'
    AND m.effective_from<=now()
    AND (m.effective_until IS NULL OR m.effective_until>now());
  SELECT count(*) INTO v_ambiguous_workspaces
  FROM (
    SELECT m.workspace_id
    FROM public.ttl_billing_account_workspaces_v2 m
    WHERE m.mapping_status='active'
      AND m.effective_from<=now()
      AND (m.effective_until IS NULL OR m.effective_until>now())
    GROUP BY m.workspace_id
    HAVING count(*) <> 1
  ) ambiguous;
  SELECT count(*) INTO v_orphan_accounts
  FROM public.ttl_billing_accounts_v2 a
  WHERE a.account_status='active' AND NOT EXISTS (
    SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
    WHERE m.billing_account_id=a.billing_account_id
      AND m.mapping_status='active'
      AND m.effective_from<=now()
      AND (m.effective_until IS NULL OR m.effective_until>now())
  );
  IF v_workspaces <> v_mapped
     OR v_effective_mapping_rows <> v_workspaces
     OR v_ambiguous_workspaces <> 0 OR v_orphan_accounts <> 0 THEN
    RAISE EXCEPTION 'Batch 2.0 bootstrap invariant failed: workspaces %, accounts %, effective mapped workspaces %, effective mapping rows %, ambiguous workspaces %, orphan accounts %',
      v_workspaces, v_accounts, v_mapped, v_effective_mapping_rows, v_ambiguous_workspaces, v_orphan_accounts;
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname='ttl_app_runtime' AND rolcanlogin AND NOT rolsuper
      AND NOT rolbypassrls AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolinherit
  ) THEN
    RAISE EXCEPTION 'ttl_app_runtime role attributes drifted';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname='ttl_billing_processor' AND NOT rolcanlogin
      AND NOT rolsuper AND NOT rolbypassrls AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolinherit
  ) THEN
    RAISE EXCEPTION 'ttl_billing_processor capability role is missing or unsafe';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname='ttl_billing_processor_worker' AND rolcanlogin
      AND NOT rolsuper AND NOT rolbypassrls AND NOT rolcreatedb AND NOT rolcreaterole AND rolinherit
  ) THEN
    RAISE EXCEPTION 'ttl_billing_processor_worker login is missing or unsafe';
  END IF;
  IF pg_has_role('ttl_app_runtime','ttl_billing_processor','MEMBER') THEN
    RAISE EXCEPTION 'ttl_app_runtime must not inherit or set the billing processor capability';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_auth_members am
    JOIN pg_roles member ON member.oid=am.member
    JOIN pg_roles granted ON granted.oid=am.roleid
    WHERE member.rolname='ttl_billing_processor_worker'
      AND granted.rolname='ttl_billing_processor'
      AND am.inherit_option AND am.set_option AND NOT am.admin_option
  ) THEN
    RAISE EXCEPTION 'worker must inherit and be able to SET ROLE ttl_billing_processor without ADMIN OPTION';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_auth_members am
    JOIN pg_roles member ON member.oid=am.member
    JOIN pg_roles granted ON granted.oid=am.roleid
    WHERE granted.rolname='ttl_billing_processor'
      AND member.rolname NOT IN ('neondb_owner','ttl_billing_processor_worker')
  ) THEN
    RAISE EXCEPTION 'Unexpected member of ttl_billing_processor exists';
  END IF;

  SELECT count(*) INTO v_price_rows
  FROM public.ttl_products_v2 prod
  JOIN public.ttl_plan_versions_v2 p ON p.product_key=prod.product_key
  JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
  WHERE prod.product_key='ttl_platform' AND p.version_number=1
    AND p.plan_key IN ('sandbox','professional','firm','institutional');
  SELECT count(*) INTO v_correct_prices
  FROM public.ttl_products_v2 prod
  JOIN public.ttl_plan_versions_v2 p ON p.product_key=prod.product_key
  JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
  WHERE prod.product_key='ttl_platform' AND p.version_number=1
    AND p.plan_key IN ('sandbox','professional','firm','institutional')
    AND prod.lifecycle_status='draft' AND p.lifecycle_status='draft'
    AND pr.lifecycle_status='draft' AND pr.currency='USD' AND pr.paddle_price_id IS NULL
    AND (
      (p.plan_key='sandbox' AND pr.amount_minor=0)
      OR (p.plan_key='professional' AND pr.amount_minor=CASE pr.billing_interval WHEN 'month' THEN 4900 ELSE 49000 END)
      OR (p.plan_key='firm' AND pr.amount_minor=CASE pr.billing_interval WHEN 'month' THEN 24900 ELSE 249000 END)
      OR (p.plan_key='institutional' AND pr.amount_minor=CASE pr.billing_interval WHEN 'month' THEN 99900 ELSE 999000 END)
    );
  IF v_price_rows <> 8 OR v_correct_prices <> 8 THEN
    RAISE EXCEPTION 'Draft catalogue price correction not complete: expected 8 rows, observed %, matching requested matrix %', v_price_rows, v_correct_prices;
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_class c
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public'
      AND c.relname IN ('ttl_entitlement_definitions_v2','ttl_usage_reservations_v2')
      AND c.relkind IN ('r','p')
      AND c.relrowsecurity IS DISTINCT FROM true
  ) THEN
    RAISE EXCEPTION 'Required RLS baseline is not enabled';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_class c
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public'
      AND c.relname IN ('ttl_entitlement_definitions_v2','ttl_usage_reservations_v2')
      AND c.relkind IN ('r','p')
      AND c.relforcerowsecurity IS DISTINCT FROM true
  ) THEN
    RAISE EXCEPTION 'Required FORCE RLS baseline is not enabled';
  END IF;

  IF to_regprocedure('public.ttl_entitlements_v22_count_account_workspaces()') IS NOT NULL THEN
    RAISE EXCEPTION 'Batch 2.2 account workspace-count function already exists; inspect before continuing';
  END IF;
  IF to_regprocedure('public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid)') IS NOT NULL THEN
    RAISE EXCEPTION 'Batch 2.2 account workspace-reservation function already exists; inspect before continuing';
  END IF;
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='ttl_entitlement_definitions_v2'
      AND column_name='quota_window'
  ) OR EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='ttl_usage_reservations_v2'
      AND column_name IN ('billing_account_id','operation_key','operation_reference','reservation_metadata','committed_event_id')
  ) THEN
    RAISE EXCEPTION 'Batch 2.2 extension columns already exist; inspect previous installation before applying';
  END IF;
END
$ttl_entitlements_v22_guard$;

ALTER TABLE public.ttl_entitlement_definitions_v2
  ADD COLUMN quota_window text;

-- Every existing quota definition receives an explicit window classification.
-- Unsupported resource counters remain capacity-shaped but have no adapter and fail closed at runtime.
UPDATE public.ttl_entitlement_definitions_v2
SET quota_window = CASE
  WHEN entitlement_type <> 'quota' THEN NULL
  WHEN entitlement_key = 'quota.storage.bytes' THEN 'gauge'
  WHEN entitlement_key LIKE '%.monthly' THEN 'billing_period'
  ELSE 'capacity'
END;

ALTER TABLE public.ttl_entitlement_definitions_v2
  ADD CONSTRAINT ck_ttl_entitlement_quota_window_v22 CHECK (
    (entitlement_type = 'quota' AND quota_window IS NOT NULL AND quota_window IN ('billing_period','gauge','capacity','unsupported'))
    OR (entitlement_type <> 'quota' AND quota_window IS NULL)
  );
COMMENT ON COLUMN public.ttl_entitlement_definitions_v2.quota_window IS
  'Batch 2.2 enforcement window: billing_period follows Paddle subscription period; gauge is cumulative; capacity is a live authoritative resource count; unsupported fails closed.';

ALTER TABLE public.ttl_usage_reservations_v2
  ADD COLUMN billing_account_id uuid,
  ADD COLUMN operation_key text NOT NULL DEFAULT 'legacy.unspecified',
  ADD COLUMN operation_reference text,
  ADD COLUMN reservation_metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  ADD COLUMN committed_event_id uuid;

ALTER TABLE public.ttl_usage_reservations_v2
  ADD CONSTRAINT fk_ttl_usage_reservation_billing_account_v22
    FOREIGN KEY (billing_account_id)
    REFERENCES public.ttl_billing_accounts_v2(billing_account_id) ON DELETE RESTRICT,
  ADD CONSTRAINT fk_ttl_usage_reservation_committed_event_v22
    FOREIGN KEY (committed_event_id)
    REFERENCES public.ttl_usage_events_v2(usage_event_id) ON DELETE RESTRICT,
  ADD CONSTRAINT ck_ttl_usage_reservation_operation_key_v22
    CHECK (length(btrim(operation_key)) BETWEEN 1 AND 128),
  ADD CONSTRAINT ck_ttl_usage_reservation_metadata_object_v22
    CHECK (jsonb_typeof(reservation_metadata) = 'object'),
  ADD CONSTRAINT ck_ttl_usage_reservation_operation_reference_v22
    CHECK (operation_reference IS NULL OR length(operation_reference) <= 200);

COMMENT ON COLUMN public.ttl_usage_reservations_v2.billing_account_id IS
  'Billing-account provenance captured when the workspace quota reservation was created.';
COMMENT ON COLUMN public.ttl_usage_reservations_v2.operation_key IS
  'Canonical TTL operation identifier consuming or reserving quota.';
COMMENT ON COLUMN public.ttl_usage_reservations_v2.operation_reference IS
  'Domain-owned operation/resource reference; not an authorization token.';
COMMENT ON COLUMN public.ttl_usage_reservations_v2.reservation_metadata IS
  'Non-secret audit metadata for reservation actor and entitlement provenance.';
COMMENT ON COLUMN public.ttl_usage_reservations_v2.committed_event_id IS
  'Usage ledger event linked to a metered reservation commit; capacity reservations may leave this NULL.';

-- A workspace-scoped count adapter for account-level workspace quotas. The
-- function accepts no workspace/account argument: it derives scope from the
-- verified request GUCs and rechecks an active membership before returning a
-- single aggregate count. It returns no account identifier or cross-tenant rows.
CREATE FUNCTION public.ttl_entitlements_v22_count_account_workspaces()
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $ttl_count_workspaces$
DECLARE
  v_workspace_id integer;
  v_user_id integer;
  v_billing_account_id uuid;
  v_account_status text;
  v_workspace_count bigint;
  v_mapping_count integer;
BEGIN
  v_workspace_id := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
  v_user_id := NULLIF(current_setting('ttl.user_id', true), '')::integer;
  IF v_workspace_id IS NULL OR v_user_id IS NULL THEN
    RAISE EXCEPTION 'verified workspace context is required' USING ERRCODE='42501';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.workspace_memberships wm
    WHERE wm.workspace_id=v_workspace_id
      AND wm.user_id=v_user_id
      AND wm.membership_status='active'
  ) THEN
    RAISE EXCEPTION 'active workspace membership is required' USING ERRCODE='42501';
  END IF;
  SELECT count(*)::integer
  INTO v_mapping_count
  FROM public.ttl_billing_account_workspaces_v2 m
  WHERE m.workspace_id=v_workspace_id
    AND m.mapping_status='active'
    AND m.effective_from<=now()
    AND (m.effective_until IS NULL OR m.effective_until>now());
  IF v_mapping_count <> 1 THEN
    RAISE EXCEPTION 'exactly one active billing account mapping is required' USING ERRCODE='42501';
  END IF;
  SELECT m.billing_account_id, a.account_status
  INTO v_billing_account_id, v_account_status
  FROM public.ttl_billing_account_workspaces_v2 m
  JOIN public.ttl_billing_accounts_v2 a ON a.billing_account_id=m.billing_account_id
  WHERE m.workspace_id=v_workspace_id AND m.mapping_status='active'
    AND m.effective_from<=now()
    AND (m.effective_until IS NULL OR m.effective_until>now());
  IF v_billing_account_id IS NULL OR v_account_status <> 'active' THEN
    RAISE EXCEPTION 'active billing account mapping to an active account is required' USING ERRCODE='42501';
  END IF;
  SELECT count(DISTINCT m.workspace_id)::bigint INTO v_workspace_count
  FROM public.ttl_billing_account_workspaces_v2 m
  JOIN public.ttl_billing_accounts_v2 a
    ON a.billing_account_id=m.billing_account_id
   AND a.account_status='active'
  WHERE m.billing_account_id=v_billing_account_id
    AND m.mapping_status='active'
    AND m.effective_from<=now()
    AND (m.effective_until IS NULL OR m.effective_until>now());
  RETURN v_workspace_count;
END
$ttl_count_workspaces$;
REVOKE ALL ON FUNCTION public.ttl_entitlements_v22_count_account_workspaces() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_entitlements_v22_count_account_workspaces() TO ttl_app_runtime;

-- Runtime RLS intentionally hides sibling-workspace reservation rows. This
-- second narrow aggregate lets the shared billing-account workspace quota
-- include active reservations from every workspace mapped to the same account.
-- It accepts only an optional reservation UUID to exclude during commit; the
-- account and workspace scope are derived from verified transaction GUCs.
CREATE FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations(
  p_exclude_reservation_id uuid
) RETURNS numeric
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $ttl_sum_account_workspace_reservations$
DECLARE
  v_workspace_id integer;
  v_user_id integer;
  v_billing_account_id uuid;
  v_account_status text;
  v_mapping_count integer;
  v_reserved numeric;
BEGIN
  v_workspace_id := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
  v_user_id := NULLIF(current_setting('ttl.user_id', true), '')::integer;
  IF v_workspace_id IS NULL OR v_user_id IS NULL THEN
    RAISE EXCEPTION 'verified workspace context is required' USING ERRCODE='42501';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.workspace_memberships wm
    WHERE wm.workspace_id=v_workspace_id
      AND wm.user_id=v_user_id
      AND wm.membership_status='active'
  ) THEN
    RAISE EXCEPTION 'active workspace membership is required' USING ERRCODE='42501';
  END IF;
  SELECT count(*)::integer
  INTO v_mapping_count
  FROM public.ttl_billing_account_workspaces_v2 m
  WHERE m.workspace_id=v_workspace_id
    AND m.mapping_status='active'
    AND m.effective_from<=now()
    AND (m.effective_until IS NULL OR m.effective_until>now());
  IF v_mapping_count <> 1 THEN
    RAISE EXCEPTION 'exactly one active billing account mapping is required' USING ERRCODE='42501';
  END IF;
  SELECT m.billing_account_id, a.account_status
  INTO v_billing_account_id, v_account_status
  FROM public.ttl_billing_account_workspaces_v2 m
  JOIN public.ttl_billing_accounts_v2 a ON a.billing_account_id=m.billing_account_id
  WHERE m.workspace_id=v_workspace_id
    AND m.mapping_status='active'
    AND m.effective_from<=now()
    AND (m.effective_until IS NULL OR m.effective_until>now());
  IF v_billing_account_id IS NULL OR v_account_status <> 'active' THEN
    RAISE EXCEPTION 'active billing account mapping to an active account is required' USING ERRCODE='42501';
  END IF;
  -- A caller may exclude only the active workspace-capacity reservation
  -- it is currently finalizing in its own workspace. Never allow an arbitrary
  -- sibling-workspace UUID to reduce the account-wide reservation aggregate.
  IF p_exclude_reservation_id IS NOT NULL AND NOT EXISTS (
    SELECT 1
    FROM public.ttl_usage_reservations_v2 own_reservation
    WHERE own_reservation.usage_reservation_id=p_exclude_reservation_id
      AND own_reservation.workspace_id=v_workspace_id
      AND own_reservation.billing_account_id=v_billing_account_id
      AND own_reservation.quota_key='quota.workspaces'
      AND own_reservation.reservation_status='reserved'
      AND own_reservation.expires_at>now()
      AND own_reservation.window_start=timestamptz '1970-01-01 00:00:00+00'
      AND own_reservation.window_end=timestamptz '9999-12-31 23:59:59+00'
  ) THEN
    RAISE EXCEPTION 'excluded reservation must be an active quota.workspaces reservation in the caller workspace'
      USING ERRCODE='42501';
  END IF;

  SELECT COALESCE(SUM(r.requested_quantity),0)::numeric
  INTO v_reserved
  FROM public.ttl_usage_reservations_v2 r
  WHERE r.billing_account_id=v_billing_account_id
    AND r.quota_key='quota.workspaces'
    AND r.reservation_status='reserved'
    AND r.expires_at>now()
    AND r.window_start=timestamptz '1970-01-01 00:00:00+00'
    AND r.window_end=timestamptz '9999-12-31 23:59:59+00'
    AND (p_exclude_reservation_id IS NULL OR r.usage_reservation_id<>p_exclude_reservation_id);
  RETURN v_reserved;
END
$ttl_sum_account_workspace_reservations$;
REVOKE ALL ON FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid) TO ttl_app_runtime;

CREATE INDEX ix_ttl_entitlement_quota_window_v22
  ON public.ttl_entitlement_definitions_v2 (entitlement_type, quota_window, lifecycle_status);
CREATE INDEX ix_ttl_usage_events_meter_v22
  ON public.ttl_usage_events_v2 (workspace_id, quota_key, billing_account_id, occurred_at);
CREATE INDEX ix_ttl_usage_reservations_meter_v22
  ON public.ttl_usage_reservations_v2 (workspace_id, quota_key, window_start, window_end, reservation_status, expires_at);
CREATE INDEX ix_ttl_usage_reservations_account_meter_v22
  ON public.ttl_usage_reservations_v2 (billing_account_id, quota_key, window_start, window_end, reservation_status, expires_at)
  WHERE billing_account_id IS NOT NULL;

-- Runtime can set only the event link in addition to the three pre-existing
-- finalization columns. It cannot rewrite billing-account or operation provenance.
GRANT UPDATE (committed_event_id)
  ON TABLE public.ttl_usage_reservations_v2 TO ttl_app_runtime;

ALTER TABLE public.ttl_entitlement_definitions_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_entitlement_definitions_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_usage_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_usage_events_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_usage_reservations_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_usage_reservations_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_usage_aggregates_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_usage_aggregates_v2 FORCE ROW LEVEL SECURITY;

COMMIT;
