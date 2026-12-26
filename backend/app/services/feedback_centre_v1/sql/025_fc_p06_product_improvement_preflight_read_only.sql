-- FC-P06 / 025 — READ-ONLY PRODUCT IMPROVEMENT PREFLIGHT
-- The existing feedback link table is reused. Satisfaction table must not already exist.
DO $fc_p06_preflight$
DECLARE
  v_rls boolean;
  v_forced boolean;
  v_qual text;
  v_check text;
  v_table text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
    RAISE EXCEPTION 'FC_P06_PREFLIGHT_FAIL: ttl_app_runtime role missing';
  END IF;
  IF to_regclass('public.ttl_feedback_items_v1') IS NULL
     OR to_regclass('public.ttl_feedback_links_v1') IS NULL
     OR to_regclass('public.ttl_feedback_events_v1') IS NULL THEN
    RAISE EXCEPTION 'FC_P06_PREFLIGHT_FAIL: canonical feedback tables missing';
  END IF;

  FOREACH v_table IN ARRAY ARRAY[
    'ttl_feedback_items_v1','ttl_feedback_links_v1','ttl_feedback_events_v1'
  ] LOOP
    SELECT relrowsecurity,relforcerowsecurity INTO v_rls,v_forced
    FROM pg_class WHERE oid=to_regclass('public.' || v_table);
    IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
      RAISE EXCEPTION 'FC_P06_PREFLIGHT_FAIL: forced RLS missing on %',v_table;
    END IF;
  END LOOP;

  IF to_regclass('public.ttl_feedback_satisfaction_v1') IS NOT NULL THEN
    RAISE EXCEPTION 'FC_P06_PREFLIGHT_FAIL: satisfaction table already exists; manual migration review required';
  END IF;

  SELECT qual,with_check INTO v_qual,v_check
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_links_v1'
    AND policyname='ttl_feedback_links_platform_v1' AND cmd='ALL';
  IF v_qual IS NULL OR v_check IS NULL
     OR v_qual NOT ILIKE '%feedback_platform_access%'
     OR v_check NOT ILIKE '%feedback_platform_access%' THEN
    RAISE EXCEPTION 'FC_P06_PREFLIGHT_FAIL: expected prior link policy missing or changed';
  END IF;

  IF EXISTS (
    SELECT 1 FROM public.ttl_feedback_links_v1
    WHERE link_status NOT IN ('ACTIVE','RETIRED')
       OR (link_status='ACTIVE' AND retired_at IS NOT NULL)
       OR (link_status='RETIRED' AND retired_at IS NULL)
  ) THEN
    RAISE EXCEPTION 'FC_P06_PREFLIGHT_FAIL: existing link lifecycle state is inconsistent';
  END IF;

  IF EXISTS (
    SELECT 1 FROM public.ttl_feedback_links_v1
    WHERE length(btrim(target_reference)) NOT BETWEEN 1 AND 256
       OR (target_uri IS NOT NULL AND (left(target_uri,8) <> 'https://' OR target_uri ~ '[[:space:]]'))
       OR target_system NOT IN ('github','linear','jira','azure_devops','internal','other')
  ) THEN
    RAISE EXCEPTION 'FC_P06_PREFLIGHT_FAIL: existing link target metadata is unsafe';
  END IF;

  IF EXISTS (
    SELECT 1
    FROM public.ttl_feedback_links_v1
    WHERE link_status='ACTIVE'
    GROUP BY feedback_id,workspace_id,link_kind,target_system,target_reference
    HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION 'FC_P06_PREFLIGHT_FAIL: duplicate active engineering/roadmap/release links exist';
  END IF;

  RAISE NOTICE 'FC_P06_PREFLIGHT=PASS; forced RLS retained; existing link lifecycle consistent; no data writes performed';
END;
$fc_p06_preflight$;
