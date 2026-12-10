-- TTL Batch 2.4.4-D4A — read-only installation/security postcheck.
BEGIN TRANSACTION READ ONLY;

SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('transaction_read_only') AS transaction_read_only,
       version() AS postgres_version;

SELECT c.relname AS table_name,
       pg_get_userbyid(c.relowner) AS table_owner,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       has_table_privilege('ttl_app_runtime',c.oid,'SELECT') AS api_select,
       has_table_privilege('ttl_app_runtime',c.oid,'INSERT') AS api_insert,
       has_table_privilege('ttl_app_runtime',c.oid,'UPDATE') AS api_update,
       has_table_privilege('ttl_notifications_dispatcher_worker',c.oid,'SELECT') AS worker_select,
       has_table_privilege('ttl_notifications_dispatcher_worker',c.oid,'INSERT') AS worker_insert,
       has_table_privilege('ttl_notifications_dispatcher_worker',c.oid,'UPDATE') AS worker_update
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN ('ttl_iean_invitation_delivery_outbox_v2','ttl_iean_invitation_delivery_attempts_v2')
ORDER BY c.relname;

SELECT p.oid::regprocedure AS function_signature,
       pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_configuration,
       has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS api_can_execute,
       has_function_privilege('ttl_notifications_dispatcher_worker',p.oid,'EXECUTE') AS worker_can_execute,
       EXISTS (
           SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) acl
            WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
       ) AS public_can_execute
FROM pg_proc p
JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public'
  AND p.proname IN (
    'ttl_iean_invitation_issue_context_v2',
    'ttl_iean_issue_invitation_v2',
    'ttl_iean_claim_next_invitation_delivery_v2',
    'ttl_iean_complete_invitation_delivery_v2',
    'ttl_iean_cancel_pending_invitation_delivery_v2',
    'ttl_iean_cancel_request_invitation_delivery_v2',
    'ttl_iean_cancel_participant_invitation_delivery_v2'
  )
ORDER BY p.proname;

SELECT tgname AS trigger_name, tgenabled AS trigger_enabled
FROM pg_trigger
WHERE tgrelid IN (
      'public.iean_invitations'::regclass,
      'public.iean_evidence_requests'::regclass,
      'public.external_participants'::regclass
  )
  AND tgname IN (
      'trg_ttl_iean_cancel_pending_invitation_delivery_v2',
      'trg_ttl_iean_cancel_request_invitation_delivery_v2',
      'trg_ttl_iean_cancel_participant_invitation_delivery_v2'
  )
  AND NOT tgisinternal
ORDER BY tgname;

SELECT CASE WHEN has_table_privilege('ttl_app_runtime',
                    'public.ttl_iean_invitation_delivery_outbox_v2','SELECT') THEN false ELSE true END
           AS api_has_no_direct_outbox_select,
       CASE WHEN has_table_privilege('ttl_app_runtime',
                    'public.ttl_iean_invitation_delivery_attempts_v2','SELECT') THEN false ELSE true END
           AS api_has_no_direct_attempt_select,
       CASE WHEN has_table_privilege('ttl_notifications_dispatcher_worker',
                    'public.ttl_iean_invitation_delivery_outbox_v2','SELECT') THEN false ELSE true END
           AS worker_has_no_direct_outbox_select,
       CASE WHEN has_table_privilege('ttl_notifications_dispatcher_worker',
                    'public.ttl_iean_invitation_delivery_attempts_v2','SELECT') THEN false ELSE true END
           AS worker_has_no_direct_attempt_select;

SELECT delivery_status, count(*) AS dispatch_rows,
       count(*) FILTER (WHERE accepted_at IS NOT NULL) AS accepted_rows,
       count(*) FILTER (WHERE lease_token IS NOT NULL) AS leased_rows
FROM public.ttl_iean_invitation_delivery_outbox_v2
GROUP BY delivery_status
ORDER BY delivery_status;

SELECT count(*) AS attempt_rows,
       count(*) FILTER (WHERE attempt_status='STARTED') AS started_attempts,
       count(*) FILTER (WHERE attempt_status='ACCEPTED_BY_PROVIDER') AS provider_accepted_attempts
FROM public.ttl_iean_invitation_delivery_attempts_v2;

ROLLBACK;
