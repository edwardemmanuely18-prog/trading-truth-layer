-- FC-P02 / 004 — READ-ONLY FORM CONTRACT PREFLIGHT
-- Target: already accepted FC-P02 Neon branch only.
DO $fc_p02_form_preflight$
DECLARE
  v_pg integer;
  v_table boolean;
  v_version boolean;
  v_answers boolean;
  v_existing_constraint_count integer;
BEGIN
  SELECT current_setting('server_version_num')::integer INTO v_pg;
  IF v_pg < 150000 THEN
    RAISE EXCEPTION 'FC_P02_FORM_PREFLIGHT_FAIL: PostgreSQL 15+ required; observed %',v_pg;
  END IF;

  SELECT to_regclass('public.ttl_feedback_items_v1') IS NOT NULL INTO v_table;
  IF NOT v_table THEN
    RAISE EXCEPTION 'FC_P02_FORM_PREFLIGHT_FAIL: ttl_feedback_items_v1 is missing';
  END IF;

  SELECT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='ttl_feedback_items_v1'
      AND column_name='form_version'
  ) INTO v_version;
  SELECT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='ttl_feedback_items_v1'
      AND column_name='form_answers_json'
  ) INTO v_answers;

  IF v_version <> v_answers THEN
    RAISE EXCEPTION 'FC_P02_FORM_PREFLIGHT_FAIL: form columns partially exist; reconcile before apply';
  END IF;

  IF v_version AND v_answers THEN
    IF NOT EXISTS (
      SELECT 1 FROM information_schema.columns
      WHERE table_schema='public' AND table_name='ttl_feedback_items_v1'
        AND column_name='form_version' AND data_type='character varying'
        AND character_maximum_length=16 AND is_nullable='NO'
    ) OR NOT EXISTS (
      SELECT 1 FROM information_schema.columns
      WHERE table_schema='public' AND table_name='ttl_feedback_items_v1'
        AND column_name='form_answers_json' AND data_type='jsonb' AND is_nullable='NO'
    ) THEN
      RAISE EXCEPTION 'FC_P02_FORM_PREFLIGHT_FAIL: existing form columns do not match the approved contract';
    END IF;
  END IF;

  SELECT count(*) INTO v_existing_constraint_count
  FROM pg_constraint
  WHERE conrelid='public.ttl_feedback_items_v1'::regclass
    AND conname IN (
      'ck_ttl_feedback_item_form_version_v1',
      'ck_ttl_feedback_item_form_answers_v1'
    );

  IF v_existing_constraint_count NOT IN (0,2) THEN
    RAISE EXCEPTION 'FC_P02_FORM_PREFLIGHT_FAIL: partial form constraint set exists';
  END IF;

  IF to_regprocedure('public.ttl_feedback_protect_item_identity_v1()') IS NULL THEN
    RAISE EXCEPTION 'FC_P02_FORM_PREFLIGHT_FAIL: immutable item trigger function is missing';
  END IF;

  RAISE NOTICE 'FC_P02_FORM_PREFLIGHT=PASS; pg=%; item_table=present; form_columns=%; constraints=%',
    v_pg, CASE WHEN v_version THEN 'present' ELSE 'absent' END, v_existing_constraint_count;
END;
$fc_p02_form_preflight$;
