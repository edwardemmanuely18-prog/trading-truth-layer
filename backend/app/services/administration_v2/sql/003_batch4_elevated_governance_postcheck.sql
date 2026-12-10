-- Batch 4 postcheck: verify the decision metadata and foreign key.
DO $batch4_postcheck$
DECLARE
    v_table regclass := to_regclass('public.workspace_elevated_permission_grants');
    v_users regclass := to_regclass('public.users');
    v_count integer;
    v_source_attnum smallint;
    v_user_id_attnum smallint;
BEGIN
    IF v_table IS NULL THEN
        RAISE EXCEPTION 'Batch 4 postcheck failed: elevated grants table is missing.';
    END IF;

    SELECT count(*) INTO v_count
      FROM pg_attribute
     WHERE attrelid = v_table
       AND attname IN ('decided_by_user_id', 'decided_at', 'decision_reason')
       AND attnum > 0 AND NOT attisdropped;
    IF v_count <> 3 THEN
        RAISE EXCEPTION 'Batch 4 postcheck failed: expected 3 decision columns, found %.', v_count;
    END IF;

    SELECT attnum INTO v_source_attnum
      FROM pg_attribute
     WHERE attrelid = v_table AND attname = 'decided_by_user_id' AND attnum > 0 AND NOT attisdropped;
    SELECT attnum INTO v_user_id_attnum
      FROM pg_attribute
     WHERE attrelid = v_users AND attname = 'id' AND attnum > 0 AND NOT attisdropped;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
         WHERE c.conname = 'fk_elevated_permission_decided_by_user'
           AND c.conrelid = v_table
           AND c.contype = 'f'
           AND c.confrelid = v_users
           AND c.conkey = ARRAY[v_source_attnum]::smallint[]
           AND c.confkey = ARRAY[v_user_id_attnum]::smallint[]
           AND c.confdeltype = 'n'
    ) THEN
        RAISE EXCEPTION 'Batch 4 postcheck failed: decision actor foreign key is missing or incompatible.';
    END IF;
END;
$batch4_postcheck$;

SELECT 'BATCH4_POSTCHECK=PASS' AS result;
