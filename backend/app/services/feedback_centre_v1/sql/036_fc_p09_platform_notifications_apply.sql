-- FC-P09 / 036 — Platform-scoped Feedback Centre notification inbox.
-- ADDITIVE ONLY. Run the matching read-only preflight first.
-- Execute as neondb_owner on neondb.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '60s';
SET LOCAL search_path TO pg_catalog, public;

DO $fc_p09_guard$
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'FC_P09_APPLY_WRONG_DATABASE_OR_ROLE';
  END IF;
  IF to_regclass('public.ttl_feedback_items_v1') IS NULL
     OR to_regclass('public.ttl_feedback_events_v1') IS NULL
     OR to_regclass('public.ttl_feedback_platform_access_grants_v1') IS NULL
     OR to_regclass('public.users') IS NULL
     OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls) THEN
    RAISE EXCEPTION 'FC_P09_REQUIRED_OBJECT_OR_SAFE_RUNTIME_ROLE_MISSING';
  END IF;
  IF to_regclass('public.ttl_platform_notifications_v2') IS NOT NULL
     OR to_regprocedure('public.ttl_feedback_notifications_publish_submission_v2(uuid)') IS NOT NULL
     OR EXISTS (
       SELECT 1 FROM pg_policies
        WHERE schemaname='public'
          AND tablename IN ('ttl_feedback_items_v1','ttl_feedback_events_v1','ttl_feedback_platform_access_grants_v1')
          AND policyname IN (
            'ttl_feedback_platform_notifications_owner_read_items_v2',
            'ttl_feedback_platform_notifications_owner_read_events_v2',
            'ttl_feedback_platform_notifications_owner_read_grants_v2'
          )
     ) THEN
    RAISE EXCEPTION 'FC_P09_PARTIAL_OR_PRIOR_INSTALLATION_FOUND_RECONCILE_FIRST';
  END IF;
END
$fc_p09_guard$;

CREATE TABLE public.ttl_platform_notifications_v2 (
  notification_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_domain varchar(64) NOT NULL DEFAULT 'feedback_centre',
  source_event_id varchar(128) NOT NULL,
  source_event_type varchar(120) NOT NULL DEFAULT 'FEEDBACK_SUBMITTED',
  source_entity_type varchar(96) NOT NULL DEFAULT 'feedback_item',
  source_entity_id varchar(128) NOT NULL,
  severity varchar(16) NOT NULL DEFAULT 'INFO',
  title_text varchar(160) NOT NULL,
  summary_text varchar(1000) NOT NULL,
  recipient_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
  recipient_state varchar(16) NOT NULL DEFAULT 'UNREAD',
  occurred_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  read_at timestamptz NULL,
  archived_at timestamptz NULL,
  CONSTRAINT uq_ttl_platform_notification_source_recipient_v2
    UNIQUE (source_domain, source_event_id, recipient_user_id),
  CONSTRAINT ck_ttl_platform_notification_source_domain_v2
    CHECK (source_domain='feedback_centre'),
  CONSTRAINT ck_ttl_platform_notification_event_type_v2
    CHECK (source_event_type='FEEDBACK_SUBMITTED'),
  CONSTRAINT ck_ttl_platform_notification_entity_type_v2
    CHECK (source_entity_type='feedback_item'),
  CONSTRAINT ck_ttl_platform_notification_source_id_v2
    CHECK (length(btrim(source_event_id)) BETWEEN 1 AND 128
       AND length(btrim(source_entity_id)) BETWEEN 1 AND 128),
  CONSTRAINT ck_ttl_platform_notification_severity_v2
    CHECK (severity IN ('INFO','LOW','MEDIUM','HIGH','CRITICAL')),
  CONSTRAINT ck_ttl_platform_notification_title_v2
    CHECK (length(btrim(title_text)) BETWEEN 1 AND 160),
  CONSTRAINT ck_ttl_platform_notification_summary_v2
    CHECK (length(btrim(summary_text)) BETWEEN 1 AND 1000),
  CONSTRAINT ck_ttl_platform_notification_state_v2
    CHECK (recipient_state IN ('UNREAD','READ','ARCHIVED')),
  CONSTRAINT ck_ttl_platform_notification_state_timestamps_v2
    CHECK (
      (recipient_state='UNREAD' AND read_at IS NULL AND archived_at IS NULL)
      OR (recipient_state='READ' AND read_at IS NOT NULL AND archived_at IS NULL)
      OR (recipient_state='ARCHIVED' AND archived_at IS NOT NULL)
    )
);

CREATE INDEX ix_ttl_platform_notifications_recipient_created_v2
  ON public.ttl_platform_notifications_v2(recipient_user_id, created_at DESC);
CREATE INDEX ix_ttl_platform_notifications_recipient_unread_v2
  ON public.ttl_platform_notifications_v2(recipient_user_id, created_at DESC)
  WHERE recipient_state='UNREAD';

-- FORCE RLS also applies to table owners. The SECURITY DEFINER publisher
-- therefore receives explicit SELECT-only owner policies on its two canonical
-- source tables; application roles receive no additional source-table access.
CREATE POLICY ttl_feedback_platform_notifications_owner_read_items_v2
ON public.ttl_feedback_items_v1
FOR SELECT TO neondb_owner
USING (true);

CREATE POLICY ttl_feedback_platform_notifications_owner_read_events_v2
ON public.ttl_feedback_events_v1
FOR SELECT TO neondb_owner
USING (true);

CREATE POLICY ttl_feedback_platform_notifications_owner_read_grants_v2
ON public.ttl_feedback_platform_access_grants_v1
FOR SELECT TO neondb_owner
USING (true);

