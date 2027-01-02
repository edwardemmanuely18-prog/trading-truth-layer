from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.evidence_registry import EvidenceRegistryModel
from app.models.provider_connection import ProviderConnectionModel
from app.models.provider_enrollment import (
    ProviderAuthorizationModel,
    ProviderConnectionAccountBindingModel,
)
from app.services.institutional_source_topology.persistence import (
    WorkspaceAccountModel,
    WorkspaceAccountSourceBindingModel,
)
from app.services.provider_connections import validation_evidence


WORKSPACE_ID = 2
CONNECTION_ID = "2:cTrader:cTrader Demo"
ENROLLMENT_ID = "enrollment-ctrader-2"
AUTHORIZATION_ID = "authorization-ctrader-2"
PROVIDER_ACCOUNT_ID = "48298956"
WORKSPACE_ACCOUNT_ID = "acct:1eb57993a7a5cbe25b2afd5ed2e09df6"


def _utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@pytest.fixture()
def projection_context(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    tables = (
        ProviderConnectionModel.__table__,
        ProviderAuthorizationModel.__table__,
        ProviderConnectionAccountBindingModel.__table__,
        WorkspaceAccountModel.__table__,
        WorkspaceAccountSourceBindingModel.__table__,
        EvidenceRegistryModel.__table__,
    )
    for table in tables:
        table.create(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = factory()

    created_at = _utc("2026-12-28T07:00:00Z")
    connection = ProviderConnectionModel(
        id=CONNECTION_ID,
        workspace_id=WORKSPACE_ID,
        connection_name="cTrader Demo",
        provider="cTrader",
        engine="desktop_trading_engine",
        environment="demo",
        configuration={"provider_source_context_id": "psc:ctrader-demo"},
        status="connected",
        health="healthy",
        verified=True,
        connected=True,
        statistics={},
        created_at=created_at.replace(tzinfo=None),
        updated_at=created_at.replace(tzinfo=None),
    )
    authorization = ProviderAuthorizationModel(
        id=AUTHORIZATION_ID,
        workspace_id=WORKSPACE_ID,
        enrollment_id=ENROLLMENT_ID,
        provider_key="ctrader",
        scopes=["accounts"],
        authorization_context_json={
            "authorized_at": "2026-12-28T07:53:44.726Z",
            "access_token_expires_at": "2027-01-27T17:53:44.424382Z",
        },
        status="authorized",
        authorized_at=created_at,
        expires_at=_utc("2027-01-27T17:53:44Z"),
        revoked_at=None,
        created_at=created_at,
        updated_at=created_at,
    )
    binding = ProviderConnectionAccountBindingModel(
        id="provider-account-binding",
        workspace_id=WORKSPACE_ID,
        provider_connection_id=CONNECTION_ID,
        enrollment_id=ENROLLMENT_ID,
        authorization_id=AUTHORIZATION_ID,
        connector_id=None,
        snapshot_id="ctrader-account-snapshot",
        account_ref="account-ref",
        account_identity_ciphertext=None,
        account_projection_json={"provider_account_id": PROVIDER_ACCOUNT_ID},
        approved_by_user_id=4,
        approved_at=created_at,
        created_at=created_at,
    )
    account = WorkspaceAccountModel(
        workspace_account_id=WORKSPACE_ACCOUNT_ID,
        workspace_id=WORKSPACE_ID,
        account_key="2|ctrader|demo|48298956",
        provider_id="ctrader",
        provider_name="cTrader",
        platform="cTrader Demo",
        environment="demo",
        provider_account_id=PROVIDER_ACCOUNT_ID,
        identity_state="VERIFIED",
        first_seen_at=created_at,
        last_seen_at=created_at,
        metadata_json={},
        created_at=created_at,
        updated_at=created_at,
    )
    account_source_binding = WorkspaceAccountSourceBindingModel(
        binding_id="account-source-binding",
        workspace_id=WORKSPACE_ID,
        workspace_account_id=WORKSPACE_ACCOUNT_ID,
        source_type="PROVIDER_CONNECTION",
        source_id=CONNECTION_ID,
        provider_connection_id=CONNECTION_ID,
        psc_id="psc:ctrader-demo",
        state="ACTIVE",
        first_observed_at=created_at,
        last_observed_at=created_at,
        metadata_json={},
    )
    db.add_all([connection, authorization, binding, account, account_source_binding])
    db.commit()

    persisted = []
    def save(record, **kwargs):
        persisted.append((record, kwargs))

    monkeypatch.setattr(
        validation_evidence.database_evidence_registry_persistence,
        "save",
        save,
    )
    monkeypatch.setattr(
        validation_evidence.provider_source_context_service,
        "get_connection_binding",
        lambda **kwargs: {"psc_id": "psc:ctrader-demo"},
    )

    yield db, persisted

    db.close()
    engine.dispose()


def _successful_validation():
    return {
        "verified": True,
        "connected": True,
        "authenticated": True,
        "account_ids": [PROVIDER_ACCOUNT_ID],
        "checks": [{"name": "runtime_authentication", "passed": True}],
        "snapshot": {
            "account": {
                "account_id": PROVIDER_ACCOUNT_ID,
                "account_name": "cTrader Demo",
                "provider": "cTrader",
                "environment": "demo",
            }
        },
    }


def test_successful_provider_validation_projects_claim_scoped_authentication_evidence(
    projection_context,
):
    db, persisted = projection_context

    result = validation_evidence.register_successful_provider_connection_validation(
        db,
        workspace_id=WORKSPACE_ID,
        connection_id=CONNECTION_ID,
        validation_result=_successful_validation(),
    )

    assert result["status"] == "registered"
    assert result["evidence_type"] == "AUTHENTICATION"
    assert result["record_count"] == 1
    assert len(persisted) == 1

    record, kwargs = persisted[0]
    metadata = record.metadata
    assert record.workspace_id == WORKSPACE_ID
    assert record.evidence_type == "AUTHENTICATION"
    assert metadata["workspace_account_id"] == WORKSPACE_ACCOUNT_ID
    assert metadata["account_id"] == PROVIDER_ACCOUNT_ID
    assert metadata["provider_account_id"] == PROVIDER_ACCOUNT_ID
    assert metadata["source_engine"] == "DESKTOP_TRADING_ENGINE"
    assert metadata["origin"] == "ACQUISITION"
    assert metadata["authentication_id"]
    assert metadata["authentication_method"] == "provider_connection_validation"
    assert metadata["authenticated"] is True
    assert metadata["permissions"] == ["accounts"]
    assert metadata["validity_period_start"] == "2026-12-28T07:53:44.726000+00:00"
    assert metadata["validity_period_end"] == "2027-01-27T17:53:44.424382+00:00"
    assert metadata["effective_at"] == metadata["validity_period_start"]
    assert metadata["validation_observed_at"] != metadata["effective_at"]
    assert metadata["api_key_present"] is False
    assert metadata["certificate_present"] is False
    assert metadata["token_present"] is True
    assert metadata["credential_material_exposed"] is False
    assert kwargs["canonical_payload"]["identity"]["workspace_account_id"] == WORKSPACE_ACCOUNT_ID
    assert kwargs["canonical_payload"]["timing"]["validity_period_start"] == metadata["validity_period_start"]
    assert WORKSPACE_ACCOUNT_ID in result["evidence_ids"][0]


def test_provider_validation_fails_closed_without_an_active_canonical_account_binding(
    projection_context,
):
    db, persisted = projection_context
    binding = (
        db.query(WorkspaceAccountSourceBindingModel)
        .filter_by(binding_id="account-source-binding")
        .one()
    )
    binding.state = "INACTIVE"
    db.commit()

    with pytest.raises(ValueError, match="exactly one active, VERIFIED"):
        validation_evidence.register_successful_provider_connection_validation(
            db,
            workspace_id=WORKSPACE_ID,
            connection_id=CONNECTION_ID,
            validation_result=_successful_validation(),
        )

    assert persisted == []


def test_provider_validation_rejects_a_native_account_that_does_not_match_the_canonical_account(
    projection_context,
):
    db, persisted = projection_context
    result = _successful_validation()
    result["account_ids"] = ["99999999"]
    result["snapshot"]["account"]["account_id"] = "99999999"

    with pytest.raises(ValueError, match="exactly one active, VERIFIED"):
        validation_evidence.register_successful_provider_connection_validation(
            db,
            workspace_id=WORKSPACE_ID,
            connection_id=CONNECTION_ID,
            validation_result=result,
        )

    assert persisted == []


def test_provider_validation_never_uses_an_account_from_another_workspace(
    projection_context,
):
    db, persisted = projection_context

    with pytest.raises(ValueError, match="not found in the authorized workspace"):
        validation_evidence.register_successful_provider_connection_validation(
            db,
            workspace_id=WORKSPACE_ID + 1,
            connection_id=CONNECTION_ID,
            validation_result=_successful_validation(),
        )

    assert persisted == []
