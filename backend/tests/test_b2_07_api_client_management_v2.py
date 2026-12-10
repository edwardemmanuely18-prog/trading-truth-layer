from __future__ import annotations

import json
import re
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ROUTE_PATH = BACKEND_ROOT / "app/api/routes/api_client_management_v2.py"
SERVICE_PATH = BACKEND_ROOT / "app/services/api_clients_v2/management.py"
SQL_PATH = BACKEND_ROOT / "sql/b2_07_api_client_management/02_apply_api_client_lifecycle_function.sql"
REGISTRY_PATH = BACKEND_ROOT / "app/services/api_clients_v2/operation_registry.py"
INVENTORY_PATH = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"


def test_internal_control_plane_routes_are_registered_and_workspace_scoped():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    rows = [row for row in payload["routes"] if row.get("module") == "app.api.routes.api_client_management_v2"]
    # Three operation-grant lifecycle routes were added after the original ten-route contract.
    assert len(rows) == 13
    assert {row["endpoint"] for row in rows} >= {
        "get_api_client_operation_grants",
        "post_api_client_operation_grant",
        "post_revoke_api_client_operation_grant",
    }
    assert len({(row["method"], row["path"]) for row in rows}) == 13
    assert all("{workspace_id}" in row["path"] for row in rows)
    assert all(row["security_class"] == "authenticated_user" for row in rows)
    assert all(row["required_domain"] == "administration" for row in rows)
    assert all(row["coverage_status"] == "b2_07_internal_api_client_management_pending_acceptance" for row in rows)


def test_internal_management_routes_are_not_external_api_product_operations():
    from types import MappingProxyType

    from app.services.api_clients_v2.operation_registry import (
        EXTERNAL_API_OPERATION_REGISTRY,
        IEC_GENERAL_ACQUISITION_CREATE,
    )

    source = ROUTE_PATH.read_text(encoding="utf-8")
    assert "/api/external/v2/" not in source
    assert isinstance(EXTERNAL_API_OPERATION_REGISTRY, MappingProxyType)
    # Product approval now registers exactly the one approved operation. The
    # control-plane routes themselves must remain outside the external API.
    assert set(EXTERNAL_API_OPERATION_REGISTRY) == {"iec.general_acquisition.create"}
    operation = EXTERNAL_API_OPERATION_REGISTRY["iec.general_acquisition.create"]
    assert operation is IEC_GENERAL_ACQUISITION_CREATE
    assert operation.http_method == "POST"
    assert operation.capability == "evidence.acquisition.manage"
    assert operation.billable_api_request is True
    assert operation.route_path.startswith("/api/external/v2/workspaces/{workspace_id}/")
    assert "billable_api_request" not in source


def test_management_routes_use_existing_identity_capabilities_and_settings_entitlement():
    source = ROUTE_PATH.read_text(encoding="utf-8")
    assert "IDENTITY_READ" in source
    assert "IDENTITY_MANAGE" in source
    assert 'feature.administration.page.settings.access' in source
    assert 'administration:settings' in source
    assert "get_v2_workspace_authorization" not in source  # nested in canonical dependency factory


def test_client_creation_is_pending_and_emits_registered_event():
    source = SERVICE_PATH.read_text(encoding="utf-8")
    assert 'client_status="pending"' in source
    assert 'event_type="registered"' in source
    assert 'registered:{client.api_client_id}' in source


def test_status_transitions_call_only_the_controlled_database_function():
    source = SERVICE_PATH.read_text(encoding="utf-8")
    assert "ttl_b207_transition_api_client_v2" in source
    assert "client.client_status =" not in source
    assert "UPDATE public.ttl_api_clients_v2" not in source


def test_revocation_returns_only_safe_credential_metadata_in_client_projection():
    source = SERVICE_PATH.read_text(encoding="utf-8")
    assert '"credential_prefix": item.credential_prefix' in source
    assert '"credential_status": item.credential_status' in source
    assert '"credential_hash"' not in source
    assert '"plaintext_credential"' not in source


