-- D4B read-only postcheck. Run on ttl244_acceptance as neondb_owner.
BEGIN TRANSACTION READ ONLY;
SELECT current_database() AS database_name, current_user AS execution_role;
SELECT p.oid::regprocedure AS function_name, pg_get_userbyid(p.proowner) AS owner,
       p.prosecdef AS security_definer, p.proconfig AS function_settings
FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public' AND p.proname IN (
 'ttl_iean_assert_external_request_reservation_v2',
 'ttl_iean_commit_external_request_usage_v2',
 'ttl_iean_issue_invitation_v2','ttl_iean_claim_next_invitation_delivery_v2',
 'ttl_iean_complete_invitation_delivery_v2'
) ORDER BY p.proname;
SELECT pg_get_functiondef('public.ttl_iean_issue_invitation_v2(integer,character varying,integer,character varying,character varying,timestamp with time zone,character varying,text,text)'::regprocedure)
       LIKE '%ttl_iean_assert_external_request_reservation_v2%' AS issue_requires_reservation,
       pg_get_functiondef('public.ttl_iean_claim_next_invitation_delivery_v2(text,integer)'::regprocedure)
       LIKE '%ttl_usage_reservations_v2%' AS claim_requires_reservation,
       pg_get_functiondef('public.ttl_iean_complete_invitation_delivery_v2(uuid,uuid,uuid,text,text,integer,text)'::regprocedure)
       LIKE '%ttl_iean_commit_external_request_usage_v2%' AS completion_commits_usage_only_via_guarded_helper;
SELECT has_function_privilege('PUBLIC','public.ttl_iean_assert_external_request_reservation_v2(integer,character varying)','EXECUTE') AS public_can_call_assert_helper,
       has_function_privilege('PUBLIC','public.ttl_iean_commit_external_request_usage_v2(integer,character varying,uuid,uuid,uuid,timestamp with time zone)','EXECUTE') AS public_can_call_commit_helper,
       has_function_privilege('ttl_app_runtime','public.ttl_iean_issue_invitation_v2(integer,character varying,integer,character varying,character varying,timestamp with time zone,character varying,text,text)','EXECUTE') AS runtime_can_issue,
       has_function_privilege('ttl_notifications_dispatcher','public.ttl_iean_complete_invitation_delivery_v2(uuid,uuid,uuid,text,text,integer,text)','EXECUTE') AS dispatcher_group_can_complete;
SELECT 'usage_reservations' AS table_name,
       (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_usage_reservations_v2'::regclass) AS rls_enabled,
       (SELECT relforcerowsecurity FROM pg_class WHERE oid='public.ttl_usage_reservations_v2'::regclass) AS force_rls
UNION ALL
SELECT 'usage_events',
       (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_usage_events_v2'::regclass),
       (SELECT relforcerowsecurity FROM pg_class WHERE oid='public.ttl_usage_events_v2'::regclass);
SELECT count(*) AS exact_iean_mapping_count
FROM public.ttl_entitlement_definitions_v2 d
JOIN public.ttl_entitlement_resource_mappings_v2 rm ON rm.entitlement_id=d.entitlement_id
WHERE d.entitlement_key='quota.iean.external_requests.monthly'
  AND d.entitlement_type='quota' AND d.lifecycle_status='active'
  AND d.enforcement_class='quota' AND d.quota_window='billing_period'
  AND d.value_type IN ('integer','numeric')
  AND rm.resource_type='operation'
  AND rm.resource_key='iean_evidence_requests.first_provider_accepted_dispatch'
  AND rm.mapping_status='validated';
SELECT count(*) AS iean_reservations,
       count(*) FILTER (WHERE reservation_status='reserved') AS open_reservations,
       count(*) FILTER (WHERE reservation_status='committed') AS committed_reservations
FROM public.ttl_usage_reservations_v2
WHERE quota_key='quota.iean.external_requests.monthly';
SELECT count(*) AS iean_usage_events,
       count(DISTINCT operation_reference) AS distinct_request_references,
       count(*) FILTER (WHERE idempotency_key LIKE 'reservation:%:commit') AS reservation_commit_events
FROM public.ttl_usage_events_v2
WHERE quota_key='quota.iean.external_requests.monthly';
SELECT NOT (
       has_table_privilege('ttl_notifications_dispatcher_worker','public.ttl_usage_reservations_v2','SELECT')
       OR has_table_privilege('ttl_notifications_dispatcher_worker','public.ttl_usage_reservations_v2','INSERT')
       OR has_table_privilege('ttl_notifications_dispatcher_worker','public.ttl_usage_reservations_v2','UPDATE')
       OR has_table_privilege('ttl_notifications_dispatcher_worker','public.ttl_usage_events_v2','SELECT')
       OR has_table_privilege('ttl_notifications_dispatcher_worker','public.ttl_usage_events_v2','INSERT')
       OR has_table_privilege('ttl_notifications_dispatcher_worker','public.ttl_usage_events_v2','UPDATE')
       ) AS dispatcher_has_no_direct_usage_table_access;
ROLLBACK;
