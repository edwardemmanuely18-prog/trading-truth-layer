-- Read-only postcheck: all flags exist, are NOT NULL/default false, and RLS remains enabled.
WITH expected(column_name) AS (
    VALUES
      ('ptl_public_profile_publication_enabled'),
      ('ptl_public_report_publication_enabled'),
      ('ptl_recipient_file_distribution_enabled'),
      ('ptl_public_artifact_verification_enabled')
)
SELECT
    e.column_name,
    c.is_nullable,
    c.column_default,
    (c.is_nullable='NO' AND lower(coalesce(c.column_default,'')) IN ('false','false::boolean')) AS default_deny_ok,
    cls.relrowsecurity,
    cls.relforcerowsecurity,
    (SELECT count(*) FROM pg_policies p WHERE p.schemaname='public' AND p.tablename='workspace_preferences') AS policy_count
FROM expected e
LEFT JOIN information_schema.columns c
  ON c.table_schema='public' AND c.table_name='workspace_preferences' AND c.column_name=e.column_name
JOIN pg_class cls ON cls.oid='public.workspace_preferences'::regclass
ORDER BY e.column_name;
