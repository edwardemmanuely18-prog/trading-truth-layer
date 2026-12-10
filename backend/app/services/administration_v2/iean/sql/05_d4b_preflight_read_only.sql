-- D4B read-only preflight. Run on ttl244_acceptance as neondb_owner.
BEGIN TRANSACTION READ ONLY;
SELECT current_database() AS database_name, current_user AS execution_role,
       (SELECT rolbypassrls AND NOT rolsuper FROM pg_roles WHERE rolname=current_user) AS owner_role_safe;
SELECT r.rolname, r.rolcanlogin, r.rolsuper, r.rolbypassrls, r.rolinherit
FROM pg_roles r WHERE r.rolname IN ('neondb_owner','ttl_app_runtime','ttl_notifications_dispatcher','ttl_notifications_dispatcher_worker')
ORDER BY r.rolname;
SELECT pg_has_role('ttl_notifications_dispatcher_worker','ttl_notifications_dispatcher','MEMBER') AS dispatcher_worker_group_member;
SELECT to_regclass('public.ttl_iean_invitation_delivery_outbox_v2') AS iean_outbox,
       to_regclass('public.ttl_iean_invitation_delivery_attempts_v2') AS iean_attempts,
       to_regclass('public.ttl_usage_reservations_v2') AS usage_reservations,
       to_regclass('public.ttl_usage_events_v2') AS usage_events,
       to_regclass('public.ttl_entitlement_definitions_v2') AS entitlement_definitions,
       to_regclass('public.ttl_entitlement_resource_mappings_v2') AS resource_mappings,
       to_regclass('public.ttl_entitlement_grants_v2') AS entitlement_grants,
       to_regclass('public.ttl_billing_account_workspaces_v2') AS billing_account_workspaces,
       to_regclass('public.ttl_billing_accounts_v2') AS billing_accounts,
       to_regclass('public.ttl_subscriptions_v2') AS subscriptions;
SELECT p.oid::regprocedure AS function_name, pg_get_userbyid(p.proowner) AS owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_settings,
       pg_get_functiondef(p.oid) LIKE '%D4A_VERIFIED_WORKSPACE_ACTOR_REQUIRED%' AS issue_body_matches_d4a,
       pg_get_functiondef(p.oid) LIKE '%ACCEPTED_BY_PROVIDER%' AS accepted_state_present
FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public' AND p.proname IN (
 'ttl_iean_issue_invitation_v2','ttl_iean_claim_next_invitation_delivery_v2',
 'ttl_iean_complete_invitation_delivery_v2',
 'ttl_iean_assert_external_request_reservation_v2','ttl_iean_commit_external_request_usage_v2'
) ORDER BY p.proname;
SELECT 'quota.iean.external_requests.monthly' AS entitlement_key,
       count(*) FILTER (WHERE rm.resource_type='operation'
          AND rm.resource_key='iean_evidence_requests.first_provider_accepted_dispatch'
          AND rm.mapping_status='validated') AS exact_validated_mapping_count,
       count(*) FILTER (WHERE d.lifecycle_status='active'
          AND d.entitlement_type='quota' AND d.value_type IN ('integer','numeric')
          AND d.enforcement_class='quota' AND d.quota_window='billing_period') AS active_billing_period_definition_count
FROM public.ttl_entitlement_definitions_v2 d
LEFT JOIN public.ttl_entitlement_resource_mappings_v2 rm ON rm.entitlement_id=d.entitlement_id
WHERE d.entitlement_key='quota.iean.external_requests.monthly';
SELECT count(*) AS effective_iean_quota_grants,
       count(*) FILTER (WHERE g.grant_status='active'
          AND g.effective_from<=now() AND (g.effective_until IS NULL OR g.effective_until>now())) AS time_effective_grants
FROM public.ttl_entitlement_grants_v2 g
WHERE g.entitlement_key='quota.iean.external_requests.monthly';
SELECT count(*) AS current_d4a_outbox_rows FROM public.ttl_iean_invitation_delivery_outbox_v2;
SELECT count(*) AS existing_iean_reservations
FROM public.ttl_usage_reservations_v2 WHERE quota_key='quota.iean.external_requests.monthly';
SELECT count(*) AS existing_iean_usage_events
FROM public.ttl_usage_events_v2 WHERE quota_key='quota.iean.external_requests.monthly';
SELECT 'usage_reservations' AS table_name,
       (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_usage_reservations_v2'::regclass) AS rls_enabled,
       (SELECT relforcerowsecurity FROM pg_class WHERE oid='public.ttl_usage_reservations_v2'::regclass) AS force_rls
UNION ALL
SELECT 'usage_events',
       (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_usage_events_v2'::regclass),
       (SELECT relforcerowsecurity FROM pg_class WHERE oid='public.ttl_usage_events_v2'::regclass);
SELECT 'owner_usage_and_entitlement_rights' AS check_name,
       has_table_privilege('neondb_owner','public.ttl_usage_reservations_v2','SELECT')
       AND has_table_privilege('neondb_owner','public.ttl_usage_reservations_v2','UPDATE')
       AND has_table_privilege('neondb_owner','public.ttl_usage_events_v2','SELECT')
       AND has_table_privilege('neondb_owner','public.ttl_usage_events_v2','INSERT')
       AND has_table_privilege('neondb_owner','public.ttl_entitlement_definitions_v2','SELECT')
       AND has_table_privilege('neondb_owner','public.ttl_entitlement_resource_mappings_v2','SELECT')
       AND has_table_privilege('neondb_owner','public.ttl_entitlement_grants_v2','SELECT')
       AND has_table_privilege('neondb_owner','public.ttl_billing_account_workspaces_v2','SELECT')
       AND has_table_privilege('neondb_owner','public.ttl_billing_accounts_v2','SELECT')
       AND has_table_privilege('neondb_owner','public.ttl_subscriptions_v2','SELECT') AS passed;
SELECT NOT (
       has_table_privilege('ttl_notifications_dispatcher_worker','public.ttl_usage_reservations_v2','SELECT')
       OR has_table_privilege('ttl_notifications_dispatcher_worker','public.ttl_usage_reservations_v2','INSERT')
       OR has_table_privilege('ttl_notifications_dispatcher_worker','public.ttl_usage_reservations_v2','UPDATE')
       OR has_table_privilege('ttl_notifications_dispatcher_worker','public.ttl_usage_events_v2','SELECT')
       OR has_table_privilege('ttl_notifications_dispatcher_worker','public.ttl_usage_events_v2','INSERT')
       OR has_table_privilege('ttl_notifications_dispatcher_worker','public.ttl_usage_events_v2','UPDATE')
       ) AS dispatcher_has_no_direct_usage_table_access;
ROLLBACK;
