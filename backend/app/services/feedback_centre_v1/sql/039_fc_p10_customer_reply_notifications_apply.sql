-- FC-P10 / 039 — Publish in-app notifications to the original feedback submitter
-- whenever TTL staff insert a customer-visible reply. Uses shared Notifications V2
-- receipts/inbox only; no parallel inbox, email delivery, or new runtime grants.
BEGIN;
SET LOCAL lock_timeout='10s';
SET LOCAL statement_timeout='60s';
SET LOCAL search_path TO pg_catalog,public;

DO $fc_p10_apply_guard$
BEGIN
  IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner' THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_APPLY_WRONG_DATABASE_OR_ROLE';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND rolbypassrls
  ) THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_OWNER_MUST_BYPASS_RLS';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_class
    WHERE oid='public.ttl_notification_event_receipts_v2'::regclass
      AND relrowsecurity AND relforcerowsecurity
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_class
    WHERE oid='public.ttl_notifications_inbox_v2'::regclass
      AND relrowsecurity AND relforcerowsecurity
  ) THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_NOTIFICATIONS_RLS_MUST_REMAIN_FORCED';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_notification_event_receipts_v2'::regclass
      AND conname='uq_ttl_notification_event_receipt_idempotency_v2'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_notifications_inbox_v2'::regclass
      AND conname='uq_ttl_notifications_inbox_recipient_event_v2'
  ) THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_IDEMPOTENCY_CONSTRAINTS_MISSING';
  END IF;
END
$fc_p10_apply_guard$;

