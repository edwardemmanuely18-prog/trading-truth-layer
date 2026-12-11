-- TTL Public Report Verification V2 — READ-ONLY POSTCHECK

DO $verify$
DECLARE
    v_rls integer;
    v_policy integer;
    v_bad integer;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_VERIFY_WRONG_DATABASE_OR_ROLE';
    END IF;
    IF coalesce(current_setting('neon.branch_id', true), '') <> 'br-round-dust-al1pfdjf' THEN
        RAISE EXCEPTION 'TTL_PRV2_VERIFY_WRONG_NEON_BRANCH';
    END IF;

    SELECT count(*) INTO v_rls
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public'
      AND c.relname IN ('ttl_public_report_registry_v2', 'ttl_public_report_registry_events_v2')
      AND c.relrowsecurity AND c.relforcerowsecurity;
    IF v_rls <> 2 THEN
        RAISE EXCEPTION 'TTL_PRV2_VERIFY_RLS_NOT_ENABLED_AND_FORCED';
    END IF;

    SELECT count(*) INTO v_rls
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public'
      AND c.relname IN ('ttl_artifact_integrity_records_v2', 'ttl_artifact_integrity_events_v2')
      AND c.relrowsecurity AND c.relforcerowsecurity;
    IF v_rls <> 2 THEN
        RAISE EXCEPTION 'TTL_PRV2_VERIFY_AIV2_RLS_BASELINE_NOT_PRESERVED';
    END IF;

    SELECT count(*) INTO v_policy
    FROM pg_policies
    WHERE schemaname = 'public'
      AND policyname IN (
          'ttl_prv2_registry_workspace_select',
          'ttl_prv2_registry_workspace_insert',
          'ttl_prv2_registry_public_select',
          'ttl_prv2_events_workspace_select',
          'ttl_prv2_events_workspace_insert',
          'ttl_prv2_events_public_select',
          'ttl_prv2_aiv2_records_public_select',
          'ttl_prv2_aiv2_events_public_select'
      );
    IF v_policy <> 8 THEN
        RAISE EXCEPTION 'TTL_PRV2_VERIFY_EXPECTED_POLICIES_MISSING';
    END IF;

    SELECT count(*) INTO v_bad
    FROM (VALUES
        ('ttl_public_report_registry_v2'),
        ('ttl_public_report_registry_events_v2')
    ) AS expected(name)
    WHERE has_table_privilege('ttl_app_runtime', 'public.' || expected.name, 'UPDATE')
       OR has_table_privilege('ttl_app_runtime', 'public.' || expected.name, 'DELETE');
    IF v_bad <> 0 THEN
        RAISE EXCEPTION 'TTL_PRV2_VERIFY_RUNTIME_MUTATION_PRIVILEGES_PRESENT';
    END IF;

    IF has_column_privilege('ttl_app_runtime', 'public.ttl_public_report_registry_events_v2', 'reason', 'SELECT')
       OR has_column_privilege('ttl_app_runtime', 'public.ttl_public_report_registry_events_v2', 'actor_user_id', 'SELECT')
       OR has_column_privilege('ttl_app_runtime', 'public.ttl_public_report_registry_events_v2', 'publication_authorization_ref', 'SELECT')
       OR has_column_privilege('ttl_app_runtime', 'public.ttl_public_report_registry_events_v2', 'event_sha256', 'SELECT') THEN
        RAISE EXCEPTION 'TTL_PRV2_VERIFY_EVENT_PRIVATE_COLUMNS_SELECTABLE';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger t
        JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public'
          AND c.relname='ttl_public_report_registry_v2'
          AND t.tgname='trg_ttl_public_report_registry_aiv2_link_v2'
          AND NOT t.tgisinternal
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_trigger t
        JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public'
          AND c.relname='ttl_public_report_registry_events_v2'
          AND t.tgname='trg_ttl_public_report_registry_event_order_v2'
          AND NOT t.tgisinternal
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_trigger t
        JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public'
          AND c.relname='ttl_public_report_registry_v2'
          AND t.tgname='trg_ttl_public_report_registry_immutable_v2'
          AND NOT t.tgisinternal
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_trigger t
        JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public'
          AND c.relname='ttl_public_report_registry_events_v2'
          AND t.tgname='trg_ttl_public_report_registry_events_immutable_v2'
          AND NOT t.tgisinternal
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_VERIFY_IMMUTABILITY_TRIGGERS_MISSING';
    END IF;

    RAISE NOTICE 'TTL_PRV2_VERIFY_PASSED';
END
$verify$;

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS rls_forced,
       has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') AS runtime_select,
       has_table_privilege('ttl_app_runtime', c.oid, 'INSERT') AS runtime_insert,
       has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE') AS runtime_update,
       has_table_privilege('ttl_app_runtime', c.oid, 'DELETE') AS runtime_delete
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('ttl_public_report_registry_v2', 'ttl_public_report_registry_events_v2')
ORDER BY c.relname;

SELECT tablename, policyname, cmd, roles
FROM pg_policies
WHERE schemaname='public'
  AND policyname LIKE 'ttl_prv2_%'
ORDER BY tablename, policyname;
