-- Batch 4 preflight: decision metadata for separately governed elevated grants.
-- Read-only. Does not change RLS, privileges, audit_events or IEAN objects.
DO $batch4_preflight$
DECLARE
    v_table regclass := to_regclass('public.workspace_elevated_permission_grants');
    v_users regclass := to_regclass('public.users');
    v_type text;
    v_source_attnum smallint;
    v_user_id_attnum smallint;
BEGIN
    IF v_table IS NULL THEN
        RAISE EXCEPTION 'Batch 4 preflight failed: public.workspace_elevated_permission_grants does not exist. Complete Batch 1 foundation first.';
    END IF;

    IF v_users IS NULL THEN
        RAISE EXCEPTION 'Batch 4 preflight failed: public.users does not exist.';
    END IF;

    SELECT format_type(a.atttypid, a.atttypmod)
      INTO v_type
      FROM pg_attribute a
     WHERE a.attrelid = v_table AND a.attname = 'decided_by_user_id' AND a.attnum > 0 AND NOT a.attisdropped;
    IF v_type IS NOT NULL AND v_type <> 'integer' THEN
        RAISE EXCEPTION 'Batch 4 preflight failed: decided_by_user_id exists with incompatible type %.', v_type;
    END IF;

    SELECT format_type(a.atttypid, a.atttypmod)
      INTO v_type
      FROM pg_attribute a
     WHERE a.attrelid = v_table AND a.attname = 'decided_at' AND a.attnum > 0 AND NOT a.attisdropped;
    IF v_type IS NOT NULL AND v_type <> 'timestamp with time zone' THEN
        RAISE EXCEPTION 'Batch 4 preflight failed: decided_at exists with incompatible type %.', v_type;
    END IF;

    SELECT format_type(a.atttypid, a.atttypmod)
      INTO v_type
      FROM pg_attribute a
     WHERE a.attrelid = v_table AND a.attname = 'decision_reason' AND a.attnum > 0 AND NOT a.attisdropped;
    IF v_type IS NOT NULL AND v_type <> 'text' THEN
        RAISE EXCEPTION 'Batch 4 preflight failed: decision_reason exists with incompatible type %.', v_type;
    END IF;

    SELECT attnum INTO v_source_attnum
      FROM pg_attribute
     WHERE attrelid = v_table AND attname = 'decided_by_user_id' AND attnum > 0 AND NOT attisdropped;
    SELECT attnum INTO v_user_id_attnum
      FROM pg_attribute
     WHERE attrelid = v_users AND attname = 'id' AND attnum > 0 AND NOT attisdropped;
    IF v_user_id_attnum IS NULL THEN
        RAISE EXCEPTION 'Batch 4 preflight failed: public.users.id is missing.';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint c
         WHERE c.conname = 'fk_elevated_permission_decided_by_user'
           AND c.conrelid = v_table
           AND (c.contype <> 'f'
                OR c.confrelid <> v_users
                OR c.conkey <> ARRAY[v_source_attnum]::smallint[]
                OR c.confkey <> ARRAY[v_user_id_attnum]::smallint[]
                OR c.confdeltype <> 'n')
    ) THEN
        RAISE EXCEPTION 'Batch 4 preflight failed: decision actor foreign key exists with an incompatible definition.';
    END IF;
END;
$batch4_preflight$;

SELECT 'BATCH4_PREFLIGHT=PASS' AS result;
