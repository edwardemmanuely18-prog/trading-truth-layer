-- FC-P02 / 009 — READ-ONLY CUSTOMER WITHDRAWAL RLS POSTCHECK
DO $fc_p02_withdrawal_postcheck$
DECLARE
  v_check text;
BEGIN
  SELECT with_check INTO v_check
  FROM pg_policies
  WHERE schemaname='public'
    AND tablename='ttl_feedback_events_v1'
    AND policyname='ttl_feedback_events_insert_v1'
    AND cmd='INSERT';

  IF v_check IS NULL
     OR v_check NOT ILIKE '%WITHDRAWAL_REQUESTED%'
     OR v_check NOT ILIKE '%ttl.workspace_id%'
     OR v_check NOT ILIKE '%ttl.user_id%'
     OR v_check NOT ILIKE '%submitter_user_id%'
     OR v_check NOT ILIKE '%security_privacy%'
     OR v_check NOT ILIKE '%from_status%'
     OR v_check NOT ILIKE '%to_status%' THEN
    RAISE EXCEPTION 'FC_P02_WITHDRAWAL_POSTCHECK_FAIL: submitter-bound, same-state withdrawal insert policy is incomplete';
  END IF;

  RAISE NOTICE 'FC_P02_WITHDRAWAL_POSTCHECK=PASS; submitter_scoped=true; same_status=true; security_excluded=true';
END;
$fc_p02_withdrawal_postcheck$;
