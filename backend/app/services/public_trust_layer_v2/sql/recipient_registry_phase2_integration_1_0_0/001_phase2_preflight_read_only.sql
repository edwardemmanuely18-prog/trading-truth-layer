-- TTL PTL Recipient Registry Phase 2 — read-only preflight.
-- Target is intentionally pinned to the existing notifications_acceptance branch.
DO $preflight$
DECLARE
    v_table text;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_WRONG_DATABASE';
    END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_WRONG_NEON_TARGET';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'ttl_app_runtime'
          AND NOT rolsuper
          AND NOT rolbypassrls
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_RUNTIME_ROLE_MISSING_OR_UNSAFE';
    END IF;
    FOREACH v_table IN ARRAY ARRAY[
        'ttl_ptl_recipient_entities_v2',
        'ttl_ptl_workspace_recipient_registrations_v2',
        'ttl_ptl_workspace_recipient_events_v2',
        'ttl_ptl_recipient_grants_v2',
        'ttl_ptl_recipient_grant_events_v2',
        'ttl_ptl_recipient_access_events_v2'
    ] LOOP
        IF to_regclass('public.' || v_table) IS NULL THEN
            RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_REQUIRED_TABLE_MISSING: %', v_table;
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM pg_class c
            WHERE c.oid = to_regclass('public.' || v_table)
              AND c.relrowsecurity AND c.relforcerowsecurity
        ) THEN
            RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_RLS_NOT_ENABLED_AND_FORCED: %', v_table;
        END IF;
    END LOOP;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.ttl_ptl_workspace_recipient_registrations_v2'::regclass
          AND contype = 'u'
          AND pg_get_constraintdef(oid, true) LIKE 'UNIQUE (workspace_id, registration_id)%'
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_REGISTRATION_COMPOSITE_KEY_MISSING';
    END IF;
    IF to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)') IS NULL THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_EXPECTED_RESOLVER_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name IN ('ttl_ptl_recipient_grants_v2','ttl_ptl_recipient_access_events_v2')
          AND column_name = 'recipient_registration_id'
          AND data_type <> 'uuid'
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_REGISTRATION_LINK_TYPE_COLLISION';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name IN ('ttl_ptl_workspace_recipient_registrations_v2','ttl_ptl_workspace_recipient_events_v2')
          AND column_name = 'evidence_version'
          AND data_type <> 'integer'
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_EVIDENCE_VERSION_TYPE_COLLISION';
    END IF;
END;
$preflight$;

SELECT
    current_database() AS database_name,
    current_setting('server_version') AS postgres_version,
    current_setting('neon.branch_id', true) AS branch_id,
    current_setting('neon.project_id', true) AS project_id,
    current_user AS operator_role,
    (SELECT count(*) FROM public.ttl_ptl_recipient_grants_v2) AS historical_grants,
    (SELECT count(*) FROM public.ttl_ptl_recipient_access_events_v2) AS historical_access_events,
    (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_registrations_v2) AS registrations,
    (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_events_v2) AS registration_events;
