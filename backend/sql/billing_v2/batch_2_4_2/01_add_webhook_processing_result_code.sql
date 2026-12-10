-- TTL Batch 2.4.2 | Durable webhook ownership/processing outcome
-- Execute once on production/neondb as neondb_owner after reviewing 00.
-- This migration adds one nullable audit/result column. It does not rewrite
-- existing events, change RLS, grant privileges, change flags, or touch V1.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SET LOCAL search_path TO pg_catalog, public;

DO $ttl_batch_2_4_2_guard$
DECLARE
    v_type text;
    v_rls boolean;
    v_force_rls boolean;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL Batch 2.4.2 requires database neondb and role neondb_owner';
    END IF;
    IF to_regclass('public.ttl_paddle_webhook_events_v2') IS NULL THEN
        RAISE EXCEPTION 'TTL Batch 2.4.2 aborted: webhook event ledger is missing';
    END IF;
    SELECT relrowsecurity, relforcerowsecurity
      INTO v_rls, v_force_rls
    FROM pg_class
    WHERE oid = 'public.ttl_paddle_webhook_events_v2'::regclass;
    IF NOT v_rls OR NOT v_force_rls THEN
        RAISE EXCEPTION 'TTL Batch 2.4.2 aborted: webhook event ledger must retain RLS and FORCE RLS';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname='ttl_billing_processor_worker'
          AND rolcanlogin AND NOT rolsuper AND NOT rolbypassrls
    ) OR NOT pg_has_role('ttl_billing_processor_worker','ttl_billing_processor','MEMBER') THEN
        RAISE EXCEPTION 'TTL Batch 2.4.2 aborted: dedicated billing processor worker role is missing or unsafe';
    END IF;
    IF NOT has_table_privilege('ttl_billing_processor_worker', 'public.ttl_paddle_webhook_events_v2', 'UPDATE') THEN
        RAISE EXCEPTION 'TTL Batch 2.4.2 aborted: processor worker lacks existing webhook-event UPDATE privilege';
    END IF;
    IF has_table_privilege('ttl_app_runtime', 'public.ttl_paddle_webhook_events_v2', 'UPDATE') THEN
        RAISE EXCEPTION 'TTL Batch 2.4.2 aborted: runtime role unexpectedly has webhook-event UPDATE privilege';
    END IF;

    SELECT format_type(a.atttypid, a.atttypmod)
      INTO v_type
    FROM pg_attribute a
    WHERE a.attrelid='public.ttl_paddle_webhook_events_v2'::regclass
      AND a.attname='processing_result_code'
      AND NOT a.attisdropped;
    IF v_type IS NOT NULL AND v_type <> 'text' THEN
        RAISE EXCEPTION 'TTL Batch 2.4.2 aborted: processing_result_code exists with unexpected type %', v_type;
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_paddle_webhook_events_v2'::regclass
          AND conname='ck_ttl_paddle_webhook_result_code_v242'
    ) THEN
        RAISE EXCEPTION 'TTL Batch 2.4.2 aborted: result-code constraint already exists; inspect before retrying';
    END IF;
END
$ttl_batch_2_4_2_guard$;

ALTER TABLE public.ttl_paddle_webhook_events_v2
    ADD COLUMN IF NOT EXISTS processing_result_code text;

ALTER TABLE public.ttl_paddle_webhook_events_v2
    ADD CONSTRAINT ck_ttl_paddle_webhook_result_code_v242
    CHECK (
      processing_result_code IS NULL
      OR processing_result_code ~ '^[a-z][a-z0-9_]{0,79}$'
    );

COMMIT;
