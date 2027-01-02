-- Notifications V2 platform-wide workspace email pause.
-- This migration does not affect the shared authentication/security email sender.
BEGIN;

DO $preconditions$
BEGIN
  IF current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'Notifications V2 platform email pause must be applied by neondb_owner';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND (rolsuper OR rolbypassrls)) THEN
    RAISE EXCEPTION 'neondb_owner must bypass RLS for the platform policy guard';
  END IF;
  IF to_regclass('public.ttl_workspace_notification_policies_v2') IS NULL
     OR to_regclass('public.ttl_user_notification_preferences_v2') IS NULL
     OR to_regclass('public.ttl_notification_delivery_outbox_v2') IS NULL
     OR to_regclass('public.ttl_notification_delivery_attempts_v2') IS NULL THEN
    RAISE EXCEPTION 'Notifications V2 policy, outbox, and attempt tables must exist';
  END IF;
  IF to_regprocedure('public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text)') IS NULL
     OR to_regprocedure('public.ttl_notifications_claim_next_email_delivery_v2(text,integer)') IS NULL THEN
    RAISE EXCEPTION 'Notifications V2 enqueue and claim functions must exist';
  END IF;
  IF to_regclass('public.ttl_notifications_platform_delivery_policy_v2') IS NOT NULL
     OR to_regprocedure('public.ttl_notifications_workspace_email_available_v2()') IS NOT NULL THEN
    RAISE EXCEPTION 'Platform email pause migration objects already exist; inspect before reapplying';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls) THEN
    RAISE EXCEPTION 'ttl_app_runtime missing or has unsafe elevated attributes';
  END IF;
END;
$preconditions$;

CREATE TABLE public.ttl_notifications_platform_delivery_policy_v2 (
  singleton_id boolean PRIMARY KEY DEFAULT true,
  workspace_email_enabled boolean NOT NULL DEFAULT false,
  policy_version integer NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ck_ttl_notifications_platform_delivery_singleton_v2 CHECK (singleton_id IS TRUE),
  CONSTRAINT ck_ttl_notifications_platform_delivery_version_v2 CHECK (policy_version >= 1)
);
ALTER TABLE public.ttl_notifications_platform_delivery_policy_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notifications_platform_delivery_policy_v2 FORCE ROW LEVEL SECURITY;

INSERT INTO public.ttl_notifications_platform_delivery_policy_v2 (
  singleton_id, workspace_email_enabled, policy_version
) VALUES (true, false, 1);

REVOKE ALL ON TABLE public.ttl_notifications_platform_delivery_policy_v2 FROM PUBLIC;
REVOKE ALL ON TABLE public.ttl_notifications_platform_delivery_policy_v2 FROM ttl_app_runtime;

CREATE OR REPLACE FUNCTION public.ttl_notifications_workspace_email_available_v2()
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
AS $function$
  SELECT COALESCE(
    (SELECT p.workspace_email_enabled
       FROM public.ttl_notifications_platform_delivery_policy_v2 p
      WHERE p.singleton_id IS TRUE),
    false
  );
$function$;
ALTER FUNCTION public.ttl_notifications_workspace_email_available_v2() OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_notifications_workspace_email_available_v2() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_workspace_email_available_v2() TO ttl_app_runtime;

-- The platform pause is separate from recipient consent. Leave personal opt-in records untouched.
-- Also explicitly switch off the workspace-level email permission for all existing workspaces.
UPDATE public.ttl_workspace_notification_policies_v2
   SET email_enabled = false,
       policy_version = policy_version + 1,
       updated_at = now()
 WHERE email_enabled IS TRUE;

-- Close active email work without converting it into a member opt-out or allowing later replay.
ALTER TABLE public.ttl_notification_delivery_outbox_v2
  DROP CONSTRAINT ck_ttl_notification_delivery_suppression_v2;
