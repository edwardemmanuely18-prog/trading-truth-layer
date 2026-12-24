from __future__ import annotations

import pytest
from types import SimpleNamespace

from app.core.rls_context import (
    RLS_CONTEXT_INFO_KEY,
    attach_verified_public_verification_rls_context,
    attach_verified_workspace_rls_context,
    apply_rls_context_after_begin,
    context_values,
    set_verified_provider_connector_rls_context,
)

CERTIFICATE_ID = "TVS2-0123456789abcdef0123456789abcdef"


class FakeSession:
    def __init__(self, values=None):
        self.info = {RLS_CONTEXT_INFO_KEY: dict(values or {})} if values is not None else {}


class FakeRlsSession(FakeSession):
    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))


CONNECTOR_ID = "f2e6f8d2-8e63-4a5c-bb7f-7cc9f7f5f0aa"


def _public_context():
    return {
        "user_id": "",
        "workspace_id": "",
        "public_verification_workspace_id": "41",
        "public_verification_claim_id": "72",
        "public_verification_version_number": "3",
        "public_verification_certificate_id": CERTIFICATE_ID,
    }


def test_public_capability_attaches_only_exact_public_proof_fields_to_target_session():
    source = FakeSession(_public_context())
    target = FakeSession()

    values = attach_verified_public_verification_rls_context(
        source, target, certificate_id=CERTIFICATE_ID
    )

    assert values["public_verification_workspace_id"] == "41"
    assert values["public_verification_claim_id"] == "72"
    assert values["public_verification_version_number"] == "3"
    assert values["public_verification_certificate_id"] == CERTIFICATE_ID
    assert values["user_id"] == ""
    assert values["workspace_id"] == ""
    assert values["api_client_id"] == ""
    assert context_values(target) == values


def test_public_capability_rejects_certificate_mismatch_and_incomplete_source():
    source = FakeSession(_public_context())
    with pytest.raises(RuntimeError, match="CERTIFICATE_MISMATCH"):
        attach_verified_public_verification_rls_context(
            source, FakeSession(), certificate_id="TVS2-ffffffffffffffffffffffffffffffff"
        )

    incomplete = _public_context()
    incomplete["public_verification_claim_id"] = ""
    with pytest.raises(RuntimeError, match="CONTEXT_REQUIRED"):
        attach_verified_public_verification_rls_context(
            FakeSession(incomplete), FakeSession(), certificate_id=CERTIFICATE_ID
        )


def test_public_capability_rejects_mixed_internal_user_context_and_conflicting_target():
    mixed_source = _public_context()
    mixed_source["user_id"] = "29"
    with pytest.raises(RuntimeError, match="MUST_BE_EXCLUSIVE"):
        attach_verified_public_verification_rls_context(
            FakeSession(mixed_source), FakeSession(), certificate_id=CERTIFICATE_ID
        )

    target = FakeSession({"user_id": "29", "workspace_id": "41"})
    with pytest.raises(RuntimeError, match="CONFLICT_WITH_VERIFIED_PUBLIC_VERIFICATION_TRANSFER"):
        attach_verified_public_verification_rls_context(
            FakeSession(_public_context()), target, certificate_id=CERTIFICATE_ID
        )


def test_workspace_context_attaches_only_the_exact_verified_user_and_workspace():
    source = FakeSession({"user_id": "29", "workspace_id": "41"})
    target = FakeSession()

    values = attach_verified_workspace_rls_context(source, target, workspace_id=41)

    assert values["user_id"] == "29"
    assert values["workspace_id"] == "41"
    assert values["public_verification_certificate_id"] == ""
    assert values["api_client_id"] == ""
    assert context_values(target) == values


def test_workspace_context_rejects_mismatch_api_client_and_conflicting_target():
    source = FakeSession({"user_id": "29", "workspace_id": "41"})
    with pytest.raises(RuntimeError, match="WORKSPACE_RLS_CONTEXT_MISMATCH"):
        attach_verified_workspace_rls_context(source, FakeSession(), workspace_id=42)

    api_client_source = FakeSession({
        "user_id": "29",
        "workspace_id": "41",
        "api_client_id": "8f0f8b7d-3b03-4a5e-8db3-92b69e11a60a",
    })
    with pytest.raises(RuntimeError, match="MUST_NOT_CARRY_API_CLIENT_IDENTITY"):
        attach_verified_workspace_rls_context(api_client_source, FakeSession(), workspace_id=41)

    target = FakeSession({"user_id": "30", "workspace_id": "41"})
    with pytest.raises(RuntimeError, match="CONFLICT_WITH_VERIFIED_WORKSPACE_TRANSFER"):
        attach_verified_workspace_rls_context(source, target, workspace_id=41)