CREATE OR REPLACE FUNCTION public.ttl_notifications_publish_feedback_customer_response_v2(
  p_feedback_id uuid,
  p_message_id uuid,
  p_workspace_id integer,
  p_actor_user_id integer,
  p_occurred_at timestamptz
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '10s'
AS $function$
DECLARE
  v_submitter_user_id integer;
  v_public_reference varchar(40);
  v_allow_contact boolean;
  v_contact_channel varchar(24);
  v_author_user_id integer;
  v_author_kind varchar(24);
  v_visibility_class varchar(32);
  v_message_created_at timestamptz;
  v_source_event_id varchar(128);
  v_payload_sha256 varchar(64);
  v_receipt_id uuid;
  v_existing_payload_sha256 varchar(64);
  v_membership_active boolean;
  v_notifications_enabled boolean;
  v_workspace_in_app_enabled boolean;
  v_user_in_app_enabled boolean;
  v_inserted integer := 0;
BEGIN
  IF p_feedback_id IS NULL OR p_message_id IS NULL
     OR p_workspace_id IS NULL OR p_workspace_id<=0
     OR p_actor_user_id IS NULL OR p_actor_user_id<=0
     OR p_occurred_at IS NULL THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_REQUIRED_ARGUMENT_INVALID';
  END IF;

  -- Resolve both sides from the immutable source message and its parent item.
  -- Never accept a recipient ID or customer-authored notification body from the caller.
  SELECT i.submitter_user_id,i.public_reference,i.allow_contact,i.contact_channel,
         m.author_user_id,m.author_kind,m.visibility_class,m.created_at
    INTO v_submitter_user_id,v_public_reference,v_allow_contact,v_contact_channel,
         v_author_user_id,v_author_kind,v_visibility_class,v_message_created_at
    FROM public.ttl_feedback_items_v1 i
    JOIN public.ttl_feedback_messages_v1 m
      ON m.feedback_id=i.feedback_id AND m.workspace_id=i.workspace_id
   WHERE i.feedback_id=p_feedback_id
     AND i.workspace_id=p_workspace_id
     AND m.message_id=p_message_id;

  IF NOT FOUND
     OR v_author_user_id IS DISTINCT FROM p_actor_user_id
     OR v_author_kind IS DISTINCT FROM 'TTL_STAFF'
     OR v_visibility_class IS DISTINCT FROM 'CUSTOMER_VISIBLE'
     OR v_message_created_at IS DISTINCT FROM p_occurred_at
     OR v_submitter_user_id IS NULL
     OR v_submitter_user_id<=0 THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_SOURCE_MESSAGE_INVALID';
  END IF;

  -- A sender who is also the submitter does not need a self-notification.
  IF v_submitter_user_id=p_actor_user_id THEN
    RETURN 0;
  END IF;

  v_source_event_id := 'feedback-response:' || p_message_id::text;
  v_payload_sha256 := encode(sha256(convert_to(
    v_source_event_id || '|' || p_workspace_id::text || '|' ||
    p_feedback_id::text || '|' || p_actor_user_id::text || '|' ||
    v_submitter_user_id::text,
    'UTF8'
  )),'hex');

  INSERT INTO public.ttl_notification_event_receipts_v2 (
    scope_kind,workspace_id,source_domain,source_event_id,schema_version,
    source_event_type,source_entity_type,source_entity_id,occurred_at,
    actor_kind,actor_id,severity,visibility_class,correlation_id,causation_id,
    safe_context_json,payload_sha256
  ) VALUES (
    'WORKSPACE',p_workspace_id,'feedback_centre',v_source_event_id,1,
    'FEEDBACK_CUSTOMER_RESPONSE_SENT','feedback_item',p_feedback_id::text,p_occurred_at,
    'INTERNAL_USER',p_actor_user_id::text,'INFO','WORKSPACE_INTERNAL',
    p_feedback_id::text,p_message_id::text,'{}'::jsonb,v_payload_sha256
  )
  ON CONFLICT (workspace_id,source_domain,source_event_id) DO NOTHING
  RETURNING receipt_id INTO v_receipt_id;

  IF v_receipt_id IS NULL THEN
    SELECT r.receipt_id,r.payload_sha256
      INTO v_receipt_id,v_existing_payload_sha256
      FROM public.ttl_notification_event_receipts_v2 r
     WHERE r.scope_kind='WORKSPACE'
       AND r.workspace_id=p_workspace_id
       AND r.source_domain='feedback_centre'
       AND r.source_event_id=v_source_event_id;

    IF v_receipt_id IS NULL OR v_existing_payload_sha256 IS DISTINCT FROM v_payload_sha256 THEN
      RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_RECEIPT_IDEMPOTENCY_CONFLICT';
    END IF;
  END IF;

  SELECT EXISTS (
    SELECT 1 FROM public.workspace_memberships m
     WHERE m.workspace_id=p_workspace_id
       AND m.user_id=v_submitter_user_id
       AND m.membership_status='active'
  ) INTO v_membership_active;

  SELECT COALESCE(wp.notifications_enabled,true),
         COALESCE(wp.in_app_enabled,true),
         COALESCE(up.in_app_enabled,true)
    INTO v_notifications_enabled,v_workspace_in_app_enabled,v_user_in_app_enabled
    FROM (SELECT 1) seed
    LEFT JOIN public.ttl_workspace_notification_policies_v2 wp
      ON wp.workspace_id=p_workspace_id
    LEFT JOIN public.ttl_user_notification_preferences_v2 up
      ON up.workspace_id=p_workspace_id AND up.user_id=v_submitter_user_id;

  -- The inbox row is created only for the original submitter, while their
  -- workspace membership and both workspace/member in-app preferences allow it.
  -- Email remains disabled unless a separate, explicit delivery contract is added.
  IF v_allow_contact
     AND v_contact_channel='IN_APP'
     AND v_membership_active
     AND v_notifications_enabled
     AND v_workspace_in_app_enabled
     AND v_user_in_app_enabled THEN
    INSERT INTO public.ttl_notifications_inbox_v2 (
      scope_kind,workspace_id,receipt_id,recipient_user_id,template_key,
      title_text,summary_text,in_app_visible,recipient_state
    ) VALUES (
      'WORKSPACE',p_workspace_id,v_receipt_id,v_submitter_user_id,'workspace_notice_v1',
      'TTL staff replied to your feedback',
      'A reply is available for feedback ' || v_public_reference || '. Open Feedback to read it.',
      true,'UNREAD'
    )
    ON CONFLICT (workspace_id,receipt_id,recipient_user_id) DO NOTHING;

    GET DIAGNOSTICS v_inserted = ROW_COUNT;
  END IF;

  RETURN v_inserted;
END
$function$;

ALTER FUNCTION public.ttl_notifications_publish_feedback_customer_response_v2(uuid,uuid,integer,integer,timestamptz)
  OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_notifications_publish_feedback_customer_response_v2(uuid,uuid,integer,integer,timestamptz)
  FROM PUBLIC,ttl_app_runtime,ttl_notifications_source_projector_worker,ttl_notifications_dispatcher_worker;

CREATE OR REPLACE FUNCTION public.ttl_notifications_after_feedback_staff_response_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '10s'
AS $function$
BEGIN
  IF NEW.author_kind='TTL_STAFF' AND NEW.visibility_class='CUSTOMER_VISIBLE' THEN
    PERFORM public.ttl_notifications_publish_feedback_customer_response_v2(
      NEW.feedback_id,NEW.message_id,NEW.workspace_id,NEW.author_user_id,NEW.created_at
    );
  END IF;
  RETURN NEW;
END
$function$;

ALTER FUNCTION public.ttl_notifications_after_feedback_staff_response_v2() OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_notifications_after_feedback_staff_response_v2()
  FROM PUBLIC,ttl_app_runtime,ttl_notifications_source_projector_worker,ttl_notifications_dispatcher_worker;

DROP TRIGGER IF EXISTS trg_ttl_notifications_after_feedback_staff_response_v2
  ON public.ttl_feedback_messages_v1;
CREATE TRIGGER trg_ttl_notifications_after_feedback_staff_response_v2
AFTER INSERT ON public.ttl_feedback_messages_v1
FOR EACH ROW
WHEN (NEW.author_kind='TTL_STAFF' AND NEW.visibility_class='CUSTOMER_VISIBLE')
EXECUTE FUNCTION public.ttl_notifications_after_feedback_staff_response_v2();

COMMENT ON FUNCTION public.ttl_notifications_publish_feedback_customer_response_v2(uuid,uuid,integer,integer,timestamptz) IS
'Creates one safe, idempotent Notifications V2 workspace inbox copy for the original feedback submitter after a verified TTL_STAFF customer-visible message. Does not expose message content or enqueue email.';

-- Backfill only through the same validated, idempotent publisher used by the trigger.
-- This repairs customer-visible staff replies already sent before FC-P10 was installed.
DO $fc_p10_backfill$
DECLARE
  v_message record;
BEGIN
  FOR v_message IN
    SELECT m.feedback_id,m.message_id,m.workspace_id,m.author_user_id,m.created_at
      FROM public.ttl_feedback_messages_v1 m
     WHERE m.author_kind='TTL_STAFF'
       AND m.visibility_class='CUSTOMER_VISIBLE'
     ORDER BY m.created_at,m.message_id
  LOOP
    PERFORM public.ttl_notifications_publish_feedback_customer_response_v2(
      v_message.feedback_id,v_message.message_id,v_message.workspace_id,
      v_message.author_user_id,v_message.created_at
    );
  END LOOP;
END
$fc_p10_backfill$;

COMMIT;