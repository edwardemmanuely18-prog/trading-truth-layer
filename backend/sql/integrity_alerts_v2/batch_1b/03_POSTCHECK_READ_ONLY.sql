-- TTL Batch 1B postcheck (READ ONLY).
DO $check$
DECLARE
  v_base bigint;
  v_state bigint;
  v_events bigint;
  v_baselines bigint;
  v_missing bigint;
  v_mismatch bigint;
BEGIN
  IF current_database() <> 'neondb' THEN RAISE EXCEPTION 'Postcheck requires neondb'; END IF;
  IF current_user <> 'neondb_owner' THEN RAISE EXCEPTION 'Postcheck requires neondb_owner'; END IF;
  IF to_regclass('public.ttl_integrity_alert_effective_v2') IS NULL
     OR to_regclass('public.ttl_integrity_alert_transitions_v2') IS NULL
     OR to_regclass('public.ttl_integrity_alert_state_current_v2') IS NULL THEN
    RAISE EXCEPTION 'Batch 1B foundation objects are incomplete';
  END IF;
  SELECT count(*) INTO v_base FROM public.integrity_alerts;
  SELECT count(*) INTO v_state FROM public.ttl_integrity_alert_state_current_v2;
  SELECT count(*) INTO v_events FROM public.ttl_integrity_alert_transitions_v2;
  SELECT count(*) INTO v_baselines FROM public.ttl_integrity_alert_transitions_v2 WHERE sequence_no=1;
  SELECT count(*) INTO v_missing FROM public.integrity_alerts a
    LEFT JOIN public.ttl_integrity_alert_state_current_v2 s
      ON s.alert_id=a.id AND s.workspace_id=a.workspace_id
    WHERE s.alert_id IS NULL;
  SELECT count(*) INTO v_mismatch
  FROM public.ttl_integrity_alert_state_current_v2 s
  JOIN public.ttl_integrity_alert_effective_v2 v ON v.id=s.alert_id AND v.workspace_id=s.workspace_id
  WHERE lower(v.status)<>lower(s.current_status);
  IF v_base<>v_state OR v_base<>v_baselines OR v_missing<>0 OR v_mismatch<>0 THEN
    RAISE EXCEPTION 'Batch 1B postcheck failed: source %, state %, baseline %, missing %, mismatch %',v_base,v_state,v_baselines,v_missing,v_mismatch;
  END IF;
  RAISE NOTICE 'TTL_BATCH1B_POSTCHECK=PASS';
  RAISE NOTICE 'SOURCE_ALERT_ROWS=%',v_base;
  RAISE NOTICE 'STATE_ROWS=%',v_state;
  RAISE NOTICE 'TRANSITION_ROWS=%',v_events;
  RAISE NOTICE 'BASELINE_ROWS=%',v_baselines;
END;
$check$;

SELECT
  (SELECT count(*) FROM public.integrity_alerts) AS source_alert_rows,
  (SELECT count(*) FROM public.ttl_integrity_alert_state_current_v2) AS current_state_rows,
  (SELECT count(*) FROM public.ttl_integrity_alert_transitions_v2) AS transition_rows,
  (SELECT count(*) FROM public.ttl_integrity_alert_state_current_v2 s
    JOIN public.ttl_integrity_alert_effective_v2 v ON v.id=s.alert_id AND v.workspace_id=s.workspace_id
    WHERE v.status<>s.current_status) AS effective_status_mismatches;

SELECT
  p.proname,
  p.proargtypes::regtype[] AS argument_types,
  position('ttl_integrity_alert_effective_v2' in pg_get_functiondef(p.oid)) > 0 AS uses_effective_alert_state
FROM pg_proc p
JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public'
  AND p.proname IN ('ttl_wlc_create_request_v2','ttl_wlc_assess_request_v2','ttl_wlc_execute_request_v2','ttl_wlc_collect_disposition_evidence_v2')
ORDER BY p.proname;
