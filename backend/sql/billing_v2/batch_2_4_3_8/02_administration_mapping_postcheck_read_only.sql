-- TTL V2 Billing & Entitlements | Batch 2.4.3.8
-- READ-ONLY postcheck. Mapping validation is not commercial entitlement activation.
BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path TO public;

WITH expected(entitlement_key, resource_type, resource_key) AS (
    VALUES
      ('feature.administration.page.members.access','subdomain','administration:members'),
      ('feature.administration.page.roles_permissions.access','subdomain','administration:roles_permissions'),
      ('feature.administration.page.billings.access','subdomain','administration:billings'),
      ('feature.administration.page.settings.access','subdomain','administration:settings'),
      ('feature.administration.roles.standard_profiles','operation','feature.administration.roles.standard_profiles'),
      ('feature.administration.members.invite','operation','feature.administration.members.invite'),
      ('feature.administration.iean.access','operation','iean.external_participants')
)
SELECT e.entitlement_key, e.resource_type, e.resource_key,
       count(rm.entitlement_id) FILTER (WHERE rm.mapping_status='validated') AS validated_exact_rows,
       min(rm.mapping_status) AS mapping_status,
       min(rm.source_reference) AS source_reference
FROM expected e
JOIN ttl_entitlement_definitions_v2 d ON d.entitlement_key = e.entitlement_key
LEFT JOIN ttl_entitlement_resource_mappings_v2 rm
  ON rm.entitlement_id = d.entitlement_id
 AND rm.resource_type = e.resource_type
 AND rm.resource_key = e.resource_key
GROUP BY e.entitlement_key, e.resource_type, e.resource_key
ORDER BY e.entitlement_key;

-- Must remain zero until the separate integrated production-activation release.
SELECT count(*) AS non_draft_platform_plans
FROM ttl_plan_versions_v2
WHERE product_key='ttl_platform' AND lifecycle_status <> 'draft';

SELECT count(*) AS non_proposed_administration_values
FROM ttl_plan_entitlement_values_v2 v
JOIN ttl_entitlement_definitions_v2 d USING (entitlement_id)
JOIN ttl_plan_versions_v2 p USING (plan_version_id)
WHERE p.product_key='ttl_platform'
  AND (d.entitlement_key LIKE 'feature.administration.%'
       OR d.entitlement_key='configuration.administration.role_model')
  AND v.proposal_status <> 'proposed';

SELECT count(*) AS administration_entitlement_grant_count_current
FROM ttl_entitlement_grants_v2
WHERE entitlement_key LIKE 'feature.administration.%'
   OR entitlement_key='configuration.administration.role_model';

COMMIT;
