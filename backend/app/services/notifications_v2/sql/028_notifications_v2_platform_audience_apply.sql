-- NOTIFICATIONS V2 / PLATFORM AUDIENCE / 028 — ADDITIVE APPLY
-- Execute only after 027 passes. This extends existing Notifications V2 receipts
-- and inbox rows; no parallel platform notification table is created.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '60s';
SET LOCAL search_path TO pg_catalog, public;

DO $platform_audience_guard$
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_APPLY_WRONG_DATABASE_OR_ROLE';
  END IF;
  IF to_regclass('public.ttl_notification_event_receipts_v2') IS NULL
     OR to_regclass('public.ttl_notifications_inbox_v2') IS NULL
     OR to_regclass('public.ttl_feedback_items_v1') IS NULL
     OR to_regclass('public.ttl_feedback_events_v1') IS NULL
     OR to_regclass('public.ttl_feedback_platform_access_grants_v1') IS NULL THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_REQUIRED_OBJECT_MISSING';
  END IF;
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
     WHERE table_schema='public'
       AND ((table_name='ttl_notification_event_receipts_v2' AND column_name='scope_kind')
         OR (table_name='ttl_notifications_inbox_v2' AND column_name='scope_kind'))
  ) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PARTIAL_INSTALLATION_FOUND';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles
     WHERE rolname='neondb_owner' AND (rolsuper OR rolbypassrls)
  ) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_OWNER_MUST_BYPASS_RLS_FOR_FIXED_PATH_PUBLISHER';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles
     WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls
  ) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_RUNTIME_ROLE_UNSAFE';
  END IF;
END
$platform_audience_guard$;

-- Serialize the cutover with feedback submission writes. This prevents a
-- submission from landing between the legacy backfill and shared-trigger
-- replacement, where it could otherwise be published only to the old table.
LOCK TABLE public.ttl_feedback_events_v1 IN SHARE ROW EXCLUSIVE MODE;

-- Explicit audience scope is independent from workspace identity. Workspace
-- rows retain their current non-null workspace_id. Platform rows have NULL.
ALTER TABLE public.ttl_notification_event_receipts_v2
  ADD COLUMN scope_kind varchar(16) NOT NULL DEFAULT 'WORKSPACE';
ALTER TABLE public.ttl_notification_event_receipts_v2
  ALTER COLUMN workspace_id DROP NOT NULL;

ALTER TABLE public.ttl_notifications_inbox_v2
  ADD COLUMN scope_kind varchar(16) NOT NULL DEFAULT 'WORKSPACE';
ALTER TABLE public.ttl_notifications_inbox_v2
  ALTER COLUMN workspace_id DROP NOT NULL;

ALTER TABLE public.ttl_notification_event_receipts_v2
  DROP CONSTRAINT ck_ttl_notification_event_visibility_v2;
ALTER TABLE public.ttl_notification_event_receipts_v2
  ADD CONSTRAINT ck_ttl_notification_event_visibility_v2 CHECK (
    (scope_kind='WORKSPACE' AND workspace_id IS NOT NULL AND visibility_class='WORKSPACE_INTERNAL')
    OR
    (scope_kind='PLATFORM' AND workspace_id IS NULL AND visibility_class='PLATFORM_INTERNAL')
  );

ALTER TABLE public.ttl_notifications_inbox_v2
  DROP CONSTRAINT ck_ttl_notifications_inbox_template_v2;
ALTER TABLE public.ttl_notifications_inbox_v2
  ADD CONSTRAINT ck_ttl_notifications_inbox_scope_template_v2 CHECK (
    (scope_kind='WORKSPACE' AND workspace_id IS NOT NULL AND template_key='workspace_notice_v1')
    OR
    (scope_kind='PLATFORM' AND workspace_id IS NULL AND template_key='platform_notice_v1')
  );

-- Recipient identity is valid for both workspace and platform audience
-- rows. Keep the existing membership FK for workspace-scoped records.
ALTER TABLE public.ttl_notifications_inbox_v2
  ADD CONSTRAINT fk_ttl_notifications_inbox_recipient_user_v2
  FOREIGN KEY (recipient_user_id)
  REFERENCES public.users(id)
  ON DELETE CASCADE;

