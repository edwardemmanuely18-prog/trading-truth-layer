from __future__ import annotations

import re
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MODEL_PATH = BACKEND_ROOT / "app/models/notifications_v2.py"
MODEL_REGISTRY_PATH = BACKEND_ROOT / "app/models/__init__.py"
SQL_PATH = BACKEND_ROOT / "app/services/notifications_v2/sql/002_notifications_v2_persistence_apply.sql"
PREFLIGHT_PATH = BACKEND_ROOT / "app/services/notifications_v2/sql/001_notifications_v2_persistence_preflight_read_only.sql"
POSTCHECK_PATH = BACKEND_ROOT / "app/services/notifications_v2/sql/003_notifications_v2_persistence_postcheck_read_only.sql"


def _read(path: Path) -> str:
    assert path.is_file(), f"Required NOTIFICATIONS-01B artifact missing: {path}"
    return path.read_text(encoding="utf-8")


def test_three_v2_models_are_registered_without_legacy_model_reuse():
    model = _read(MODEL_PATH)
    registry = _read(MODEL_REGISTRY_PATH)
    for name in (
        "NotificationEventReceiptV2",
        "WorkspaceNotificationPolicyV2",
        "UserNotificationPreferenceV2",
    ):
        assert f"class {name}(Base):" in model
        assert f'"{name}"' in registry
    assert "ttl_notification_event_receipts_v2" in model
    assert "ttl_workspace_notification_policies_v2" in model
    assert "ttl_user_notification_preferences_v2" in model
    assert "integrity_alert_feed" not in registry
    assert "integrity_alerts" not in registry


def test_event_receipt_has_tenant_scoped_idempotency_and_bounded_safe_context():
    model = _read(MODEL_PATH)
    sql = _read(SQL_PATH)
    assert "uq_ttl_notification_event_receipt_idempotency_v2" in model
    assert "UNIQUE (workspace_id, source_domain, source_event_id)" in sql
    assert "payload_sha256 ~ '^[0-9a-f]{64}$'" in sql
    assert "jsonb_typeof(safe_context_json) = 'object'" in sql
    assert "octet_length(safe_context_json::text) <= 16384" in sql
    assert "visibility_class = 'WORKSPACE_INTERNAL'" in sql


def test_user_preferences_are_self_scoped_and_bound_to_membership():
    model = _read(MODEL_PATH)
    sql = _read(SQL_PATH)
    assert "workspace_memberships.workspace_id" in model
    assert "workspace_memberships.user_id" in model
    assert "FOREIGN KEY (workspace_id, user_id)" in sql
    assert "AND user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer" in sql


def test_all_three_tables_have_forced_rls_and_least_privilege():
    sql = _read(SQL_PATH)
    post = _read(POSTCHECK_PATH)
    assert sql.count("ENABLE ROW LEVEL SECURITY") == 3
    assert sql.count("FORCE ROW LEVEL SECURITY") == 3
    assert "GRANT SELECT, INSERT, UPDATE ON TABLE public.ttl_workspace_notification_policies_v2 TO ttl_app_runtime" in sql
    assert "GRANT SELECT, INSERT, UPDATE ON TABLE public.ttl_user_notification_preferences_v2 TO ttl_app_runtime" in sql
    assert "GRANT SELECT, INSERT ON TABLE public.ttl_notification_event_receipts_v2 TO ttl_app_runtime" in sql
    assert "GRANT SELECT, INSERT, UPDATE, DELETE" not in sql
    assert "event_receipts_runtime_select_insert_only" in post
    assert "NOT has_table_privilege('ttl_app_runtime','public.ttl_notification_event_receipts_v2','DELETE')" in post


def test_preflight_is_read_only_and_checks_all_required_dependencies():
    pre = _read(PREFLIGHT_PATH).upper()
    assert "CREATE TABLE" not in pre
    assert "ALTER TABLE" not in pre
    assert "INSERT INTO" not in pre
    for token in (
        "SERVER_VERSION_NUM", "PUBLIC.WORKSPACES", "PUBLIC.USERS",
        "PUBLIC.WORKSPACE_MEMBERSHIPS", "UQ_WORKSPACE_MEMBERSHIP_WORKSPACE_USER",
        "TTL_APP_RUNTIME", "GEN_RANDOM_UUID", "READY_TO_APPLY",
    ):
        assert token in pre


def test_01b_does_not_add_routes_workers_delivery_tables_or_commercial_changes():
    sql = _read(SQL_PATH).lower()
    model = _read(MODEL_PATH).lower()
    assert "create table public.ttl_notification_inbox" not in sql
    assert "create table public.ttl_notification_delivery" not in sql
    assert "create role" not in sql
    assert "ttl_notifications_dispatcher" not in sql
    assert "notification_inbox" not in model
    assert "paddle" not in sql
    assert "ttl_entitlement" not in sql
    assert "feature.administration.page.settings.access" not in sql
