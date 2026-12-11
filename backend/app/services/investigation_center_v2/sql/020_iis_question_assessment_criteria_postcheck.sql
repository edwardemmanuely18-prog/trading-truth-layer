-- TTL IIS Assessment Criteria Governance - read-only Neon postcheck.

SELECT table_name,
       to_regclass('public.' || table_name) IS NOT NULL AS present,
       COALESCE((SELECT c.relrowsecurity FROM pg_class c WHERE c.oid=to_regclass('public.' || table_name)), false) AS rls_enabled,
       COALESCE((SELECT c.relforcerowsecurity FROM pg_class c WHERE c.oid=to_regclass('public.' || table_name)), false) AS rls_forced,
       (SELECT COUNT(*) FROM pg_policies p WHERE p.schemaname='public' AND p.tablename=required.table_name) AS policy_count
FROM (VALUES
    ('ttl_iis_question_criteria_revisions_v2'),
    ('ttl_iis_question_criteria_reviews_v2'),
    ('ttl_iis_question_criteria_decisions_v2')
) AS required(table_name)
ORDER BY table_name;

-- Referential-integrity checks: the two ledger foreign keys must target the exact
-- workspace/case/revision unique key, not rely on the globally unique revision_id alone.
WITH expected_fk(child_table, expected_name) AS (
    VALUES
      ('ttl_iis_question_criteria_reviews_v2', 'fk_iis_criteria_review_revision'),
      ('ttl_iis_question_criteria_decisions_v2', 'fk_iis_criteria_decision_revision')
), observed AS (
    SELECT e.child_table, e.expected_name,
           EXISTS (
               SELECT 1
               FROM pg_constraint c
               WHERE c.conrelid=to_regclass('public.' || e.child_table)
                 AND c.conname=e.expected_name
                 AND c.contype='f'
                 AND c.confrelid=to_regclass('public.ttl_iis_question_criteria_revisions_v2')
                 AND ARRAY(
                     SELECT a.attname::TEXT
                     FROM unnest(c.conkey) WITH ORDINALITY AS key_column(attnum, ordinal)
                     JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=key_column.attnum
                     ORDER BY key_column.ordinal
                 ) = ARRAY['workspace_id','investigation_id','revision_id']::TEXT[]
                 AND ARRAY(
                     SELECT a.attname::TEXT
                     FROM unnest(c.confkey) WITH ORDINALITY AS key_column(attnum, ordinal)
                     JOIN pg_attribute a ON a.attrelid=c.confrelid AND a.attnum=key_column.attnum
                     ORDER BY key_column.ordinal
                 ) = ARRAY['workspace_id','investigation_id','revision_id']::TEXT[]
                 AND c.convalidated IS TRUE
           ) AS exact_revision_fk_present
    FROM expected_fk e
)
SELECT child_table, expected_name, exact_revision_fk_present,
       CASE WHEN exact_revision_fk_present THEN 'OK' ELSE 'BLOCK' END AS foreign_key_state
FROM observed
ORDER BY child_table;

SELECT EXISTS (
    SELECT 1 FROM pg_constraint c
    WHERE c.conrelid=to_regclass('public.ttl_iis_question_criteria_revisions_v2')
      AND c.conname='uq_iis_criteria_revision_case_identity'
      AND c.contype='u'
      AND ARRAY(
          SELECT a.attname::TEXT
          FROM unnest(c.conkey) WITH ORDINALITY AS key_column(attnum, ordinal)
          JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=key_column.attnum
          ORDER BY key_column.ordinal
      ) = ARRAY['workspace_id','investigation_id','revision_id']::TEXT[]
      AND c.convalidated IS TRUE
) AS composite_revision_identity_unique_key_present;