-- The legacy composite receipt FK remains authoritative for workspace rows.
-- A receipt_id FK additionally protects platform rows where workspace_id=NULL.
ALTER TABLE public.ttl_notifications_inbox_v2
  ADD CONSTRAINT fk_ttl_notifications_inbox_receipt_global_v2
  FOREIGN KEY (receipt_id)
  REFERENCES public.ttl_notification_event_receipts_v2(receipt_id)
  ON DELETE CASCADE;

CREATE UNIQUE INDEX uq_ttl_notification_event_receipt_platform_idempotency_v2
  ON public.ttl_notification_event_receipts_v2(source_domain,source_event_id)
  WHERE scope_kind='PLATFORM';

CREATE UNIQUE INDEX uq_ttl_notifications_inbox_platform_recipient_v2
  ON public.ttl_notifications_inbox_v2(receipt_id,recipient_user_id)
  WHERE scope_kind='PLATFORM';

CREATE INDEX ix_ttl_notifications_inbox_platform_recipient_created_v2
  ON public.ttl_notifications_inbox_v2(recipient_user_id,created_at DESC)
  WHERE scope_kind='PLATFORM' AND in_app_visible=true;

-- Platform access is added as a separate permissive RLS branch. Existing
-- workspace policies remain unchanged and still require the workspace/user pair.
-- A narrow SECURITY DEFINER predicate avoids recursive RLS: receipt
-- visibility is established by checking the caller's own inbox copy while
-- executing as the trusted owner, which bypasses RLS on that lookup.
CREATE FUNCTION public.ttl_notifications_platform_receipt_visible_to_current_user_v2(
  p_receipt_id uuid
) RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
AS $function$
  SELECT session_user='ttl_app_runtime'
     AND EXISTS (
       SELECT 1
         FROM public.ttl_notifications_inbox_v2 i
        WHERE i.receipt_id=p_receipt_id
          AND i.scope_kind='PLATFORM'
          AND i.workspace_id IS NULL
          AND i.recipient_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
          AND i.in_app_visible=true
          AND i.template_key='platform_notice_v1'
     )
$function$;
ALTER FUNCTION public.ttl_notifications_platform_receipt_visible_to_current_user_v2(uuid)
  OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_notifications_platform_receipt_visible_to_current_user_v2(uuid)
  FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_platform_receipt_visible_to_current_user_v2(uuid)
  TO ttl_app_runtime;

CREATE POLICY ttl_notification_event_receipts_platform_select_v2
ON public.ttl_notification_event_receipts_v2
FOR SELECT TO ttl_app_runtime
USING (
  scope_kind='PLATFORM'
  AND workspace_id IS NULL
  AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
  AND public.ttl_notifications_platform_receipt_visible_to_current_user_v2(receipt_id)
);

CREATE POLICY ttl_notifications_inbox_platform_recipient_select_v2
ON public.ttl_notifications_inbox_v2
FOR SELECT TO ttl_app_runtime
USING (
  scope_kind='PLATFORM'
  AND workspace_id IS NULL
  AND recipient_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
  AND in_app_visible=true
  AND template_key='platform_notice_v1'
  AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
);

CREATE POLICY ttl_notifications_inbox_platform_recipient_update_v2
ON public.ttl_notifications_inbox_v2
FOR UPDATE TO ttl_app_runtime
USING (
  scope_kind='PLATFORM'
  AND workspace_id IS NULL
  AND recipient_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
  AND in_app_visible=true
  AND template_key='platform_notice_v1'
  AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
)
WITH CHECK (
  scope_kind='PLATFORM'
  AND workspace_id IS NULL
  AND recipient_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
  AND in_app_visible=true
  AND template_key='platform_notice_v1'
  AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
);

