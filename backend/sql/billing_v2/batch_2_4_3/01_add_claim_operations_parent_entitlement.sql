-- TTL Batch 2.4.3.1 — Add matrix-defined Claim Operations parent-page entitlement.
-- Atomic, owner-only INSERT operations. No grants, approvals, activation or flag changes.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
SET LOCAL search_path TO public;

DO $ttl_b243_guard$
DECLARE
    v_plan_count integer;
    v_value_count integer;
    v_mapping_count integer;
    v_child_definition_count integer;
    v_child_value_count integer;
    v_child_mapping_count integer;
    v_existing_parent integer;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 requires neondb / neondb_owner';
    END IF;

    SELECT count(*) INTO v_plan_count
    FROM public.ttl_plan_versions_v2
    WHERE product_key='ttl_platform'
      AND plan_key IN ('sandbox','professional','firm','institutional')
      AND version_number=1
      AND lifecycle_status='draft';
    IF v_plan_count <> 4 THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 aborted: expected four version-1 draft plan rows; found %', v_plan_count;
    END IF;

    SELECT count(*) INTO v_value_count
    FROM public.ttl_plan_entitlement_values_v2 v
    JOIN public.ttl_plan_versions_v2 p ON p.plan_version_id=v.plan_version_id
    WHERE p.product_key='ttl_platform' AND p.version_number=1
      AND v.proposal_status='proposed';
    IF v_value_count <> 572 OR EXISTS (
        SELECT 1 FROM public.ttl_plan_entitlement_values_v2 v
        JOIN public.ttl_plan_versions_v2 p ON p.plan_version_id=v.plan_version_id
        WHERE p.product_key='ttl_platform' AND p.version_number=1
          AND v.proposal_status <> 'proposed'
    ) THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 aborted: expected exactly 572 proposed plan values and no approved values; found %', v_value_count;
    END IF;

    SELECT count(*) INTO v_mapping_count
    FROM public.ttl_entitlement_resource_mappings_v2;
    IF v_mapping_count <> 141 THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 aborted: expected 141 existing resource mappings; found %', v_mapping_count;
    END IF;
    IF EXISTS (SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 WHERE mapping_status <> 'unverified') THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 aborted: resource mapping lifecycle changed; reconcile before proceeding';
    END IF;

    SELECT count(*) INTO v_existing_parent
    FROM public.ttl_entitlement_definitions_v2
    WHERE entitlement_key='feature.claim_operations.access';
    IF v_existing_parent <> 0 THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 aborted: parent entitlement already exists';
    END IF;
    IF EXISTS (
        SELECT 1 FROM public.ttl_plan_entitlement_values_v2 v
        JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=v.entitlement_id
        WHERE d.entitlement_key='feature.claim_operations.access'
    ) OR EXISTS (
        SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 m
        JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=m.entitlement_id
        WHERE d.entitlement_key='feature.claim_operations.access'
    ) OR EXISTS (
        SELECT 1 FROM public.ttl_entitlement_grants_v2
        WHERE entitlement_key='feature.claim_operations.access'
    ) THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 aborted: unexpected parent entitlement values, mappings or grants exist';
    END IF;

    SELECT count(*) INTO v_child_definition_count
    FROM public.ttl_entitlement_definitions_v2
    WHERE entitlement_key IN (
      'feature.claim_operations.page.overview.access',
      'feature.claim_operations.page.evidence_review.access',
      'feature.claim_operations.page.claim_builder.access',
      'feature.claim_operations.page.schema_registry.access',
      'feature.claim_operations.page.claim_library.access',
      'feature.claim_operations.page.templates.access'
    ) AND lifecycle_status='draft';
    IF v_child_definition_count <> 6 THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 aborted: expected six existing draft child-page definitions; found %', v_child_definition_count;
    END IF;

    SELECT count(*) INTO v_child_value_count
    FROM public.ttl_plan_entitlement_values_v2 v
    JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=v.entitlement_id
    JOIN public.ttl_plan_versions_v2 p ON p.plan_version_id=v.plan_version_id
    WHERE d.entitlement_key IN (
      'feature.claim_operations.page.overview.access',
      'feature.claim_operations.page.evidence_review.access',
      'feature.claim_operations.page.claim_builder.access',
      'feature.claim_operations.page.schema_registry.access',
      'feature.claim_operations.page.claim_library.access',
      'feature.claim_operations.page.templates.access'
    ) AND p.product_key='ttl_platform' AND p.version_number=1
      AND v.proposal_status='proposed' AND v.entitlement_value='true'::jsonb;
    IF v_child_value_count <> 24 THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 aborted: expected six child keys x four proposed TRUE values; found %', v_child_value_count;
    END IF;

    SELECT count(*) INTO v_child_mapping_count
    FROM public.ttl_entitlement_resource_mappings_v2 m
    JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=m.entitlement_id
    WHERE d.entitlement_key IN (
      'feature.claim_operations.page.overview.access',
      'feature.claim_operations.page.evidence_review.access',
      'feature.claim_operations.page.claim_builder.access',
      'feature.claim_operations.page.schema_registry.access',
      'feature.claim_operations.page.claim_library.access',
      'feature.claim_operations.page.templates.access'
    ) AND m.mapping_status='unverified';
    IF v_child_mapping_count <> 6 THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 aborted: expected six existing unverified child page mappings; found %', v_child_mapping_count;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM public.ttl_product_domains_v2 WHERE domain_key='claim_operations') THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 aborted: claim_operations domain is missing';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public' AND tablename='ttl_entitlement_definitions_v2'
          AND policyname='ttl_neondb_owner_insert_v2' AND cmd='INSERT'
          AND 'neondb_owner'=ANY(roles)
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public' AND tablename='ttl_plan_entitlement_values_v2'
          AND policyname='ttl_neondb_owner_insert_v2' AND cmd='INSERT'
          AND 'neondb_owner'=ANY(roles)
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public' AND tablename='ttl_entitlement_resource_mappings_v2'
          AND policyname='ttl_neondb_owner_insert_v2' AND cmd='INSERT'
          AND 'neondb_owner'=ANY(roles)
    ) THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 aborted: expected narrow owner INSERT policies are missing';
    END IF;
