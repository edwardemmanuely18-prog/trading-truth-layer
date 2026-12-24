-- FC-P02 / 007 — READ-ONLY CUSTOMER WITHDRAWAL RLS PREFLIGHT
DO $fc_p02_withdrawal_preflight$
BEGIN
  IF to_regclass('public.ttl_feedback_events_v1') IS NULL
     OR to_regclass('public.ttl_feedback_items_v1') IS NULL THEN
    RAISE EXCEPTION 'FC_P02_WITHDRAWAL_PREFLIGHT_FAIL: feedback item/event tables are missing';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public'
      AND tablename='ttl_feedback_events_v1'
      AND policyname='ttl_feedback_events_insert_v1'
      AND cmd='INSERT'
  ) THEN
    RAISE EXCEPTION 'FC_P02_WITHDRAWAL_PREFLIGHT_FAIL: canonical event insert policy is missing';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls
  ) THEN
    RAISE EXCEPTION 'FC_P02_WITHDRAWAL_PREFLIGHT_FAIL: least-privilege runtime role is missing';
  END IF;
  RAISE NOTICE 'FC_P02_WITHDRAWAL_PREFLIGHT=PASS; event_tables=present; insert_policy=present; runtime_role=least_privilege';
END;
$fc_p02_withdrawal_preflight$;