-- SECURITY DEFINER publisher owner policies are narrowly read-scoped on the
-- three canonical source tables and write-scoped to platform receipt/inbox rows.
CREATE POLICY ttl_notifications_platform_feedback_owner_read_items_v2
ON public.ttl_feedback_items_v1 FOR SELECT TO neondb_owner USING (true);
CREATE POLICY ttl_notifications_platform_feedback_owner_read_events_v2
ON public.ttl_feedback_events_v1 FOR SELECT TO neondb_owner USING (true);
CREATE POLICY ttl_notifications_platform_feedback_owner_read_grants_v2
ON public.ttl_feedback_platform_access_grants_v1 FOR SELECT TO neondb_owner USING (true);

CREATE POLICY ttl_notification_event_receipts_platform_owner_v2
ON public.ttl_notification_event_receipts_v2
FOR ALL TO neondb_owner
USING (true) WITH CHECK (true);

CREATE POLICY ttl_notifications_inbox_platform_owner_v2
ON public.ttl_notifications_inbox_v2
FOR ALL TO neondb_owner
USING (true) WITH CHECK (true);

-- Import legacy FC-P09 recipient copies, if an earlier acceptance run
-- installed its dedicated projection. Preserve all old rows and states.
DO $platform_legacy_copy$
BEGIN
  IF to_regclass('public.ttl_platform_notifications_v2') IS NOT NULL THEN
    INSERT INTO public.ttl_notification_event_receipts_v2 (
      scope_kind,workspace_id,source_domain,source_event_id,schema_version,
      source_event_type,source_entity_type,source_entity_id,occurred_at,
      actor_kind,actor_id,severity,visibility_class,correlation_id,causation_id,
      safe_context_json,payload_sha256
    )
    SELECT DISTINCT ON (
      l.source_domain,
      COALESCE('feedback-submitted:' || submitted.event_id::text,l.source_event_id)
    )
      'PLATFORM',NULL,l.source_domain,
      COALESCE('feedback-submitted:' || submitted.event_id::text,l.source_event_id),
      1,l.source_event_type,l.source_entity_type,l.source_entity_id,
      COALESCE(submitted.occurred_at,l.occurred_at),
      'SERVICE','feedback_centre_legacy_migration','INFO','PLATFORM_INTERNAL',
      l.source_entity_id,l.source_event_id,'{}'::jsonb,
      encode(sha256(convert_to(
        l.source_domain || '|' ||
        COALESCE('feedback-submitted:' || submitted.event_id::text,l.source_event_id) || '|' ||
        l.source_entity_id || '|' ||
        COALESCE(submitted.occurred_at,l.occurred_at)::text,'UTF8'
      )),'hex')
    FROM public.ttl_platform_notifications_v2 l
    JOIN public.ttl_feedback_items_v1 f
      ON f.feedback_id::text=l.source_entity_id
     AND f.feedback_type_code IS DISTINCT FROM 'security_privacy'
    LEFT JOIN LATERAL (
      SELECT e.event_id,e.occurred_at
        FROM public.ttl_feedback_events_v1 e
       WHERE e.feedback_id::text=l.source_entity_id
         AND e.event_code='SUBMITTED'
         AND e.actor_kind='CUSTOMER'
         AND e.visibility_class='CUSTOMER_VISIBLE'
       ORDER BY e.occurred_at,e.event_id
       LIMIT 1
    ) submitted ON true
    WHERE l.source_domain='feedback_centre'
      AND l.source_event_type='FEEDBACK_SUBMITTED'
      AND l.source_entity_type='feedback_item'
    ORDER BY
      l.source_domain,
      COALESCE('feedback-submitted:' || submitted.event_id::text,l.source_event_id),
      l.created_at
    ON CONFLICT (source_domain,source_event_id) WHERE scope_kind='PLATFORM' DO NOTHING;

    INSERT INTO public.ttl_notifications_inbox_v2 (
      scope_kind,workspace_id,receipt_id,recipient_user_id,
      template_key,title_text,summary_text,in_app_visible,recipient_state,
      created_at,read_at,archived_at,updated_at
    )
    SELECT
      'PLATFORM',NULL,r.receipt_id,l.recipient_user_id,
      'platform_notice_v1',l.title_text,l.summary_text,true,l.recipient_state,
      l.created_at,l.read_at,l.archived_at,l.updated_at
    FROM public.ttl_platform_notifications_v2 l
    JOIN public.ttl_feedback_items_v1 f
      ON f.feedback_id::text=l.source_entity_id
     AND f.feedback_type_code IS DISTINCT FROM 'security_privacy'
    LEFT JOIN LATERAL (
      SELECT e.event_id
        FROM public.ttl_feedback_events_v1 e
       WHERE e.feedback_id::text=l.source_entity_id
         AND e.event_code='SUBMITTED'
         AND e.actor_kind='CUSTOMER'
         AND e.visibility_class='CUSTOMER_VISIBLE'
       ORDER BY e.occurred_at,e.event_id
       LIMIT 1
    ) submitted ON true
    JOIN public.ttl_notification_event_receipts_v2 r
      ON r.scope_kind='PLATFORM'
     AND r.source_domain=l.source_domain
     AND r.source_event_id=COALESCE(
       'feedback-submitted:' || submitted.event_id::text,l.source_event_id
     )
    WHERE l.source_domain='feedback_centre'
      AND l.source_event_type='FEEDBACK_SUBMITTED'
      AND l.source_entity_type='feedback_item'
    ON CONFLICT (receipt_id,recipient_user_id) WHERE scope_kind='PLATFORM' DO NOTHING;

    -- The legacy table, rows, policies and old function remain for historical inspection.
  END IF;
