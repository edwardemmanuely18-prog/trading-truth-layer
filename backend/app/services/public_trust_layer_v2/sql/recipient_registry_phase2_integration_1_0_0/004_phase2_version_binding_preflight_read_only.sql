-- TTL PTL Recipient Registry Phase 2.1 — read-only preflight.
BEGIN;
SET TRANSACTION READ ONLY;
DO $preflight$
DECLARE v_owner text; v_security_definer boolean;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_PREFLIGHT_WRONG_TARGET_OR_OPERATOR';
    END IF;
    IF to_regclass('public.ttl_ptl_recipient_grants_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_grant_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_publication_governance_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_access_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_PREFLIGHT_REQUIRED_TABLE_MISSING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public'
                   AND table_name='ttl_ptl_recipient_grants_v2' AND column_name='recipient_registration_id'
                   AND data_type='uuid' AND is_nullable='YES') THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_PREFLIGHT_REGISTRATION_LINK_COLUMN_MISSING';
    END IF;
    SELECT pg_get_userbyid(p.proowner), p.prosecdef INTO v_owner, v_security_definer
      FROM pg_proc p WHERE p.oid=to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    IF NOT FOUND OR v_owner <> 'neondb_owner' OR v_security_definer IS DISTINCT FROM true THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_PREFLIGHT_RESOLVER_OWNER_OR_SECURITY_MODE_INVALID';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolbypassrls) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_PREFLIGHT_RUNTIME_BYPASSRLS_FORBIDDEN';
    END IF;
END;
$preflight$;
SELECT current_database() AS database_name, current_setting('server_version') AS postgres_version,
       current_setting('neon.branch_id',true) AS branch_id, current_setting('neon.project_id',true) AS project_id,
       current_user AS preflight_role,
       has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT') AS grant_table_insert_before,
       has_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','recipient_registration_id','INSERT') AS registration_link_column_insert_before,
       has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') AS grant_event_table_insert_before,
       has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','INSERT') AS access_event_table_insert_before,
       (SELECT count(*) FROM public.ttl_ptl_recipient_grants_v2) AS existing_grants,
       (SELECT count(*) FROM public.ttl_ptl_recipient_access_events_v2) AS existing_access_events;
COMMIT;
