-- TTL PTL D08 controlled-writer preflight. Read-only; exact acceptance target only.
BEGIN;
SET TRANSACTION READ ONLY;
DO $preflight$
DECLARE
    v_resolver_owner text;
    v_resolver_security_definer boolean;
    v_trigger_owner text;
    v_trigger_security_definer boolean;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner'
       OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_PREFLIGHT_WRONG_TARGET_OR_OPERATOR';
    END IF;
    IF to_regclass('public.ttl_ptl_recipient_grants_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_grant_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_publication_governance_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_publications_v2') IS NULL
       OR to_regclass('public.ttl_ptl_publication_disclosure_snapshots_v2') IS NULL
       OR to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_entities_v2') IS NULL
       OR to_regclass('public.ttl_ptl_subjects_v2') IS NULL
       OR to_regclass('public.workspace_memberships') IS NULL OR to_regclass('public.users') IS NULL THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_PREFLIGHT_REQUIRED_RELATION_MISSING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolsuper IS FALSE AND rolbypassrls IS FALSE)
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND rolbypassrls IS TRUE)
       OR pg_has_role('ttl_app_runtime','neondb_owner','MEMBER') THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_PREFLIGHT_ROLE_SECURITY_INVALID';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','UPDATE')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','TRUNCATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','UPDATE')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','TRUNCATE') THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_PREFLIGHT_UNSAFE_RUNTIME_DML_PRIVILEGE_PRESENT';
    END IF;
    IF to_regprocedure('public.ttl_ptl_issue_recipient_grant_v2(uuid,integer,uuid,integer,uuid,text,text,text,text,uuid,integer,text,integer,text,timestamptz)') IS NOT NULL
       OR to_regprocedure('public.ttl_ptl_revoke_recipient_grant_v2(integer,uuid,integer,text)') IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_PREFLIGHT_FUNCTION_ALREADY_EXISTS_RECONCILE';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_class c WHERE c.oid='public.ttl_ptl_recipient_grants_v2'::regclass
                   AND c.relowner='neondb_owner'::regrole AND c.relrowsecurity AND c.relforcerowsecurity)
       OR NOT EXISTS (SELECT 1 FROM pg_class c WHERE c.oid='public.ttl_ptl_recipient_grant_events_v2'::regclass
                   AND c.relowner='neondb_owner'::regrole AND c.relrowsecurity AND c.relforcerowsecurity) THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_PREFLIGHT_OWNER_OR_RLS_INVALID';
    END IF;
    IF to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)') IS NULL
       OR to_regprocedure('public.ttl_ptl_recipient_access_event_registration_guard_v2()') IS NULL THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_PREFLIGHT_RESOLVER_OR_TRIGGER_MISSING';
    END IF;
    SELECT pg_get_userbyid(p.proowner), p.prosecdef
      INTO v_resolver_owner, v_resolver_security_definer
      FROM pg_proc p WHERE p.oid=to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    IF v_resolver_owner <> 'neondb_owner' OR v_resolver_security_definer IS DISTINCT FROM true THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_PREFLIGHT_RESOLVER_OWNER_OR_SECURITY_MODE_INVALID';
    END IF;
    SELECT pg_get_userbyid(p.proowner), p.prosecdef
      INTO v_trigger_owner, v_trigger_security_definer
      FROM pg_proc p WHERE p.oid=to_regprocedure('public.ttl_ptl_recipient_access_event_registration_guard_v2()');
    IF v_trigger_owner <> 'neondb_owner' OR v_trigger_security_definer IS DISTINCT FROM false
       OR NOT EXISTS (
            SELECT 1 FROM pg_trigger t
            WHERE t.tgrelid='public.ttl_ptl_recipient_access_events_v2'::regclass
              AND t.tgfoid=to_regprocedure('public.ttl_ptl_recipient_access_event_registration_guard_v2()')
              AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal
       ) THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_PREFLIGHT_ACCESS_EVENT_TRIGGER_ATTACHMENT_INVALID';
    END IF;
END;
$preflight$;
SELECT current_database() AS database_name,
       current_setting('server_version') AS postgres_version,
       current_setting('neon.branch_id',true) AS branch_id,
       current_setting('neon.project_id',true) AS project_id,
       current_user AS preflight_role,
       has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT') AS runtime_grant_table_insert_before,
       has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT') AS runtime_grant_column_insert_before,
       has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') AS runtime_revoke_table_insert_before,
       has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') AS runtime_revoke_column_insert_before,
       (SELECT count(*) FROM public.ttl_ptl_recipient_grants_v2) AS historical_grants,
       (SELECT count(*) FROM public.ttl_ptl_recipient_grant_events_v2) AS historical_grant_events,
       (SELECT count(*) FROM public.ttl_ptl_publication_governance_events_v2
         WHERE event_type IN ('RECIPIENT_GRANT_ISSUED','RECIPIENT_GRANT_REVOKED')) AS historical_grant_governance_events;
COMMIT;
