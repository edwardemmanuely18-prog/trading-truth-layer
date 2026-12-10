-- TTL Administration V2 Batch 1 — READ-ONLY Neon postcheck.
-- Run after manually applying 001_administration_v2_foundation.sql.

SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_name IN (
    'workspace_access_profiles',
    'workspace_access_profile_versions',
    'workspace_access_profile_domain_grants',
    'workspace_member_access_assignments',
    'workspace_access_scope_assignments',
    'workspace_domain_access_grants',
    'workspace_elevated_permission_grants',
    'workspace_access_reviews'
  )
ORDER BY table_name;

SELECT table_name, column_name, data_type, is_nullable, column_default
FROM information_schema.columns
WHERE table_schema = 'public'
  AND (
    (table_name = 'workspace_memberships' AND column_name IN (
      'membership_status','organizational_designation','department','membership_description',
      'activated_at','suspended_at','revoked_at','status_reason','membership_version',
      'created_by_user_id','updated_by_user_id','created_at','updated_at'
    ))
    OR
    (table_name = 'workspace_invites' AND column_name IN (
      'full_name','organizational_designation','department','membership_description',
      'configuration_version','sent_at','revoked_at','revoked_by_user_id','revocation_reason','updated_at'
    ))
    OR
    (table_name = 'authorization_v2_grants' AND column_name IN (
      'scope_resource_kind','scope_resource_id'
    ))
  )
ORDER BY table_name, ordinal_position;

-- Confirm the V2 scope constraint now accepts all canonical scope kinds.
SELECT conname, pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid = 'public.authorization_v2_grants'::regclass
  AND conname IN ('ck_authorization_v2_scope_kind','ck_authorization_v2_scope_resource')
ORDER BY conname;

-- Explicitly verify the deferred RLS gate was NOT activated by Batch 1.
SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS rls_forced
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
    'audit_events','workspace_access_profiles','workspace_access_profile_versions',
    'workspace_member_access_assignments','workspace_access_scope_assignments',
    'workspace_domain_access_grants','workspace_elevated_permission_grants',
    'workspace_access_reviews'
  )
ORDER BY c.relname;

-- Check direct runtime privileges. Batch 1 intentionally adds no new grants.
SELECT c.relname AS table_name,
       has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') AS runtime_select,
       has_table_privilege('ttl_app_runtime', c.oid, 'INSERT') AS runtime_insert,
       has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE') AS runtime_update,
       has_table_privilege('ttl_app_runtime', c.oid, 'DELETE') AS runtime_delete
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname LIKE 'workspace_%access%'
ORDER BY c.relname;

-- Historical timestamp quality: NULL means no defensible creation time was
-- recoverable from the legacy audit/invitation records at migration time.
SELECT
    COUNT(*) FILTER (WHERE created_at IS NULL) AS memberships_with_unknown_legacy_created_at,
    COUNT(*) FILTER (WHERE created_at IS NOT NULL) AS memberships_with_recovered_or_new_created_at
FROM public.workspace_memberships;
