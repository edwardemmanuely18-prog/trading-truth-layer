-- FC-P09 / 035 — Platform-scoped Feedback Centre notification preflight.
-- READ ONLY. Execute against neondb as neondb_owner before the apply script.

DO $fc_p09_preflight$
DECLARE
  v_missing text[] := ARRAY[]::text[];
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'FC_P09_PREFLIGHT_WRONG_DATABASE_OR_ROLE';
  END IF;

  IF to_regclass('public.ttl_feedback_items_v1') IS NULL THEN
    v_missing := array_append(v_missing, 'ttl_feedback_items_v1');
  END IF;
  IF to_regclass('public.ttl_feedback_events_v1') IS NULL THEN
    v_missing := array_append(v_missing, 'ttl_feedback_events_v1');
  END IF;
  IF to_regclass('public.ttl_feedback_platform_access_grants_v1') IS NULL THEN
    v_missing := array_append(v_missing, 'ttl_feedback_platform_access_grants_v1');
  END IF;
  IF to_regclass('public.users') IS NULL THEN
    v_missing := array_append(v_missing, 'users');
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls) THEN
    v_missing := array_append(v_missing, 'safe_ttl_app_runtime_role');
  END IF;

  IF cardinality(v_missing) > 0 THEN
    RAISE EXCEPTION 'FC_P09_REQUIRED_OBJECTS_MISSING: %', array_to_string(v_missing, ',');
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_policies
     WHERE schemaname='public'
       AND tablename IN ('ttl_feedback_items_v1','ttl_feedback_events_v1','ttl_feedback_platform_access_grants_v1')
       AND policyname IN (
         'ttl_feedback_platform_notifications_owner_read_items_v2',
         'ttl_feedback_platform_notifications_owner_read_events_v2',
         'ttl_feedback_platform_notifications_owner_read_grants_v2'
       )
  ) THEN
    RAISE EXCEPTION 'FC_P09_SOURCE_OWNER_POLICIES_ALREADY_EXIST_RECONCILE_FIRST';
  END IF;

  IF to_regclass('public.ttl_platform_notifications_v2') IS NOT NULL THEN
    RAISE EXCEPTION 'FC_P09_TARGET_TABLE_ALREADY_EXISTS_RECONCILE_BEFORE_APPLY';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
     WHERE table_schema='public' AND table_name='users'
       AND column_name='email_verified'
  ) THEN
    RAISE EXCEPTION 'FC_P09_VERIFIED_USER_COLUMN_MISSING';
  END IF;

  IF EXISTS (
    SELECT required.table_name
      FROM (VALUES ('ttl_feedback_items_v1'),('ttl_feedback_events_v1'),('ttl_feedback_platform_access_grants_v1')) AS required(table_name)
      JOIN pg_class c ON c.oid=to_regclass('public.'||required.table_name)
     WHERE NOT c.relrowsecurity OR NOT c.relforcerowsecurity
  ) THEN
    RAISE EXCEPTION 'FC_P09_SOURCE_TABLE_RLS_NOT_ENABLED_AND_FORCED';
  END IF;

  RAISE NOTICE 'FC_P09_PLATFORM_NOTIFICATIONS_PREFLIGHT=PASS';
END
$fc_p09_preflight$;

SELECT
  to_regclass('public.ttl_feedback_items_v1') IS NOT NULL AS feedback_items_present,
  to_regclass('public.ttl_feedback_events_v1') IS NOT NULL AS feedback_events_present,
  to_regclass('public.ttl_feedback_platform_access_grants_v1') IS NOT NULL AS staff_grants_present,
  to_regclass('public.ttl_platform_notifications_v2') IS NULL AS notification_target_absent,
  EXISTS (
    SELECT 1 FROM pg_roles
     WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls
  ) AS runtime_role_is_rls_safe;