ALTER TABLE public.ttl_notification_delivery_outbox_v2
  ADD CONSTRAINT ck_ttl_notification_delivery_suppression_v2
  CHECK (
    suppression_reason IS NULL OR suppression_reason IN (
      'WORKSPACE_NOTIFICATIONS_DISABLED',
      'WORKSPACE_EMAIL_DISABLED',
      'RECIPIENT_EMAIL_DISABLED',
      'RECIPIENT_EMAIL_UNVERIFIED',
      'RECIPIENT_MEMBERSHIP_INACTIVE',
      'RECIPIENT_EMAIL_SUPPRESSED',
      'PLATFORM_EMAIL_PAUSED'
    )
  );

UPDATE public.ttl_notification_delivery_attempts_v2 a
   SET attempt_status = 'ABANDONED',
       error_type = 'platform_email_paused',
       completed_at = now()
 WHERE a.attempt_status = 'STARTED'
   AND EXISTS (
     SELECT 1
       FROM public.ttl_notification_delivery_outbox_v2 o
      WHERE o.workspace_id = a.workspace_id
        AND o.delivery_id = a.delivery_id
        AND o.delivery_status IN ('PENDING','RETRY_SCHEDULED','PROCESSING')
   );

UPDATE public.ttl_notification_delivery_outbox_v2 o
   SET delivery_status = 'SUPPRESSED',
       suppression_reason = 'PLATFORM_EMAIL_PAUSED',
       lease_owner = NULL,
       lease_token = NULL,
       lease_expires_at = NULL,
       updated_at = now()
 WHERE o.delivery_status IN ('PENDING','RETRY_SCHEDULED','PROCESSING');