class FakeConnection:
    dialect = SimpleNamespace(name="postgresql")

    def __init__(self):
        self.statement = None
        self.parameters = None

    def execute(self, statement, parameters):
        self.statement = str(statement)
        self.parameters = dict(parameters)


def test_after_begin_listener_applies_attached_workspace_scope_transaction_locally():
    source = FakeSession({"user_id": "29", "workspace_id": "41"})
    target = FakeSession()
    attach_verified_workspace_rls_context(source, target, workspace_id=41)
    connection = FakeConnection()

    apply_rls_context_after_begin(target, SimpleNamespace(parent=None), connection)

    assert "set_config('ttl.user_id'" in connection.statement
    assert connection.parameters["user_id"] == "29"
    assert connection.parameters["workspace_id"] == "41"
    assert connection.parameters["public_verification_certificate_id"] == ""


def test_after_begin_listener_applies_attached_public_proof_scope_without_user_context():
    source = FakeSession(_public_context())
    target = FakeSession()
    attach_verified_public_verification_rls_context(
        source, target, certificate_id=CERTIFICATE_ID
    )
    connection = FakeConnection()

    apply_rls_context_after_begin(target, SimpleNamespace(parent=None), connection)

    assert connection.parameters["public_verification_workspace_id"] == "41"
    assert connection.parameters["public_verification_certificate_id"] == CERTIFICATE_ID
    assert connection.parameters["user_id"] == ""
    assert connection.parameters["workspace_id"] == ""


def test_workspace_transfer_rejects_malformed_source_ids():
    source = FakeSession({"user_id": "not-an-id", "workspace_id": "41"})
    with pytest.raises(ValueError, match="user_id must be a positive integer"):
        attach_verified_workspace_rls_context(source, FakeSession(), workspace_id=41)

    source = FakeSession({"user_id": "29", "workspace_id": "041"})
    with pytest.raises(RuntimeError, match="VERIFIED_WORKSPACE_RLS_CONTEXT_MISMATCH"):
        attach_verified_workspace_rls_context(source, FakeSession(), workspace_id=41)



def test_verified_connector_scope_attaches_only_database_verified_workspace_and_connector():
    session = FakeRlsSession()

    values = set_verified_provider_connector_rls_context(
        session,
        workspace_id=41,
        connector_id=CONNECTOR_ID,
    )

    assert values["user_id"] == ""
    assert values["workspace_id"] == "41"
    assert values["provider_connector_id"] == CONNECTOR_ID
    assert values["api_client_id"] == ""
    assert values["api_client_credential_hash"] == ""
    assert context_values(session) == values


def test_verified_connector_scope_rejects_human_or_conflicting_workspace_identity():
    human_session = FakeRlsSession({"user_id": "29", "workspace_id": "41"})
    with pytest.raises(RuntimeError, match="EXCLUSIVE_CONNECTOR_CONTEXT"):
        set_verified_provider_connector_rls_context(
            human_session,
            workspace_id=41,
            connector_id=CONNECTOR_ID,
        )

    wrong_workspace = FakeRlsSession({"workspace_id": "42"})
    with pytest.raises(RuntimeError, match="WORKSPACE_CONTEXT_MISMATCH"):
        set_verified_provider_connector_rls_context(
            wrong_workspace,
            workspace_id=41,
            connector_id=CONNECTOR_ID,
        )

    wrong_connector = FakeRlsSession({
        "workspace_id": "41",
        "provider_connector_id": "a0b4f49e-7d0c-4c44-9f52-6c7c1b112233",
    })
    with pytest.raises(RuntimeError, match="IDENTITY_CONTEXT_MISMATCH"):
        set_verified_provider_connector_rls_context(
            wrong_connector,
            workspace_id=41,
            connector_id=CONNECTOR_ID,
        )


def test_verified_connector_scope_rejects_invalid_identity_values():
    session = FakeRlsSession()
    with pytest.raises(ValueError, match="provider_connector_id must be a canonical UUID"):
        set_verified_provider_connector_rls_context(
            session,
            workspace_id=41,
            connector_id="not-a-uuid",
        )
