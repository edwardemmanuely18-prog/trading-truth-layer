-- TTL V2 Billing & Entitlements | Batch 2.4.3.8
-- READ-ONLY preflight: Administration resource mapping readiness.
-- Run only against the intended production database as neondb_owner.
-- This file performs no DDL/DML and does not activate plan values or feature flags.

BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path TO public;

SELECT current_database() AS database_name, current_user AS execution_role,
       current_setting('transaction_read_only') AS transaction_read_only;

WITH expected(entitlement_key, resource_type, resource_key, expected_enforcement_class) AS (
    VALUES
      ('feature.administration.page.members.access','subdomain','administration:members','page_access'),
      ('feature.administration.page.roles_permissions.access','subdomain','administration:roles_permissions','page_access'),
      ('feature.administration.page.billings.access','subdomain','administration:billings','page_access'),
      ('feature.administration.page.settings.access','subdomain','administration:settings','page_access'),
      ('feature.administration.roles.standard_profiles','operation','feature.administration.roles.standard_profiles','operation'),
      ('feature.administration.members.invite','operation','feature.administration.members.invite','operation'),
      ('feature.administration.iean.access','operation','iean.external_participants','operation')
)
SELECT e.entitlement_key,
       e.resource_type AS expected_resource_type,
       e.resource_key AS expected_resource_key,
       e.expected_enforcement_class,
       d.entitlement_id,
       d.domain_key,
       d.subdomain_key,
       d.enforcement_class AS actual_enforcement_class,
       d.lifecycle_status AS definition_status,
       rm.resource_type AS actual_resource_type,
       rm.resource_key AS actual_resource_key,
       rm.mapping_status,
       rm.source_reference
FROM expected e
LEFT JOIN ttl_entitlement_definitions_v2 d
  ON d.entitlement_key = e.entitlement_key
LEFT JOIN ttl_entitlement_resource_mappings_v2 rm
  ON rm.entitlement_id = d.entitlement_id
 AND rm.resource_type = e.resource_type
 AND rm.resource_key = e.resource_key
ORDER BY e.entitlement_key;

-- Show all non-target mappings for the seven keys. They are not substitutes for
-- the exact mappings above and must not be silently promoted by this batch.
SELECT d.entitlement_key, rm.resource_type, rm.resource_key, rm.mapping_status,
       rm.source_reference
FROM ttl_entitlement_definitions_v2 d
JOIN ttl_entitlement_resource_mappings_v2 rm
  ON rm.entitlement_id = d.entitlement_id
WHERE d.entitlement_key IN (
  'feature.administration.page.members.access',
  'feature.administration.page.roles_permissions.access',
  'feature.administration.page.billings.access',
  'feature.administration.page.settings.access',
  'feature.administration.roles.standard_profiles',
  'feature.administration.members.invite',
  'feature.administration.iean.access'
)
ORDER BY d.entitlement_key, rm.resource_type, rm.resource_key;

-- Proposed plan values are informational only: this batch must leave them
-- proposal_status='proposed' and all plan versions in draft.
SELECT p.plan_key, p.version_number, p.lifecycle_status AS plan_status,
       d.entitlement_key, v.entitlement_value, v.proposal_status
FROM ttl_plan_versions_v2 p
JOIN ttl_plan_entitlement_values_v2 v ON v.plan_version_id = p.plan_version_id
JOIN ttl_entitlement_definitions_v2 d ON d.entitlement_id = v.entitlement_id
WHERE d.entitlement_key LIKE 'feature.administration.%'
   OR d.entitlement_key = 'configuration.administration.role_model'
ORDER BY p.plan_key, d.entitlement_key;

COMMIT;
