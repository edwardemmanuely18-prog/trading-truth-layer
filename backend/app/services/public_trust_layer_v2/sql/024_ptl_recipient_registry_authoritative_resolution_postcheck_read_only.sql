-- PTL D09 recipient registry enforcement postcheck — read-only.
BEGIN;
SET TRANSACTION READ ONLY;
DO $postcheck$
DECLARE
    v_resolver oid;
    v_resolver_def text;
    v_registry_tables integer;
    v_force_rls integer;
    v_trigger_count integer;
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462'
       OR current_setting('transaction_read_only') <> 'on' THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_POSTCHECK_TARGET_OR_READONLY_MISMATCH';
    END IF;
    v_resolver := to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    IF v_resolver IS NULL THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_POSTCHECK_RECIPIENT_RESOLVER_MISSING';
    END IF;
    SELECT pg_get_functiondef(v_resolver) INTO v_resolver_def;
    IF NOT (SELECT prosecdef FROM pg_proc WHERE oid=v_resolver)
       OR pg_get_userbyid((SELECT proowner FROM pg_proc WHERE oid=v_resolver)) <> 'neondb_owner'
       OR NOT has_function_privilege('ttl_app_runtime',v_resolver,'EXECUTE')
       OR position('ttl_ptl_workspace_recipient_registrations_v2' in v_resolver_def)=0
       OR position('lifecycle_state=''VERIFIED''' in v_resolver_def)=0
       OR position('rr.workspace_id=g.workspace_id' in v_resolver_def)=0
       OR position('rr.audience_class=g.audience_class' in v_resolver_def)=0 THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_POSTCHECK_RESOLVER_REGISTRY_BINDING_MISMATCH';
    END IF;
    SELECT count(*) INTO v_registry_tables
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relkind='r'
       AND c.relname IN ('ttl_ptl_recipient_entities_v2','ttl_ptl_workspace_recipient_registrations_v2','ttl_ptl_workspace_recipient_events_v2');
    SELECT count(*) INTO v_force_rls
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity
       AND c.relname IN ('ttl_ptl_recipient_entities_v2','ttl_ptl_workspace_recipient_registrations_v2','ttl_ptl_workspace_recipient_events_v2');
    SELECT count(*) INTO v_trigger_count FROM pg_trigger t
      JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND NOT t.tgisinternal AND t.tgname IN (
       'trg_ttl_ptl_recipient_entity_no_mutation_v2',
       'trg_ttl_ptl_recipient_registration_no_delete_v2',
       'trg_ttl_ptl_recipient_registration_guard_v2',
       'trg_ttl_ptl_recipient_event_no_mutation_v2');
    IF v_registry_tables<>3 OR v_force_rls<>3 OR v_trigger_count<>4 THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_POSTCHECK_FOUNDATION_PRESERVATION_MISMATCH';
    END IF;
    RAISE NOTICE 'PTL_D09_REGISTRY_POSTCHECK_PASS resolver=SECURITY_DEFINER_RUNTIME_ONLY_VERIFIED_WORKSPACE_AUDIENCE_BOUND rls_force=3 immutable_triggers=4';
END;
$postcheck$;
SELECT
  'PTL_D09_RECIPIENT_REGISTRY_RESOLUTION_POSTCHECK_PASS_READ_ONLY' AS result,
  current_database() AS database_name,
  current_setting('neon.branch_id',true) AS branch_id,
  (SELECT count(*) FROM public.ttl_ptl_recipient_entities_v2) AS recipient_entity_rows,
  (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_registrations_v2) AS workspace_registration_rows,
  (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_events_v2) AS registry_event_rows;
ROLLBACK;