-- Each ledger table must have both its INSERT guard and immutable/append-only guard.
WITH expected_triggers(table_name, trigger_name, expected_event) AS (
    VALUES
      ('ttl_iis_question_criteria_revisions_v2', 'trg_iis_assessment_criteria_revision_insert_guard', 'INSERT'),
      ('ttl_iis_question_criteria_revisions_v2', 'trg_iis_assessment_criteria_revision_immutable', 'UPDATE'),
      ('ttl_iis_question_criteria_revisions_v2', 'trg_iis_assessment_criteria_revision_immutable', 'DELETE'),
      ('ttl_iis_question_criteria_reviews_v2', 'trg_iis_assessment_criteria_review_insert_guard', 'INSERT'),
      ('ttl_iis_question_criteria_reviews_v2', 'trg_iis_assessment_criteria_review_append_only', 'UPDATE'),
      ('ttl_iis_question_criteria_reviews_v2', 'trg_iis_assessment_criteria_review_append_only', 'DELETE'),
      ('ttl_iis_question_criteria_decisions_v2', 'trg_iis_assessment_criteria_decision_insert_guard', 'INSERT'),
      ('ttl_iis_question_criteria_decisions_v2', 'trg_iis_assessment_criteria_decision_append_only', 'UPDATE'),
      ('ttl_iis_question_criteria_decisions_v2', 'trg_iis_assessment_criteria_decision_append_only', 'DELETE')
)
SELECT e.table_name, e.trigger_name, e.expected_event,
       EXISTS (
           SELECT 1 FROM information_schema.triggers t
           WHERE t.trigger_schema='public'
             AND t.event_object_table=e.table_name
             AND t.trigger_name=e.trigger_name
             AND t.action_timing='BEFORE'
             AND t.event_manipulation=e.expected_event
       ) AS trigger_present,
       CASE WHEN EXISTS (
           SELECT 1 FROM information_schema.triggers t
           WHERE t.trigger_schema='public'
             AND t.event_object_table=e.table_name
             AND t.trigger_name=e.trigger_name
             AND t.action_timing='BEFORE'
             AND t.event_manipulation=e.expected_event
       ) THEN 'OK' ELSE 'BLOCK' END AS trigger_state
FROM expected_triggers e
ORDER BY e.table_name, e.trigger_name, e.expected_event;

SELECT
    to_regprocedure('public.ttl_iis_guard_assessment_criteria_ledger_insert_v2()') IS NOT NULL AS insert_guard_function_present,
    to_regprocedure('public.ttl_iis_guard_assessment_criteria_revision_v2()') IS NOT NULL AS revision_lifecycle_guard_function_present,
    to_regprocedure('public.ttl_iis_reject_assessment_criteria_ledger_mutation_v2()') IS NOT NULL AS append_only_guard_function_present;

SELECT
    'ttl_iis_workplans_v2' AS source_table,
    (SELECT COUNT(*) FROM pg_policies p WHERE p.schemaname='public' AND p.tablename='ttl_iis_workplans_v2') AS source_policy_count,
    target_name.tablename AS target_table,
    COUNT(target.policyname) AS target_policy_count,
    COALESCE(target_state.relrowsecurity, false) AS target_rls_enabled,
    COALESCE(target_state.relforcerowsecurity, false) AS target_rls_forced,
    source_state.relrowsecurity AS source_rls_enabled,
    source_state.relforcerowsecurity AS source_rls_forced,
    CASE WHEN COUNT(target.policyname) = (SELECT COUNT(*) FROM pg_policies p WHERE p.schemaname='public' AND p.tablename='ttl_iis_workplans_v2')
              AND COALESCE(target_state.relrowsecurity, false) = source_state.relrowsecurity
              AND COALESCE(target_state.relforcerowsecurity, false) = source_state.relforcerowsecurity
         THEN 'OK' ELSE 'BLOCK' END AS policy_clone_state
FROM (VALUES
    ('ttl_iis_question_criteria_revisions_v2'),
    ('ttl_iis_question_criteria_reviews_v2'),
    ('ttl_iis_question_criteria_decisions_v2')
) AS target_name(tablename)
LEFT JOIN pg_policies target ON target.schemaname='public' AND target.tablename=target_name.tablename
CROSS JOIN pg_class source_state
LEFT JOIN pg_class target_state ON target_state.oid=to_regclass('public.' || target_name.tablename)
WHERE source_state.oid=to_regclass('public.ttl_iis_workplans_v2')
GROUP BY target_name.tablename, target_state.relrowsecurity, target_state.relforcerowsecurity,
         source_state.relrowsecurity, source_state.relforcerowsecurity
ORDER BY target_name.tablename;

