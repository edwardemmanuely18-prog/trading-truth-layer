-- TTL Phase 1A/1B — read-only founder bootstrap preflight.
-- Run first in Neon SQL Editor. This script performs SELECTs only.

SELECT
    current_database() AS database_name,
    current_user AS database_role,
    r.rolcanlogin,
    r.rolsuper,
    r.rolbypassrls,
    r.rolcreatedb,
    r.rolcreaterole,
    r.rolinherit
FROM pg_roles r
WHERE r.rolname = current_user;

SELECT
    to_regclass('public.workspaces') AS workspaces,
    to_regclass('public.workspace_memberships') AS workspace_memberships,
    to_regclass('public.workspace_member_access_assignments') AS workspace_member_access_assignments,
    to_regclass('public.workspace_access_scope_assignments') AS workspace_access_scope_assignments,
    to_regclass('public.workspace_domain_access_grants') AS workspace_domain_access_grants,
    to_regclass('public.workspace_elevated_permission_grants') AS workspace_elevated_permission_grants;

SELECT
    wm.workspace_id,
    wm.id AS membership_id,
    wm.user_id,
    wm.role AS legacy_designation,
    wm.membership_status,
    a.id AS assignment_id,
    a.assignment_version,
    a.baseline_code,
    a.assignment_source,
    a.status AS assignment_status,
    a.starts_at,
    a.expires_at,
    CASE WHEN a.id = 18 AND wm.id = 1 AND wm.user_id = 1
         AND wm.workspace_id = 1 AND wm.membership_status = 'active'
         AND wm.role = 'owner' AND a.status = 'active'
         AND a.baseline_code = 'workspace_owner_v2'
         AND a.membership_id = wm.id AND a.workspace_id = wm.workspace_id
         THEN 'PASS' ELSE 'STOP — assignment 18 / owner baseline invariant mismatch' END AS assignment_18_preflight
FROM public.workspace_memberships wm
LEFT JOIN public.workspace_member_access_assignments a
       ON a.id = 18
      AND a.membership_id = wm.id
      AND a.workspace_id = wm.workspace_id
WHERE wm.workspace_id = 1 AND wm.id = 1 AND wm.user_id = 1;

WITH expected(domain_key) AS (
    VALUES ('dashboard'), ('evidence_acquisition'), ('evidence_registry'),
           ('claim_operations'), ('market_environment'), ('trust_intelligence'),
           ('iis'), ('public_trust_layer'), ('administration')
),
owner_scopes AS (
    SELECT domain_key, count(*) AS scope_rows,
           count(*) FILTER (WHERE scope_kind = 'workspace') AS workspace_scope_rows
    FROM public.workspace_access_scope_assignments
    WHERE assignment_id = 18 AND workspace_id = 1
    GROUP BY domain_key
),
owner_grants AS (
    SELECT domain_key, count(*) AS grant_rows,
           count(*) FILTER (WHERE status = 'active' AND access_level = 'operating') AS active_operating_rows
    FROM public.workspace_domain_access_grants
    WHERE assignment_id = 18 AND workspace_id = 1
    GROUP BY domain_key
)
SELECT e.domain_key,
       coalesce(s.scope_rows, 0) AS scope_rows,
       coalesce(s.workspace_scope_rows, 0) AS workspace_scope_rows,
       coalesce(g.grant_rows, 0) AS grant_rows,
       coalesce(g.active_operating_rows, 0) AS active_operating_rows,
       CASE WHEN coalesce(s.scope_rows, 0) = 1
                  AND coalesce(s.workspace_scope_rows, 0) = 1
                  AND coalesce(g.grant_rows, 0) = 1
                  AND coalesce(g.active_operating_rows, 0) = 1
            THEN 'PASS' ELSE 'STOP — owner grant/scope matrix mismatch' END AS domain_preflight
FROM expected e
LEFT JOIN owner_scopes s USING (domain_key)
LEFT JOIN owner_grants g USING (domain_key)
ORDER BY e.domain_key;

SELECT
    (SELECT count(*) FROM public.workspace_domain_access_grants
      WHERE assignment_id = 18 AND workspace_id = 1 AND status = 'active') AS active_base_grants,
    (SELECT count(*) FROM public.workspace_access_scope_assignments
      WHERE assignment_id = 18 AND workspace_id = 1 AND scope_kind = 'workspace') AS workspace_scopes,
    (SELECT count(*) FROM public.workspace_elevated_permission_grants
      WHERE assignment_id = 18 AND workspace_id = 1 AND status = 'active') AS existing_active_elevated_grants,
    (SELECT count(*) FROM public.workspace_member_access_assignments
      WHERE workspace_id = 1 AND membership_id = 1 AND status = 'active') AS active_assignments_for_membership_1,
    (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname='public' AND c.relname='workspace_founder_bootstraps_v2') AS founder_bootstrap_table_present;

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS rls_forced
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('workspace_elevated_permission_grants', 'workspace_founder_bootstraps_v2')
ORDER BY c.relname;

SELECT policyname, tablename, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN ('workspace_elevated_permission_grants', 'workspace_founder_bootstraps_v2')
ORDER BY tablename, policyname;