-- Enqueue continues to persist the in-app inbox copy, but cannot create an email row.
CREATE OR REPLACE FUNCTION public.ttl_notifications_enqueue_recipient_v2(p_workspace_id integer, p_receipt_id uuid, p_recipient_user_id integer, p_template_key text, p_title_text text, p_summary_text text)
 RETURNS TABLE(result_code text, notification_id uuid, email_delivery_id uuid)
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_actor_user_id integer;
    v_actor_active boolean;
    v_recipient_active boolean;
    v_workspace_notifications_enabled boolean;
    v_workspace_in_app_enabled boolean;
    v_workspace_email_enabled boolean;
    v_user_in_app_enabled boolean;
    v_user_email_enabled boolean;
    v_email_verified boolean;
    v_notification_id uuid;
    v_email_delivery_id uuid;
    v_in_app_visible boolean;
    v_email_eligible boolean;
    v_platform_email_enabled boolean;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_CALLER_NOT_ALLOWED';
    END IF;
    IF p_workspace_id IS NULL OR p_recipient_user_id IS NULL OR p_receipt_id IS NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_REQUIRED_ID_MISSING';
    END IF;
    IF COALESCE(NULLIF(current_setting('ttl.workspace_id', true), '')::integer, -1) <> p_workspace_id THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_WORKSPACE_CONTEXT_MISMATCH';
    END IF;
    v_actor_user_id := COALESCE(NULLIF(current_setting('ttl.user_id', true), '')::integer, -1);
    IF v_actor_user_id <= 0 THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_VERIFIED_ACTOR_REQUIRED';
    END IF;
    IF p_template_key IS DISTINCT FROM 'workspace_notice_v1'
       OR length(btrim(COALESCE(p_title_text,''))) NOT BETWEEN 1 AND 160
       OR length(btrim(COALESCE(p_summary_text,''))) NOT BETWEEN 1 AND 1000
       OR COALESCE(p_title_text,'') ~ '[[:cntrl:]]' THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_RENDER_FIELDS_INVALID';
    END IF;
    SELECT EXISTS (
        SELECT 1 FROM public.workspace_memberships m
        WHERE m.workspace_id=p_workspace_id AND m.user_id=v_actor_user_id AND m.membership_status='active'
    ) INTO v_actor_active;
    IF NOT v_actor_active THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_ACTOR_NOT_ACTIVE_MEMBER';
    END IF;
    SELECT EXISTS (
        SELECT 1 FROM public.workspace_memberships m
        WHERE m.workspace_id=p_workspace_id AND m.user_id=p_recipient_user_id AND m.membership_status='active'
    ) INTO v_recipient_active;
    IF NOT v_recipient_active THEN
        RETURN QUERY SELECT 'SUPPRESSED_RECIPIENT_MEMBERSHIP'::text, NULL::uuid, NULL::uuid;
        RETURN;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.ttl_notification_event_receipts_v2 r
        WHERE r.workspace_id=p_workspace_id AND r.receipt_id=p_receipt_id
    ) THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_EVENT_RECEIPT_NOT_FOUND';
    END IF;
    SELECT COALESCE(p.notifications_enabled,true), COALESCE(p.in_app_enabled,true), COALESCE(p.email_enabled,false)
      INTO v_workspace_notifications_enabled, v_workspace_in_app_enabled, v_workspace_email_enabled
      FROM (SELECT 1) seed LEFT JOIN public.ttl_workspace_notification_policies_v2 p ON p.workspace_id=p_workspace_id;
    SELECT COALESCE(p.in_app_enabled,true), COALESCE(p.email_enabled,false)
      INTO v_user_in_app_enabled, v_user_email_enabled
      FROM (SELECT 1) seed LEFT JOIN public.ttl_user_notification_preferences_v2 p
        ON p.workspace_id=p_workspace_id AND p.user_id=p_recipient_user_id;
    IF NOT v_workspace_notifications_enabled THEN
        RETURN QUERY SELECT 'SUPPRESSED_WORKSPACE_POLICY'::text, NULL::uuid, NULL::uuid;
        RETURN;
    END IF;
    v_in_app_visible := v_workspace_in_app_enabled AND v_user_in_app_enabled;
    v_platform_email_enabled := public.ttl_notifications_workspace_email_available_v2();
    v_email_eligible := v_platform_email_enabled AND v_workspace_email_enabled AND v_user_email_enabled;
    IF NOT v_in_app_visible AND NOT v_email_eligible THEN
        RETURN QUERY SELECT 'SUPPRESSED_RECIPIENT_PREFERENCES'::text, NULL::uuid, NULL::uuid;
        RETURN;
    END IF;

    INSERT INTO public.ttl_notifications_inbox_v2 (
        workspace_id, receipt_id, recipient_user_id, template_key,
        title_text, summary_text, in_app_visible, recipient_state
    ) VALUES (
        p_workspace_id, p_receipt_id, p_recipient_user_id, p_template_key,
        btrim(p_title_text), btrim(p_summary_text), v_in_app_visible, 'UNREAD'
    )
    ON CONFLICT (workspace_id, receipt_id, recipient_user_id) DO NOTHING
    RETURNING ttl_notifications_inbox_v2.notification_id INTO v_notification_id;

    IF v_notification_id IS NULL THEN
        SELECT n.notification_id INTO v_notification_id
        FROM public.ttl_notifications_inbox_v2 n
        WHERE n.workspace_id=p_workspace_id AND n.receipt_id=p_receipt_id AND n.recipient_user_id=p_recipient_user_id;
        RETURN QUERY SELECT 'DUPLICATE'::text, v_notification_id, NULL::uuid;
        RETURN;
    END IF;

    IF v_email_eligible THEN
        SELECT u.email_verified INTO v_email_verified
        FROM public.users u WHERE u.id=p_recipient_user_id;
        INSERT INTO public.ttl_notification_delivery_outbox_v2 (
            workspace_id, notification_id, channel, provider, delivery_status, suppression_reason
        ) VALUES (
            p_workspace_id, v_notification_id, 'EMAIL', 'RESEND',
            CASE WHEN COALESCE(v_email_verified,false) THEN 'PENDING' ELSE 'SUPPRESSED' END,
            CASE WHEN COALESCE(v_email_verified,false) THEN NULL ELSE 'RECIPIENT_EMAIL_UNVERIFIED' END
        )
        ON CONFLICT (workspace_id, notification_id, channel) DO NOTHING
        RETURNING ttl_notification_delivery_outbox_v2.delivery_id INTO v_email_delivery_id;
    END IF;
    RETURN QUERY SELECT 'CREATED'::text, v_notification_id, v_email_delivery_id;
