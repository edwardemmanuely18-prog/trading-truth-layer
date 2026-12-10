from __future__ import annotations

import os
from typing import Any


def emit(name: str, passed: bool, observed: str) -> None:
    print(f"{name}|{'PASS' if passed else 'FAIL'}|{observed}")


def main() -> int:
    """Verify the dedicated worker deployment boundary without starting it.

    This preflight requires a separately provisioned worker LOGIN and secret.
    It does not enable the projector, claim an event, read a recipient snapshot,
    materialize an inbox row, or enqueue email.
    """
    required = ("DATABASE_URL", "TTL_DATABASE_SERVICE", "TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED")
    missing = [name for name in required if not str(os.environ.get(name, "")).strip()]
    emit("required_process_environment_present", not missing, "ALL_PRESENT" if not missing else "MISSING=" + ",".join(missing))
    if missing:
        print("STATUS=FAIL")
        return 1

    service = str(os.environ.get("TTL_DATABASE_SERVICE", "")).strip().lower()
    enabled = str(os.environ.get("TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED", "")).strip().lower()
    service_ok = service == "notifications_source_projector"
    disabled_ok = enabled in {"0", "false", "no"}
    emit("dedicated_database_service_selected", service_ok, service or "EMPTY")
    emit("projector_remains_disabled_during_preflight", disabled_ok, "DISABLED" if disabled_ok else "ENABLED_OR_INVALID")
    if not service_ok or not disabled_ok:
        print("STATUS=FAIL")
        return 1

    try:
        from sqlalchemy import text
        from sqlalchemy.engine import make_url
        from app.core.config import settings
        from app.core.db import engine

        url = make_url(os.environ["DATABASE_URL"])
        shape_ok = bool(
            url.username == "ttl_notifications_source_projector_worker"
            and url.password and url.host and url.drivername.startswith("postgresql")
        )
        emit("dedicated_worker_database_url_shape", shape_ok, "EXPECTED_ROLE_AND_POSTGRESQL" if shape_ok else "ROLE_OR_SCHEME_MISMATCH")
        sslmode = str(url.query.get("sslmode", "")).lower()
        tls_ok = sslmode in {"require", "verify-full"}
        emit("database_tls_required", tls_ok, "TLS_REQUIRED" if tls_ok else "SSL_MODE_NOT_REQUIRE_OR_VERIFY_FULL")
        model_config = settings.model_config
        dotenv_ok = model_config.get("env_file") is None
        emit("shared_dotenv_disabled", dotenv_ok, "NO_SHARED_ENV_FILE" if dotenv_ok else "SHARED_ENV_FILE_ENABLED")
        typed_service_ok = str(getattr(settings, "TTL_DATABASE_SERVICE", "")).strip().lower() == service
        emit("typed_process_identity_matches_environment", typed_service_ok, "MATCH" if typed_service_ok else "MISMATCH")
        if not (shape_ok and tls_ok and dotenv_ok and typed_service_ok):
            print("STATUS=FAIL")
            return 1

        query = text("""
            WITH role_state AS (
                SELECT r.*,
                       pg_catalog.pg_has_role(r.rolname, 'ttl_notifications_source_projector', 'MEMBER') AS projector_member
                  FROM pg_catalog.pg_roles r
                 WHERE r.rolname=current_user
            ),
            required_functions(signature, expected_timeout) AS (
                VALUES
                  ('public.ttl_notifications_source_projector_claim_v2(integer)', 'statement_timeout=10s'),
                  ('public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)', 'statement_timeout=10s'),
                  ('public.ttl_notifications_source_projector_renew_lease_v2(uuid,uuid,bigint,integer)', 'statement_timeout=5s'),
                  ('public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)', 'statement_timeout=20s'),
                  ('public.ttl_notifications_source_projector_record_failure_v2(uuid,uuid,bigint,text,integer)', 'statement_timeout=5s')
            ),
            functions AS (
                SELECT req.signature,
                       req.expected_timeout,
                       p.oid IS NOT NULL AS function_exists,
                       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.pg_get_userbyid(p.proowner) END AS owner_name,
                       COALESCE(p.prosecdef,false) AS security_definer,
                       COALESCE(p.proconfig, ARRAY[]::text[]) AS function_settings,
                       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.has_function_privilege(current_user,p.oid,'EXECUTE') ELSE false END AS worker_execute,
                       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.has_function_privilege('ttl_notifications_source_projector',p.oid,'EXECUTE') ELSE false END AS group_execute,
                       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') ELSE false END AS app_execute,
                       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.has_function_privilege('ttl_notifications_dispatcher_worker',p.oid,'EXECUTE') ELSE false END AS dispatcher_execute,
                       CASE WHEN p.oid IS NOT NULL THEN EXISTS (
                           SELECT 1 FROM pg_catalog.aclexplode(
                               COALESCE(p.proacl, pg_catalog.acldefault('f',p.proowner))
                           ) acl WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
                       ) ELSE false END AS public_execute
                  FROM required_functions req
                  LEFT JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(req.signature)
            ),
            required_sources(table_name) AS (
                VALUES
                  ('workspace_memberships'),
                  ('workspace_member_access_assignments'),
                  ('workspace_access_scope_assignments'),
                  ('workspace_domain_access_grants'),
                  ('workspace_elevated_permission_grants'),
                  ('workspace_founder_bootstraps_v2'),
                  ('workspace_invites'),
                  ('audit_events'),
                  ('iean_submissions'),
                  ('iean_evidence_requests'),
                  ('iean_submission_sessions'),
                  ('iean_invitations'),
                  ('market_environment_acquisition_runs'),
                  ('market_environment_audit_events')
            ),
            source_access AS (
                SELECT s.table_name,
                       c.oid IS NOT NULL AS relation_exists,
                       COALESCE(c.relrowsecurity,false) AS rls_enabled,
                       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege(current_user,'public.'||s.table_name,'SELECT') ELSE false END AS worker_select,
                       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector','public.'||s.table_name,'SELECT') ELSE false END AS group_select,
                       CASE WHEN c.oid IS NOT NULL THEN (
                           EXISTS (
                               SELECT 1 FROM pg_catalog.pg_policies pol
                                WHERE pol.schemaname='public' AND pol.tablename=s.table_name
                                  AND pol.cmd IN ('SELECT','ALL') AND pol.permissive='PERMISSIVE'
                                  AND (
                                      'ttl_notifications_source_projector'=ANY(pol.roles::text[])
                                      OR 'ttl_notifications_source_projector_worker'=ANY(pol.roles::text[])
                                      OR 'public'=ANY(pol.roles::text[])
                                  )
                                  AND COALESCE(pol.qual,'') ILIKE '%ttl.workspace_id%'
                           )
                           AND NOT EXISTS (
                               SELECT 1 FROM pg_catalog.pg_policies pol
                                WHERE pol.schemaname='public' AND pol.tablename=s.table_name
                                  AND pol.cmd IN ('SELECT','ALL') AND pol.permissive='PERMISSIVE'
                                  AND (
                                      'ttl_notifications_source_projector'=ANY(pol.roles::text[])
                                      OR 'ttl_notifications_source_projector_worker'=ANY(pol.roles::text[])
                                      OR 'public'=ANY(pol.roles::text[])
                                  )
                                  AND COALESCE(pol.qual,'') NOT ILIKE '%ttl.workspace_id%'
                           )
                       ) ELSE false END AS group_workspace_select_policy,
                       CASE WHEN c.oid IS NOT NULL THEN (
                           pg_catalog.has_table_privilege(current_user,'public.'||s.table_name,'INSERT')
                           OR pg_catalog.has_table_privilege(current_user,'public.'||s.table_name,'UPDATE')
                           OR pg_catalog.has_table_privilege(current_user,'public.'||s.table_name,'DELETE')
                           OR pg_catalog.has_table_privilege(current_user,'public.'||s.table_name,'TRUNCATE')
                       ) ELSE false END AS worker_mutation
                  FROM required_sources s
                  LEFT JOIN pg_catalog.pg_class c ON c.relname=s.table_name
                  LEFT JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace AND n.nspname='public'
                 WHERE c.oid IS NULL OR n.oid IS NOT NULL
            ),
            protected_tables(table_name) AS (
                VALUES
                  ('ttl_notification_source_event_outbox_v2'),
                  ('ttl_notification_source_event_recipients_v2'),
                  ('ttl_notification_event_receipts_v2'),
                  ('ttl_notifications_inbox_v2'),
                  ('ttl_notification_delivery_outbox_v2'),
                  ('ttl_notification_delivery_attempts_v2')
            ),
            protected_access AS (
                SELECT p.table_name,
                       c.oid IS NOT NULL AS relation_exists,
                       CASE WHEN c.oid IS NOT NULL THEN (
                           pg_catalog.has_table_privilege(current_user,'public.'||p.table_name,'SELECT')
                           OR pg_catalog.has_table_privilege(current_user,'public.'||p.table_name,'INSERT')
                           OR pg_catalog.has_table_privilege(current_user,'public.'||p.table_name,'UPDATE')
                           OR pg_catalog.has_table_privilege(current_user,'public.'||p.table_name,'DELETE')
                           OR pg_catalog.has_table_privilege(current_user,'public.'||p.table_name,'TRUNCATE')
                       ) ELSE false END AS worker_direct_access
                  FROM protected_tables p
                  LEFT JOIN pg_catalog.pg_class c ON c.relname=p.table_name
                  LEFT JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace AND n.nspname='public'
                 WHERE c.oid IS NULL OR n.oid IS NOT NULL
            )
            SELECT current_database() AS database_name,
                   current_user AS current_user_name,
                   session_user AS session_user_name,
                   current_setting('statement_timeout') AS statement_timeout,
                   r.rolcanlogin AS role_can_login,
                   r.rolsuper AS role_superuser,
                   r.rolbypassrls AS role_bypassrls,
                   r.rolinherit AS role_inherit,
                   r.rolconnlimit AS role_connection_limit,
                   r.projector_member,
                   pg_catalog.has_schema_privilege(current_user,'public','USAGE') AS public_usage,
                   pg_catalog.has_schema_privilege(current_user,'public','CREATE') AS public_create,
                   (SELECT count(*) FROM functions) AS function_count,
                   (SELECT count(*) FROM functions f WHERE f.function_exists AND f.owner_name='neondb_owner' AND f.security_definer
                      AND 'search_path=pg_catalog, public'=ANY(f.function_settings)
                      AND f.expected_timeout=ANY(f.function_settings)
                      AND f.worker_execute AND f.group_execute
                      AND NOT f.app_execute AND NOT f.dispatcher_execute AND NOT f.public_execute) AS compliant_function_count,
                   (SELECT COALESCE(array_agg(f.signature ORDER BY f.signature),ARRAY[]::text[]) FROM functions f
                     WHERE NOT (f.function_exists AND f.owner_name='neondb_owner' AND f.security_definer
                       AND 'search_path=pg_catalog, public'=ANY(f.function_settings)
                       AND f.expected_timeout=ANY(f.function_settings)
                       AND f.worker_execute AND f.group_execute
                       AND NOT f.app_execute AND NOT f.dispatcher_execute AND NOT f.public_execute)
                   ) AS noncompliant_functions,
                   (SELECT COALESCE(array_agg(s.table_name ORDER BY s.table_name),ARRAY[]::text[]) FROM source_access s
                     WHERE NOT (s.relation_exists AND s.rls_enabled AND s.worker_select AND s.group_select AND s.group_workspace_select_policy AND NOT s.worker_mutation)
                   ) AS noncompliant_source_tables,
                   (SELECT COALESCE(array_agg(p.table_name ORDER BY p.table_name),ARRAY[]::text[]) FROM protected_access p
                     WHERE p.relation_exists AND p.worker_direct_access
                   ) AS protected_tables_with_direct_worker_access,
                   (SELECT COALESCE(array_agg(p.table_name ORDER BY p.table_name),ARRAY[]::text[]) FROM protected_access p
                     WHERE NOT p.relation_exists
                   ) AS missing_protected_tables
              FROM role_state r
        """)
        with engine.connect() as connection:
            row: dict[str, Any] = dict(connection.execute(query).mappings().one())

        identity_ok = (
            row["database_name"] == "neondb"
            and row["current_user_name"] == "ttl_notifications_source_projector_worker"
            and row["session_user_name"] == "ttl_notifications_source_projector_worker"
            and row["role_can_login"] is True
            and row["role_superuser"] is False
            and row["role_bypassrls"] is False
            and row["role_inherit"] is True
            and row["role_connection_limit"] == 2
            and row["projector_member"] is True
            and row["public_usage"] is True
            and row["public_create"] is False
        )
        emit("database_identity_and_role_boundary", identity_ok, "ROLE_AND_MEMBERSHIP_MATCH" if identity_ok else "ROLE_OR_MEMBERSHIP_MISMATCH")
        functions_ok = row["function_count"] == 5 and row["compliant_function_count"] == 5
        emit("projector_function_security_and_grants", functions_ok, "ALL_FIVE_FUNCTIONS_COMPLIANT" if functions_ok else "NONCOMPLIANT_FUNCTIONS=" + ",".join(row["noncompliant_functions"] or []))
        sources_ok = not row["noncompliant_source_tables"]
        emit("canonical_resolver_source_reads_and_rls", sources_ok, "ALL_REQUIRED_SOURCE_READS_AND_WORKSPACE_SCOPED_RLS_COMPLIANT" if sources_ok else "NONCOMPLIANT_TABLES=" + ",".join(row["noncompliant_source_tables"] or []))
        protected_access = row["protected_tables_with_direct_worker_access"] or []
        protected_missing = row["missing_protected_tables"] or []
        protected_ok = not protected_access and not protected_missing
        protected_observed = "ALL_PRESENT_AND_NO_DIRECT_WORKER_GRANTS" if protected_ok else (
            "MISSING=" + ",".join(protected_missing) + ";DIRECT_ACCESS=" + ",".join(protected_access)
        )
        emit("notification_and_email_tables_function_only", protected_ok, protected_observed)
        timeout_ok = str(row["statement_timeout"]).lower() in {"15s", "15000ms"}
        emit("worker_statement_timeout", timeout_ok, "15_SECONDS" if timeout_ok else "UNEXPECTED_TIMEOUT")
        if not (identity_ok and functions_ok and sources_ok and protected_ok and timeout_ok):
            print("STATUS=FAIL")
            return 1
    except Exception as exc:
        # Driver errors can include URLs; only exception type is emitted.
        emit("database_connectivity_and_privilege_verification", False, "ERROR_TYPE=" + type(exc).__name__)
        print("STATUS=FAIL")
        return 1

    print("SOURCE_OUTBOX_CLAIMED=NO")
    print("RECIPIENT_SNAPSHOTS_READ=NO")
    print("INBOX_WRITTEN=NO")
    print("EMAIL_ENQUEUED=NO")
    print("WORKER_STARTED=NO")
    print("STATUS=PASS")
    return 0
