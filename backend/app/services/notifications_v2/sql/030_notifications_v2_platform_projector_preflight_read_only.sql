-- NOTIFICATIONS V2 / PLATFORM SOURCE PROJECTOR / 030 — READ-ONLY PREFLIGHT
-- Execute on neondb as neondb_owner after 028 and before 031.
-- Verifies safe additive extension of the existing durable source outbox/projector.

DO $platform_projector_preflight$
DECLARE
  v_missing text[] := ARRAY[]::text[];
  v_collision text[] := ARRAY[]::text[];
BEGIN
  IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner' THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_PREFLIGHT_WRONG_DATABASE_OR_ROLE';
  END IF;
  IF current_setting('server_version_num')::integer < 160000 THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_POSTGRESQL_16_REQUIRED';
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls)
     OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_source_projector' AND NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls)
     OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_source_projector_worker' AND rolcanlogin AND NOT rolsuper AND NOT rolbypassrls)
     OR NOT pg_has_role('ttl_notifications_source_projector_worker','ttl_notifications_source_projector','MEMBER') THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_ROLE_CONTRACT_INVALID';
  END IF;

  IF to_regclass('public.ttl_notification_source_event_outbox_v2') IS NULL
     OR to_regclass('public.ttl_notification_source_event_recipients_v2') IS NULL
     OR to_regclass('public.ttl_notification_event_receipts_v2') IS NULL
     OR to_regclass('public.ttl_notifications_inbox_v2') IS NULL
     OR to_regclass('public.ttl_feedback_items_v1') IS NULL
     OR to_regclass('public.ttl_feedback_events_v1') IS NULL
     OR to_regclass('public.ttl_feedback_platform_access_grants_v1') IS NULL
     OR to_regclass('public.users') IS NULL THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_REQUIRED_TABLE_MISSING';
  END IF;

  IF EXISTS (
    SELECT 1 FROM (VALUES
      ('ttl_notification_source_event_outbox_v2','scope_kind'),
      ('ttl_notification_source_event_recipients_v2','scope_kind'),
      ('ttl_notification_source_event_recipients_v2','platform_access_grant_id'),
      ('ttl_notification_source_event_recipients_v2','platform_grant_version')
    ) v(table_name,column_name)
    JOIN information_schema.columns c
      ON c.table_schema='public' AND c.table_name=v.table_name AND c.column_name=v.column_name
  ) THEN
    v_collision:=array_append(v_collision,'platform_projector_scope_columns_already_present');
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND conname IN ('ck_ttl_notification_source_event_scope_v2',
                       'ck_ttl_notification_source_event_platform_policy_v2')
  ) OR EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_source_event_recipients_v2'::regclass
       AND conname IN ('ck_ttl_notification_source_recipient_scope_v2',
                       'fk_ttl_notification_source_recipient_platform_grant_v2')
  ) THEN
    v_collision:=array_append(v_collision,'platform_projector_constraints_already_present');
  END IF;

  IF to_regclass('public.uq_ttl_notification_source_event_platform_idempotency_v2') IS NOT NULL
     OR to_regclass('public.uq_ttl_notification_source_event_platform_key_v2') IS NOT NULL
     OR to_regclass('public.uq_ttl_notification_source_recipient_platform_user_v2') IS NOT NULL THEN
    v_collision:=array_append(v_collision,'platform_projector_indexes_already_present');
  END IF;

  IF to_regprocedure('public.ttl_notifications_platform_grant_is_current_v2(uuid,integer,integer)') IS NOT NULL
     OR to_regprocedure('public.ttl_notifications_source_projector_project_platform_v2(uuid,uuid,bigint,integer[],integer,integer)') IS NOT NULL
     OR to_regprocedure('public.ttl_notifications_feedback_append_submission_v2(uuid,uuid,timestamptz)') IS NOT NULL THEN
    v_collision:=array_append(v_collision,'platform_projector_functions_already_present');
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND conname='ck_ttl_notification_source_event_domain_type_v2'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND conname='ck_ttl_notification_source_event_actor_v2'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND conname='ck_ttl_notification_source_event_recipient_policy_pair_v2'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_source_event_recipients_v2'::regclass
       AND conname='fk_ttl_notification_source_recipient_event_v2'
  ) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_EXISTING_CONSTRAINT_CONTRACT_INVALID';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_class c
     WHERE c.oid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND c.relrowsecurity AND c.relforcerowsecurity
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_class c
     WHERE c.oid='public.ttl_notification_source_event_recipients_v2'::regclass
       AND c.relrowsecurity AND c.relforcerowsecurity
  ) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_EXISTING_RLS_POSTURE_INVALID';
  END IF;

  IF (
    SELECT count(*) FROM (
      SELECT conname FROM pg_constraint
       WHERE conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
         AND contype='f' AND conname='fk_ttl_notification_source_event_workspace_v2'
    ) f
  )<>1 OR NOT has_table_privilege('neondb_owner','public.ttl_feedback_items_v1','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_feedback_events_v1','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_feedback_platform_access_grants_v1','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.users','SELECT')
       OR to_regprocedure('pg_catalog.sha256(bytea)') IS NULL THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_OWNER_PRIVILEGE_OR_HASH_CONTRACT_INVALID';
  END IF;

  IF cardinality(v_collision)>0 THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_COLLISION_REQUIRES_RECONCILIATION:%',
      array_to_string(v_collision,',');
  END IF;
  RAISE NOTICE 'NOTIFICATIONS_PLATFORM_PROJECTOR_PREFLIGHT=PASS';
END
$platform_projector_preflight$;

SELECT
  to_regclass('public.ttl_notification_source_event_outbox_v2') IS NOT NULL AS source_outbox_present,
  to_regclass('public.ttl_notification_source_event_recipients_v2') IS NOT NULL AS source_recipients_present,
  to_regclass('public.ttl_notifications_inbox_v2') IS NOT NULL AS shared_inbox_present,
  (SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid='public.ttl_notification_source_event_outbox_v2'::regclass) AS outbox_rls_forced,
  (SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid='public.ttl_notification_source_event_recipients_v2'::regclass) AS recipients_rls_forced;
