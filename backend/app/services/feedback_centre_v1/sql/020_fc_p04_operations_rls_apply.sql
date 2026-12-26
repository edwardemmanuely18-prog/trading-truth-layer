-- FC-P04 / 020 — GRANT-AWARE OPERATIONS RLS AND MINIMUM PRIVILEGES
-- Transactional, additive policy/privilege upgrade. No table shape or data changes.
-- Attachment/storage runtime is deliberately untouched and remains disabled.
BEGIN;

LOCK TABLE public.ttl_feedback_items_v1,
  public.ttl_feedback_events_v1,
  public.ttl_feedback_assignments_v1,
  public.ttl_feedback_decisions_v1
  IN SHARE ROW EXCLUSIVE MODE;

DO $fc_p04_ops_apply_guard$
DECLARE
  v_table text;
  v_rls boolean;
  v_forced boolean;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
    RAISE EXCEPTION 'FC_P04_OPS_APPLY_ABORTED: ttl_app_runtime role missing';
  END IF;
  FOREACH v_table IN ARRAY ARRAY[
    'ttl_feedback_items_v1',
    'ttl_feedback_events_v1',
    'ttl_feedback_assignments_v1',
    'ttl_feedback_decisions_v1'
  ] LOOP
    SELECT c.relrowsecurity,c.relforcerowsecurity INTO v_rls,v_forced
    FROM pg_class c WHERE c.oid=to_regclass('public.' || v_table);
    IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
      RAISE EXCEPTION 'FC_P04_OPS_APPLY_ABORTED: RLS must be enabled and forced on %',v_table;
    END IF;
  END LOOP;
END;
$fc_p04_ops_apply_guard$;

-- Internal-only event metadata (including investigation notes) is readable
-- only in the independently granted record-management scope. Customer-visible
-- projections remain limited to the submitter or explicit shared-read scope.
DROP POLICY IF EXISTS ttl_feedback_events_select_v1
  ON public.ttl_feedback_events_v1;
CREATE POLICY ttl_feedback_events_select_v1
  ON public.ttl_feedback_events_v1
  FOR SELECT TO ttl_app_runtime
  USING (
    EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_events_v1.feedback_id
        AND i.workspace_id=ttl_feedback_events_v1.workspace_id
        AND (
          (
            COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
            AND (
              visibility_class='CUSTOMER_VISIBLE'
              OR COALESCE(NULLIF(current_setting('ttl.feedback_investigate_access',true),''),'false')='true'
            )
            AND (
              i.feedback_type_code <> 'security_privacy'
              OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
            )
          )
          OR (
            visibility_class='CUSTOMER_VISIBLE'
            AND workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
            AND i.feedback_type_code <> 'security_privacy'
            AND (
              i.submitter_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
              OR (
                i.visibility='WORKSPACE_SHARED'
                AND COALESCE(NULLIF(current_setting('ttl.feedback_shared_read',true),''),'false')='true'
              )
            )
          )
        )
    )
  );

-- Staff internal events require platform access + the dedicated investigate grant. Customer-visible
-- status/decision summaries additionally require the separately verified
-- feedback.respond capability mapped to feedback_respond_access by the route.
-- Customer submission/withdrawal event branches are preserved unchanged.
DROP POLICY IF EXISTS ttl_feedback_events_insert_v1
  ON public.ttl_feedback_events_v1;
