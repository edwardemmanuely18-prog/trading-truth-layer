-- TTL V2 Billing & Entitlements | Batch 3.1 | Controlled function-only rollback
-- This rollback refuses to run while Sandbox contract grants exist. It never
-- deletes/revokes entitlement grants or mutates snapshots/audit history.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='60s';
SET LOCAL search_path TO pg_catalog,public;

DO $ttl_b31_rollback_guard$
BEGIN
  IF current_database()<>'neondb' OR current_user<>'neondb_owner' THEN
    RAISE EXCEPTION 'TTL Batch 3.1 rollback requires neondb / neondb_owner';
  END IF;
  IF EXISTS (
    SELECT 1 FROM public.ttl_entitlement_grants_v2
    WHERE grant_source='contract'
      AND source_reference LIKE 'ttl-sandbox-v2:%'
  ) THEN
    RAISE EXCEPTION 'TTL Batch 3.1 rollback refused: Sandbox contract grants exist; preserve grant history and reconcile a forward migration instead';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_proc p
    WHERE p.oid='public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer)'::regprocedure
      AND pg_get_userbyid(p.proowner)='neondb_owner'
      AND p.prosecdef
  ) THEN
    RAISE EXCEPTION 'TTL Batch 3.1 rollback stopped: expected owned SECURITY DEFINER function is missing or drifted';
  END IF;
END
$ttl_b31_rollback_guard$;

REVOKE ALL ON FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer) FROM ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer) FROM ttl_billing_processor;
DROP FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer);
DROP INDEX public.uq_ttl_contract_entitlement_grant_workspace_v2;

COMMIT;
