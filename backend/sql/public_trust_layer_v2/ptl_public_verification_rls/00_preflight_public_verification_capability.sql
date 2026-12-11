-- TTL PTL Public Verification Capability Preflight 1.0.0
-- READ ONLY. Run on Primary / neondb / neondb_owner.
-- Verifies the exact target function name and additive policy names before installation.
BEGIN READ ONLY;

SELECT current_database() AS database_name, current_user AS executing_role,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT r.rolname, r.rolsuper, r.rolbypassrls,
       has_schema_privilege(r.rolname, 'public', 'USAGE') AS public_usage
FROM pg_roles r
WHERE r.rolname IN ('neondb_owner', 'ttl_app_runtime')
ORDER BY r.rolname;

SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls_enabled,
       has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') AS runtime_select
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('ucs_claims', 'ucs_claim_snapshots', 'ucs_claim_governance_records')
ORDER BY c.relname;

SELECT p.oid::regprocedure AS conflicting_function,
       pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname = 'ttl_resolve_public_ucs_certificate';

SELECT schemaname, tablename, policyname, cmd, roles, qual
FROM pg_policies
WHERE schemaname = 'public'
  AND policyname IN (
    'ttl_app_runtime_public_verification_claim_select',
    'ttl_app_runtime_public_verification_snapshot_select',
    'ttl_app_runtime_public_verification_governance_select'
  )
ORDER BY tablename, policyname;

SELECT count(*) AS matching_candidate_rows,
       count(*) FILTER (
         WHERE upper(coalesce(c.lifecycle::text, '')) = 'LOCKED'
           AND upper(coalesce(c.visibility::text, '')) = 'PUBLIC'
       ) AS locked_public_candidate_rows,
       count(*) FILTER (
         WHERE s.bundle_json #>> '{verification,certificate_id}' =
                   'TVS2-c7c08ef4cd494f6daf6d2d436b187ffa'
           AND s.public_claim_directory_projection_json ->> 'certificate_id' =
                   'TVS2-c7c08ef4cd494f6daf6d2d436b187ffa'
           AND s.public_claim_directory_projection_json #>> '{verification,certificate_id}' =
                   'TVS2-c7c08ef4cd494f6daf6d2d436b187ffa'
       ) AS all_identity_fields_match
FROM public.ucs_claim_snapshots s
JOIN public.ucs_claims c
  ON c.workspace_id = s.workspace_id
 AND c.id = s.claim_id
 AND c.version_number = s.version_number
WHERE s.bundle_json #>> '{verification,certificate_id}' =
      'TVS2-c7c08ef4cd494f6daf6d2d436b187ffa';

ROLLBACK;