CREATE POLICY ttl_feedback_events_insert_v1
  ON public.ttl_feedback_events_v1
  FOR INSERT TO ttl_app_runtime
  WITH CHECK (
    (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND actor_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND actor_kind='TTL_STAFF'
      AND visibility_class='INTERNAL_ONLY'
      AND (event_code <> 'INTERNAL_NOTE_ADDED' OR COALESCE(NULLIF(current_setting('ttl.feedback_investigate_access',true),''),'false')='true')
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_events_v1.feedback_id
          AND i.workspace_id=ttl_feedback_events_v1.workspace_id
          AND (
            i.feedback_type_code <> 'security_privacy'
            OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
          )
      )
    )
    OR (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_respond_access',true),''),'false')='true'
      AND actor_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND actor_kind='TTL_STAFF'
      AND visibility_class='CUSTOMER_VISIBLE'
      AND (
        (
          event_code IN ('STATUS_UPDATED','RESOLVED','CLOSED')
          AND from_status IS NOT NULL
          AND to_status IS NOT NULL
          AND to_status IN (
            'TRIAGE','UNDER_REVIEW','INVESTIGATION','AWAITING_SUBMITTER',
            'ACTION_TRACKING','RESOLVED','DUPLICATE','CLOSED'
          )
          AND (
            (event_code='STATUS_UPDATED' AND to_status IN (
              'TRIAGE','UNDER_REVIEW','INVESTIGATION','AWAITING_SUBMITTER',
              'ACTION_TRACKING','DUPLICATE'
            ))
            OR (event_code='RESOLVED' AND to_status='RESOLVED')
            OR (event_code='CLOSED' AND to_status='CLOSED')
          )
        )
        OR (
          event_code='DECISION_PUBLISHED'
          AND from_status IS NULL
          AND to_status IS NULL
        )
      )
      AND safe_metadata_json='{}'::jsonb
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_events_v1.feedback_id
          AND i.workspace_id=ttl_feedback_events_v1.workspace_id
          AND (
            i.feedback_type_code <> 'security_privacy'
            OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
          )
          AND (
            (
              event_code IN ('STATUS_UPDATED','RESOLVED','CLOSED')
              AND i.workflow_status=to_status
              AND i.customer_status_summary IS NOT NULL
              AND i.customer_status_label IS NOT NULL
            )
            OR (
              event_code='DECISION_PUBLISHED'
              AND i.decision_visibility='SUMMARY_ONLY'
              AND i.customer_decision_code IS NOT NULL
              AND i.customer_decision_rationale IS NOT NULL
            )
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

-- Assignment reads are needed by queue/detail projections. Writes require the narrower record-manage context.
DROP POLICY IF EXISTS ttl_feedback_assignment_platform_v1 ON public.ttl_feedback_assignments_v1;
DROP POLICY IF EXISTS ttl_feedback_assignment_select_v1 ON public.ttl_feedback_assignments_v1;
DROP POLICY IF EXISTS ttl_feedback_assignment_insert_v1 ON public.ttl_feedback_assignments_v1;
DROP POLICY IF EXISTS ttl_feedback_assignment_update_v1 ON public.ttl_feedback_assignments_v1;

CREATE POLICY ttl_feedback_assignment_select_v1
  ON public.ttl_feedback_assignments_v1 FOR SELECT TO ttl_app_runtime
  USING (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_assignments_v1.feedback_id
        AND i.workspace_id=ttl_feedback_assignments_v1.workspace_id
        AND (i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
    )
  );

CREATE POLICY ttl_feedback_assignment_insert_v1
  ON public.ttl_feedback_assignments_v1 FOR INSERT TO ttl_app_runtime
  WITH CHECK (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_assignments_v1.feedback_id
        AND i.workspace_id=ttl_feedback_assignments_v1.workspace_id
        AND (i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
    )
  );

CREATE POLICY ttl_feedback_assignment_update_v1
  ON public.ttl_feedback_assignments_v1 FOR UPDATE TO ttl_app_runtime
  USING (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_assignments_v1.feedback_id
        AND i.workspace_id=ttl_feedback_assignments_v1.workspace_id
        AND (i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
    )
  )
  WITH CHECK (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_assignments_v1.feedback_id
        AND i.workspace_id=ttl_feedback_assignments_v1.workspace_id
        AND (i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
    )
  );

DROP POLICY IF EXISTS ttl_feedback_decision_platform_v1 ON public.ttl_feedback_decisions_v1;
DROP POLICY IF EXISTS ttl_feedback_decision_select_v1 ON public.ttl_feedback_decisions_v1;
DROP POLICY IF EXISTS ttl_feedback_decision_insert_v1 ON public.ttl_feedback_decisions_v1;

-- Internal decision rationale is private to investigators; the item-level
-- approved customer decision summary remains readable via the item projection.
CREATE POLICY ttl_feedback_decision_select_v1
  ON public.ttl_feedback_decisions_v1 FOR SELECT TO ttl_app_runtime
  USING (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_investigate_access',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_decisions_v1.feedback_id
        AND i.workspace_id=ttl_feedback_decisions_v1.workspace_id
        AND (i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
    )
  );

CREATE POLICY ttl_feedback_decision_insert_v1
  ON public.ttl_feedback_decisions_v1 FOR INSERT TO ttl_app_runtime
  WITH CHECK (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_decisions_v1.feedback_id
        AND i.workspace_id=ttl_feedback_decisions_v1.workspace_id
        AND (i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
    )
  );

-- Private messages are readable only by an investigator; customer-visible
-- communication stays available to authenticated platform/customer readers.
DROP POLICY IF EXISTS ttl_feedback_messages_select_v1 ON public.ttl_feedback_messages_v1;
CREATE POLICY ttl_feedback_messages_select_v1
  ON public.ttl_feedback_messages_v1 FOR SELECT TO ttl_app_runtime
  USING (
    EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_messages_v1.feedback_id
        AND i.workspace_id=ttl_feedback_messages_v1.workspace_id
        AND (
          (
            COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
            AND (
              visibility_class='CUSTOMER_VISIBLE'
              OR COALESCE(NULLIF(current_setting('ttl.feedback_investigate_access',true),''),'false')='true'
            )
            AND (i.feedback_type_code <> 'security_privacy'
              OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
          )
          OR (
            visibility_class='CUSTOMER_VISIBLE'
            AND workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
            AND i.feedback_type_code <> 'security_privacy'
            AND (
              i.submitter_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
              OR (
                i.visibility='WORKSPACE_SHARED'
                AND COALESCE(NULLIF(current_setting('ttl.feedback_shared_read',true),''),'false')='true'
              )
            )
          )
        )
    )
  );

GRANT UPDATE ON public.ttl_feedback_items_v1 TO ttl_app_runtime;
GRANT SELECT,INSERT,UPDATE ON public.ttl_feedback_assignments_v1 TO ttl_app_runtime;
GRANT SELECT,INSERT ON public.ttl_feedback_decisions_v1 TO ttl_app_runtime;

-- Decisions are append-only and all operation records remain non-deletable.
REVOKE UPDATE,DELETE ON public.ttl_feedback_decisions_v1 FROM PUBLIC,ttl_app_runtime;
REVOKE DELETE ON TABLE
  public.ttl_feedback_items_v1,
  public.ttl_feedback_events_v1,
  public.ttl_feedback_assignments_v1
FROM PUBLIC,ttl_app_runtime;

COMMIT;
