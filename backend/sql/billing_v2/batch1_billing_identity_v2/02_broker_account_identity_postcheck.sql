-- READ-ONLY POSTCHECK. Run against d5_acceptance / ttl244_acceptance as neondb_owner.
BEGIN READ ONLY;
SELECT
  current_database() AS database_name,
  current_user AS audit_role,
  current_setting('transaction_read_only') AS transaction_read_only,
  current_setting('server_version') AS server_version,
  (SELECT count(*) FROM public.broker_accounts) AS canonical_broker_account_rows,
  (SELECT count(*) FROM public.broker_account_connection_links_v2) AS account_connection_link_rows,
  (SELECT count(*) FROM public.broker_account_connection_links_v2 WHERE ended_at IS NULL) AS active_account_connection_links,
  (SELECT count(*) FROM public.broker_accounts ba WHERE NOT EXISTS (
     SELECT 1 FROM public.broker_account_connection_links_v2 l
     WHERE l.broker_account_id=ba.id AND l.connection_id=ba.connection_id AND l.ended_at IS NULL
  )) AS missing_primary_connection_links,
  (SELECT count(*) FROM (
    SELECT workspace_id, identity_provider, identity_server, identity_account_id, identity_environment
    FROM public.broker_accounts
    GROUP BY workspace_id, identity_provider, identity_server, identity_account_id, identity_environment
    HAVING count(*) > 1
  ) d) AS duplicate_canonical_identity_groups,
  (SELECT count(*) FROM public.broker_accounts WHERE workspace_id IS NULL OR identity_provider IS NULL OR identity_account_id IS NULL OR identity_environment IS NULL) AS incomplete_canonical_identity_rows,
  (SELECT count(*) FROM public.broker_accounts WHERE identity_environment = 'unknown') AS unknown_environment_accounts,
  (SELECT count(*) FROM public.broker_accounts WHERE identity_environment NOT IN ('live', 'non_live', 'unknown')) AS unclassified_environment_accounts,
  (SELECT relrowsecurity FROM pg_class WHERE oid='public.broker_account_connection_links_v2'::regclass) AS links_rls_enabled,
  (SELECT relforcerowsecurity FROM pg_class WHERE oid='public.broker_account_connection_links_v2'::regclass) AS links_force_rls,
  has_table_privilege('ttl_app_runtime', 'public.broker_connections', 'SELECT') AS runtime_connections_select,
  has_table_privilege('ttl_app_runtime', 'public.broker_connections', 'INSERT') AS runtime_connections_insert,
  has_table_privilege('ttl_app_runtime', 'public.broker_connections', 'UPDATE') AS runtime_connections_update,
  has_table_privilege('ttl_app_runtime', 'public.broker_connections', 'DELETE') AS runtime_connections_delete,
  has_table_privilege('ttl_app_runtime', 'public.broker_accounts', 'SELECT') AS runtime_accounts_select,
  has_table_privilege('ttl_app_runtime', 'public.broker_accounts', 'INSERT') AS runtime_accounts_insert,
  has_table_privilege('ttl_app_runtime', 'public.broker_accounts', 'UPDATE') AS runtime_accounts_update,
  has_table_privilege('ttl_app_runtime', 'public.broker_accounts', 'DELETE') AS runtime_accounts_delete,
  has_table_privilege('ttl_app_runtime', 'public.broker_adapters', 'SELECT') AS runtime_adapters_select,
  has_table_privilege('ttl_app_runtime', 'public.broker_account_connection_links_v2', 'SELECT') AS runtime_links_select,
  has_table_privilege('ttl_app_runtime', 'public.broker_account_connection_links_v2', 'INSERT') AS runtime_links_insert,
  has_table_privilege('ttl_app_runtime', 'public.broker_account_connection_links_v2', 'UPDATE') AS runtime_links_update,
  has_table_privilege('ttl_app_runtime', 'public.broker_account_connection_links_v2', 'DELETE') AS runtime_links_delete,
  has_sequence_privilege('ttl_app_runtime', 'public.broker_account_connection_links_v2_id_seq', 'USAGE') AS runtime_links_sequence_usage,
  (SELECT count(*) FROM pg_trigger WHERE tgrelid='public.broker_accounts'::regclass AND tgname='trg_broker_accounts_workspace_guard_v2' AND NOT tgisinternal) AS broker_account_workspace_guard_trigger_count,
  (SELECT count(*) FROM pg_trigger WHERE tgrelid='public.broker_accounts'::regclass AND tgname='trg_broker_accounts_preserve_delete_v2' AND NOT tgisinternal) AS broker_account_preserve_delete_trigger_count,
  (SELECT count(*) FROM pg_trigger WHERE tgrelid='public.broker_connections'::regclass AND tgname='trg_broker_connections_identity_guard_v2' AND NOT tgisinternal) AS broker_connection_identity_guard_trigger_count,
  (SELECT count(*) FROM pg_trigger WHERE tgrelid='public.broker_account_connection_links_v2'::regclass AND tgname='trg_broker_account_connection_link_history_guard_v2' AND NOT tgisinternal) AS connection_link_history_guard_trigger_count,
  (SELECT count(*) FROM pg_policies WHERE schemaname='public' AND tablename='broker_account_connection_links_v2' AND roles @> ARRAY['ttl_app_runtime']::name[] AND cmd IN ('SELECT','INSERT','UPDATE')) AS link_workspace_policy_count,
  (SELECT count(*) FROM pg_policies WHERE schemaname='public' AND tablename='broker_account_connection_links_v2' AND roles @> ARRAY['ttl_app_runtime']::name[] AND cmd='DELETE') AS link_delete_policy_count,
  (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_workspace_billing_context_v2'::regclass) AS billing_context_rls_enabled,
  (SELECT relforcerowsecurity FROM pg_class WHERE oid='public.ttl_workspace_billing_context_v2'::regclass) AS billing_context_force_rls,
  has_table_privilege('ttl_app_runtime', 'public.ttl_workspace_billing_context_v2', 'SELECT') AS runtime_billing_context_select,
  has_table_privilege('ttl_app_runtime', 'public.ttl_workspace_billing_context_v2', 'INSERT') AS runtime_billing_context_insert,
  has_table_privilege('ttl_app_runtime', 'public.ttl_workspace_billing_context_v2', 'UPDATE') AS runtime_billing_context_update,
  has_table_privilege('ttl_app_runtime', 'public.ttl_workspace_billing_context_v2', 'DELETE') AS runtime_billing_context_delete;

SELECT tablename, policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname='public'
  AND tablename='broker_account_connection_links_v2'
ORDER BY policyname;

SELECT tablename, indexname, indexdef
FROM pg_indexes
WHERE schemaname='public'
  AND tablename IN ('broker_accounts','broker_account_connection_links_v2')
ORDER BY tablename, indexname;
ROLLBACK;
