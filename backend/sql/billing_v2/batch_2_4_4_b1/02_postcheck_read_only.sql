-- TTL V2 Billing & Entitlements | Batch 2.4.4-B1 | Read-only postcheck
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='60s';
SET LOCAL lock_timeout='3s';

SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT p.proname,
       r.rolname AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_configuration,
       has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS runtime_can_execute,
       EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) acl
               WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE') AS public_can_execute,
       md5(pg_get_functiondef(p.oid)) AS function_definition_md5
FROM pg_proc p
JOIN pg_namespace n ON n.oid=p.pronamespace
JOIN pg_roles r ON r.oid=p.proowner
WHERE n.nspname='public'
  AND p.proname IN ('ttl_accept_workspace_invite','ttl_prepare_workspace_invite_acceptance')
ORDER BY p.proname;

SELECT
  position('membership_status' in pg_get_functiondef('public.ttl_accept_workspace_invite(text,boolean)'::regprocedure)) > 0
    AS acceptance_checks_membership_status,
  position('membership_inactive_requires_reactivation' in pg_get_functiondef('public.ttl_accept_workspace_invite(text,boolean)'::regprocedure)) > 0
    AS acceptance_rejects_inactive_retained_memberships,
  position('workspace_invite.accept' in pg_get_functiondef('public.ttl_accept_workspace_invite(text,boolean)'::regprocedure)) > 0
    AS acceptance_recognizes_v2_seat_reservation,
  position('IF NOT v_has_seat_reservation' in pg_get_functiondef('public.ttl_accept_workspace_invite(text,boolean)'::regprocedure)) > 0
    AS legacy_member_limit_is_bypassed_only_with_exact_v2_reservation,
  position('FOR UPDATE' in pg_get_functiondef('public.ttl_prepare_workspace_invite_acceptance(text)'::regprocedure)) > 0
    AS preparation_helper_serializes_invite_and_workspace;

SELECT c.relname AS table_name,c.relrowsecurity AS rls_enabled,c.relforcerowsecurity AS force_rls
FROM pg_class c
WHERE c.relnamespace='public'::regnamespace
  AND c.relname IN ('workspace_invites','workspace_memberships','workspaces','ttl_usage_events_v2','ttl_usage_reservations_v2','ttl_usage_aggregates_v2')
ORDER BY c.relname;

SELECT tablename,policyname,cmd,roles,qual,with_check
FROM pg_policies
WHERE schemaname='public'
  AND (
    (tablename='workspace_memberships' AND policyname='ttl_app_runtime_workspace_memberships_select')
    OR (tablename='ttl_usage_reservations_v2' AND policyname IN (
    'ttl_app_runtime_usage_reservations_select_v2',
    'ttl_app_runtime_usage_reservations_insert_v2',
    'ttl_app_runtime_usage_reservations_update_v2'
    ))
  )
ORDER BY tablename,policyname;

-- Commercial catalogue must remain unchanged by this function-only migration.
SELECT entitlement_key,lifecycle_status,
       (SELECT count(*) FROM public.ttl_entitlement_resource_mappings_v2 rm
        WHERE rm.entitlement_id=d.entitlement_id) AS resource_mapping_count,
       (SELECT count(*) FROM public.ttl_entitlement_grants_v2 g
        WHERE g.entitlement_key=d.entitlement_key AND g.grant_status='active') AS active_grant_count
FROM public.ttl_entitlement_definitions_v2 d
WHERE entitlement_key='quota.seats';

COMMIT;
