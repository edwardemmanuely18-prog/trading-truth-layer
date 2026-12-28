-- NOTIFICATIONS V2 / PLATFORM AUDIENCE / 027 — READ-ONLY PREFLIGHT
-- Execute on neondb as neondb_owner. No DDL/DML is performed.

DO $platform_audience_preflight$
DECLARE
  v_missing text[] := ARRAY[]::text[];
  v_collision text[] := ARRAY[]::text[];
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PREFLIGHT_WRONG_DATABASE_OR_ROLE';
  END IF;

  IF current_setting('server_version_num')::integer < 160000 THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_POSTGRESQL_16_REQUIRED';
  END IF;

  IF to_regclass('public.ttl_notification_event_receipts_v2') IS NULL THEN
    v_missing := array_append(v_missing, 'ttl_notification_event_receipts_v2');
  END IF;
  IF to_regclass('public.ttl_notifications_inbox_v2') IS NULL THEN
    v_missing := array_append(v_missing, 'ttl_notifications_inbox_v2');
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
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles
     WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls
  ) THEN
    v_missing := array_append(v_missing, 'safe_ttl_app_runtime');
  END IF;

  IF cardinality(v_missing) > 0 THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_REQUIRED_OBJECTS_MISSING: %',
      array_to_string(v_missing, ',');
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
     WHERE table_schema='public' AND table_name='users'
       AND column_name='email_verified' AND data_type='boolean'
  ) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_VERIFIED_EMAIL_COLUMN_INVALID';
  END IF;

  IF NOT EXISTS (
    SELECT 1
      FROM pg_roles
     WHERE rolname='neondb_owner'
       AND (rolsuper OR rolbypassrls)
  ) OR NOT has_table_privilege('neondb_owner','public.users','SELECT') THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_OWNER_SOURCE_PRIVILEGE_INVALID';
  END IF;

  IF EXISTS (
    SELECT required.table_name, required.column_name
      FROM (VALUES
        ('ttl_feedback_items_v1','feedback_id'),
        ('ttl_feedback_items_v1','workspace_id'),
        ('ttl_feedback_items_v1','submitter_user_id'),
        ('ttl_feedback_items_v1','public_reference'),
        ('ttl_feedback_items_v1','feedback_type_code'),
        ('ttl_feedback_items_v1','workflow_status'),
        ('ttl_feedback_events_v1','event_id'),
        ('ttl_feedback_events_v1','feedback_id'),
        ('ttl_feedback_events_v1','workspace_id'),
        ('ttl_feedback_events_v1','event_code'),
        ('ttl_feedback_events_v1','actor_user_id'),
        ('ttl_feedback_events_v1','actor_kind'),
        ('ttl_feedback_events_v1','visibility_class'),
        ('ttl_feedback_events_v1','occurred_at'),
        ('ttl_feedback_platform_access_grants_v1','user_id'),
        ('ttl_feedback_platform_access_grants_v1','capability_code'),
        ('ttl_feedback_platform_access_grants_v1','grant_status'),
        ('ttl_feedback_platform_access_grants_v1','effective_from'),
        ('ttl_feedback_platform_access_grants_v1','expires_at'),
        ('ttl_feedback_platform_access_grants_v1','revoked_at')
      ) AS required(table_name,column_name)
      LEFT JOIN information_schema.columns c
        ON c.table_schema='public'
       AND c.table_name=required.table_name
       AND c.column_name=required.column_name
     WHERE c.column_name IS NULL
  ) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_SOURCE_COLUMN_CONTRACT_INVALID';
  END IF;

  IF (
    SELECT count(*)
      FROM pg_class c
     WHERE c.oid IN (
       'public.ttl_feedback_items_v1'::regclass,
       'public.ttl_feedback_events_v1'::regclass,
       'public.ttl_feedback_platform_access_grants_v1'::regclass
     )
       AND c.relrowsecurity
       AND c.relforcerowsecurity
  ) <> 3 THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_SOURCE_RLS_POSTURE_INVALID';
  END IF;

  IF EXISTS (
    SELECT 1
      FROM (VALUES
        ('ttl_notification_event_receipts_v2','scope_kind'),
        ('ttl_notifications_inbox_v2','scope_kind')
      ) AS target(table_name,column_name)
      JOIN information_schema.columns c
        ON c.table_schema='public'
       AND c.table_name=target.table_name
       AND c.column_name=target.column_name
  ) THEN
    v_collision := array_append(v_collision,'scope_kind_columns_already_present');
  END IF;

  -- A legacy Feedback Centre projection may exist from an earlier acceptance
  -- run. It is intentionally not a blocker: migration 028 copies its recipient
  -- state into the shared inbox and retains the old table as historical data.
  IF to_regprocedure('public.ttl_notifications_publish_feedback_submission_v2(uuid,uuid,timestamptz)') IS NOT NULL
     OR to_regprocedure('public.ttl_notifications_after_feedback_submission_v2()') IS NOT NULL
     OR to_regprocedure('public.ttl_notifications_platform_receipt_visible_to_current_user_v2(uuid)') IS NOT NULL THEN
    v_collision := array_append(v_collision,'platform_feedback_publisher_already_exists');
  END IF;

  IF EXISTS (
    SELECT 1
      FROM pg_constraint
     WHERE conrelid='public.ttl_notifications_inbox_v2'::regclass
       AND conname IN (
         'fk_ttl_notifications_inbox_recipient_user_v2',
         'fk_ttl_notifications_inbox_receipt_global_v2',
         'ck_ttl_notifications_inbox_scope_template_v2'
       )
  ) THEN
    v_collision := array_append(v_collision,'platform_inbox_constraints_already_present');
  END IF;

  IF to_regclass('public.uq_ttl_notification_event_receipt_platform_idempotency_v2') IS NOT NULL
     OR to_regclass('public.uq_ttl_notifications_inbox_platform_recipient_v2') IS NOT NULL
     OR to_regclass('public.ix_ttl_notifications_inbox_platform_recipient_created_v2') IS NOT NULL THEN
    v_collision := array_append(v_collision,'platform_inbox_indexes_already_present');
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_policies
     WHERE schemaname='public'
       AND tablename IN ('ttl_feedback_items_v1','ttl_feedback_events_v1','ttl_feedback_platform_access_grants_v1')
       AND policyname IN (
         'ttl_notifications_platform_feedback_owner_read_items_v2',
         'ttl_notifications_platform_feedback_owner_read_events_v2',
         'ttl_notifications_platform_feedback_owner_read_grants_v2'
       )
  ) THEN
    v_collision := array_append(v_collision,'platform_feedback_owner_read_policy_exists');
  END IF;

  IF cardinality(v_collision) > 0 THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_COLLISION_REQUIRES_RECONCILIATION: %',
      array_to_string(v_collision, ',');
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_class c
     WHERE c.oid='public.ttl_notification_event_receipts_v2'::regclass
       AND c.relrowsecurity AND c.relforcerowsecurity
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_class c
     WHERE c.oid='public.ttl_notifications_inbox_v2'::regclass
       AND c.relrowsecurity AND c.relforcerowsecurity
  ) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_EXISTING_RLS_POSTURE_INVALID';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_event_receipts_v2'::regclass
       AND conname='ck_ttl_notification_event_visibility_v2'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notifications_inbox_v2'::regclass
       AND conname='fk_ttl_notifications_inbox_receipt_v2'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notifications_inbox_v2'::regclass
       AND conname='fk_ttl_notifications_inbox_membership_v2'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notifications_inbox_v2'::regclass
       AND conname='ck_ttl_notifications_inbox_template_v2'
  ) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_EXISTING_CONSTRAINT_CONTRACT_INVALID';
  END IF;

  RAISE NOTICE 'NOTIFICATIONS_PLATFORM_AUDIENCE_PREFLIGHT=PASS';
END
$platform_audience_preflight$;

SELECT
  current_database() AS database_name,
  current_user AS execution_role,
  to_regclass('public.ttl_notification_event_receipts_v2') IS NOT NULL AS receipt_table_present,
  to_regclass('public.ttl_notifications_inbox_v2') IS NOT NULL AS inbox_table_present,
  to_regclass('public.ttl_feedback_items_v1') IS NOT NULL AS feedback_items_present,
  to_regclass('public.ttl_feedback_events_v1') IS NOT NULL AS feedback_events_present,
  to_regclass('public.ttl_feedback_platform_access_grants_v1') IS NOT NULL AS triage_grants_present,
  to_regclass('public.ttl_platform_notifications_v2') IS NOT NULL AS legacy_platform_table_present,
  (SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid='public.ttl_notification_event_receipts_v2'::regclass) AS receipts_rls_forced,
  (SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid='public.ttl_notifications_inbox_v2'::regclass) AS inbox_rls_forced;
