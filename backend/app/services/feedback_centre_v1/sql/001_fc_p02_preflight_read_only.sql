-- FC-P02 / 001 — READ-ONLY PREFLIGHT
-- Target must be a Neon acceptance branch derived from TTL production.
DO $fc_p02_preflight$
DECLARE
  v_pg integer;
  v_existing integer;
  v_runtime integer;
  v_tables text[] := ARRAY[
    'ttl_feedback_categories_v1',
    'ttl_feedback_items_v1',
    'ttl_feedback_messages_v1',
    'ttl_feedback_events_v1',
    'ttl_feedback_assignments_v1',
    'ttl_feedback_decisions_v1',
    'ttl_feedback_links_v1',
    'ttl_feedback_attachments_v1',
    'ttl_feedback_platform_access_grants_v1',
    'ttl_feedback_security_payloads_v1',
    'ttl_feedback_ai_assessments_v1'
  ];
BEGIN
  SELECT current_setting('server_version_num')::integer INTO v_pg;
  IF v_pg < 150000 THEN
    RAISE EXCEPTION 'FC_P02_PREFLIGHT_FAIL: PostgreSQL 15+ required; observed %', v_pg;
  END IF;
  IF to_regclass('public.users') IS NULL
     OR to_regclass('public.workspaces') IS NULL
     OR to_regclass('public.workspace_memberships') IS NULL
     OR to_regclass('public.audit_events') IS NULL THEN
    RAISE EXCEPTION 'FC_P02_PREFLIGHT_FAIL: required TTL identity/workspace/audit tables are missing';
  END IF;
  SELECT count(*) INTO v_existing
  FROM unnest(v_tables) AS expected(table_name)
  JOIN pg_class c ON c.relname=expected.table_name
  JOIN pg_namespace n ON n.oid=c.relnamespace
  WHERE n.nspname='public';
  IF v_existing <> 0 THEN
    RAISE EXCEPTION 'FC_P02_PREFLIGHT_FAIL: % Feedback Centre tables already exist; reconcile before applying', v_existing;
  END IF;
  SELECT count(*) INTO v_runtime FROM pg_roles
  WHERE rolname='ttl_app_runtime' AND rolbypassrls=false AND rolsuper=false;
  IF v_runtime <> 1 THEN
    RAISE EXCEPTION 'FC_P02_PREFLIGHT_FAIL: ttl_app_runtime missing or has BYPASSRLS/SUPERUSER';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.workspace_memberships'::regclass
      AND contype='u'
      AND pg_get_constraintdef(oid) LIKE 'UNIQUE (workspace_id, user_id)%'
  ) THEN
    RAISE EXCEPTION 'FC_P02_PREFLIGHT_FAIL: workspace membership composite identity constraint missing';
  END IF;
  RAISE NOTICE 'FC_P02_PREFLIGHT=PASS; pg=%; new_tables=%; runtime_role=ttl_app_runtime', v_pg, cardinality(v_tables);
END;
$fc_p02_preflight$;
