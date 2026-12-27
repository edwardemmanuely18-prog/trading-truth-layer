-- FC-P08 / 034 — READ-ONLY postcheck for staff-access audit INSERT RETURNING.
DO $fc_p08_audit_returning_postcheck$
DECLARE
  v_count integer;
  v_qual text;
BEGIN
  SELECT count(*), max(qual) INTO v_count, v_qual
  FROM pg_policies
  WHERE schemaname='public'
    AND tablename='audit_events'
    AND policyname='ttl_feedback_staff_access_audit_select_v1'
    AND cmd='SELECT'
    AND roles @> ARRAY['ttl_app_runtime']::name[];

  IF v_count <> 1 THEN
    RAISE EXCEPTION 'FC_P08_AUDIT_RETURNING_FAIL: narrow staff-access SELECT policy missing';
  END IF;

  IF v_qual NOT LIKE '%ttl.feedback_access_audit%'
     OR v_qual NOT LIKE '%TTL_STAFF_ACCESS_REQUESTED%'
     OR v_qual NOT LIKE '%TTL_STAFF_ACCESS_EXPIRED%'
     OR v_qual NOT LIKE '%actor_id%'
     OR v_qual NOT LIKE '%ttl.user_id%'
     OR v_qual NOT LIKE '%ttl_feedback_platform_access_grant%'
     OR v_qual NOT LIKE '%PLATFORM%'
     OR v_qual NOT LIKE '%workspace_id%' THEN
    RAISE EXCEPTION 'FC_P08_AUDIT_RETURNING_FAIL: staff-access SELECT policy predicate is incomplete';
  END IF;

  IF NOT has_table_privilege('ttl_app_runtime','public.audit_events','INSERT')
     OR NOT has_table_privilege('ttl_app_runtime','public.audit_events','SELECT') THEN
    RAISE EXCEPTION 'FC_P08_AUDIT_RETURNING_FAIL: runtime INSERT/SELECT table privileges missing';
  END IF;

  IF NOT EXISTS (
    SELECT 1
    FROM pg_policies
    WHERE schemaname='public'
      AND tablename='audit_events'
      AND policyname='ttl_feedback_staff_access_audit_insert_v1'
      AND cmd='INSERT'
      AND roles @> ARRAY['ttl_app_runtime']::name[]
      AND with_check LIKE '%ttl.feedback_access_audit%'
      AND with_check LIKE '%TTL_STAFF_ACCESS_REQUESTED%'
      AND with_check LIKE '%actor_id%'
  ) THEN
    RAISE EXCEPTION 'FC_P08_AUDIT_RETURNING_FAIL: companion staff-access INSERT policy missing';
  END IF;

  RAISE NOTICE 'FC_P08_AUDIT_RETURNING_PASS: INSERT RETURNING visibility is limited to one-shot staff-access audit scope';
END
$fc_p08_audit_returning_postcheck$;

SELECT policyname, cmd, roles, qual
FROM pg_policies
WHERE schemaname='public'
  AND tablename='audit_events'
  AND policyname IN (
    'ttl_feedback_staff_access_audit_insert_v1',
    'ttl_feedback_staff_access_audit_select_v1'
  )
ORDER BY policyname;
