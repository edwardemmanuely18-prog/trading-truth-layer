-- FC-P08 / 029 — READ-ONLY staff access governance postcheck.
DO $fc_p08_postcheck$
DECLARE
  v_count integer;
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_attribute
    WHERE attrelid='public.ttl_feedback_platform_access_grants_v1'::regclass
      AND attname='decided_by_user_id' AND NOT attisdropped
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_attribute
    WHERE attrelid='public.ttl_feedback_platform_access_grants_v1'::regclass
      AND attname='revocation_reason' AND NOT attisdropped
  ) THEN
    RAISE EXCEPTION 'FC_P08_FAIL: decision/revocation columns missing';
  END IF;
  SELECT count(*) INTO v_count
  FROM pg_trigger
  WHERE tgrelid='public.ttl_feedback_platform_access_grants_v1'::regclass
    AND tgname='trg_ttl_feedback_platform_access_guard_v2'
    AND NOT tgisinternal AND tgenabled <> 'D';
  IF v_count <> 1 THEN
    RAISE EXCEPTION 'FC_P08_FAIL: active grants guard trigger missing';
  END IF;
  SELECT count(*) INTO v_count
  FROM pg_policies
  WHERE schemaname='public'
    AND tablename='ttl_feedback_platform_access_grants_v1'
    AND policyname IN (
      'ttl_feedback_grants_self_read_v1',
      'ttl_feedback_grants_manage_v1',
      'ttl_feedback_grants_self_request_v2',
      'ttl_feedback_grants_bootstrap_select_v2',
      'ttl_feedback_grants_bootstrap_decision_v2'
    );
  IF v_count <> 5 THEN
    RAISE EXCEPTION 'FC_P08_FAIL: expected five self/manager/bootstrap policies, found %',v_count;
  END IF;
  IF NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','user_id','INSERT')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','capability_code','INSERT')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','requested_by_user_id','INSERT')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','reason','INSERT')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','grant_id','INSERT')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','grant_status','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','DELETE')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','SELECT') THEN
    RAISE EXCEPTION 'FC_P08_FAIL: runtime grant-table column insert/read/delete privileges invalid';
  END IF;
  IF NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','grant_status','UPDATE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','user_id','UPDATE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','capability_code','UPDATE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','requested_by_user_id','UPDATE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','reason','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','approved_by_user_id','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','decided_by_user_id','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','decided_at','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','decision_reason','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','expires_at','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','revoked_at','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','revoked_by_user_id','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','revocation_reason','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','row_version','UPDATE') THEN
    RAISE EXCEPTION 'FC_P08_FAIL: update column privilege boundary invalid';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public'
      AND tablename='audit_events'
      AND policyname='ttl_feedback_staff_access_audit_insert_v1'
      AND cmd='INSERT'
      AND with_check LIKE '%ttl.feedback_access_audit%'
      AND with_check LIKE '%TTL_STAFF_ACCESS_REQUESTED%'
      AND with_check LIKE '%TTL_STAFF_ACCESS_EXPIRED%'
      AND with_check LIKE '%actor_id%'
  ) THEN
    RAISE EXCEPTION 'FC_P08_FAIL: narrow staff access audit policy missing or incomplete';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public'
      AND tablename='audit_events'
      AND policyname='ttl_feedback_staff_access_audit_insert_v1'
      AND cmd='INSERT'
      AND with_check LIKE '%ttl.feedback_access_audit%'
      AND with_check LIKE '%actor_id%'
      AND with_check LIKE '%TTL_STAFF_ACCESS_REQUESTED%'
      AND with_check LIKE '%TTL_STAFF_ACCESS_EXPIRED%'
  ) THEN
    RAISE EXCEPTION 'FC_P08_FAIL: narrow staff access audit policy missing or incomplete';
  END IF;
  RAISE NOTICE 'FC_P08_PASS: pending self-request insert, independent review, configured bootstrap, manager-only revocation, expiry history and narrowly scoped audit writes verified';
END
$fc_p08_postcheck$;

SELECT
  c.relrowsecurity AS rls_enabled,
  c.relforcerowsecurity AS rls_forced,
  (SELECT count(*) FROM pg_policies WHERE schemaname='public' AND tablename='ttl_feedback_platform_access_grants_v1') AS grant_policy_count,
  (SELECT count(*) FROM pg_trigger WHERE tgrelid=c.oid AND tgname='trg_ttl_feedback_platform_access_guard_v2' AND NOT tgisinternal AND tgenabled <> 'D') AS guard_trigger_count
FROM pg_class c
WHERE c.oid=to_regclass('public.ttl_feedback_platform_access_grants_v1');
