-- Batch 4 additive elevated-permission decision metadata.
-- No RLS or privilege changes. No audit_events or IEAN objects are touched.
ALTER TABLE public.workspace_elevated_permission_grants
    ADD COLUMN IF NOT EXISTS decided_by_user_id integer,
    ADD COLUMN IF NOT EXISTS decided_at timestamptz,
    ADD COLUMN IF NOT EXISTS decision_reason text;

DO $batch4_constraints$
DECLARE
    v_table regclass := 'public.workspace_elevated_permission_grants'::regclass;
    v_users regclass := 'public.users'::regclass;
    v_source_attnum smallint;
    v_user_id_attnum smallint;
BEGIN
    SELECT attnum INTO v_source_attnum
      FROM pg_attribute
     WHERE attrelid = v_table AND attname = 'decided_by_user_id' AND attnum > 0 AND NOT attisdropped;
    SELECT attnum INTO v_user_id_attnum
      FROM pg_attribute
     WHERE attrelid = v_users AND attname = 'id' AND attnum > 0 AND NOT attisdropped;
    IF EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conname = 'fk_elevated_permission_decided_by_user'
           AND conrelid = 'public.workspace_elevated_permission_grants'::regclass
           AND (contype <> 'f'
                OR confrelid <> v_users
                OR conkey <> ARRAY[v_source_attnum]::smallint[]
                OR confkey <> ARRAY[v_user_id_attnum]::smallint[]
                OR confdeltype <> 'n')
    ) THEN
        RAISE EXCEPTION 'Batch 4 schema failed: fk_elevated_permission_decided_by_user exists with an incompatible definition.';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conname = 'fk_elevated_permission_decided_by_user'
           AND conrelid = 'public.workspace_elevated_permission_grants'::regclass
    ) THEN
        ALTER TABLE public.workspace_elevated_permission_grants
            ADD CONSTRAINT fk_elevated_permission_decided_by_user
            FOREIGN KEY (decided_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;
    END IF;
END;
$batch4_constraints$;

SELECT 'BATCH4_ELEVATED_GOVERNANCE_SCHEMA=APPLIED' AS result;
