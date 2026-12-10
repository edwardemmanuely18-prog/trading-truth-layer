-- PTL-01 postcheck. Read-only: verifies table, RLS, policy and runtime grants.

SELECT
    has_schema_privilege('ttl_app_runtime', 'public', 'USAGE') AS runtime_role_has_public_schema_usage,
    current_user <> 'ttl_app_runtime' AS postcheck_is_not_runtime_role;

SELECT
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS rls_forced,
    pg_get_userbyid(c.relowner) AS table_owner
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
      'ttl_ptl_subjects_v2',
      'ttl_ptl_subject_relationships_v2',
      'ttl_ptl_profile_configurations_v2',
      'ttl_ptl_publications_v2',
      'ttl_ptl_publication_snapshots_v2'
  )
ORDER BY c.relname;

SELECT tablename, policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN (
      'ttl_ptl_subjects_v2',
      'ttl_ptl_subject_relationships_v2',
      'ttl_ptl_profile_configurations_v2',
      'ttl_ptl_publications_v2',
      'ttl_ptl_publication_snapshots_v2'
  )
ORDER BY tablename, policyname;

SELECT
    table_name,
    has_table_privilege('ttl_app_runtime', 'public.' || table_name, 'SELECT') AS runtime_table_select,
    has_table_privilege('ttl_app_runtime', 'public.' || table_name, 'DELETE') AS runtime_table_delete
FROM (VALUES
    ('ttl_ptl_subjects_v2'),
    ('ttl_ptl_subject_relationships_v2'),
    ('ttl_ptl_profile_configurations_v2'),
    ('ttl_ptl_publications_v2'),
    ('ttl_ptl_publication_snapshots_v2')
) AS targets(table_name)
ORDER BY table_name;

SELECT
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_subjects_v2', 'subject_type', 'INSERT') AS may_insert_subject,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_subjects_v2', 'description', 'UPDATE') AS may_update_subject_profile,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_subjects_v2', 'profile_status', 'INSERT') AS may_insert_subject_status,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_subjects_v2', 'profile_status', 'UPDATE') AS may_change_subject_status,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_subject_relationships_v2', 'source_subject_id', 'INSERT') AS may_insert_relationship,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_subject_relationships_v2', 'effective_to', 'UPDATE') AS may_end_relationship,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_profile_configurations_v2', 'included_sections_json', 'UPDATE') AS may_update_profile_configuration,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'subject_id', 'INSERT') AS may_create_publication_draft,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'lifecycle_state', 'INSERT') AS may_insert_publication_state,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'lifecycle_state', 'UPDATE') AS may_change_publication_state,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'audience_class', 'INSERT') AS may_insert_publication_audience,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'audience_class', 'UPDATE') AS may_change_publication_audience,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'published_at', 'INSERT') AS may_insert_published_at,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'published_at', 'UPDATE') AS may_set_published_at,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publication_snapshots_v2', 'snapshot_payload', 'INSERT') AS may_append_snapshot,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publication_snapshots_v2', 'snapshot_kind', 'INSERT') AS may_insert_snapshot_kind,
    has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publication_snapshots_v2', 'snapshot_payload', 'UPDATE') AS may_rewrite_snapshot;


SELECT
    (SELECT count(*) FROM public.ttl_ptl_subjects_v2) AS subjects,
    (SELECT count(*) FROM public.ttl_ptl_subject_relationships_v2) AS relationships,
    (SELECT count(*) FROM public.ttl_ptl_profile_configurations_v2) AS profile_configurations,
    (SELECT count(*) FROM public.ttl_ptl_publications_v2) AS publication_candidates,
    (SELECT count(*) FROM public.ttl_ptl_publication_snapshots_v2) AS publication_snapshots;

-- Expected:
--  * all five tables exist with RLS enabled and forced.
--  * SELECT is available on all five tables; DELETE is unavailable.
--  * PTL-01 writable columns are limited to profile draft operations and snapshot INSERT.
--  * the runtime cannot alter subject status, publication state/audience/published_at, or snapshot payload.
--  * every policy filters workspace_id by transaction-local ttl.workspace_id.
