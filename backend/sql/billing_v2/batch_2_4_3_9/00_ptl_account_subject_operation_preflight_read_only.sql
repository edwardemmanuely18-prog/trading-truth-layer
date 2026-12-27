-- TTL V2 Billing & Entitlements | Batch 2.4.3.9
-- READ-ONLY preflight for the PTL Account subject-linking operation.
-- Target scope: workspace 1 only. No account, provider, plan, subscription or grant changes.
BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path TO public;

SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('transaction_read_only') AS transaction_read_only,
       1 AS target_workspace_id;

WITH expected(entitlement_key, resource_type, resource_key, enforcement_class) AS (
    VALUES
      ('feature.public_trust.account_subject.manage',
       'operation',
       'public_trust_layer:account_subject.manage',
       'operation')
)
SELECT e.entitlement_key,
       e.resource_type AS expected_resource_type,
       e.resource_key AS expected_resource_key,
       e.enforcement_class AS expected_enforcement_class,
       d.entitlement_id,
       d.entitlement_type,
       d.domain_key,
       d.subdomain_key,
       d.enforcement_class AS actual_enforcement_class,
       d.lifecycle_status,
       rm.mapping_status,
       rm.resource_type AS actual_resource_type,
       rm.resource_key AS actual_resource_key,
       rm.source_reference
FROM expected e
LEFT JOIN ttl_entitlement_definitions_v2 d
  ON d.entitlement_key = e.entitlement_key
LEFT JOIN ttl_entitlement_resource_mappings_v2 rm
  ON rm.entitlement_id = d.entitlement_id
 AND rm.resource_type = e.resource_type
 AND rm.resource_key = e.resource_key
ORDER BY e.entitlement_key;

-- The existing Profile Foundation page gate must remain independently active.
SELECT d.entitlement_key,
       d.lifecycle_status AS definition_status,
       rm.resource_type,
       rm.resource_key,
       rm.mapping_status,
       count(g.entitlement_grant_id) FILTER (
           WHERE g.workspace_id = 1
             AND g.grant_status = 'active'
             AND g.entitlement_value = 'true'::jsonb
             AND g.effective_from <= statement_timestamp()
             AND (g.effective_until IS NULL OR g.effective_until > statement_timestamp())
       ) AS active_workspace_1_page_grants
FROM ttl_entitlement_definitions_v2 d
LEFT JOIN ttl_entitlement_resource_mappings_v2 rm
  ON rm.entitlement_id = d.entitlement_id
 AND rm.resource_type = 'subdomain'
 AND rm.resource_key = 'public_trust_layer:fund_institution_strategy_profile'
LEFT JOIN ttl_entitlement_grants_v2 g
  ON g.entitlement_key = d.entitlement_key
WHERE d.entitlement_key = 'feature.public_trust.page.fund_institution_strategy_profile.access'
GROUP BY d.entitlement_key, d.lifecycle_status, rm.resource_type, rm.resource_key, rm.mapping_status;

-- Report all existing account-link grants. The apply script expects none.
SELECT workspace_id, grant_source, source_reference, entitlement_value,
       grant_status, effective_from, effective_until
FROM ttl_entitlement_grants_v2
WHERE entitlement_key = 'feature.public_trust.account_subject.manage'
ORDER BY workspace_id, created_at;

-- Baseline only: six verified identities have active authoritative bindings;
-- the remaining seventeen are still DISCOVERED and must not be linked by this migration.
SELECT w.id AS workspace_id,
       w.name AS workspace_name,
       count(wa.workspace_account_id) AS canonical_account_count,
       count(wa.workspace_account_id) FILTER (
           WHERE wa.identity_state = 'VERIFIED'
             AND EXISTS (
                 SELECT 1
                 FROM workspace_account_source_bindings b
                 WHERE b.workspace_id = wa.workspace_id
                   AND b.workspace_account_id = wa.workspace_account_id
                   AND b.source_type IN ('PROVIDER_CONNECTION', 'PROVIDER_SOURCE_CONTEXT')
                   AND b.state = 'ACTIVE'
             )
       ) AS verified_with_active_authoritative_binding,
       count(wa.workspace_account_id) FILTER (
           WHERE wa.identity_state = 'DISCOVERED'
       ) AS discovered_not_yet_verified,
       count(wa.workspace_account_id) FILTER (
           WHERE wa.identity_state NOT IN ('VERIFIED', 'DISCOVERED')
       ) AS other_identity_states
FROM workspaces w
LEFT JOIN workspace_accounts wa ON wa.workspace_id = w.id
WHERE w.id = 1
GROUP BY w.id, w.name;

SELECT subject_type, profile_status, count(*) AS subject_count
FROM ttl_ptl_subjects_v2
WHERE workspace_id = 1
GROUP BY subject_type, profile_status
ORDER BY subject_type, profile_status;

-- This batch creates no plan values. Report current target-key plan-value rows.
SELECT count(*) AS account_subject_plan_value_rows
FROM ttl_plan_entitlement_values_v2 v
JOIN ttl_entitlement_definitions_v2 d USING (entitlement_id)
WHERE d.entitlement_key = 'feature.public_trust.account_subject.manage';

COMMIT;