END;
$function$;


-- A worker started later is unable to claim workspace email while the pause is active.
CREATE OR REPLACE FUNCTION public.ttl_notifications_claim_next_email_delivery_v2(p_worker_id text, p_lease_seconds integer DEFAULT 180)
 RETURNS TABLE(out_delivery_id uuid, out_notification_id uuid, out_workspace_id integer, out_recipient_user_id integer, out_attempt_id uuid, out_attempt_number smallint, out_lease_token uuid, out_recipient_email text, out_template_key text, out_title_text text, out_summary_text text)
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_delivery_id uuid;
    v_workspace_id integer;
    v_notification_id uuid;
    v_current_status text;
    v_attempt_count smallint;
    v_max_attempts smallint;
    v_old_lease_token uuid;
    v_member_status text;
    v_email text;
    v_email_verified boolean;
    v_workspace_notifications_enabled boolean;
    v_workspace_email_enabled boolean;
    v_user_email_enabled boolean;
    v_template_key text;
    v_title_text text;
    v_summary_text text;
    v_suppression_reason text;
    v_new_lease_token uuid;
    v_attempt_id uuid;
    v_attempt_number smallint;
    v_scanned integer := 0;
BEGIN
    IF session_user <> 'ttl_notifications_dispatcher_worker'
       OR NOT pg_has_role(session_user, 'ttl_notifications_dispatcher', 'MEMBER') THEN
        RAISE EXCEPTION 'NOTIFICATIONS_DISPATCHER_CALLER_NOT_ALLOWED';
    END IF;
    IF p_worker_id IS NULL OR p_worker_id !~ '^[A-Za-z0-9._:-]{1,120}$'
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 600 THEN
        RAISE EXCEPTION 'NOTIFICATIONS_DISPATCHER_CLAIM_ARGUMENT_INVALID';
    END IF;

    -- Platform-wide fail-closed guard; queued legacy work is separately suppressed by migration.
    IF NOT public.ttl_notifications_workspace_email_available_v2() THEN
        RETURN;
    END IF;

    WHILE v_scanned < 50 LOOP
        v_scanned := v_scanned + 1;
        SELECT o.delivery_id, o.workspace_id, o.notification_id, o.delivery_status,
               o.attempt_count, o.max_attempts, o.lease_token
          INTO v_delivery_id, v_workspace_id, v_notification_id, v_current_status,
               v_attempt_count, v_max_attempts, v_old_lease_token
        FROM public.ttl_notification_delivery_outbox_v2 o
        WHERE (
            (o.delivery_status IN ('PENDING','RETRY_SCHEDULED') AND o.next_attempt_at <= now())
            OR (o.delivery_status='PROCESSING' AND o.lease_expires_at < now())
        )
        ORDER BY o.next_attempt_at, o.created_at, o.delivery_id
        LIMIT 1
        FOR UPDATE SKIP LOCKED;
        IF NOT FOUND THEN
            RETURN;
        END IF;

        IF v_current_status='PROCESSING' AND v_old_lease_token IS NOT NULL THEN
            UPDATE public.ttl_notification_delivery_attempts_v2 a
               SET attempt_status='ABANDONED', error_type='lease_expired', completed_at=now()
             WHERE a.workspace_id=v_workspace_id AND a.delivery_id=v_delivery_id
               AND a.lease_token=v_old_lease_token AND a.attempt_status='STARTED';
        END IF;

        IF v_attempt_count >= v_max_attempts THEN
            UPDATE public.ttl_notification_delivery_outbox_v2 o
               SET delivery_status='FAILED_FINAL', last_error_type='attempt_limit_exceeded',
                   lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=now()
             WHERE o.workspace_id=v_workspace_id AND o.delivery_id=v_delivery_id;
            CONTINUE;
        END IF;

        SELECT m.membership_status, u.email, u.email_verified,
               COALESCE(wp.notifications_enabled,true), COALESCE(wp.email_enabled,false),
               COALESCE(up.email_enabled,false), n.template_key, n.title_text, n.summary_text
          INTO v_member_status, v_email, v_email_verified,
               v_workspace_notifications_enabled, v_workspace_email_enabled,
               v_user_email_enabled, v_template_key, v_title_text, v_summary_text
        FROM public.ttl_notifications_inbox_v2 n
        LEFT JOIN public.workspace_memberships m
          ON m.workspace_id=n.workspace_id AND m.user_id=n.recipient_user_id
        LEFT JOIN public.users u ON u.id=n.recipient_user_id
        LEFT JOIN public.ttl_workspace_notification_policies_v2 wp ON wp.workspace_id=n.workspace_id
        LEFT JOIN public.ttl_user_notification_preferences_v2 up
          ON up.workspace_id=n.workspace_id AND up.user_id=n.recipient_user_id
        WHERE n.workspace_id=v_workspace_id AND n.notification_id=v_notification_id;

        v_suppression_reason := CASE
            WHEN v_member_status IS DISTINCT FROM 'active' THEN 'RECIPIENT_MEMBERSHIP_INACTIVE'
            WHEN COALESCE(v_workspace_notifications_enabled,false)=false THEN 'WORKSPACE_NOTIFICATIONS_DISABLED'
            WHEN COALESCE(v_workspace_email_enabled,false)=false THEN 'WORKSPACE_EMAIL_DISABLED'
            WHEN COALESCE(v_user_email_enabled,false)=false THEN 'RECIPIENT_EMAIL_DISABLED'
            WHEN COALESCE(v_email_verified,false)=false OR v_email IS NULL THEN 'RECIPIENT_EMAIL_UNVERIFIED'
            ELSE NULL
        END;
        IF v_suppression_reason IS NOT NULL THEN
            UPDATE public.ttl_notification_delivery_outbox_v2 o
               SET delivery_status='SUPPRESSED', suppression_reason=v_suppression_reason,
                   lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=now()
             WHERE o.workspace_id=v_workspace_id AND o.delivery_id=v_delivery_id;
            CONTINUE;
        END IF;

        v_attempt_number := v_attempt_count + 1;
        v_new_lease_token := gen_random_uuid();
        v_attempt_id := gen_random_uuid();
        UPDATE public.ttl_notification_delivery_outbox_v2 o
           SET delivery_status='PROCESSING', attempt_count=v_attempt_number,
               lease_owner=p_worker_id, lease_token=v_new_lease_token,
               lease_expires_at=now() + make_interval(secs => p_lease_seconds),
               next_attempt_at=now(), updated_at=now(), suppression_reason=NULL
         WHERE o.workspace_id=v_workspace_id AND o.delivery_id=v_delivery_id;
        INSERT INTO public.ttl_notification_delivery_attempts_v2 (
            attempt_id, workspace_id, delivery_id, attempt_number, lease_token,
            worker_id, provider, attempt_status
        ) VALUES (
            v_attempt_id, v_workspace_id, v_delivery_id, v_attempt_number,
            v_new_lease_token, p_worker_id, 'RESEND', 'STARTED'
        );

        RETURN QUERY SELECT v_delivery_id, v_notification_id, v_workspace_id,
                            (SELECT n.recipient_user_id FROM public.ttl_notifications_inbox_v2 n
                             WHERE n.workspace_id=v_workspace_id AND n.notification_id=v_notification_id),
                            v_attempt_id, v_attempt_number, v_new_lease_token,
                            v_email, v_template_key, v_title_text, v_summary_text;
        RETURN;
    END LOOP;
    RETURN;
END;
$function$;


COMMIT;
