-- FC-P02 / 008 — ADDITIVE CUSTOMER WITHDRAWAL RLS POLICY UPDATE
-- Customer withdrawal is an append-only event. It never changes item status.
BEGIN;

DROP POLICY IF EXISTS ttl_feedback_events_insert_v1 ON public.ttl_feedback_events_v1;
CREATE POLICY ttl_feedback_events_insert_v1 ON public.ttl_feedback_events_v1
  FOR INSERT TO ttl_app_runtime WITH CHECK (
    (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND actor_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND actor_kind='TTL_STAFF'
      AND visibility_class='INTERNAL_ONLY'
      AND EXISTS (SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_events_v1.feedback_id
          AND i.workspace_id=ttl_feedback_events_v1.workspace_id
          AND (
            i.feedback_type_code <> 'security_privacy'
            OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
          )
      )
    )
    OR (
      workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
      AND actor_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND actor_kind='CUSTOMER'
      AND visibility_class='CUSTOMER_VISIBLE'
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_events_v1.feedback_id
          AND i.workspace_id=ttl_feedback_events_v1.workspace_id
          AND i.submitter_user_id=actor_user_id
          AND i.feedback_type_code <> 'security_privacy'
          AND (
            (
              event_code='SUBMITTED'
              AND from_status IS NULL
              AND to_status='RECEIVED'
              AND i.workflow_status='RECEIVED'
            )
            OR (
              event_code='WITHDRAWAL_REQUESTED'
              AND from_status=to_status
              AND from_status IN (
                'RECEIVED','TRIAGE','UNDER_REVIEW','INVESTIGATION',
                'AWAITING_SUBMITTER','ACTION_TRACKING','RESOLVED'
              )
              AND i.workflow_status=from_status
            )
          )
      )
    )
  );

COMMIT;
