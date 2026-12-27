-- TTL V2 Billing & Entitlements | Batch 2.4.3.9
-- Add one PTL Account subject-linking operation entitlement and one workspace-1 grant.
-- This does not change subscription plans, plan versions, plan values, provider connections,
-- source bindings, canonical accounts, PTL subjects, or any other workspace.
-- Execute only after the preflight and source regression checks have been reviewed.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
SET LOCAL search_path TO public;

DO $ptl_account_subject_preconditions$
DECLARE
    v_page_definition_count integer;
    v_page_mapping_count integer;
    v_page_grant_count integer;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_ACCOUNT_SUBJECT_GRANT_REQUIRES_NEONDB_OWNER_ON_NEONDB';
    END IF;
    IF session_user = 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'PTL_ACCOUNT_SUBJECT_GRANT_MUST_NOT_RUN_AS_RUNTIME';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.workspaces WHERE id = 1) THEN
        RAISE EXCEPTION 'PTL_ACCOUNT_SUBJECT_TARGET_WORKSPACE_1_MISSING';
    END IF;

    SELECT count(*) INTO v_page_definition_count
    FROM public.ttl_entitlement_definitions_v2
    WHERE entitlement_key = 'feature.public_trust.page.fund_institution_strategy_profile.access'
      AND entitlement_type = 'feature'
      AND value_type = 'boolean'
      AND domain_key = 'public_trust_layer'
      AND subdomain_key = 'fund_institution_strategy_profile'
      AND enforcement_class = 'page_access'
      AND lifecycle_status = 'active';

    SELECT count(*) INTO v_page_mapping_count
    FROM public.ttl_entitlement_definitions_v2 d
    JOIN public.ttl_entitlement_resource_mappings_v2 rm
      ON rm.entitlement_id = d.entitlement_id
    WHERE d.entitlement_key = 'feature.public_trust.page.fund_institution_strategy_profile.access'
      AND rm.resource_type = 'subdomain'
      AND rm.resource_key = 'public_trust_layer:fund_institution_strategy_profile'
      AND rm.mapping_status = 'validated';

    SELECT count(*) INTO v_page_grant_count
    FROM public.ttl_entitlement_grants_v2
    WHERE workspace_id = 1
      AND entitlement_key = 'feature.public_trust.page.fund_institution_strategy_profile.access'
      AND entitlement_value = 'true'::jsonb
      AND grant_status = 'active'
      AND effective_from <= statement_timestamp()
      AND (effective_until IS NULL OR effective_until > statement_timestamp());

    IF v_page_definition_count <> 1 OR v_page_mapping_count <> 1 OR v_page_grant_count < 1 THEN
        RAISE EXCEPTION 'PTL_ACCOUNT_SUBJECT_PAGE_ACCESS_BASELINE_NOT_VALIDATED';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.ttl_entitlement_definitions_v2
        WHERE entitlement_key = 'feature.public_trust.account_subject.manage'
    ) THEN
        RAISE EXCEPTION 'PTL_ACCOUNT_SUBJECT_ENTITLEMENT_DEFINITION_ALREADY_EXISTS';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM public.ttl_entitlement_grants_v2
        WHERE entitlement_key = 'feature.public_trust.account_subject.manage'
    ) THEN
        RAISE EXCEPTION 'PTL_ACCOUNT_SUBJECT_GRANT_ALREADY_EXISTS';
    END IF;

    -- The operation entitlement has no plan value by design. Do not add a plan-wide value.
    IF EXISTS (
        SELECT 1
        FROM public.ttl_plan_entitlement_values_v2 v
        JOIN public.ttl_entitlement_definitions_v2 d USING (entitlement_id)
        WHERE d.entitlement_key = 'feature.public_trust.account_subject.manage'
    ) THEN
        RAISE EXCEPTION 'PTL_ACCOUNT_SUBJECT_PLAN_VALUE_UNEXPECTED';
    END IF;
END
$ptl_account_subject_preconditions$;

INSERT INTO public.ttl_entitlement_definitions_v2 (
    entitlement_key,
    display_label,
    entitlement_type,
    value_type,
    domain_key,
    subdomain_key,
    enforcement_class,
    lifecycle_status,
    definition_note,
    quota_window
)
VALUES (
    'feature.public_trust.account_subject.manage',
    'Public Trust Layer Account subject linking',
    'feature',
    'boolean',
    'public_trust_layer',
    'fund_institution_strategy_profile',
    'operation',
    'active',
    'Dedicated operation-level authorization for linking a verified canonical workspace account to an internal PTL Account subject. It is separate from Profile Foundation page visibility and does not authorize provider changes, source-binding changes, broker-account reconciliation, publication, or external disclosure.',
    NULL
);