END
$ttl_b243_guard$;

INSERT INTO public.ttl_entitlement_definitions_v2
(entitlement_key,display_label,entitlement_type,value_type,unit_label,domain_key,subdomain_key,enforcement_class,lifecycle_status,definition_note)
VALUES
('feature.claim_operations.access','Claim Operations parent page access','feature','boolean',NULL,'claim_operations',NULL,'page_access','draft',
 'Matrix-defined parent page gate. All plans may access the six Claim Operations pages; operation and claim-pillar entitlements, Authorization V2 and isolated Sandbox lifecycle remain independently enforced. Added by Batch 2.4.3.1; requires route/service validation before activation.');

INSERT INTO public.ttl_plan_entitlement_values_v2
(plan_version_id,entitlement_id,entitlement_value,proposal_status,value_note)
SELECT p.plan_version_id, d.entitlement_id, 'true'::jsonb, 'proposed',
       'Batch 2.4.3.1 matrix alignment proposal; not approved or runtime-effective.'
FROM public.ttl_plan_versions_v2 p
JOIN public.ttl_entitlement_definitions_v2 d
  ON d.entitlement_key='feature.claim_operations.access'
WHERE p.product_key='ttl_platform'
  AND p.plan_key IN ('sandbox','professional','firm','institutional')
  AND p.version_number=1;

INSERT INTO public.ttl_entitlement_resource_mappings_v2
(entitlement_id,resource_type,resource_key,mapping_status,source_reference)
SELECT d.entitlement_id, 'domain', 'claim_operations', 'unverified',
       'TTL V2 Commercial Workflow and Entitlement Matrix v2.0; Batch 2.4.3.1 page-to-route alignment; awaiting end-to-end route/service acceptance.'
FROM public.ttl_entitlement_definitions_v2 d
WHERE d.entitlement_key='feature.claim_operations.access';

DO $ttl_b243_transaction_postcheck$
BEGIN
    IF (SELECT count(*) FROM public.ttl_entitlement_definitions_v2 WHERE entitlement_key='feature.claim_operations.access' AND lifecycle_status='draft') <> 1 THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 transaction postcheck failed: parent definition';
    END IF;
    IF (SELECT count(*) FROM public.ttl_plan_entitlement_values_v2 v
        JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=v.entitlement_id
        WHERE d.entitlement_key='feature.claim_operations.access'
          AND v.proposal_status='proposed' AND v.entitlement_value='true'::jsonb) <> 4 THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 transaction postcheck failed: four proposed values';
    END IF;
    IF (SELECT count(*) FROM public.ttl_entitlement_resource_mappings_v2 m
        JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=m.entitlement_id
        WHERE d.entitlement_key='feature.claim_operations.access'
          AND m.resource_type='domain' AND m.resource_key='claim_operations'
          AND m.mapping_status='unverified') <> 1 THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 transaction postcheck failed: unverified domain mapping';
    END IF;
    IF (SELECT count(*) FROM public.ttl_plan_entitlement_values_v2) <> 576 THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 transaction postcheck failed: total proposed value count';
    END IF;
    IF (SELECT count(*) FROM public.ttl_entitlement_resource_mappings_v2) <> 142 THEN
        RAISE EXCEPTION 'TTL Batch 2.4.3.1 transaction postcheck failed: total resource mapping count';
    END IF;
END
$ttl_b243_transaction_postcheck$;

COMMIT;
