-- TTL PTL Entity Discovery B1 — READ-ONLY post-install verification.

SELECT
    rolname AS role_name,
    rolsuper AS is_superuser,
    rolbypassrls AS bypasses_rls
FROM pg_roles
WHERE rolname = 'ttl_app_runtime';

SELECT
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS rls_forced,
    pg_size_pretty(pg_total_relation_size(c.oid)) AS total_size
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
      'ttl_ptl_entity_discovery_runs_v2',
      'ttl_ptl_entity_discovery_candidates_v2',
      'ttl_ptl_entity_source_identifiers_v2',
      'ttl_ptl_entity_evidence_observations_v2',
      'ttl_ptl_source_relationship_observations_v2',
      'ttl_ptl_entity_discovery_decisions_v2'
  )
ORDER BY c.relname;

SELECT
    tablename,
    policyname,
    permissive,
    roles,
    cmd,
    qual,
    with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN (
      'ttl_ptl_entity_discovery_runs_v2',
      'ttl_ptl_entity_discovery_candidates_v2',
      'ttl_ptl_entity_source_identifiers_v2',
      'ttl_ptl_entity_evidence_observations_v2',
      'ttl_ptl_source_relationship_observations_v2',
      'ttl_ptl_entity_discovery_decisions_v2'
  )
ORDER BY tablename, policyname;

SELECT
    event_object_table AS table_name,
    trigger_name,
    event_manipulation,
    action_timing,
    action_statement
FROM information_schema.triggers
WHERE trigger_schema = 'public'
  AND event_object_table IN (
      'ttl_ptl_entity_discovery_runs_v2',
      'ttl_ptl_entity_discovery_candidates_v2',
      'ttl_ptl_entity_source_identifiers_v2',
      'ttl_ptl_entity_evidence_observations_v2',
      'ttl_ptl_source_relationship_observations_v2',
      'ttl_ptl_entity_discovery_decisions_v2'
  )
ORDER BY event_object_table, trigger_name;

SELECT
    table_name,
    grantee,
    privilege_type
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND table_name IN (
      'ttl_ptl_entity_discovery_runs_v2',
      'ttl_ptl_entity_discovery_candidates_v2',
      'ttl_ptl_entity_source_identifiers_v2',
      'ttl_ptl_entity_evidence_observations_v2',
      'ttl_ptl_source_relationship_observations_v2',
      'ttl_ptl_entity_discovery_decisions_v2'
  )
  AND grantee IN ('ttl_app_runtime', 'PUBLIC')
ORDER BY table_name, grantee, privilege_type;

SELECT
    conrelid::regclass AS table_name,
    conname,
    contype,
    pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid IN (
    'public.ttl_ptl_entity_discovery_runs_v2'::regclass,
    'public.ttl_ptl_entity_discovery_candidates_v2'::regclass,
    'public.ttl_ptl_entity_source_identifiers_v2'::regclass,
    'public.ttl_ptl_entity_evidence_observations_v2'::regclass,
    'public.ttl_ptl_source_relationship_observations_v2'::regclass,
    'public.ttl_ptl_entity_discovery_decisions_v2'::regclass
)
ORDER BY table_name, conname;

-- Expected: exactly six tables; RLS enabled=true and RLS forced=true on all;
-- workspace policy on every table; actor INSERT policies on all; actor UPDATE
-- policies on mutable run/candidate/identifier tables; immutable triggers on
-- evidence observations, source relationship observations and decisions.
