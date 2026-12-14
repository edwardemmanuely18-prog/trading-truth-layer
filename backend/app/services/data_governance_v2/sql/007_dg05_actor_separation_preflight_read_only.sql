-- DG-05 actor-separation preflight. READ ONLY; safe before or after schema apply.
-- Run on the approved Data Governance acceptance branch, never production.
BEGIN TRANSACTION READ ONLY;
DO $dg05_actor_separation_preflight$
DECLARE
    v_submission_table regclass := to_regclass('public.ttl_dg_retention_policy_submissions_v2');
    v_activation_table regclass := to_regclass('public.ttl_dg_retention_policy_activation_events_v2');
    v_submission_rows bigint := 0;
    v_submission_violations bigint := 0;
    v_activation_rows bigint := 0;
    v_activation_violations bigint := 0;
BEGIN
    IF v_submission_table IS NOT NULL THEN
        EXECUTE 'SELECT count(*) FROM public.ttl_dg_retention_policy_submissions_v2'
            INTO v_submission_rows;
        EXECUTE 'SELECT count(*) FROM public.ttl_dg_retention_policy_submissions_v2 WHERE submitted_by_user_id = policy_author_user_id'
            INTO v_submission_violations;
    END IF;

    IF v_activation_table IS NOT NULL THEN
        EXECUTE 'SELECT count(*) FROM public.ttl_dg_retention_policy_activation_events_v2'
            INTO v_activation_rows;
        EXECUTE 'SELECT count(*) FROM public.ttl_dg_retention_policy_activation_events_v2 WHERE policy_author_user_id = submitted_by_user_id OR activated_by_user_id IN (policy_author_user_id, submitted_by_user_id, decided_by_user_id)'
            INTO v_activation_violations;
    END IF;

    RAISE NOTICE 'DG05_ACTOR_PREFLIGHT submissions_table_present=% submissions=% submission_actor_violations=% activation_table_present=% activation_events=% activation_actor_violations=%',
        v_submission_table IS NOT NULL, v_submission_rows, v_submission_violations,
        v_activation_table IS NOT NULL, v_activation_rows, v_activation_violations;
END
$dg05_actor_separation_preflight$;
COMMIT;