SELECT target_name.table_name AS target_table,
       COUNT(source_policy.policyname) AS source_policy_count,
       COUNT(target_policy.policyname) FILTER (
           WHERE target_policy.permissive IS NOT DISTINCT FROM source_policy.permissive
             AND target_policy.roles IS NOT DISTINCT FROM source_policy.roles
             AND target_policy.cmd IS NOT DISTINCT FROM source_policy.cmd
             AND target_policy.qual IS NOT DISTINCT FROM source_policy.qual
             AND target_policy.with_check IS NOT DISTINCT FROM source_policy.with_check
       ) AS matching_policy_count,
       CASE WHEN COUNT(source_policy.policyname) = COUNT(target_policy.policyname)
                 AND COUNT(source_policy.policyname) = COUNT(target_policy.policyname) FILTER (
                     WHERE target_policy.permissive IS NOT DISTINCT FROM source_policy.permissive
                       AND target_policy.roles IS NOT DISTINCT FROM source_policy.roles
                       AND target_policy.cmd IS NOT DISTINCT FROM source_policy.cmd
                       AND target_policy.qual IS NOT DISTINCT FROM source_policy.qual
                       AND target_policy.with_check IS NOT DISTINCT FROM source_policy.with_check
                 )
            THEN 'OK' ELSE 'BLOCK' END AS policy_definition_state
FROM (VALUES
    ('ttl_iis_question_criteria_revisions_v2', 'revision'),
    ('ttl_iis_question_criteria_reviews_v2', 'review'),
    ('ttl_iis_question_criteria_decisions_v2', 'decision')
) AS target_name(table_name, policy_prefix)
CROSS JOIN pg_policies source_policy
LEFT JOIN pg_policies target_policy
  ON target_policy.schemaname='public'
 AND target_policy.tablename=target_name.table_name
 AND target_policy.policyname='iis_acr_' || target_name.policy_prefix || '_' || substr(md5(source_policy.policyname), 1, 16)
WHERE source_policy.schemaname='public' AND source_policy.tablename='ttl_iis_workplans_v2'
GROUP BY target_name.table_name
ORDER BY target_name.table_name;

SELECT c.relname AS table_name, i.relname AS index_name
FROM pg_index x
JOIN pg_class c ON c.oid=x.indrelid
JOIN pg_class i ON i.oid=x.indexrelid
WHERE c.relname IN (
    'ttl_iis_question_criteria_revisions_v2',
    'ttl_iis_question_criteria_reviews_v2',
    'ttl_iis_question_criteria_decisions_v2'
)
ORDER BY c.relname, i.relname;

SELECT event_object_table AS table_name, trigger_name, action_timing, event_manipulation
FROM information_schema.triggers
WHERE trigger_schema='public'
  AND event_object_table IN (
    'ttl_iis_question_criteria_revisions_v2',
    'ttl_iis_question_criteria_reviews_v2',
    'ttl_iis_question_criteria_decisions_v2'
  )
ORDER BY event_object_table, trigger_name, event_manipulation;

SELECT policyname, tablename, permissive, roles, cmd, qual, with_check
FROM pg_policies
WHERE schemaname='public'
  AND tablename IN (
    'ttl_iis_workplans_v2',
    'ttl_iis_question_criteria_revisions_v2',
    'ttl_iis_question_criteria_reviews_v2',
    'ttl_iis_question_criteria_decisions_v2'
  )
ORDER BY tablename, policyname;

-- Expected: 3 tables present; each has RLS enabled/force state consistent with
-- ttl_iis_workplans_v2 and the same policy count; the composite revision key and both
-- exact ledger foreign keys are present; all six lifecycle/INSERT triggers and their
-- guard functions exist; indexes and runtime privilege states match the least-privilege matrix.
-- The only source-table privilege change is UPDATE for ttl_app_runtime on workplans;
-- no existing rows, policies, workflow records or old scope rows are rewritten.

