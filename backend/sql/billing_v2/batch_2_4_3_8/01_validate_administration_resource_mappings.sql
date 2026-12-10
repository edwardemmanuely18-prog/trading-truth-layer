-- TTL V2 Billing & Entitlements | Batch 2.4.3.8
-- GUARDED mapping-status promotion. This does not activate any plan entitlement.
-- Execute only after backend/frontend regression tests are accepted and the
-- 00 read-only preflight output has been reviewed by the release operator.
-- Changes exactly seven Administration mapping rows; no plan values, plan
-- versions, definitions, subscriptions, Paddle IDs, grants, usage events,
-- billing records, RLS policies or feature flags are altered.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
SET LOCAL search_path TO public;

DO $ttl_admin_2438_preconditions$
DECLARE
    v_count integer;
    v_bad integer;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'Batch 2.4.3.8 mapping validation requires neondb / neondb_owner';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'ttl_app_runtime' AND rolcanlogin AND NOT rolbypassrls
    ) THEN
        RAISE EXCEPTION 'ttl_app_runtime role is missing or unsafe';
    END IF;

    WITH expected(entitlement_key, resource_type, resource_key, expected_class, expected_domain, expected_subdomain) AS (
        VALUES
          ('feature.administration.page.members.access','subdomain','administration:members','page_access','administration','members'),
          ('feature.administration.page.roles_permissions.access','subdomain','administration:roles_permissions','page_access','administration','roles_permissions'),
          ('feature.administration.page.billings.access','subdomain','administration:billings','page_access','administration','billings'),
          ('feature.administration.page.settings.access','subdomain','administration:settings','page_access','administration','settings'),
          ('feature.administration.roles.standard_profiles','operation','feature.administration.roles.standard_profiles','operation','administration','roles_permissions'),
          ('feature.administration.members.invite','operation','feature.administration.members.invite','operation','administration','members'),
          ('feature.administration.iean.access','operation','iean.external_participants','operation','administration',NULL)
    ), checked AS (
        SELECT e.*, d.entitlement_id, d.enforcement_class, d.domain_key,
               d.subdomain_key, d.lifecycle_status,
               count(rm.entitlement_id) AS mapping_count,
               min(rm.mapping_status) AS mapping_status
        FROM expected e
        LEFT JOIN ttl_entitlement_definitions_v2 d
          ON d.entitlement_key = e.entitlement_key
        LEFT JOIN ttl_entitlement_resource_mappings_v2 rm
          ON rm.entitlement_id = d.entitlement_id
         AND rm.resource_type = e.resource_type
         AND rm.resource_key = e.resource_key
        GROUP BY e.entitlement_key, e.resource_type, e.resource_key,
                 e.expected_class, e.expected_domain, e.expected_subdomain,
                 d.entitlement_id, d.enforcement_class, d.domain_key,
                 d.subdomain_key, d.lifecycle_status
    )
    SELECT count(*) FILTER (
        WHERE entitlement_id IS NULL
           OR mapping_count <> 1
           OR enforcement_class <> expected_class
           OR domain_key <> expected_domain
           OR (expected_subdomain IS NOT NULL AND subdomain_key <> expected_subdomain)
           OR lifecycle_status NOT IN ('draft','active')
           OR mapping_status NOT IN ('unverified','validated')
    )
    INTO v_bad
    FROM checked;

    IF coalesce(v_bad, 999) <> 0 THEN
        RAISE EXCEPTION 'Administration resource mapping preconditions failed for % expected rows', v_bad;
    END IF;

    -- No Administration definitions may have been changed to a reserved state.
    IF EXISTS (
        SELECT 1 FROM ttl_entitlement_definitions_v2
        WHERE entitlement_key LIKE 'feature.administration.%'
          AND lifecycle_status = 'reserved_not_implemented'
    ) THEN
        RAISE EXCEPTION 'An Administration feature definition is unexpectedly reserved';
    END IF;

    -- This mapping-only batch may not promote plan versions or proposal values.
    IF EXISTS (
        SELECT 1 FROM ttl_plan_versions_v2
        WHERE product_key = 'ttl_platform' AND lifecycle_status <> 'draft'
    ) THEN
        RAISE EXCEPTION 'Plan versions are no longer all draft; stop and reconcile commercial release state';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM ttl_plan_entitlement_values_v2 v
        JOIN ttl_entitlement_definitions_v2 d USING (entitlement_id)
        JOIN ttl_plan_versions_v2 p USING (plan_version_id)
        WHERE p.product_key = 'ttl_platform'
          AND (d.entitlement_key LIKE 'feature.administration.%'
               OR d.entitlement_key = 'configuration.administration.role_model')
          AND v.proposal_status <> 'proposed'
    ) THEN
        RAISE EXCEPTION 'Administration plan values are not all proposed; stop and reconcile before mapping validation';
    END IF;
END
$ttl_admin_2438_preconditions$;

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
UPDATE ttl_entitlement_resource_mappings_v2 rm
SET mapping_status = 'validated',
    source_reference = 'TTL Batch 2.4.3.8 Administration route/service/UI crosswalk; exact mapping verified by release acceptance.'
FROM expected e
JOIN ttl_entitlement_definitions_v2 d
  ON d.entitlement_key = e.entitlement_key
WHERE rm.entitlement_id = d.entitlement_id
  AND rm.resource_type = e.resource_type
  AND rm.resource_key = e.resource_key
  AND rm.mapping_status IN ('unverified','validated');

DO $ttl_admin_2438_post_update$
DECLARE
    v_count integer;
BEGIN
    SELECT count(*) INTO v_count
    FROM (
        VALUES
          ('feature.administration.page.members.access','subdomain','administration:members'),
          ('feature.administration.page.roles_permissions.access','subdomain','administration:roles_permissions'),
          ('feature.administration.page.billings.access','subdomain','administration:billings'),
          ('feature.administration.page.settings.access','subdomain','administration:settings'),
          ('feature.administration.roles.standard_profiles','operation','feature.administration.roles.standard_profiles'),
          ('feature.administration.members.invite','operation','feature.administration.members.invite'),
          ('feature.administration.iean.access','operation','iean.external_participants')
    ) AS e(entitlement_key, resource_type, resource_key)
    JOIN ttl_entitlement_definitions_v2 d ON d.entitlement_key = e.entitlement_key
    JOIN ttl_entitlement_resource_mappings_v2 rm
      ON rm.entitlement_id = d.entitlement_id
     AND rm.resource_type = e.resource_type
     AND rm.resource_key = e.resource_key
     AND rm.mapping_status = 'validated';

    IF v_count <> 7 THEN
        RAISE EXCEPTION 'Expected exactly seven validated Administration mappings; found %', v_count;
    END IF;
END
$ttl_admin_2438_post_update$;

COMMIT;
