from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.db import Base
from app.models.evidence_registry import EvidenceRegistryModel
from app.models.provider_connection import ProviderConnectionModel
from app.models.provider_enrollment import (
    ProviderAuthorizationModel,
    ProviderConnectionAccountBindingModel,
)
from app.services.claim_operations_v2.evidence_eligibility import EvidenceEligibilityService
from app.services.claim_operations_v2.models import (
    ClaimScope,
    ScopeBoundary,
    ScopeBoundaryType,
    ScopeInclusionMode,
)
from app.services.institutional_source_topology.persistence import (
    WorkspaceAccountModel,
    WorkspaceAccountSourceBindingModel,
)
from app.services.provider_connections import validation_evidence as projection


WORKSPACE_ID = 2
CONNECTION_ID = "2:cTrader:cTrader Demo"
WORKSPACE_ACCOUNT_ID = "acct:1eb57993a7a5cbe25b2afd5ed2e09df6"
AUTHORIZATION_ID = "933cf713-d7b3-4f7b-b991-259722e8bbd5"
ACCOUNT_ID = "48298956"
AUTHORIZATION_START = datetime(2026, 12, 28, 7, 53, 44, tzinfo=timezone.utc)
AUTHORIZATION_END = datetime(2027, 1, 27, 17, 53, 44, tzinfo=timezone.utc)


def _database():
    engine = create_engine("sqlite:///:memory:")
    for model in (
        ProviderConnectionModel,
        ProviderAuthorizationModel,
        ProviderConnectionAccountBindingModel,
        WorkspaceAccountModel,
        WorkspaceAccountSourceBindingModel,
        EvidenceRegistryModel,
    ):
        model.__table__.create(engine, checkfirst=True)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    return engine, factory()


def _seed_canonical_connection(db, *, workspace_id: int = WORKSPACE_ID):
    db.add(
        ProviderConnectionModel(
            id=CONNECTION_ID,
            workspace_id=workspace_id,
            connection_name="cTrader Demo",
            provider="cTrader",
            engine="desktop_trading_engine",
            environment="demo",
            configuration={"provider_source_context_id": "psc:test-ctrader"},
            status="connected",
            health="healthy",
            verified=True,
            connected=True,
            statistics={},
            created_at=datetime(2026, 12, 28, tzinfo=timezone.utc),
            updated_at=datetime(2026, 12, 29, tzinfo=timezone.utc),
        )
    )
    db.add(
        ProviderAuthorizationModel(
            id=AUTHORIZATION_ID,
            workspace_id=workspace_id,
            enrollment_id="enrollment-ctrader-2",
            provider_key="ctrader",
            scopes=["accounts"],
            authorization_context_json={
                "authorized_at": AUTHORIZATION_START.isoformat(),
                "access_token_expires_at": AUTHORIZATION_END.isoformat(),
            },
            status="authorized",
            authorized_at=AUTHORIZATION_START,
            expires_at=AUTHORIZATION_END,
            revoked_at=None,
            created_at=AUTHORIZATION_START,
            updated_at=AUTHORIZATION_START,
        )
    )
    db.add(
        ProviderConnectionAccountBindingModel(
            id="binding-ctrader-2",
            workspace_id=workspace_id,
            provider_connection_id=CONNECTION_ID,
            enrollment_id="enrollment-ctrader-2",
            authorization_id=AUTHORIZATION_ID,
            connector_id=None,
            snapshot_id="snapshot-ctrader-2",
            account_ref="account-ref-ctrader-2",
            account_identity_ciphertext=None,
            account_projection_json={
                "account_id": ACCOUNT_ID,
                "provider_account_id": ACCOUNT_ID,
                "account_name": "5882506",
            },
            approved_by_user_id=4,
            approved_at=AUTHORIZATION_START,
            created_at=AUTHORIZATION_START,
        )
    )
    db.add(
        WorkspaceAccountModel(
            workspace_account_id=WORKSPACE_ACCOUNT_ID,
            workspace_id=workspace_id,
            account_key=f"{workspace_id}|ctrader|demo|{ACCOUNT_ID}",
            provider_id="ctrader",
            provider_name="cTrader",
            platform="cTrader Demo",
            environment="demo",
            provider_account_id=ACCOUNT_ID,
            account_name="5882506",
            account_type="demo",
            currency="USD",
            identity_state="VERIFIED",
            first_seen_at=AUTHORIZATION_START,
            last_seen_at=AUTHORIZATION_START,
            metadata_json={},
            created_at=AUTHORIZATION_START,
            updated_at=AUTHORIZATION_START,
        )
    )
    db.add(
        WorkspaceAccountSourceBindingModel(
            binding_id="source-binding-ctrader-2",
            workspace_id=workspace_id,
            workspace_account_id=WORKSPACE_ACCOUNT_ID,
            source_type="PROVIDER_CONNECTION",
            source_id=CONNECTION_ID,
            provider_connection_id=CONNECTION_ID,
            psc_id="psc:test-ctrader",
            state="ACTIVE",
            first_observed_at=AUTHORIZATION_START,
            last_observed_at=AUTHORIZATION_START,
            metadata_json={},
        )
    )
    db.flush()


