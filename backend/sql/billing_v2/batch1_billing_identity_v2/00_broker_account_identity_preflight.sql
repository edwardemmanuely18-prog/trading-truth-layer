-- READ-ONLY PREFLIGHT. Run against d5_acceptance / ttl244_acceptance as neondb_owner.
BEGIN READ ONLY;
SELECT
  current_database() AS database_name,
  current_user AS audit_role,
  current_setting('transaction_read_only') AS transaction_read_only,
  current_setting('server_version') AS server_version,
  (SELECT relrowsecurity FROM pg_class WHERE oid='public.broker_accounts'::regclass) AS broker_accounts_rls,
  (SELECT relforcerowsecurity FROM pg_class WHERE oid='public.broker_accounts'::regclass) AS broker_accounts_force_rls,
  (SELECT relrowsecurity FROM pg_class WHERE oid='public.broker_connections'::regclass) AS broker_connections_rls,
  (SELECT relforcerowsecurity FROM pg_class WHERE oid='public.broker_connections'::regclass) AS broker_connections_force_rls,
  (SELECT count(*) FROM public.broker_accounts) AS broker_account_rows,
  (SELECT count(*) FROM public.broker_connections) AS broker_connection_rows,
  (SELECT count(*) FROM (
    SELECT bc.workspace_id,
           lower(btrim(normalize(bc.provider, NFC))) AS identity_provider,
           lower(btrim(normalize(coalesce(bc.broker_server, ''), NFC))) AS identity_server,
           btrim(normalize(ba.broker_account_id, NFC)) AS identity_account_id,
           CASE
             WHEN lower(btrim(normalize(coalesce(nullif(btrim(ba.environment), ''), nullif(btrim(bc.account_environment), ''), 'unknown'), NFC))) = 'live' THEN 'live'
             WHEN lower(btrim(normalize(coalesce(nullif(btrim(ba.environment), ''), nullif(btrim(bc.account_environment), ''), 'unknown'), NFC))) IN ('demo', 'paper', 'practice', 'sandbox') THEN 'non_live'
             WHEN lower(btrim(normalize(coalesce(nullif(btrim(ba.environment), ''), nullif(btrim(bc.account_environment), ''), 'unknown'), NFC))) IN ('', 'unknown') THEN 'unknown'
             ELSE lower(btrim(normalize(coalesce(nullif(btrim(ba.environment), ''), nullif(btrim(bc.account_environment), ''), 'unknown'), NFC)))
           END AS identity_environment
    FROM public.broker_accounts ba
    JOIN public.broker_connections bc ON bc.id=ba.connection_id
    GROUP BY bc.workspace_id,
             lower(btrim(normalize(bc.provider, NFC))),
             lower(btrim(normalize(coalesce(bc.broker_server, ''), NFC))),
             btrim(normalize(ba.broker_account_id, NFC)),
             CASE
               WHEN lower(btrim(normalize(coalesce(nullif(btrim(ba.environment), ''), nullif(btrim(bc.account_environment), ''), 'unknown'), NFC))) = 'live' THEN 'live'
               WHEN lower(btrim(normalize(coalesce(nullif(btrim(ba.environment), ''), nullif(btrim(bc.account_environment), ''), 'unknown'), NFC))) IN ('demo', 'paper', 'practice', 'sandbox') THEN 'non_live'
               WHEN lower(btrim(normalize(coalesce(nullif(btrim(ba.environment), ''), nullif(btrim(bc.account_environment), ''), 'unknown'), NFC))) IN ('', 'unknown') THEN 'unknown'
               ELSE lower(btrim(normalize(coalesce(nullif(btrim(ba.environment), ''), nullif(btrim(bc.account_environment), ''), 'unknown'), NFC)))
             END
    HAVING count(*) > 1
  ) duplicate_groups) AS normalized_identity_duplicate_groups,
  to_regprocedure('public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid)') IS NOT NULL AS shared_workspace_helper_exists,
  has_function_privilege('ttl_app_runtime', 'public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid)', 'EXECUTE') AS runtime_can_execute_shared_workspace_helper,
  (SELECT tgenabled FROM pg_trigger WHERE tgrelid='public.workspaces'::regclass AND tgname='trg_ttl_billing_v2_workspace_account' AND NOT tgisinternal) AS workspace_billing_trigger_state;
ROLLBACK;
