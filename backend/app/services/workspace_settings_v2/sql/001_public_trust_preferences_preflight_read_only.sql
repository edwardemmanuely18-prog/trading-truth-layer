-- Read-only preflight for Public Trust workspace preference columns.
SELECT
    to_regclass('public.workspace_preferences') IS NOT NULL AS target_table_exists,
    EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='workspace_preferences' AND column_name='ptl_public_profile_publication_enabled') AS profile_preference_exists,
    EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='workspace_preferences' AND column_name='ptl_public_report_publication_enabled') AS report_preference_exists,
    EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='workspace_preferences' AND column_name='ptl_recipient_file_distribution_enabled') AS recipient_preference_exists,
    EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='workspace_preferences' AND column_name='ptl_public_artifact_verification_enabled') AS artifact_verification_preference_exists,
    c.relrowsecurity AS row_level_security_enabled,
    c.relforcerowsecurity AS row_level_security_forced,
    (SELECT count(*) FROM pg_policies p WHERE p.schemaname='public' AND p.tablename='workspace_preferences') AS existing_policy_count
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relname='workspace_preferences';
