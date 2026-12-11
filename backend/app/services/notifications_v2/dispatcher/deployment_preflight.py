from __future__ import annotations

import os
import re
import sys
from email.utils import parseaddr
from typing import Any


def emit(name: str, passed: bool, observed: str) -> None:
    print(f"{name}|{'PASS' if passed else 'FAIL'}|{observed}")


def main() -> int:
    # Check presence before importing Settings/DB; values are never printed.
    required = ("DATABASE_URL", "RESEND_API_KEY", "EMAIL_FROM", "TTL_DATABASE_SERVICE", "TTL_NOTIFICATIONS_DISPATCHER_ENABLED")
    missing = [name for name in required if not str(os.environ.get(name, "")).strip()]
    emit("required_worker_environment_present", not missing, "ALL_PRESENT" if not missing else "MISSING=" + ",".join(missing))
    if missing:
        print("STATUS=FAIL")
        return 1

    service = os.environ.get("TTL_DATABASE_SERVICE", "").strip().lower()
    enabled_raw = os.environ.get("TTL_NOTIFICATIONS_DISPATCHER_ENABLED", "").strip().lower()
    emit("dedicated_database_service_selected", service == "notifications_dispatcher", service or "EMPTY")
    emit("worker_remains_disabled_during_preflight", enabled_raw in {"0", "false", "no"}, "DISABLED" if enabled_raw in {"0", "false", "no"} else "ENABLED_OR_INVALID")

    api_key = os.environ.get("RESEND_API_KEY", "").strip()
    emit("resend_key_present_without_disclosure", len(api_key) >= 10, "PRESENT" if len(api_key) >= 10 else "EMPTY_OR_TOO_SHORT")
    sender_raw = os.environ.get("EMAIL_FROM", "").strip()
    _, sender_email = parseaddr(sender_raw)
    sender_ok = bool(sender_email and re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", sender_email))
    emit("email_sender_address_syntax", sender_ok, "VALID_ADDRESS" if sender_ok else "INVALID_ADDRESS")
    sender_domain = sender_email.rsplit("@", 1)[-1].lower() if sender_ok else ""
    emit("email_sender_domain_present", bool(sender_domain), sender_domain if sender_domain else "MISSING")

    try:
        from app.core.config import Settings, settings
        env_file_disabled = Settings.model_config.get("env_file") is None
        emit("dispatcher_shared_dotenv_disabled", env_file_disabled, "NO_SHARED_ENV_FILE" if env_file_disabled else "SHARED_ENV_FILE_ENABLED")
        emit("dispatcher_service_setting", settings.TTL_DATABASE_SERVICE == "notifications_dispatcher", settings.TTL_DATABASE_SERVICE)
        emit("dispatcher_enable_flag_false", settings.TTL_NOTIFICATIONS_DISPATCHER_ENABLED is False, str(settings.TTL_NOTIFICATIONS_DISPATCHER_ENABLED))
        emit("poll_interval_in_range", 1.0 <= float(settings.TTL_NOTIFICATIONS_DISPATCHER_POLL_SECONDS) <= 60.0, "1_TO_60_SECONDS" if 1.0 <= float(settings.TTL_NOTIFICATIONS_DISPATCHER_POLL_SECONDS) <= 60.0 else "OUT_OF_RANGE")
        emit("lease_interval_in_range", 30 <= int(settings.TTL_NOTIFICATIONS_DISPATCHER_LEASE_SECONDS) <= 600, "30_TO_600_SECONDS" if 30 <= int(settings.TTL_NOTIFICATIONS_DISPATCHER_LEASE_SECONDS) <= 600 else "OUT_OF_RANGE")
    except Exception as exc:
        emit("worker_settings_load", False, "ERROR_TYPE=" + type(exc).__name__)
        print("STATUS=FAIL")
        return 1

    try:
        from sqlalchemy import text
        from sqlalchemy.engine import make_url
        from app.core.db import engine
        url = make_url(os.environ["DATABASE_URL"])
        url_ok = bool(url.username == "ttl_notifications_dispatcher_worker" and url.password and url.host and url.drivername.startswith("postgresql"))
        emit("dedicated_worker_database_url_shape", url_ok, "EXPECTED_WORKER_ROLE_AND_POSTGRESQL" if url_ok else "ROLE_OR_SCHEME_MISMATCH")
        sslmode = str(url.query.get("sslmode", "")).lower()
        emit("database_tls_required", sslmode in {"require", "verify-full"}, "TLS_REQUIRED" if sslmode in {"require", "verify-full"} else "SSL_MODE_NOT_REQUIRE_OR_VERIFY_FULL")
        if not url_ok or sslmode not in {"require", "verify-full"}:
            print("STATUS=FAIL")
            return 1
        query = text("""
            SELECT
                current_user AS current_user_name,
                session_user AS session_user_name,
                current_setting('statement_timeout') AS statement_timeout,
                pg_has_role(current_user, 'ttl_notifications_dispatcher', 'MEMBER') AS dispatcher_member,
                r.rolsuper AS role_superuser,
                r.rolbypassrls AS role_bypassrls,
                r.rolinherit AS role_inherit,
                r.rolconnlimit AS role_connection_limit,
                has_function_privilege(current_user, 'public.ttl_notifications_claim_next_email_delivery_v2(text,integer)', 'EXECUTE') AS claim_execute,
                has_function_privilege(current_user, 'public.ttl_notifications_complete_email_delivery_v2(uuid,uuid,uuid,text,text,integer,text)', 'EXECUTE') AS complete_execute,
                has_schema_privilege(current_user, 'public', 'USAGE') AS schema_usage,
                has_schema_privilege(current_user, 'public', 'CREATE') AS schema_create,
                has_table_privilege(current_user, 'public.ttl_notifications_inbox_v2', 'SELECT') AS inbox_select,
                has_table_privilege(current_user, 'public.ttl_notification_delivery_outbox_v2', 'SELECT') AS outbox_select,
                has_table_privilege(current_user, 'public.ttl_notification_delivery_attempts_v2', 'SELECT') AS attempts_select,
                pg_has_role('ttl_app_runtime', 'ttl_notifications_dispatcher', 'MEMBER') AS api_dispatcher_member,
                pg_has_role('ttl_app_runtime', 'ttl_notifications_dispatcher_worker', 'MEMBER') AS api_worker_member
            FROM pg_roles r WHERE r.rolname = current_user
        """)
        with engine.connect() as connection:
            row = connection.execute(query).mappings().one()
        role_ok = (
            row["current_user_name"] == "ttl_notifications_dispatcher_worker"
            and row["session_user_name"] == "ttl_notifications_dispatcher_worker"
            and row["dispatcher_member"] is True
            and row["role_superuser"] is False
            and row["role_bypassrls"] is False
            and row["role_inherit"] is True
            and row["role_connection_limit"] == 2
            and row["claim_execute"] is True
            and row["complete_execute"] is True
            and row["schema_usage"] is True
            and row["schema_create"] is False
            and row["inbox_select"] is False
            and row["outbox_select"] is False
            and row["attempts_select"] is False
            and row["api_dispatcher_member"] is False
            and row["api_worker_member"] is False
        )
        emit("database_worker_identity_and_privileges", role_ok, "ROLE_AND_LEAST_PRIVILEGE_MATCH" if role_ok else "ROLE_OR_PRIVILEGE_MISMATCH")
        timeout_ok = str(row["statement_timeout"]).lower() in {"30s", "30000ms"}
        emit("worker_statement_timeout", timeout_ok, "30_SECONDS" if timeout_ok else "UNEXPECTED_TIMEOUT")
        if not role_ok or not timeout_ok:
            print("STATUS=FAIL")
            return 1
    except Exception as exc:
        # Exception text is deliberately omitted because driver errors can contain URLs.
        emit("database_connectivity_and_role_verification", False, "ERROR_TYPE=" + type(exc).__name__)
        print("STATUS=FAIL")
        return 1

    print("RESEND_API_CALL=NOT_PERFORMED")
    print("EMAIL_SENT=NO")
    print("QUEUE_CLAIMED=NO")
    print("DATABASE_WRITES=NONE")
    print("WORKER_STARTED=NO")
    print("STATUS=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