def test_provider_validation_projects_credential_free_authentication_to_exact_workspace_account(monkeypatch):
    engine, db = _database()
    saved = []
    try:
        _seed_canonical_connection(db)
        monkeypatch.setattr(
            projection.provider_source_context_service,
            "get_connection_binding",
            lambda **kwargs: {"psc_id": "psc:test-ctrader"},
        )

        def capture_save(record, **kwargs):
            saved.append((record, kwargs))

        monkeypatch.setattr(projection.database_evidence_registry_persistence, "save", capture_save)
        result = projection.register_successful_provider_connection_validation(
            db,
            workspace_id=WORKSPACE_ID,
            connection_id=CONNECTION_ID,
            validation_result={
                "verified": True,
                "account_ids": [ACCOUNT_ID],
                "verification_scope": "provider_connection",
                "checks": [{"name": "oauth_token_refresh", "passed": True}],
                "snapshot": {
                    "account": {
                        "account_id": ACCOUNT_ID,
                        "provider_account_id": ACCOUNT_ID,
                        "account_name": "5882506",
                        "currency": "USD",
                    }
                },
            },
        )

        assert result["status"] == "registered"
        assert result["record_count"] == 1
        assert len(saved) == 1
        record, kwargs = saved[0]
        metadata = record.metadata
        canonical = kwargs["canonical_payload"]

        assert record.evidence_type == "AUTHENTICATION"
        assert record.workspace_id == WORKSPACE_ID
        assert metadata["workspace_account_id"] == WORKSPACE_ACCOUNT_ID
        assert metadata["account_id"] == ACCOUNT_ID
        assert metadata["provider_account_id"] == ACCOUNT_ID
        assert metadata["authenticated"] is True
        assert metadata["authentication_method"] == "provider_connection_validation"
        assert metadata["provider_authorization_id"] == AUTHORIZATION_ID
        assert metadata["provider_authorization_valid_from"] == AUTHORIZATION_START.isoformat()
        assert metadata["provider_authorization_valid_until"] == AUTHORIZATION_END.isoformat()
        assert metadata["timestamp"] == AUTHORIZATION_START.isoformat()
        assert metadata["validation_observed_at"] != metadata["timestamp"]
        assert metadata["token_present"] is True
        assert metadata["credential_material_exposed"] is False
        assert "access_token" not in repr(metadata).lower()
        assert "refresh_token" not in repr(metadata).lower()
        assert canonical["identity"]["workspace_account_id"] == WORKSPACE_ACCOUNT_ID
        assert canonical["timing"]["timestamp"] == AUTHORIZATION_START.isoformat()
        assert canonical["timing"]["validity_period_start"] == AUTHORIZATION_START.isoformat()
        assert canonical["timing"]["validity_period_end"] == AUTHORIZATION_END.isoformat()
        assert kwargs["provenance_payload"]["workspace_account_id"] == WORKSPACE_ACCOUNT_ID
        assert kwargs["db_session"] is db

        scope = ClaimScope(
            period_start="2026-12-25",
            period_end="2026-12-31",
            account_ids=(ACCOUNT_ID,),
            boundaries=(
                ScopeBoundary(
                    boundary_type=ScopeBoundaryType.ACCOUNT,
                    values=(WORKSPACE_ACCOUNT_ID,),
                    mode=ScopeInclusionMode.INCLUDE,
                    required=True,
                ),
            ),
        )
        eligibility = object.__new__(EvidenceEligibilityService)
        assert eligibility._scope_exclusion_reason(
            {
                **metadata,
                "registered_at": record.registered_at.isoformat(),
            },
            scope,
        ) is None
    finally:
        db.close()
        engine.dispose()


def test_provider_validation_fails_closed_without_exact_verified_workspace_account_binding(monkeypatch):
    engine, db = _database()
    saved = []
    try:
        _seed_canonical_connection(db)
        db.query(WorkspaceAccountSourceBindingModel).delete()
        db.flush()
        monkeypatch.setattr(
            projection.provider_source_context_service,
            "get_connection_binding",
            lambda **kwargs: {"psc_id": "psc:test-ctrader"},
        )
        monkeypatch.setattr(
            projection.database_evidence_registry_persistence,
            "save",
            lambda record, **kwargs: saved.append(record),
        )

        with pytest.raises(ValueError, match="exactly one active, VERIFIED"):
            projection.register_successful_provider_connection_validation(
                db,
                workspace_id=WORKSPACE_ID,
                connection_id=CONNECTION_ID,
                validation_result={
                    "verified": True,
                    "account_ids": [ACCOUNT_ID],
                    "snapshot": {"account": {"account_id": ACCOUNT_ID}},
                },
            )

        assert saved == []
    finally:
        db.close()
        engine.dispose()


def test_account_binding_from_another_workspace_cannot_resolve_workspace_two(monkeypatch):
    engine, db = _database()
    try:
        _seed_canonical_connection(db, workspace_id=3)
        db.flush()
        with pytest.raises(ValueError, match="exactly one active, VERIFIED"):
            projection._resolve_verified_workspace_account_id(
                db,
                workspace_id=2,
                connection_id=CONNECTION_ID,
                provider_key="ctrader",
                environment="demo",
                provider_account_id=ACCOUNT_ID,
            )
    finally:
        db.close()
        engine.dispose()


def test_wrong_provider_environment_or_native_account_does_not_resolve_canonical_account():
    engine, db = _database()
    try:
        _seed_canonical_connection(db)
        with pytest.raises(ValueError, match="exactly one active, VERIFIED"):
            projection._resolve_verified_workspace_account_id(
                db,
                workspace_id=WORKSPACE_ID,
                connection_id=CONNECTION_ID,
                provider_key="ctrader",
                environment="live",
                provider_account_id=ACCOUNT_ID,
            )
        with pytest.raises(ValueError, match="exactly one active, VERIFIED"):
            projection._resolve_verified_workspace_account_id(
                db,
                workspace_id=WORKSPACE_ID,
                connection_id=CONNECTION_ID,
                provider_key="ctrader",
                environment="demo",
                provider_account_id="99999999",
            )
    finally:
        db.close()
        engine.dispose()
