-- TTL Public Report Verification V2 — Slice 2 preflight
-- Read-only. Target is the approved notifications_acceptance Neon branch.
DO $preflight$
DECLARE
    v_branch text;
    v_published_events bigint;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_PREFLIGHT_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf' THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_PREFLIGHT_WRONG_NEON_BRANCH';
    END IF;
    IF to_regclass('public.ttl_public_report_registry_events_v2') IS NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_PREFLIGHT_SLICE1_EVENT_TABLE_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public'
          AND table_name='ttl_public_report_registry_events_v2'
          AND column_name='publication_authorization_sha256'
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_PREFLIGHT_COLUMN_ALREADY_EXISTS';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint c
        JOIN pg_class t ON t.oid=c.conrelid
        JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname='public'
          AND t.relname='ttl_public_report_registry_events_v2'
          AND c.conname='ck_ttl_public_report_event_authorization_sha256_v2'
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_PREFLIGHT_CONSTRAINT_NAME_COLLISION';
    END IF;
    SELECT count(*) INTO v_published_events
    FROM public.ttl_public_report_registry_events_v2
    WHERE event_type='PUBLISHED';
    IF v_published_events <> 0 THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_PREFLIGHT_EXISTING_PUBLISHED_EVENTS_REQUIRE_RECONCILIATION';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger t
        JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public'
          AND c.relname='ttl_public_report_registry_events_v2'
          AND t.tgname='trg_ttl_public_report_registry_event_order_v2'
          AND NOT t.tgisinternal
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_PREFLIGHT_EVENT_LIFECYCLE_TRIGGER_MISSING';
    END IF;
    RAISE NOTICE 'TTL_PRV2_S2_PREFLIGHT_PASSED published_events=% branch_id=%',
        v_published_events, v_branch;
END
$preflight$;
