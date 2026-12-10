from __future__ import annotations

from types import SimpleNamespace
import pytest

from app.core.rls_context import (
    context_values,
    set_rls_api_client_credential_context,
    set_rls_api_client_workspace_context,
)
from app.services.api_clients_v2.credentials import (
    API_KEY_PREFIX,
    APIClientCredentialError,
    credential_sha256,
)
from app.services.api_clients_v2.operation_registry import (
    EXTERNAL_API_OPERATION_REGISTRY,
    ExternalAPIOperation,
    get_external_api_operation,
)
from app.services.authorization_v2.contracts import PrincipalKind, ResourceKind
from app.models.api_client_credentials_v2 import (
    TTLAPIClientCredentialEventV2,
    TTLAPIClientCredentialV2,
)


class _SQLiteSession:
    def __init__(self) -> None:
        self.info: dict[str, object] = {}

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))


def test_api_client_credential_hash_is_sha256_of_high_entropy_bearer_value():
    token = API_KEY_PREFIX + "A" * 43
    digest = credential_sha256(token)
    assert len(digest) == 64
    assert all(character in "0123456789abcdef" for character in digest)
    assert digest == credential_sha256(token)
    assert digest != credential_sha256(API_KEY_PREFIX + "B" * 43)


def test_api_client_credential_hash_rejects_wrong_prefix_and_short_values():
    with pytest.raises(APIClientCredentialError):
        credential_sha256("Bearer not-a-ttl-key")
    with pytest.raises(APIClientCredentialError):
        credential_sha256(API_KEY_PREFIX + "short")


def test_api_client_credential_bootstrap_scope_has_no_user_or_workspace_identity():
    session = _SQLiteSession()
    digest = "a" * 64
    set_rls_api_client_credential_context(session, digest)
    values = context_values(session)
    assert values["api_client_credential_hash"] == digest
    assert values["user_id"] == ""
    assert values["workspace_id"] == ""


def test_api_client_workspace_promotion_clears_credential_hash_and_keeps_user_null():
    session = _SQLiteSession()
    set_rls_api_client_credential_context(session, "b" * 64)
    set_rls_api_client_workspace_context(session, 57)
    values = context_values(session)
    assert values["workspace_id"] == "57"
    assert values["user_id"] == ""
    assert values["api_client_credential_hash"] == ""


def test_api_client_principal_and_operation_resource_are_distinct_v2_kinds():
    assert PrincipalKind.API_CLIENT.value == "api_client"
    assert ResourceKind.API_OPERATION.value == "api_operation"


def test_approved_iec_general_acquisition_operation_is_registered_and_other_operations_fail_closed():
    operation = get_external_api_operation("iec.general_acquisition.create")
    assert operation.http_method == "POST"
    assert operation.route_path == (
        "/api/external/v2/workspaces/{workspace_id}/iec/profiles/{profile_id}/"
        "institutional-sources/{system_connection_id}/general-acquisitions"
    )
    assert operation.capability == "evidence.acquisition.manage"
    assert operation.billable_api_request is True
    with pytest.raises(KeyError, match="not approved"):
        get_external_api_operation("evidence.acquisition.submit")


def test_get_operation_requires_explicit_billability_decision():
    with pytest.raises(ValueError, match="billability must be explicitly approved"):
        ExternalAPIOperation(
            operation_key="evidence.records.read",
            http_method="GET",
            route_path="/api/external/v2/workspaces/{workspace_id}/evidence",
            capability="evidence.acquisition.read",
            billable_api_request=None,
        )


def test_workspace_operation_requires_workspace_path_binding():
    with pytest.raises(ValueError, match="workspace-scoped"):
        ExternalAPIOperation(
            operation_key="evidence.records.read",
            http_method="POST",
            route_path="/api/external/v2/evidence",
            capability="evidence.acquisition.read",
            billable_api_request=True,
        )


def test_external_operation_must_use_dedicated_v2_api_namespace():
    with pytest.raises(ValueError, match="dedicated V2 namespace"):
        ExternalAPIOperation(
            operation_key="evidence.records.read",
            http_method="GET",
            route_path="/api/workspaces/{workspace_id}/evidence",
            capability="evidence.acquisition.read",
            billable_api_request=False,
        )


def test_external_operation_rejects_non_boolean_billability():
    with pytest.raises(ValueError, match="as a boolean"):
        ExternalAPIOperation(
            operation_key="evidence.records.read",
            http_method="GET",
            route_path="/api/external/v2/workspaces/{workspace_id}/evidence",
            capability="evidence.acquisition.read",
            billable_api_request="true",
        )


def test_external_operation_rejects_protocol_probe_method():
    with pytest.raises(ValueError, match="approved external API method"):
        ExternalAPIOperation(
            operation_key="evidence.options",
            http_method="OPTIONS",
            route_path="/api/external/v2/workspaces/{workspace_id}/evidence",
            capability="evidence.acquisition.read",
            billable_api_request=False,
        )


def test_credential_orm_uses_hash_verifier_and_workspace_scoped_foreign_keys():
    credential = TTLAPIClientCredentialV2.__table__
    events = TTLAPIClientCredentialEventV2.__table__
    assert "credential_hash" in credential.c
    assert "plaintext_credential" not in credential.c
    assert "credential_prefix" in credential.c
    assert any(
        {element.parent.name for element in constraint.elements}
        == {"workspace_id", "api_client_id"}
        for constraint in credential.foreign_key_constraints
    )
    assert any(
        {element.parent.name for element in constraint.elements}
        == {"workspace_id", "credential_id"}
        for constraint in events.foreign_key_constraints
    )