-- Effective application-runtime privileges. These checks include inherited and
-- PUBLIC grants. UPDATE on workplans and revisions is column-scoped only; review
-- and decision ledgers remain append-only. DELETE is absent from all new tables.
WITH required_runtime_privileges(table_name, expect_select, expect_insert, expect_table_update, expect_any_column_update, expect_delete) AS (
    VALUES
      ('ttl_iis_workplans_v2', true, true, false, true, NULL),
      ('ttl_iis_question_criteria_revisions_v2', true, true, false, true, false),
      ('ttl_iis_question_criteria_reviews_v2', true, true, false, false, false),
      ('ttl_iis_question_criteria_decisions_v2', true, true, false, false, false)
), observed AS (
    SELECT table_name,
           has_table_privilege('ttl_app_runtime', 'public.' || table_name, 'SELECT') AS can_select,
           has_table_privilege('ttl_app_runtime', 'public.' || table_name, 'INSERT') AS can_insert,
           has_table_privilege('ttl_app_runtime', 'public.' || table_name, 'UPDATE') AS can_table_update,
           has_any_column_privilege('ttl_app_runtime', 'public.' || table_name, 'UPDATE') AS can_any_column_update,
           has_table_privilege('ttl_app_runtime', 'public.' || table_name, 'DELETE') AS can_delete,
           expect_select, expect_insert, expect_table_update, expect_any_column_update, expect_delete
    FROM required_runtime_privileges
)
SELECT table_name, can_select, can_insert, can_table_update, can_any_column_update, can_delete,
       CASE WHEN can_select=expect_select
                  AND can_insert=expect_insert
                  AND can_table_update=expect_table_update
                  AND can_any_column_update=expect_any_column_update
                  AND (expect_delete IS NULL OR can_delete=expect_delete)
            THEN 'OK' ELSE 'BLOCK' END AS runtime_privilege_state
FROM observed
ORDER BY table_name;

-- Verify that no non-lifecycle column on workplans or criteria revisions
-- receives UPDATE. The approved workplan payload/hash and criteria payload/provenance
-- fields are outside the allowlist and must remain non-updatable by the runtime role.
WITH lifecycle_columns(table_name, allowed_columns) AS (
    VALUES
      ('ttl_iis_workplans_v2', ARRAY[
          'status','submitted_by_user_id','submitted_at','updated_at',
          'reviewed_by_user_id','reviewed_at','review_rationale',
          'decided_by_user_id','decided_at','decision_rationale'
      ]::TEXT[]),
      ('ttl_iis_question_criteria_revisions_v2', ARRAY[
          'status','submitted_by_user_id','submitted_at','updated_at'
      ]::TEXT[])
), observed AS (
    SELECT l.table_name,
           COUNT(c.column_name) FILTER (
               WHERE NOT (c.column_name = ANY(l.allowed_columns))
                 AND has_column_privilege('ttl_app_runtime', 'public.' || l.table_name, c.column_name, 'UPDATE')
           ) AS non_lifecycle_update_privilege_count
    FROM lifecycle_columns l
    JOIN information_schema.columns c
      ON c.table_schema='public' AND c.table_name=l.table_name
    GROUP BY l.table_name
)
SELECT table_name, non_lifecycle_update_privilege_count,
       CASE WHEN non_lifecycle_update_privilege_count=0 THEN 'OK' ELSE 'BLOCK' END AS column_privilege_boundary_state
FROM observed
ORDER BY table_name;

-- Verify every lifecycle column the current service code updates. The approved
-- plan/workplan payload and integrity fields are intentionally not granted UPDATE.
SELECT
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'status', 'UPDATE') AS workplan_status_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'submitted_by_user_id', 'UPDATE') AS workplan_submitted_by_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'submitted_at', 'UPDATE') AS workplan_submitted_at_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'updated_at', 'UPDATE') AS workplan_updated_at_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'reviewed_by_user_id', 'UPDATE') AS workplan_reviewed_by_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'reviewed_at', 'UPDATE') AS workplan_reviewed_at_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'review_rationale', 'UPDATE') AS workplan_review_rationale_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'decided_by_user_id', 'UPDATE') AS workplan_decided_by_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'decided_at', 'UPDATE') AS workplan_decided_at_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'decision_rationale', 'UPDATE') AS workplan_decision_rationale_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'status', 'UPDATE') AS revision_status_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'submitted_by_user_id', 'UPDATE') AS revision_submitted_by_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'submitted_at', 'UPDATE') AS revision_submitted_at_update,
    has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'updated_at', 'UPDATE') AS revision_updated_at_update;

SELECT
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
    ) AS source_workspace_update_policy_preserved,
    has_table_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'UPDATE') AS runtime_workplan_update_available;
