-- FC-P02 / 006 — READ-ONLY VERSIONED FORM POSTCHECK
DO $fc_p02_form_postcheck$
DECLARE
  v_version_type text;
  v_answers_type text;
  v_version_nullable text;
  v_answers_nullable text;
  v_constraint_count integer;
  v_trigger_definition text;
  v_trigger_function text;
BEGIN
  SELECT data_type,is_nullable INTO v_version_type,v_version_nullable
  FROM information_schema.columns
  WHERE table_schema='public' AND table_name='ttl_feedback_items_v1'
    AND column_name='form_version';

  SELECT data_type,is_nullable INTO v_answers_type,v_answers_nullable
  FROM information_schema.columns
  WHERE table_schema='public' AND table_name='ttl_feedback_items_v1'
    AND column_name='form_answers_json';

  IF v_version_type IS DISTINCT FROM 'character varying'
     OR v_answers_type IS DISTINCT FROM 'jsonb'
     OR v_version_nullable IS DISTINCT FROM 'NO'
     OR v_answers_nullable IS DISTINCT FROM 'NO' THEN
    RAISE EXCEPTION 'FC_P02_FORM_POSTCHECK_FAIL: form columns missing or wrong type/nullability';
  END IF;

  SELECT count(*) INTO v_constraint_count
  FROM pg_constraint
  WHERE conrelid='public.ttl_feedback_items_v1'::regclass
    AND conname IN (
      'ck_ttl_feedback_item_form_version_v1',
      'ck_ttl_feedback_item_form_answers_v1'
    )
    AND convalidated;

  IF v_constraint_count <> 2 THEN
    RAISE EXCEPTION 'FC_P02_FORM_POSTCHECK_FAIL: form constraints missing or unvalidated';
  END IF;

  SELECT pg_get_triggerdef(t.oid,true) INTO v_trigger_definition
  FROM pg_trigger t
  WHERE t.tgrelid='public.ttl_feedback_items_v1'::regclass
    AND t.tgname='trg_ttl_feedback_protect_item_identity_v1'
    AND NOT t.tgisinternal;

  IF v_trigger_definition IS NULL
     OR position('ttl_feedback_protect_item_identity_v1' in v_trigger_definition)=0
     OR position('BEFORE UPDATE' in v_trigger_definition)=0 THEN
    RAISE EXCEPTION 'FC_P02_FORM_POSTCHECK_FAIL: immutable submission trigger missing';
  END IF;

  SELECT pg_get_functiondef(t.tgfoid) INTO v_trigger_function
  FROM pg_trigger t
  WHERE t.tgrelid='public.ttl_feedback_items_v1'::regclass
    AND t.tgname='trg_ttl_feedback_protect_item_identity_v1'
    AND NOT t.tgisinternal;

  IF v_trigger_function IS NULL
     OR position('NEW.form_version' in v_trigger_function)=0
     OR position('NEW.form_answers_json' in v_trigger_function)=0 THEN
    RAISE EXCEPTION 'FC_P02_FORM_POSTCHECK_FAIL: form answer immutability is not enforced by trigger function';
  END IF;

  IF EXISTS (
    SELECT 1 FROM public.ttl_feedback_items_v1
    WHERE form_version IS NULL
       OR length(btrim(form_version))=0
       OR jsonb_typeof(form_answers_json)<>'object'
  ) THEN
    RAISE EXCEPTION 'FC_P02_FORM_POSTCHECK_FAIL: invalid persisted form contract rows';
  END IF;

  RAISE NOTICE 'FC_P02_FORM_POSTCHECK=PASS; form_version=varchar(16); form_answers=jsonb_object; constraints=2; immutable_trigger=present';
END;
$fc_p02_form_postcheck$;
