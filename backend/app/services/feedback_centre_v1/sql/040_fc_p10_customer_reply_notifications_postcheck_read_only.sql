-- FC-P10 / 040 — READ-ONLY postcheck for customer-visible TTL staff reply notifications.
DO $fc_p10_postcheck$
DECLARE
  v_trigger_count integer;
  v_publisher_owner text;
  v_trigger_owner text;
  v_publisher_security_definer boolean;
  v_trigger_security_definer boolean;
  v_workspace_rls boolean;
  v_inbox_rls boolean;
  v_missing_receipts integer;
  v_missing_inbox integer;
BEGIN
  IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner' THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_POSTCHECK_WRONG_DATABASE_OR_ROLE';
  END IF;

  SELECT count(*) INTO v_trigger_count
    FROM pg_trigger
   WHERE tgrelid='public.ttl_feedback_messages_v1'::regclass
     AND tgname='trg_ttl_notifications_after_feedback_staff_response_v2'
     AND NOT tgisinternal;

  SELECT pg_get_userbyid(p.proowner),p.prosecdef
    INTO v_publisher_owner,v_publisher_security_definer
    FROM pg_proc p
   WHERE p.oid=to_regprocedure(
     'public.ttl_notifications_publish_feedback_customer_response_v2(uuid,uuid,integer,integer,timestamptz)'
   );
  SELECT pg_get_userbyid(p.proowner),p.prosecdef
    INTO v_trigger_owner,v_trigger_security_definer
    FROM pg_proc p
   WHERE p.oid=to_regprocedure(
     'public.ttl_notifications_after_feedback_staff_response_v2()'
   );

  SELECT relrowsecurity AND relforcerowsecurity INTO v_workspace_rls
    FROM pg_class WHERE oid='public.ttl_notification_event_receipts_v2'::regclass;
  SELECT relrowsecurity AND relforcerowsecurity INTO v_inbox_rls
    FROM pg_class WHERE oid='public.ttl_notifications_inbox_v2'::regclass;

  SELECT count(*) INTO v_missing_receipts
    FROM public.ttl_feedback_messages_v1 m
   JOIN public.ttl_feedback_items_v1 i
     ON i.feedback_id=m.feedback_id AND i.workspace_id=m.workspace_id
   WHERE m.author_kind='TTL_STAFF'
     AND m.visibility_class='CUSTOMER_VISIBLE'
     AND m.author_user_id<>i.submitter_user_id
     AND i.allow_contact IS TRUE
     AND i.contact_channel='IN_APP'
     AND NOT EXISTS (
       SELECT 1 FROM public.ttl_notification_event_receipts_v2 r
        WHERE r.scope_kind='WORKSPACE'
          AND r.workspace_id=m.workspace_id
          AND r.source_domain='feedback_centre'
          AND r.source_event_id='feedback-response:' || m.message_id::text
     );

  SELECT count(*) INTO v_missing_inbox
    FROM public.ttl_feedback_messages_v1 m
    JOIN public.ttl_feedback_items_v1 i
      ON i.feedback_id=m.feedback_id AND i.workspace_id=m.workspace_id
    JOIN public.workspace_memberships wm
      ON wm.workspace_id=i.workspace_id
     AND wm.user_id=i.submitter_user_id
     AND wm.membership_status='active'
    LEFT JOIN public.ttl_workspace_notification_policies_v2 wp
      ON wp.workspace_id=i.workspace_id
    LEFT JOIN public.ttl_user_notification_preferences_v2 up
      ON up.workspace_id=i.workspace_id AND up.user_id=i.submitter_user_id
   WHERE m.author_kind='TTL_STAFF'
     AND m.visibility_class='CUSTOMER_VISIBLE'
     AND m.author_user_id<>i.submitter_user_id
     AND i.allow_contact IS TRUE
     AND i.contact_channel='IN_APP'
     AND COALESCE(wp.notifications_enabled,true)
     AND COALESCE(wp.in_app_enabled,true)
     AND COALESCE(up.in_app_enabled,true)
     AND NOT EXISTS (
       SELECT 1
         FROM public.ttl_notification_event_receipts_v2 r
         JOIN public.ttl_notifications_inbox_v2 n
           ON n.workspace_id=r.workspace_id AND n.receipt_id=r.receipt_id
        WHERE r.scope_kind='WORKSPACE'
          AND r.workspace_id=m.workspace_id
          AND r.source_domain='feedback_centre'
          AND r.source_event_id='feedback-response:' || m.message_id::text
          AND n.scope_kind='WORKSPACE'
          AND n.recipient_user_id=i.submitter_user_id
          AND n.in_app_visible
     );

  IF v_trigger_count<>1
     OR v_publisher_owner IS DISTINCT FROM 'neondb_owner'
     OR v_trigger_owner IS DISTINCT FROM 'neondb_owner'
     OR NOT COALESCE(v_publisher_security_definer,false)
     OR NOT COALESCE(v_trigger_security_definer,false)
     OR NOT COALESCE(v_workspace_rls,false)
     OR NOT COALESCE(v_inbox_rls,false)
     OR v_missing_receipts<>0
     OR v_missing_inbox<>0
     OR has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','DELETE')
     OR has_function_privilege(
       'ttl_app_runtime',
       'public.ttl_notifications_publish_feedback_customer_response_v2(uuid,uuid,integer,integer,timestamptz)',
       'EXECUTE'
     )
     OR has_function_privilege(
       'ttl_app_runtime',
       'public.ttl_notifications_after_feedback_staff_response_v2()',
       'EXECUTE'
     ) THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_POSTCHECK_FAILED';
  END IF;

  RAISE NOTICE 'FC_P10_CUSTOMER_REPLY_NOTIFICATION_POSTCHECK=PASS';
END
$fc_p10_postcheck$;

SELECT
  (SELECT count(*) FROM pg_trigger
    WHERE tgrelid='public.ttl_feedback_messages_v1'::regclass
      AND tgname='trg_ttl_notifications_after_feedback_staff_response_v2'
      AND NOT tgisinternal) AS customer_reply_trigger_count,
  (SELECT count(*)
     FROM public.ttl_notification_event_receipts_v2
    WHERE scope_kind='WORKSPACE'
      AND source_domain='feedback_centre'
      AND source_event_type='FEEDBACK_CUSTOMER_RESPONSE_SENT') AS customer_reply_receipt_count,
  (SELECT count(*)
     FROM public.ttl_notifications_inbox_v2 n
     JOIN public.ttl_notification_event_receipts_v2 r
       ON r.workspace_id=n.workspace_id AND r.receipt_id=n.receipt_id
    WHERE n.scope_kind='WORKSPACE'
      AND n.in_app_visible
      AND r.source_domain='feedback_centre'
      AND r.source_event_type='FEEDBACK_CUSTOMER_RESPONSE_SENT') AS customer_reply_inbox_count,
  (SELECT relrowsecurity AND relforcerowsecurity
     FROM pg_class WHERE oid='public.ttl_notifications_inbox_v2'::regclass) AS inbox_rls_forced,
  has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','INSERT') AS runtime_direct_insert_denied,
  has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','DELETE') AS runtime_delete_denied;