-- TTL IIS Assessment Criteria Governance - read-only Neon preflight.
-- Run this file first. It does not create or change schema, policies or data.

WITH required_tables(table_name) AS (
    VALUES
      ('ttl_investigation_cases_v2'),
      ('ttl_iis_scope_versions_v2'),
      ('ttl_iis_questions_v2'),
      ('ttl_iis_workplans_v2'),
      ('ttl_investigation_events_v2'),
      ('ttl_iis_idempotency_v2')
), table_state AS (
    SELECT r.table_name,
           to_regclass('public.' || r.table_name) IS NOT NULL AS present,
           COALESCE(c.relrowsecurity, false) AS rls_enabled,
           COALESCE(c.relforcerowsecurity, false) AS rls_forced,
           (SELECT COUNT(*) FROM pg_policies p
             WHERE p.schemaname='public' AND p.tablename=r.table_name) AS policy_count
    FROM required_tables r
    LEFT JOIN pg_class c ON c.oid=to_regclass('public.' || r.table_name)
)
SELECT table_name, present, rls_enabled, rls_forced, policy_count,
       CASE WHEN present AND rls_enabled AND policy_count > 0 THEN 'OK' ELSE 'BLOCK' END AS preflight_state
FROM table_state
ORDER BY table_name;

SELECT
    has_table_privilege(current_user, 'public.ttl_iis_workplans_v2', 'SELECT') AS can_select_source,
    has_table_privilege(current_user, 'public.ttl_iis_workplans_v2', 'INSERT') AS can_insert_source,
    has_table_privilege(current_user, 'public.ttl_iis_workplans_v2', 'UPDATE') AS can_update_source,
    has_table_privilege(current_user, 'public.ttl_iis_workplans_v2', 'DELETE') AS can_delete_source,
    has_table_privilege(current_user, 'public.ttl_iis_idempotency_v2', 'SELECT') AS can_select_idempotency,
    has_table_privilege(current_user, 'public.ttl_iis_idempotency_v2', 'INSERT') AS can_insert_idempotency,
    has_schema_privilege(current_user, 'public', 'CREATE') AS can_create_public_objects,
    to_regclass('public.ttl_iis_question_criteria_revisions_v2') IS NULL AS revisions_table_absent,
    to_regclass('public.ttl_iis_question_criteria_reviews_v2') IS NULL AS reviews_table_absent,
    to_regclass('public.ttl_iis_question_criteria_decisions_v2') IS NULL AS decisions_table_absent,
    to_regprocedure('public.ttl_iis_guard_assessment_criteria_revision_v2()') IS NULL AS revision_guard_function_absent,
    to_regprocedure('public.ttl_iis_reject_assessment_criteria_ledger_mutation_v2()') IS NULL AS ledger_guard_function_absent,
    to_regprocedure('public.ttl_iis_guard_assessment_criteria_ledger_insert_v2()') IS NULL AS insert_guard_function_absent;

-- Check the runtime role and the existing workspace-scoped workplan UPDATE policy.
-- runtime_workplans_update_before_migration is expected to be FALSE on the known
-- pre-migration state; the additive migration grants it without changing rows.
SELECT
    EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') AS runtime_role_exists,
    CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime')
         THEN has_any_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'UPDATE')
         ELSE false END AS runtime_workplans_any_column_update_before_migration,
    CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime')
         THEN has_table_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'UPDATE')
         ELSE false END AS runtime_workplans_table_level_update_before_migration,
    (SELECT COUNT(*)
     FROM information_schema.columns c
     WHERE c.table_schema='public' AND c.table_name='ttl_iis_workplans_v2'
       AND c.column_name <> ALL(ARRAY[
           'status','submitted_by_user_id','submitted_at','updated_at',
           'reviewed_by_user_id','reviewed_at','review_rationale',
           'decided_by_user_id','decided_at','decision_rationale'
       ])
       AND has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', c.column_name, 'UPDATE')
    ) AS runtime_workplans_non_lifecycle_update_column_count_before_migration,
    (
        has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'status', 'UPDATE WITH GRANT OPTION') AND
        has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'submitted_by_user_id', 'UPDATE WITH GRANT OPTION') AND
        has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'submitted_at', 'UPDATE WITH GRANT OPTION') AND
        has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'updated_at', 'UPDATE WITH GRANT OPTION') AND
        has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'reviewed_by_user_id', 'UPDATE WITH GRANT OPTION') AND
        has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'reviewed_at', 'UPDATE WITH GRANT OPTION') AND
        has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'review_rationale', 'UPDATE WITH GRANT OPTION') AND
        has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'decided_by_user_id', 'UPDATE WITH GRANT OPTION') AND
        has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'decided_at', 'UPDATE WITH GRANT OPTION') AND
        has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'decision_rationale', 'UPDATE WITH GRANT OPTION')
    ) AS can_grant_runtime_workplan_update,
    EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname='public'
          AND p.tablename='ttl_iis_workplans_v2'
          AND p.cmd='UPDATE'
          AND 'ttl_app_runtime'::name = ANY(p.roles)
          AND p.qual ILIKE '%workspace_id%'
          AND p.qual ILIKE '%ttl.workspace_id%'
          AND p.with_check ILIKE '%workspace_id%'
          AND p.with_check ILIKE '%ttl.workspace_id%'
    ) AS workspace_scoped_runtime_update_policy_present;

-- Inspect exact source policy definitions. The migration clones these policies
-- onto the new IIS records; it does not invent or weaken workspace isolation.
SELECT policyname, permissive, roles, cmd, qual, with_check
FROM pg_policies
WHERE schemaname='public' AND tablename='ttl_iis_workplans_v2'
ORDER BY policyname;

-- Expected: six required tables PRESENT; RLS enabled and at least one policy on
-- each source table; required source/idempotency privileges available; all three new
-- criteria tables and all criteria guard functions absent. The runtime workplan UPDATE
-- grant may be FALSE before migration; the role and its workspace-scoped UPDATE policy
-- must be PRESENT. Stop if a prerequisite fails.
