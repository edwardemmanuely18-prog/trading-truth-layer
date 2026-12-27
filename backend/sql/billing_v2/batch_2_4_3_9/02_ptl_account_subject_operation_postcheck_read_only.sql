-- TTL V2 Billing & Entitlements | Batch 2.4.3.9
-- READ-ONLY postcheck. It verifies the single workspace-1 operation grant and unchanged plan scope.
BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path TO public;

SELECT d.entitlement_key,
       d.entitlement_type,
       d.value_type,
       d.domain_key,
       d.subdomain_key,
       d.enforcement_class,
       d.lifecycle_status,
       rm.resource_type,
       rm.resource_key,
       rm.mapping_status,
       rm.source_reference
FROM ttl_entitlement_definitions_v2 d
LEFT JOIN ttl_entitlement_resource_mappings_v2 rm ON rm.entitlement_id = d.entitlement_id
WHERE d.entitlement_key = 'feature.public_trust.account_subject.manage';

SELECT workspace_id, entitlement_value, grant_source, source_reference,
       grant_status, effective_from, effective_until, created_by
FROM ttl_entitlement_grants_v2
WHERE entitlement_key = 'feature.public_trust.account_subject.manage'
ORDER BY workspace_id, created_at;

SELECT count(*) FILTER (WHERE workspace_id = 1) AS workspace_1_grants,
       count(*) FILTER (WHERE workspace_id <> 1) AS other_workspace_grants,
       count(*) AS total_grants
FROM ttl_entitlement_grants_v2
WHERE entitlement_key = 'feature.public_trust.account_subject.manage';

SELECT count(*) AS account_subject_plan_value_rows
FROM ttl_plan_entitlement_values_v2 v
JOIN ttl_entitlement_definitions_v2 d USING (entitlement_id)
WHERE d.entitlement_key = 'feature.public_trust.account_subject.manage';

-- The account population is reported, not changed, by this entitlement migration.
SELECT wa.identity_state,
       count(*) AS account_count,
       count(*) FILTER (
           WHERE EXISTS (
               SELECT 1
               FROM workspace_account_source_bindings b
               WHERE b.workspace_id = wa.workspace_id
                 AND b.workspace_account_id = wa.workspace_account_id
                 AND b.source_type IN ('PROVIDER_CONNECTION', 'PROVIDER_SOURCE_CONTEXT')
                 AND b.state = 'ACTIVE'
           )
       ) AS accounts_with_active_authoritative_binding
FROM workspace_accounts wa
WHERE wa.workspace_id = 1
GROUP BY wa.identity_state
ORDER BY wa.identity_state;

SELECT subject_type, profile_status, count(*) AS subject_count
FROM ttl_ptl_subjects_v2
WHERE workspace_id = 1
GROUP BY subject_type, profile_status
ORDER BY subject_type, profile_status;

COMMIT;
