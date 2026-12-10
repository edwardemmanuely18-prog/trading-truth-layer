-- TTL PTL Recipient Registry Foundation V1.1 postcheck. Read-only.
BEGIN;
SET TRANSACTION READ ONLY;

DO $postcheck$
DECLARE
    v_table_count integer;
    v_rls_count integer;
    v_policy_count integer;
    v_trigger_count integer;
    v_required_columns integer;
    v_visibility_policy_count integer;
BEGIN
    IF current_database() <> 'neondb'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462'
       OR current_setting('transaction_read_only') <> 'on' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_POSTCHECK_TARGET_OR_READONLY_MISMATCH';
    END IF;

    SELECT count(*) INTO v_table_count
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relname IN (
        'ttl_ptl_recipient_entities_v2',
        'ttl_ptl_workspace_recipient_registrations_v2',
        'ttl_ptl_workspace_recipient_events_v2'
    ) AND c.relkind='r';
    IF v_table_count <> 3 THEN RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_POSTCHECK_TABLE_COUNT: %', v_table_count; END IF;

    SELECT count(*) INTO v_rls_count
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relname IN (
        'ttl_ptl_recipient_entities_v2',
        'ttl_ptl_workspace_recipient_registrations_v2',
        'ttl_ptl_workspace_recipient_events_v2'
    ) AND c.relrowsecurity AND c.relforcerowsecurity;
    IF v_rls_count <> 3 THEN RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_POSTCHECK_RLS_FORCE_COUNT: %', v_rls_count; END IF;

    SELECT count(*) INTO v_policy_count FROM pg_policies
    WHERE schemaname='public' AND policyname IN (
        'ttl_ptl_recipient_entities_workspace_context_v2',
        'ttl_ptl_recipient_entities_origin_workspace_insert_v2',
        'ttl_ptl_workspace_recipient_registrations_scope_v2',
        'ttl_ptl_workspace_recipient_events_scope_v2'
    );
    IF v_policy_count <> 4 THEN RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_POSTCHECK_POLICY_COUNT: %', v_policy_count; END IF;

    SELECT count(*) INTO v_visibility_policy_count
    FROM pg_policies
    WHERE schemaname='public'
      AND tablename='ttl_ptl_recipient_entities_v2'
      AND policyname='ttl_ptl_recipient_entities_workspace_context_v2'
      AND position('created_in_workspace_id' in coalesce(qual, '')) > 0
      AND position('ttl_ptl_workspace_recipient_registrations_v2' in coalesce(qual, '')) > 0
      AND position('recipient_entity_id' in coalesce(qual, '')) > 0;
    IF v_visibility_policy_count <> 1 THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_POSTCHECK_ENTITY_VISIBILITY_POLICY_MISMATCH';
    END IF;

    SELECT count(*) INTO v_trigger_count FROM pg_trigger t
    JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND NOT t.tgisinternal AND t.tgname IN (
        'trg_ttl_ptl_recipient_entity_no_mutation_v2',
        'trg_ttl_ptl_recipient_registration_no_delete_v2',
        'trg_ttl_ptl_recipient_registration_guard_v2',
        'trg_ttl_ptl_recipient_event_no_mutation_v2'
    );
    IF v_trigger_count <> 4 THEN RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_POSTCHECK_TRIGGER_COUNT: %', v_trigger_count; END IF;

    SELECT count(*) INTO v_required_columns FROM information_schema.columns
    WHERE table_schema='public' AND (
        (table_name='ttl_ptl_recipient_entities_v2' AND column_name IN ('recipient_entity_id','recipient_reference','legal_name','institution_type','jurisdiction','registry_authority','external_registry_reference','created_in_workspace_id','created_by_user_id'))
        OR (table_name='ttl_ptl_workspace_recipient_registrations_v2' AND column_name IN ('registration_id','workspace_id','recipient_entity_id','audience_class','lifecycle_state','identity_assurance_level','evidence_source_type','evidence_reference','evidence_sha256','created_by_user_id','verified_by_user_id','verified_at','version_number'))
        OR (table_name='ttl_ptl_workspace_recipient_events_v2' AND column_name IN ('event_id','workspace_id','registration_id','event_sequence','event_type','actor_user_id','reason','previous_event_sha256','event_sha256'))
    );
    IF v_required_columns <> 31 THEN RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_POSTCHECK_REQUIRED_COLUMN_COUNT: %', v_required_columns; END IF;

    RAISE NOTICE 'PTL_RECIPIENT_REGISTRY_POSTCHECK_PASS tables=3 rls_force=3 policies=4 entity_visibility=origin_or_registered_workspace append_only_triggers=4 required_columns=31';
END;
$postcheck$;

ROLLBACK;
