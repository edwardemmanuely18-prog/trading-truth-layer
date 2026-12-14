-- TTL Batch 1B / Stage A+B preflight (READ ONLY)
-- Expected execution: approved non-production Neon acceptance branch, database neondb,
-- operator role neondb_owner. This script does not modify any database object or row.

DO $preflight$
DECLARE
  v_runtime oid;
  v_alerts bigint;
  v_existing_objects text[] := ARRAY[]::text[];
  v_bad_statuses text[];
BEGIN
  IF current_database() <> 'neondb' THEN
    RAISE EXCEPTION 'TTL Batch 1B requires database neondb; found %', current_database();
  END IF;
  IF current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'TTL Batch 1B preflight requires neondb_owner; found %', current_user;
  END IF;

  IF to_regclass('public.integrity_alerts') IS NULL THEN
    RAISE EXCEPTION 'Required source table public.integrity_alerts is missing';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='integrity_alerts'
      AND column_name='id' AND data_type='integer'
  ) OR NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='integrity_alerts'
      AND column_name='workspace_id' AND data_type='integer'
  ) OR NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='integrity_alerts'
      AND column_name='status'
  ) THEN
    RAISE EXCEPTION 'integrity_alerts source columns are incompatible';
  END IF;

  SELECT oid INTO v_runtime FROM pg_roles WHERE rolname='ttl_app_runtime';
  IF v_runtime IS NULL THEN
    RAISE EXCEPTION 'Required runtime role ttl_app_runtime is missing';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_roles WHERE oid=v_runtime
      AND (rolsuper OR rolbypassrls)
  ) THEN
    RAISE EXCEPTION 'ttl_app_runtime role is unsafe for this rollout';
  END IF;

  SELECT count(*) INTO v_alerts FROM public.integrity_alerts;
  IF v_alerts < 0 THEN
    RAISE EXCEPTION 'Invalid source alert count';
  END IF;

  IF to_regclass('public.ttl_integrity_alert_transitions_v2') IS NOT NULL THEN
    v_existing_objects := array_append(v_existing_objects, 'ttl_integrity_alert_transitions_v2');
  END IF;
  IF to_regclass('public.ttl_integrity_alert_state_current_v2') IS NOT NULL THEN
    v_existing_objects := array_append(v_existing_objects, 'ttl_integrity_alert_state_current_v2');
  END IF;
  IF to_regclass('public.ttl_integrity_alert_effective_v2') IS NOT NULL THEN
    v_existing_objects := array_append(v_existing_objects, 'ttl_integrity_alert_effective_v2');
  END IF;
  IF to_regprocedure('public.ttl_integrity_alert_apply_transition_v2(integer,integer,text,text,text,text,text,text,text,jsonb)') IS NOT NULL THEN
    v_existing_objects := array_append(v_existing_objects, 'ttl_integrity_alert_apply_transition_v2');
  END IF;
  IF cardinality(v_existing_objects) > 0 THEN
    RAISE EXCEPTION 'Partial/existing Batch 1B objects found: %. Stop for explicit reconciliation; do not rerun blindly.', array_to_string(v_existing_objects, ', ');
  END IF;

  SELECT array_agg(DISTINCT lower(coalesce(nullif(btrim(status),''),'open')) ORDER BY lower(coalesce(nullif(btrim(status),''),'open')))
    INTO v_bad_statuses
  FROM public.integrity_alerts
  WHERE lower(coalesce(nullif(btrim(status),''),'open')) NOT IN
    ('open','acknowledged','investigating','resolved','closed','dismissed');

  IF v_bad_statuses IS NOT NULL THEN
    RAISE EXCEPTION 'Unrecognized integrity alert status values require explicit reconciliation: %', array_to_string(v_bad_statuses, ', ');
  END IF;

  RAISE NOTICE 'TTL_BATCH1B_PREFLIGHT=PASS';
  RAISE NOTICE 'SOURCE_ALERT_COUNT=%', v_alerts;
  RAISE NOTICE 'UNRECOGNIZED_LEGACY_STATUS_VALUES=%', coalesce(array_to_string(v_bad_statuses, ','), 'none');
  RAISE NOTICE 'NOTE: Source rows are read only. No schema or data changes were made.';
END;
$preflight$;

SELECT
  current_database() AS database_name,
  current_user AS execution_role,
  count(*) AS source_alert_count,
  count(*) FILTER (WHERE status IS NULL OR btrim(status)='') AS blank_status_count,
  count(DISTINCT workspace_id) AS workspace_count
FROM public.integrity_alerts;
