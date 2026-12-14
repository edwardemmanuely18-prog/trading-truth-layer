-- Roll back only the WLC function-body compatibility patch.
-- This does NOT drop the Batch 1B ledger, current-state projection, or view.
-- Run only while the application is rolled back to a version that still treats
-- integrity_alerts.status as authoritative.

BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '30s';

DO $rollback$
DECLARE
  v_row record;
  v_current text;
BEGIN
  IF current_database()<>'neondb' THEN RAISE EXCEPTION 'Rollback requires neondb'; END IF;
  IF current_user<>'neondb_owner' THEN RAISE EXCEPTION 'Rollback requires neondb_owner'; END IF;
  IF to_regclass('public.ttl_integrity_alert_wlc_function_backups_v2') IS NULL THEN
    RAISE EXCEPTION 'No WLC compatibility backup table exists';
  END IF;
  FOR v_row IN
    SELECT function_identity,function_definition
    FROM public.ttl_integrity_alert_wlc_function_backups_v2
    ORDER BY function_identity
  LOOP
    IF to_regprocedure(v_row.function_identity) IS NULL THEN
      RAISE EXCEPTION 'Cannot restore missing function %',v_row.function_identity;
    END IF;
    SELECT pg_get_functiondef(to_regprocedure(v_row.function_identity)) INTO v_current;
    IF position('ttl_integrity_alert_effective_v2' IN v_current)=0 THEN
      RAISE EXCEPTION 'Function % no longer matches Batch 1B patch; refusing automatic rollback',v_row.function_identity;
    END IF;
    EXECUTE v_row.function_definition;
  END LOOP;
  RAISE NOTICE 'TTL_BATCH1B_WLC_COMPAT_ROLLBACK=PASS';
END;
$rollback$;

COMMIT;