ALTER TABLE public.ttl_platform_notifications_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_platform_notifications_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_platform_notifications_owner_v2
ON public.ttl_platform_notifications_v2
FOR ALL TO neondb_owner
USING (true)
WITH CHECK (true);

CREATE POLICY ttl_platform_notifications_recipient_read_v2
ON public.ttl_platform_notifications_v2
FOR SELECT TO ttl_app_runtime
USING (
  recipient_user_id = NULLIF(current_setting('ttl.user_id', true),'')::integer
  AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
);

CREATE POLICY ttl_platform_notifications_recipient_update_v2
ON public.ttl_platform_notifications_v2
FOR UPDATE TO ttl_app_runtime
USING (
  recipient_user_id = NULLIF(current_setting('ttl.user_id', true),'')::integer
  AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
)
WITH CHECK (
  recipient_user_id = NULLIF(current_setting('ttl.user_id', true),'')::integer
  AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
);

REVOKE ALL ON TABLE public.ttl_platform_notifications_v2 FROM PUBLIC, ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_platform_notifications_v2 TO ttl_app_runtime;
GRANT UPDATE (recipient_state, read_at, archived_at, updated_at)
  ON TABLE public.ttl_platform_notifications_v2 TO ttl_app_runtime;

CREATE FUNCTION public.ttl_feedback_notifications_publish_submission_v2(
  p_feedback_id uuid
) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '10s'
AS $function$
DECLARE
  v_item record;
  v_source_event_id varchar(128);
  v_inserted integer := 0;
BEGIN
  IF current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'FC_P09_PUBLISHER_OWNER_REQUIRED' USING ERRCODE='42501';
  END IF;
  IF p_feedback_id IS NULL THEN
    RAISE EXCEPTION 'FC_P09_FEEDBACK_ID_REQUIRED' USING ERRCODE='22023';
  END IF;

  SELECT i.feedback_id, i.workspace_id, i.submitter_user_id,
         i.feedback_type_code, i.public_reference, i.workflow_status,
         i.created_at
    INTO v_item
    FROM public.ttl_feedback_items_v1 i
   WHERE i.feedback_id=p_feedback_id;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'FC_P09_FEEDBACK_SOURCE_NOT_FOUND' USING ERRCODE='P0002';
  END IF;

  IF v_item.workflow_status <> 'RECEIVED'
     OR NOT EXISTS (
       SELECT 1
         FROM public.ttl_feedback_events_v1 e
        WHERE e.feedback_id=v_item.feedback_id
          AND e.workspace_id=v_item.workspace_id
          AND e.event_code='SUBMITTED'
          AND e.actor_user_id=v_item.submitter_user_id
     ) THEN
    RAISE EXCEPTION 'FC_P09_CANONICAL_SUBMISSION_EVENT_NOT_FOUND' USING ERRCODE='23514';
  END IF;

  -- Security/privacy submissions are deliberately excluded from the general
  -- triage audience. A dedicated security-only recipient workflow is required
  -- before these alerts can be exposed to staff notifications.
  IF v_item.feedback_type_code='security_privacy' THEN
    RETURN 0;
  END IF;

  v_source_event_id := 'feedback-submitted:' || p_feedback_id::text;

  INSERT INTO public.ttl_platform_notifications_v2 (
    source_domain, source_event_id, source_event_type,
    source_entity_type, source_entity_id, severity,
    title_text, summary_text, recipient_user_id,
    recipient_state, occurred_at
  )
  SELECT
    'feedback_centre',
    v_source_event_id,
    'FEEDBACK_SUBMITTED',
    'feedback_item',
    v_item.feedback_id::text,
    'INFO',
    'New customer feedback submitted',
    'Feedback ' || v_item.public_reference || ' is awaiting triage.',
    g.user_id,
    'UNREAD',
    v_item.created_at
  FROM public.ttl_feedback_platform_access_grants_v1 g
  JOIN public.users u ON u.id=g.user_id
  WHERE g.capability_code='feedback.triage'
    AND g.grant_status='ACTIVE'
    AND g.effective_from <= transaction_timestamp()
    AND (g.expires_at IS NULL OR g.expires_at > transaction_timestamp())
    AND g.revoked_at IS NULL
    AND u.email_verified IS TRUE
  ON CONFLICT (source_domain, source_event_id, recipient_user_id) DO NOTHING;

  GET DIAGNOSTICS v_inserted = ROW_COUNT;
  RETURN v_inserted;
END
$function$;

ALTER FUNCTION public.ttl_feedback_notifications_publish_submission_v2(uuid)
  OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_feedback_notifications_publish_submission_v2(uuid)
  FROM PUBLIC, ttl_app_runtime;

-- Bind publication to the canonical submission event in the same database
-- transaction. A later application failure cannot strand a committed feedback
-- record without its staff inbox notifications.
CREATE FUNCTION public.ttl_feedback_notifications_after_event_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '10s'
AS $function$
BEGIN
  IF NEW.event_code='SUBMITTED' THEN
    PERFORM public.ttl_feedback_notifications_publish_submission_v2(NEW.feedback_id);
  END IF;
  RETURN NEW;
END
$function$;

ALTER FUNCTION public.ttl_feedback_notifications_after_event_v2()
  OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_feedback_notifications_after_event_v2()
  FROM PUBLIC, ttl_app_runtime;

CREATE TRIGGER trg_ttl_feedback_notifications_after_submission_v2
AFTER INSERT ON public.ttl_feedback_events_v1
FOR EACH ROW
WHEN (NEW.event_code='SUBMITTED')
EXECUTE FUNCTION public.ttl_feedback_notifications_after_event_v2();

COMMIT;