def test_metadata_rejects_credential_and_secret_fields():
    source = SERVICE_PATH.read_text(encoding="utf-8").lower()
    for key in ("secret", "token", "credential", "password", "private_key", "api_key", "authorization"):
        assert key in source


def test_plaintext_api_key_is_returned_once_by_the_create_credential_endpoint():
    source = ROUTE_PATH.read_text(encoding="utf-8")
    assert '"api_key": issued.plaintext_credential' in source
    assert '"shown_once": True' in source
    assert "credential_hash" not in source


def test_credential_issue_response_is_explicitly_non_cacheable():
    source = ROUTE_PATH.read_text(encoding="utf-8")
    endpoint = source.split("def post_api_client_credential(", 1)[1].split(
        "\n@router.post(", 1
    )[0]
    assert "response: Response" in endpoint
    assert 'response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"' in endpoint
    assert 'response.headers["Pragma"] = "no-cache"' in endpoint
    assert 'response.headers["Expires"] = "0"' in endpoint


def test_credential_revocation_is_bound_to_exact_parent_client():
    source = ROUTE_PATH.read_text(encoding="utf-8")
    assert "TTLAPIClientCredentialV2.api_client_id == api_client_id" in source
    assert "TTLAPIClientCredentialV2.credential_id == credential_id" in source


def test_lifecycle_sql_is_security_definer_and_runtime_only():
    source = SQL_PATH.read_text(encoding="utf-8")
    assert "SECURITY DEFINER" in source
    assert "SET search_path TO pg_catalog, public" in source
    assert "session_user <> 'ttl_app_runtime'" in source
    assert "p_target_status IS NULL OR p_target_status NOT IN" in source
    assert "REVOKE ALL ON FUNCTION" in source
    assert "FROM PUBLIC" in source
    assert "TO ttl_app_runtime" in source


def test_revoking_client_revokes_active_credentials_in_the_same_transaction():
    source = SQL_PATH.read_text(encoding="utf-8")
    assert "credential_status = 'active'" in source
    assert "credential_status = 'revoked'" in source
    assert "revocation_source', 'api_client_lifecycle'" in source
    assert "INSERT INTO public.ttl_api_client_credential_events_v2" in source


def test_database_lifecycle_function_checks_verified_context_and_active_membership():
    source = SQL_PATH.read_text(encoding="utf-8")
    assert "current_setting('ttl.workspace_id', true)" in source
    assert "current_setting('ttl.user_id', true)" in source
    assert "wm.membership_status = 'active'" in source


def test_transition_function_returns_the_new_status_not_the_locked_pre_transition_row():
    source = SQL_PATH.read_text(encoding="utf-8")
    assert "RETURN QUERY SELECT p_api_client_id, previous_status, p_target_status, true;" in source


def test_transition_matrix_is_terminal_after_revocation():
    source = SQL_PATH.read_text(encoding="utf-8")
    assert "v_client.client_status = 'pending' AND p_target_status IN ('active','revoked')" in source
    assert "v_client.client_status = 'active' AND p_target_status IN ('suspended','revoked')" in source
    assert "v_client.client_status = 'suspended' AND p_target_status IN ('active','revoked')" in source
    assert "v_client.client_status = 'revoked'" not in source  # no transition out of revoked is registered


def test_package_contains_no_quota_reservation_or_commit_calls():
    route = ROUTE_PATH.read_text(encoding="utf-8")
    service = SERVICE_PATH.read_text(encoding="utf-8")
    forbidden = ("reserve_quota", "commit_quota_reservation", "quota.api_requests.monthly", "quota.external_requests.monthly")
    assert all(item not in route for item in forbidden)
    assert all(item not in service for item in forbidden)


def test_sql_apply_is_additive_and_contains_no_destructive_schema_operations():
    source = SQL_PATH.read_text(encoding="utf-8").lower()
    assert "create function public.ttl_b207_transition_api_client_v2" in source
    assert "drop table" not in source
    assert "truncate table" not in source
    assert "delete from public.ttl_api_clients_v2" not in source
    assert "delete from public.ttl_api_client_credentials_v2" not in source