END
$platform_legacy_copy$;

-- SECURITY DEFINER publisher

CREATE FUNCTION public.ttl_notifications_publish_feedback_submission_v2(
  p_feedback_id uuid,
  p_event_id uuid,
  p_occurred_at timestamptz
) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '10s'
AS $function$
DECLARE
  v_item record;
  v_receipt_id uuid;
  v_source_event_id varchar(128);
  v_inserted integer := 0;
BEGIN
  IF current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PUBLISHER_OWNER_REQUIRED' USING ERRCODE='42501';
  END IF;
  IF p_feedback_id IS NULL OR p_event_id IS NULL OR p_occurred_at IS NULL THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PUBLISHER_REQUIRED_ID_MISSING' USING ERRCODE='22023';
  END IF;

  SELECT i.feedback_id,i.workspace_id,i.submitter_user_id,i.public_reference,i.feedback_type_code,i.workflow_status
    INTO v_item
    FROM public.ttl_feedback_items_v1 i
   WHERE i.feedback_id=p_feedback_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_FEEDBACK_SOURCE_NOT_FOUND' USING ERRCODE='P0002';
  END IF;

  IF v_item.workflow_status <> 'RECEIVED'
     OR NOT EXISTS (
       SELECT 1 FROM public.ttl_feedback_events_v1 e
        WHERE e.event_id=p_event_id
          AND e.feedback_id=v_item.feedback_id
          AND e.workspace_id=v_item.workspace_id
          AND e.event_code='SUBMITTED'
          AND e.actor_kind='CUSTOMER'
          AND e.actor_user_id=v_item.submitter_user_id
          AND e.visibility_class='CUSTOMER_VISIBLE'
     ) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_CANONICAL_SUBMISSION_EVENT_NOT_FOUND' USING ERRCODE='23514';
  END IF;

  -- Restricted security/privacy feedback never enters general triage inboxes.
  IF v_item.feedback_type_code='security_privacy' THEN
    RETURN 0;
  END IF;

  v_source_event_id := 'feedback-submitted:' || p_event_id::text;

  INSERT INTO public.ttl_notification_event_receipts_v2 (
    scope_kind,workspace_id,source_domain,source_event_id,schema_version,
    source_event_type,source_entity_type,source_entity_id,occurred_at,
    actor_kind,actor_id,severity,visibility_class,correlation_id,causation_id,
    safe_context_json,payload_sha256
  ) VALUES (
    'PLATFORM',NULL,'feedback_centre',v_source_event_id,1,
    'FEEDBACK_SUBMITTED','feedback_item',v_item.feedback_id::text,p_occurred_at,
    'SERVICE','feedback_centre_notification_publisher','INFO','PLATFORM_INTERNAL',
    v_item.feedback_id::text,p_event_id::text,'{}'::jsonb,
    encode(sha256(convert_to(v_source_event_id || '|' || v_item.public_reference || '|' || p_occurred_at::text,'UTF8')),'hex')
  )
  ON CONFLICT (source_domain,source_event_id) WHERE scope_kind='PLATFORM' DO NOTHING
  RETURNING receipt_id INTO v_receipt_id;

  IF v_receipt_id IS NULL THEN
    SELECT r.receipt_id INTO v_receipt_id
      FROM public.ttl_notification_event_receipts_v2 r
     WHERE r.scope_kind='PLATFORM'
       AND r.source_domain='feedback_centre'
       AND r.source_event_id=v_source_event_id;
  END IF;
  IF v_receipt_id IS NULL THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_RECEIPT_RESOLUTION_FAILED';
  END IF;

  INSERT INTO public.ttl_notifications_inbox_v2 (
    scope_kind,workspace_id,receipt_id,recipient_user_id,template_key,
    title_text,summary_text,in_app_visible,recipient_state
  )
  SELECT
    'PLATFORM',NULL,v_receipt_id,g.user_id,'platform_notice_v1',
    'New customer feedback submitted',
    'Feedback ' || v_item.public_reference || ' is awaiting triage.',
    true,'UNREAD'
  FROM public.ttl_feedback_platform_access_grants_v1 g
  JOIN public.users u ON u.id=g.user_id
  WHERE g.capability_code='feedback.triage'
    AND g.grant_status='ACTIVE'
    AND g.effective_from <= transaction_timestamp()
    AND (g.expires_at IS NULL OR g.expires_at > transaction_timestamp())
    AND g.revoked_at IS NULL
    AND u.email_verified IS TRUE
  ON CONFLICT (receipt_id,recipient_user_id) WHERE scope_kind='PLATFORM' DO NOTHING;

  GET DIAGNOSTICS v_inserted = ROW_COUNT;
  RETURN v_inserted;