INSERT INTO public.ttl_entitlement_resource_mappings_v2 (
    entitlement_id,
    resource_type,
    resource_key,
    mapping_status,
    source_reference
)
SELECT d.entitlement_id,
       'operation',
       'public_trust_layer:account_subject.manage',
       'validated',
       'PTL-P01 account-subject linking source crosswalk; backend/app/services/entitlements_v2/resource_mappings.py; backend/app/services/authorization_v2/route_policy_inventory.json; source_commit=ddb2156b7158e1bf46ba82fc420e9f60f764611a'
FROM public.ttl_entitlement_definitions_v2 d
WHERE d.entitlement_key = 'feature.public_trust.account_subject.manage';

-- Manual workspace-scoped grant. No plan entitlement values or subscription records are changed.
INSERT INTO public.ttl_entitlement_grants_v2 (
    workspace_id,
    billing_account_id,
    entitlement_key,
    entitlement_value,
    grant_source,
    source_reference,
    grant_status,
    effective_from,
    effective_until,
    created_by
)
VALUES (
    1,
    NULL,
    'feature.public_trust.account_subject.manage',
    'true'::jsonb,
    'manual_comp',
    'ptl_account_subject_linking_workspace_1_20261227',
    'active',
    statement_timestamp(),
    NULL,
    'workspace_1_account_subject_linking_migration_20261227'
);

DO $ptl_account_subject_postconditions$
DECLARE
    v_definition_count integer;
    v_mapping_count integer;
    v_mapping_total integer;
    v_workspace_1_grants integer;
    v_other_workspace_grants integer;
    v_plan_value_count integer;
BEGIN
    SELECT count(*) INTO v_definition_count
    FROM public.ttl_entitlement_definitions_v2
    WHERE entitlement_key = 'feature.public_trust.account_subject.manage'
      AND entitlement_type = 'feature'
      AND value_type = 'boolean'
      AND domain_key = 'public_trust_layer'
      AND subdomain_key = 'fund_institution_strategy_profile'
      AND enforcement_class = 'operation'
      AND lifecycle_status = 'active';

    SELECT count(*) FILTER (
        WHERE rm.resource_type = 'operation'
          AND rm.resource_key = 'public_trust_layer:account_subject.manage'
          AND rm.mapping_status = 'validated'
    ), count(*)
    INTO v_mapping_count, v_mapping_total
    FROM public.ttl_entitlement_definitions_v2 d
    JOIN public.ttl_entitlement_resource_mappings_v2 rm
      ON rm.entitlement_id = d.entitlement_id
    WHERE d.entitlement_key = 'feature.public_trust.account_subject.manage';

    SELECT count(*) INTO v_workspace_1_grants
    FROM public.ttl_entitlement_grants_v2
    WHERE workspace_id = 1
      AND entitlement_key = 'feature.public_trust.account_subject.manage'
      AND entitlement_value = 'true'::jsonb
      AND grant_source = 'manual_comp'
      AND source_reference = 'ptl_account_subject_linking_workspace_1_20261227'
      AND grant_status = 'active';

    SELECT count(*) INTO v_other_workspace_grants
    FROM public.ttl_entitlement_grants_v2
    WHERE workspace_id <> 1
      AND entitlement_key = 'feature.public_trust.account_subject.manage';

    SELECT count(*) INTO v_plan_value_count
    FROM public.ttl_plan_entitlement_values_v2 v
    JOIN public.ttl_entitlement_definitions_v2 d USING (entitlement_id)
    WHERE d.entitlement_key = 'feature.public_trust.account_subject.manage';

    IF v_definition_count <> 1
       OR v_mapping_count <> 1
       OR v_mapping_total <> 1
       OR v_workspace_1_grants <> 1
       OR v_other_workspace_grants <> 0
       OR v_plan_value_count <> 0 THEN
        RAISE EXCEPTION 'PTL_ACCOUNT_SUBJECT_GRANT_POSTCONDITION_FAILED';
    END IF;
END
$ptl_account_subject_postconditions$;

COMMIT;