END
$function$;

ALTER FUNCTION public.ttl_notifications_publish_feedback_submission_v2(uuid,uuid,timestamptz)
  OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_notifications_publish_feedback_submission_v2(uuid,uuid,timestamptz)
  FROM PUBLIC,ttl_app_runtime;

CREATE FUNCTION public.ttl_notifications_after_feedback_submission_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '10s'
AS $function$
BEGIN
  IF NEW.event_code='SUBMITTED'
     AND NEW.actor_kind='CUSTOMER'
     AND NEW.visibility_class='CUSTOMER_VISIBLE' THEN
    PERFORM public.ttl_notifications_publish_feedback_submission_v2(
      NEW.feedback_id,NEW.event_id,NEW.occurred_at
    );
  END IF;
  RETURN NEW;
END
$function$;

ALTER FUNCTION public.ttl_notifications_after_feedback_submission_v2() OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_notifications_after_feedback_submission_v2() FROM PUBLIC,ttl_app_runtime;

DROP TRIGGER IF EXISTS trg_ttl_notifications_after_feedback_submission_v2
  ON public.ttl_feedback_events_v1;
-- Retire the obsolete dedicated-table trigger even if the historical
-- projection was removed manually after a prior migration.
DROP TRIGGER IF EXISTS trg_ttl_feedback_notifications_after_submission_v2
  ON public.ttl_feedback_events_v1;
DROP TRIGGER IF EXISTS trg_ttl_notifications_after_feedback_submission_v2
  ON public.ttl_feedback_events_v1;
CREATE TRIGGER trg_ttl_notifications_after_feedback_submission_v2
AFTER INSERT ON public.ttl_feedback_events_v1
FOR EACH ROW
WHEN (NEW.event_code='SUBMITTED' AND NEW.actor_kind='CUSTOMER')
EXECUTE FUNCTION public.ttl_notifications_after_feedback_submission_v2();

COMMIT;
