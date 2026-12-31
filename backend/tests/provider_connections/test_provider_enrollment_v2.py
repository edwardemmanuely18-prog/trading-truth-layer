from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import Query, Session, sessionmaker

from app.core.config import settings
from app.core.db import Base
from app.models.evidence_registry import EvidenceRegistryModel
from app.services.provider_source_context.models.persistence import ProviderSourceConnectionBindingModel
from app.models.provider_enrollment import (
    ProviderEnrollmentModel,
    ProviderAuthorizationModel,
    ProviderConnectorModel,
    ProviderAccountDiscoverySnapshotModel,
    ProviderConnectionAccountBindingModel,
    ProviderConnectorCommandModel,
)
from app.services.provider_connections.credential_references import (
    CredentialReferenceError,
    open_provider_enrollment_credentials,
    seal_provider_enrollment_credentials,
    seal_provider_account_identity,
)
from app.services.provider_connections.enrollment_v2 import (
    PROVIDER_ENROLLMENT_CATALOG,
    ProviderEnrollmentError,
    ProviderEnrollmentService,
)
from app.services.provider_connections import service as provider_connections_service_module
from app.services.provider_connections.service import ProviderConnectionsService
from app.services.provider_connections.registry import ConnectionRegistry
from app.services.provider_connections.persistence.memory import MemoryConnectionPersistence
from app.services.provider_connections.ctrader_token_lifecycle import open_token_bundle
import app.services.provider_connections.ctrader_enrollment as ctrader_enrollment_module
import app.services.provider_connections.native_connector_enrollment as native_connector_enrollment_module
from app.services.provider_connections.native_connector_enrollment import _native_raw_evidence


ENROLLMENT_TABLES = [
    EvidenceRegistryModel.__table__,
    ProviderEnrollmentModel.__table__,
    ProviderAuthorizationModel.__table__,
    ProviderConnectorModel.__table__,
    ProviderAccountDiscoverySnapshotModel.__table__,
    ProviderConnectionAccountBindingModel.__table__,
    ProviderConnectorCommandModel.__table__,
    ProviderSourceConnectionBindingModel.__table__,
]


@pytest.fixture
def enrollment_context(monkeypatch):
    monkeypatch.setenv(
        "TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY",
        Fernet.generate_key().decode("ascii"),
    )
    monkeypatch.setattr(
        settings,
        "PROVIDER_ENROLLMENT_REFERENCE_KEY",
        SecretStr("test-provider-enrollment-reference-key-32-bytes"),
    )
    monkeypatch.setitem(
        PROVIDER_ENROLLMENT_CATALOG,
        "test_oauth",
        {
            "label": "Test OAuth",
            "authorization_method": "oauth",
            "availability": "available",
            "connector_required": False,
            "notes": "Synthetic provider used only by service tests.",
        },
    )
    monkeypatch.setitem(
        PROVIDER_ENROLLMENT_CATALOG,
        "test_native",
        {
            "label": "Test Native",
            "authorization_method": "native_connector",
            "availability": "available",
            "connector_required": True,
            "notes": "Synthetic connector used only by service tests.",
        },
    )

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine, tables=ENROLLMENT_TABLES)
    factory = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)
    db = factory()
    service = ProviderEnrollmentService()
    try:
        yield service, db
    finally:
        db.close()
        engine.dispose()


def _create(service, db, **overrides):
    values = {
        "workspace_id": 41,
        "user_id": 72,
        "provider_key": "test_oauth",
        "connection_name": "Broker read-only",
        "environment": "demo",
        "synchronization_profile": "incremental",
        "evidence_categories": ["trades", "positions"],
        "idempotency_key": "enrollment-test-0001",
        "metadata": {"provider_region": "eu"},
    }
    values.update(overrides)
    return service.create_enrollment(db, **values)


def _authorize(service, db, enrollment_id, *, user_id=72, expires_at=None):
    return service.persist_authorization(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=user_id,
        access_token="synthetic-access-token-do-not-log",
        refresh_token="synthetic-refresh-token-do-not-log",
        scopes=["read", "offline_access"],
        provider_subject_ref_hash="a" * 64,
        expires_at=expires_at,
    )


def _prepare_mt5_native_connector_for_sync(service, db, monkeypatch):
    descriptor = dict(PROVIDER_ENROLLMENT_CATALOG["metatrader_5"])
    descriptor.update({
        "label": "MetaTrader 5",
        "authorization_method": "native_connector",
        "availability": "available",
        "connector_required": True,
    })
    monkeypatch.setitem(PROVIDER_ENROLLMENT_CATALOG, "metatrader_5", descriptor)
    created = _create(
        service,
        db,
        provider_key="metatrader_5",
        idempotency_key="mt5-incremental-setup-0001",
        connection_name="MT5 incremental test",
        metadata={"provider_region": "test"},
    )
    enrollment = (
        db.query(ProviderEnrollmentModel)
        .filter_by(workspace_id=41, id=created["enrollment_id"])
        .one()
    )
    account_ref = "e" * 64
    enrollment.status = "completed"
    enrollment.selected_account_ref = account_ref
    enrollment.selected_snapshot_id = "test-snapshot"
    enrollment.selected_snapshot_revision = "test-revision"

    private_key = Ed25519PrivateKey.generate()
    public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    attached = service.attach_connector(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        public_key=public_key_pem,
        software_name="TTL MT5 Connector",
        software_version="1.0.0",
        device_label="MT5 incremental test",
    )
    proof_message = base64.urlsafe_b64decode(
        attached["proof_message"] + "=" * (-len(attached["proof_message"]) % 4)
    )
    signature = base64.urlsafe_b64encode(private_key.sign(proof_message)).decode("ascii").rstrip("=")
    paired = service.pair_connector(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        challenge=attached["challenge"],
        signature=signature,
    )
    db.add(ProviderConnectionAccountBindingModel(
        id=str(uuid4()),
        workspace_id=41,
        provider_connection_id="41:MetaTrader 5:MT5 incremental test",
        enrollment_id=created["enrollment_id"],
        connector_id=attached["connector_id"],
        snapshot_id="test-snapshot",
        account_ref=account_ref,
        account_identity_ciphertext="encrypted-account-identity-test-value",
        account_projection_json={
            "agent_account_ref": "a" * 64,
            "agent_installation_ref": "b" * 64,
            "agent_inventory_sha256": "c" * 64,
        },
        approved_by_user_id=72,
        approved_at=datetime.now(timezone.utc),
    ))
    db.flush()
    return created["enrollment_id"], attached["connector_id"], paired["credential_token"], account_ref


def _prepare_ninjatrader_native_connector_for_sync(service, db, monkeypatch):
    descriptor = dict(PROVIDER_ENROLLMENT_CATALOG["ninjatrader"])
    descriptor.update({
        "label": "NinjaTrader",
        "authorization_method": "native_connector",
        "availability": "available",
        "connector_required": True,
    })
    monkeypatch.setitem(PROVIDER_ENROLLMENT_CATALOG, "ninjatrader", descriptor)
    created = _create(
        service,
        db,
        provider_key="ninjatrader",
        idempotency_key="ninjatrader-sync-setup-0001",
        connection_name="NinjaTrader native test",
        metadata={"provider_region": "test"},
    )
    enrollment = (
        db.query(ProviderEnrollmentModel)
        .filter_by(workspace_id=41, id=created["enrollment_id"])
        .one()
    )
    account_ref = "e" * 64
    enrollment.status = "completed"
    enrollment.selected_account_ref = account_ref
    enrollment.selected_snapshot_id = "ninjatrader-test-snapshot"
    enrollment.selected_snapshot_revision = "ninjatrader-test-revision"

    private_key = Ed25519PrivateKey.generate()
    public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    attached = service.attach_connector(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        public_key=public_key_pem,
        software_name="TTL NinjaTrader Connector",
        software_version="1.0.0",
        device_label="NinjaTrader incremental test",
    )
    proof_message = base64.urlsafe_b64decode(
        attached["proof_message"] + "=" * (-len(attached["proof_message"]) % 4)
    )
    signature = base64.urlsafe_b64encode(private_key.sign(proof_message)).decode("ascii").rstrip("=")
    paired = service.pair_connector(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        challenge=attached["challenge"],
        signature=signature,
    )
    db.add(ProviderConnectionAccountBindingModel(
        id=str(uuid4()),
        workspace_id=41,
        provider_connection_id="41:NinjaTrader:NinjaTrader native test",
        enrollment_id=created["enrollment_id"],
        connector_id=attached["connector_id"],
        snapshot_id="ninjatrader-test-snapshot",
        account_ref=account_ref,
        account_identity_ciphertext="encrypted-ninjatrader-account-identity-test-value",
        account_projection_json={
            "agent_account_ref": "a" * 64,
            "agent_installation_ref": "b" * 64,
            "agent_inventory_sha256": "c" * 64,
            "account_name": "NinjaTrader Demo",
            "account_type": "Futures",
            "currency": "USD",
            "status": "connected",
            "environment": "demo",
        },
        approved_by_user_id=72,
        approved_at=datetime.now(timezone.utc),
    ))
    db.flush()
    return created["enrollment_id"], attached["connector_id"], paired["credential_token"], account_ref


def test_enrollment_creation_is_idempotent_and_workspace_scoped(enrollment_context):
    service, db = enrollment_context

    first = _create(service, db)
    repeated = _create(service, db)

    assert first["enrollment_id"] == repeated["enrollment_id"]
    assert first["status"] == "created"
    assert first["workspace_id"] == 41

    with pytest.raises(ProviderEnrollmentError) as mismatch:
        _create(service, db, connection_name="A different request")
    assert mismatch.value.code == "idempotency_conflict"

    with pytest.raises(ProviderEnrollmentError) as other_workspace:
        service.get_enrollment(
            db,
            workspace_id=42,
            enrollment_id=first["enrollment_id"],
        )
    assert other_workspace.value.code == "enrollment_not_found"


def test_enrollment_accepts_desktop_provider_evidence_categories(enrollment_context):
    service, db = enrollment_context
    categories = [
        "trades", "orders", "deals", "positions", "account", "balance",
        "equity", "margin", "buying_power", "broker", "server", "terminal",
        "user", "symbols", "prices", "activity", "history",
    ]

    created = _create(
        service,
        db,
        idempotency_key="enrollment-desktop-categories-01",
        evidence_categories=categories,
    )
    assert created["evidence_categories"] == sorted(categories)

    with pytest.raises(ProviderEnrollmentError) as unsupported:
        _create(
            service,
            db,
            idempotency_key="enrollment-unsupported-category-01",
            evidence_categories=["trades", "unrecognized_payload"],
        )
    assert unsupported.value.code == "evidence_categories_invalid"


def test_native_mt5_ingestion_advances_checkpoint_only_after_complete_registry_receipts(
    enrollment_context,
    monkeypatch,
):
    from app.services.provider_source_context.models.enums import PSCState
    from app.services.provider_source_context.service import provider_source_context_service

    service, db = enrollment_context
    enrollment_id, connector_id, _token, account_ref = _prepare_mt5_native_connector_for_sync(
        service, db, monkeypatch
    )
    provider_connection_id = "41:MetaTrader 5:MT5 incremental test"
    command = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        connector_id=connector_id,
        user_id=72,
        command_type="synchronize_history",
        idempotency_key="mt5-ingestion-acceptance-history-0001",
        payload={"evidence_categories": ["trades", "deals"], "history_days": 14},
        account_ref=account_ref,
    )
    command_row = (
        db.query(ProviderConnectorCommandModel)
        .filter_by(id=command["command_id"], workspace_id=41)
        .one()
    )
    window_end = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=1)
    window_start = window_end - timedelta(days=14)
    sync_window = {
        "start_at": window_start.isoformat().replace("+00:00", "Z"),
        "end_at": window_end.isoformat().replace("+00:00", "Z"),
    }
    command_row.status = "completed"
    command_row.response_json = {
        "success": True,
        "records": [_native_trade_record()],
        "sync_window": sync_window,
    }

    binding = (
        db.query(ProviderConnectionAccountBindingModel)
        .filter_by(workspace_id=41, enrollment_id=enrollment_id)
        .one()
    )
    binding.account_projection_json = {
        **dict(binding.account_projection_json or {}),
        "account_name": "MT5 Demo Account",
        "account_type": "netting",
        "currency": "USD",
        "status": "active",
        "environment": "demo",
    }

    psc_id = "psc-mt5-ingestion-acceptance"
    connection = SimpleNamespace(
        provider="MetaTrader 5",
        configuration={
            "provider_source_context_id": psc_id,
            "native_connector_enrollment": {
                "enrollment_id": enrollment_id,
                "connector_id": connector_id,
                "account_ref": account_ref,
            },
        },
        status=None,
        health=None,
        connected=False,
        updated_at=None,
        statistics=SimpleNamespace(
            synchronization_count=0,
            successful_synchronizations=0,
            evidence_packages=0,
            last_synchronization=None,
        ),
    )
    persistence = native_connector_enrollment_module.provider_connections_service.persistence
    monkeypatch.setattr(
        persistence,
        "get_for_workspace_readonly_in_session",
        lambda _db, *, workspace_id, connection_id: (
            connection
            if workspace_id == 41 and connection_id == provider_connection_id
            else None
        ),
        raising=False,
    )
    monkeypatch.setattr(
        persistence,
        "update_in_session",
        lambda _db, updated_connection: None,
        raising=False,
    )
    psc = SimpleNamespace(psc_id=psc_id, state=PSCState.ACTIVE)
    monkeypatch.setattr(
        provider_source_context_service.repository,
        "get_by_provider_connection_id",
        lambda workspace_id, connection_id, *, db_session=None: (
            psc if workspace_id == 41 and connection_id == provider_connection_id else None
        ),
    )

    synchronizer_calls = []

    def partial_synchronizer(evidences):
        synchronizer_calls.append("partial")
        return SimpleNamespace(
            status="PARTIAL",
            metrics=SimpleNamespace(
                failed=1,
                processed=len(evidences),
                registered=0,
                duplicates=0,
                canonicalized=0,
                published=0,
            ),
            durable_registry_receipts={},
        )

    adapter = native_connector_enrollment_module.native_connector_enrollment_adapter
    partial = adapter.ingest_completed_sync_command(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        connector_id=connector_id,
        command_id=command["command_id"],
        provider_connection_id=provider_connection_id,
        user_id=72,
        synchronizer=SimpleNamespace(synchronize_batch=partial_synchronizer),
    )
    assert partial["status"] == "partial"
    assert partial["registry_receipt_count"] == 0
    assert "sync_window" in partial
    assert connection.connected is False
    assert command_row.response_json["ingestion"]["status"] == "partial"

    with pytest.raises(ProviderEnrollmentError) as partial_checkpoint:
        service.enqueue_connector_command(
            db,
            workspace_id=41,
            enrollment_id=enrollment_id,
            connector_id=connector_id,
            user_id=72,
            command_type="synchronize_incremental",
            idempotency_key="mt5-ingestion-acceptance-incremental-blocked",
            payload={"evidence_categories": ["trades", "deals"], "history_days": 14},
            account_ref=account_ref,
        )
    assert partial_checkpoint.value.code == "connector_sync_ingestion_pending"

    def successful_synchronizer(evidences):
        synchronizer_calls.append("success")
        return SimpleNamespace(
            status="SUCCESS",
            metrics=SimpleNamespace(
                failed=0,
                processed=len(evidences),
                registered=len(evidences),
                duplicates=0,
                canonicalized=len(evidences),
                published=len(evidences),
            ),
            durable_registry_receipts={
                str(evidence.evidence_hash): {"status": "registered"}
                for evidence in evidences
            },
        )

    accepted = adapter.ingest_completed_sync_command(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        connector_id=connector_id,
        command_id=command["command_id"],
        provider_connection_id=provider_connection_id,
        user_id=72,
        synchronizer=SimpleNamespace(synchronize_batch=successful_synchronizer),
    )
    assert accepted["status"] == "completed"
    assert accepted["registry_receipt_count"] == 1
    assert accepted["sync_window"] == sync_window
    assert connection.connected is True
    assert synchronizer_calls == ["partial", "success"]

    replay = adapter.ingest_completed_sync_command(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        connector_id=connector_id,
        command_id=command["command_id"],
        provider_connection_id=provider_connection_id,
        user_id=72,
        synchronizer=SimpleNamespace(
            synchronize_batch=lambda _evidences: pytest.fail("accepted ingestion must be idempotent")
        ),
    )
    assert replay == accepted
    assert synchronizer_calls == ["partial", "success"]

    incremental = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        connector_id=connector_id,
        user_id=72,
        command_type="synchronize_incremental",
        idempotency_key="mt5-ingestion-acceptance-incremental-after-success",
        payload={"evidence_categories": ["trades", "deals"], "history_days": 14},
        account_ref=account_ref,
    )
    incremental_row = (
        db.query(ProviderConnectorCommandModel)
        .filter_by(id=incremental["command_id"], workspace_id=41)
        .one()
    )
    assert incremental_row.payload_json["history_since"] == sync_window["end_at"]


def test_mt5_incremental_command_requires_and_uses_registry_accepted_checkpoint(enrollment_context, monkeypatch):
    service, db = enrollment_context
    enrollment_id, connector_id, _token, account_ref = _prepare_mt5_native_connector_for_sync(
        service, db, monkeypatch
    )

    with pytest.raises(ProviderEnrollmentError) as no_history:
        service.enqueue_connector_command(
            db,
            workspace_id=41,
            enrollment_id=enrollment_id,
            connector_id=connector_id,
            user_id=72,
            command_type="synchronize_incremental",
            idempotency_key="mt5-incremental-before-history-0001",
            payload={"evidence_categories": ["trades"], "history_since": "2000-01-01T00:00:00Z"},
            account_ref=account_ref,
        )
    assert no_history.value.code == "connector_incremental_checkpoint_unavailable"

    history = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        connector_id=connector_id,
        user_id=72,
        command_type="synchronize_history",
        idempotency_key="mt5-history-accepted-batch-0001",
        payload={"evidence_categories": ["trades", "deals"], "history_days": 14},
        account_ref=account_ref,
    )
    history_row = (
        db.query(ProviderConnectorCommandModel)
        .filter_by(id=history["command_id"], workspace_id=41)
        .one()
    )

    # Repeating the exact historical request is idempotent, but a different
    # historical request cannot overlap the first batch before ingestion.
    repeated_history = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        connector_id=connector_id,
        user_id=72,
        command_type="synchronize_history",
        idempotency_key="mt5-history-accepted-batch-0001",
        payload={"evidence_categories": ["trades", "deals"], "history_days": 14},
        account_ref=account_ref,
    )
    assert repeated_history["command_id"] == history["command_id"]

    with pytest.raises(ProviderEnrollmentError) as overlapping_history:
        service.enqueue_connector_command(
            db,
            workspace_id=41,
            enrollment_id=enrollment_id,
            connector_id=connector_id,
            user_id=72,
            command_type="synchronize_history",
            idempotency_key="mt5-history-overlap-batch-0001",
            payload={"evidence_categories": ["trades", "deals"], "history_days": 14},
            account_ref=account_ref,
        )
    assert overlapping_history.value.code == "connector_sync_ingestion_pending"

    accepted_window = {
        "start_at": "2026-12-01T10:00:00Z",
        "end_at": "2026-12-02T10:00:00Z",
    }

    # Agent completion is not Evidence Registry acceptance. A partial batch
    # must block both another history run and incremental checkpoint creation.
    history_row.status = "completed"
    history_row.response_json = {
        "success": True,
        "records": [],
        "sync_window": accepted_window,
        "ingestion": {
            "status": "partial",
            "sync_window": accepted_window,
            "uea_status": "PARTIAL",
            "registry_receipt_count": 0,
        },
    }
    db.flush()
    with pytest.raises(ProviderEnrollmentError) as partial_ingestion:
        service.enqueue_connector_command(
            db,
            workspace_id=41,
            enrollment_id=enrollment_id,
            connector_id=connector_id,
            user_id=72,
            command_type="synchronize_incremental",
            idempotency_key="mt5-incremental-after-partial-0001",
            payload={"evidence_categories": ["trades", "deals"], "history_days": 14},
            account_ref=account_ref,
        )
    assert partial_ingestion.value.code == "connector_sync_ingestion_pending"

    history_row.response_json = {
        "success": True,
        "records": [],
        "sync_window": accepted_window,
        "ingestion": {
            "status": "completed",
            "sync_window": accepted_window,
            "uea_status": "SUCCESS",
            "registry_receipt_count": 1,
        },
    }
    db.flush()

    incremental_payload = {
        "evidence_categories": ["trades", "deals"],
        "history_days": 14,
        # The service must discard this untrusted selector.
        "history_since": "2000-01-01T00:00:00Z",
    }
    incremental = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        connector_id=connector_id,
        user_id=72,
        command_type="synchronize_incremental",
        idempotency_key="mt5-incremental-after-history-0001",
        payload=incremental_payload,
        account_ref=account_ref,
    )
    incremental_row = (
        db.query(ProviderConnectorCommandModel)
        .filter_by(id=incremental["command_id"], workspace_id=41)
        .one()
    )
    assert incremental_row.payload_json["history_since"] == accepted_window["end_at"]
    assert incremental_row.payload_json["history_since"] != incremental_payload["history_since"]

    # A same-key retry must keep its original cursor after the checkpoint moves.
    history_row.response_json = {
        **dict(history_row.response_json),
        "ingestion": {
            **dict(history_row.response_json["ingestion"]),
            "sync_window": {
                "start_at": "2026-12-02T10:00:00Z",
                "end_at": "2026-12-03T10:00:00Z",
            },
        },
    }
    db.flush()
    repeated = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        connector_id=connector_id,
        user_id=72,
        command_type="synchronize_incremental",
        idempotency_key="mt5-incremental-after-history-0001",
        payload=incremental_payload,
        account_ref=account_ref,
    )
    assert repeated["command_id"] == incremental["command_id"]
    assert repeated["payload"]["history_since"] == accepted_window["end_at"]


def test_ninjatrader_incremental_command_requires_registry_accepted_checkpoint(enrollment_context, monkeypatch):
    service, db = enrollment_context
    enrollment_id, connector_id, _token, account_ref = _prepare_ninjatrader_native_connector_for_sync(
        service, db, monkeypatch
    )

    with pytest.raises(ProviderEnrollmentError) as no_history:
        service.enqueue_connector_command(
            db,
            workspace_id=41,
            enrollment_id=enrollment_id,
            connector_id=connector_id,
            user_id=72,
            command_type="synchronize_incremental",
            idempotency_key="ninjatrader-incremental-before-history-0001",
            payload={
                "evidence_categories": ["orders", "executions"],
                "history_since": "2000-01-01T00:00:00Z",
            },
            account_ref=account_ref,
        )
    assert no_history.value.code == "connector_incremental_checkpoint_unavailable"

    history = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        connector_id=connector_id,
        user_id=72,
        command_type="synchronize_history",
        idempotency_key="ninjatrader-history-accepted-batch-0001",
        payload={"evidence_categories": ["orders", "executions"], "history_days": 14},
        account_ref=account_ref,
    )
    history_row = (
        db.query(ProviderConnectorCommandModel)
        .filter_by(id=history["command_id"], workspace_id=41)
        .one()
    )
    accepted_window = {
        "start_at": "2026-12-01T10:00:00Z",
        "end_at": "2026-12-02T10:00:00Z",
    }
    history_row.status = "completed"
    history_row.response_json = {
        "success": True,
        "records": [],
        "sync_window": accepted_window,
        "ingestion": {
            "status": "completed",
            "sync_window": accepted_window,
            "uea_status": "SUCCESS",
            "registry_receipt_count": 1,
        },
    }
    db.flush()

    untrusted_payload = {
        "evidence_categories": ["orders", "executions"],
        "history_days": 14,
        "history_since": "2000-01-01T00:00:00Z",
        "installation_id": "f" * 64,
        "account_ref": "f" * 64,
        "inventory_sha256": "f" * 64,
    }
    incremental = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        connector_id=connector_id,
        user_id=72,
        command_type="synchronize_incremental",
        idempotency_key="ninjatrader-incremental-after-history-0001",
        payload=untrusted_payload,
        account_ref=account_ref,
    )
    incremental_row = (
        db.query(ProviderConnectorCommandModel)
        .filter_by(id=incremental["command_id"], workspace_id=41)
        .one()
    )
    assert incremental_row.payload_json["provider_key"] == "ninjatrader"
    assert incremental_row.payload_json["account_ref"] == "a" * 64
    assert incremental_row.payload_json["installation_id"] == "b" * 64
    assert incremental_row.payload_json["inventory_sha256"] == "c" * 64
    assert incremental_row.payload_json["history_since"] == accepted_window["end_at"]
    assert incremental_row.payload_json["history_since"] != untrusted_payload["history_since"]

    # A same-key retry must keep its original cursor after the accepted window advances.
    history_row.response_json = {
        **dict(history_row.response_json),
        "ingestion": {
            **dict(history_row.response_json["ingestion"]),
            "sync_window": {
                "start_at": "2026-12-02T10:00:00Z",
                "end_at": "2026-12-03T10:00:00Z",
            },
        },
    }
    db.flush()
    repeated = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        connector_id=connector_id,
        user_id=72,
        command_type="synchronize_incremental",
        idempotency_key="ninjatrader-incremental-after-history-0001",
        payload=untrusted_payload,
        account_ref=account_ref,
    )
    assert repeated["command_id"] == incremental["command_id"]
    assert repeated["payload"]["history_since"] == accepted_window["end_at"]


def test_ninjatrader_snapshot_account_reference_is_scoped_by_installation(enrollment_context, monkeypatch):
    service, db = enrollment_context
    descriptor = dict(PROVIDER_ENROLLMENT_CATALOG["ninjatrader"])
    descriptor.update({
        "label": "NinjaTrader",
        "authorization_method": "native_connector",
        "availability": "available",
        "connector_required": True,
    })
    monkeypatch.setitem(PROVIDER_ENROLLMENT_CATALOG, "ninjatrader", descriptor)
    created = _create(
        service,
        db,
        provider_key="ninjatrader",
        idempotency_key="ninjatrader-snapshot-scope-0001",
        connection_name="NinjaTrader multi-install test",
        metadata={"provider_region": "test"},
    )
    private_key = Ed25519PrivateKey.generate()
    public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    attached = service.attach_connector(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        public_key=public_key_pem,
        software_name="TTL NinjaTrader Connector",
        software_version="1.0.0",
        device_label="NinjaTrader multi-install test",
    )
    proof_message = base64.urlsafe_b64decode(
        attached["proof_message"] + "=" * (-len(attached["proof_message"]) % 4)
    )
    signature = base64.urlsafe_b64encode(private_key.sign(proof_message)).decode("ascii").rstrip("=")
    service.pair_connector(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        challenge=attached["challenge"],
        signature=signature,
    )

    snapshot = service.persist_discovery_snapshot(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        connector_id=attached["connector_id"],
        accounts=[
            {
                "account_id": "SAME-BROKER-ACCOUNT",
                "account_name": "Demo account at install A",
                "environment": "demo",
                "eligible": True,
                "agent_account_ref": "a" * 64,
                "agent_installation_ref": "b" * 64,
                "agent_inventory_sha256": "c" * 64,
            },
            {
                "account_id": "SAME-BROKER-ACCOUNT",
                "account_name": "Demo account at install B",
                "environment": "demo",
                "eligible": True,
                "agent_account_ref": "d" * 64,
                "agent_installation_ref": "e" * 64,
                "agent_inventory_sha256": "f" * 64,
            },
        ],
    )

    assert len(snapshot["accounts"]) == 2
    account_refs = {item["account_ref"] for item in snapshot["accounts"]}
    installation_refs = {item["agent_installation_ref"] for item in snapshot["accounts"]}
    assert len(account_refs) == 2
    assert installation_refs == {"b" * 64, "e" * 64}
    assert "SAME-BROKER-ACCOUNT" not in str(snapshot)
    stored = (
        db.query(ProviderAccountDiscoverySnapshotModel)
        .filter_by(workspace_id=41, enrollment_id=created["enrollment_id"])
        .one()
    )
    assert len(stored.accounts_json) == 2
    assert all(item.get("account_identity_ciphertext") for item in stored.accounts_json)
    assert all(item["account_ref"] in account_refs for item in stored.accounts_json)


def test_enrollment_enables_ctrader_but_rejects_unapproved_adapters(enrollment_context):
    service, db = enrollment_context

    ctrader = _create(
        service,
        db,
        provider_key="ctrader",
        idempotency_key="enrollment-ctrader-0001",
    )
    assert ctrader["provider_key"] == "ctrader"
    assert ctrader["status"] == "created"
    assert ctrader["environment"] == "demo"

    with pytest.raises(ProviderEnrollmentError) as tradestation:
        _create(
            service,
            db,
            provider_key="tradestation",
            idempotency_key="enrollment-tradestation-01",
        )
    assert tradestation.value.code == "provider_not_available"


@pytest.mark.parametrize(
    ("provider_key", "expected_availability"),
    [
        ("tradestation", "external_approval_required"),
        ("metatrader_4", "connector_implementation_pending"),
        ("metatrader_5", "connector_implementation_pending"),
        ("motivewave", "connector_implementation_pending"),
        ("ninjatrader", "connector_implementation_pending"),
        ("quantower", "connector_implementation_pending"),
        ("sierra_chart", "connector_implementation_pending"),
        ("multicharts", "edition_confirmation_required"),
        ("interactive_brokers", "connector_implementation_pending"),
        ("trading_technologies", "runtime_unavailable"),
    ],
)
def test_provider_catalog_keeps_unaccepted_native_vendors_unavailable(
    enrollment_context,
    provider_key,
    expected_availability,
):
    service, db = enrollment_context
    assert PROVIDER_ENROLLMENT_CATALOG[provider_key]["availability"] == expected_availability

    with pytest.raises(ProviderEnrollmentError) as rejected:
        _create(
            service,
            db,
            provider_key=provider_key,
            idempotency_key="unavailable-" + provider_key.replace("_", "-") + "-01",
        )
    assert rejected.value.code == "provider_not_available"


def test_enrollment_metadata_is_allowlisted_and_cannot_override_system_fields(enrollment_context):
    service, db = enrollment_context

    with pytest.raises(ProviderEnrollmentError) as secret_metadata:
        _create(
            service,
            db,
            idempotency_key="enrollment-secret-metadata-001",
            metadata={"provider_region": "eu", "client_secret": "must-not-be-stored"},
        )
    assert secret_metadata.value.code == "metadata_field_not_allowed"

    with pytest.raises(ProviderEnrollmentError) as reserved_metadata:
        _create(
            service,
            db,
            idempotency_key="enrollment-reserved-metadata-001",
            metadata={"environment": "live"},
        )
    assert reserved_metadata.value.code == "metadata_field_not_allowed"


def test_enrollment_credentials_are_authenticated_ciphertext(enrollment_context):
    service, db = enrollment_context
    created = _create(service, db)
    _authorize(service, db, created["enrollment_id"])

    authorization = (
        db.query(ProviderAuthorizationModel)
        .filter_by(enrollment_id=created["enrollment_id"])
        .one()
    )
    assert "synthetic-access-token" not in authorization.credential_ciphertext
    assert "synthetic-refresh-token" not in authorization.credential_ciphertext
    assert open_provider_enrollment_credentials(
        authorization.credential_ciphertext
    ) == {
        "access_token": "synthetic-access-token-do-not-log",
        "refresh_token": "synthetic-refresh-token-do-not-log",
    }
    assert service.get_authorization_credentials(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
    ) == {
        "access_token": "synthetic-access-token-do-not-log",
        "refresh_token": "synthetic-refresh-token-do-not-log",
    }


def test_account_discovery_returns_opaque_reference_and_explicit_selection(enrollment_context):
    service, db = enrollment_context
    created = _create(service, db)
    enrollment_id = created["enrollment_id"]
    _authorize(service, db, enrollment_id)

    snapshot = service.persist_discovery_snapshot(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
        accounts=[
            {
                "account_id": "PROVIDER-ACCOUNT-987654",
                "account_name": "Demo Portfolio",
                "account_type": "cash",
                "currency": "USD",
                "status": "active",
                "environment": "demo",
                "eligible": True,
            }
        ],
    )

    serialized = str(snapshot)
    assert "PROVIDER-ACCOUNT-987654" not in serialized
    assert "credential_ciphertext" not in serialized
    assert len(snapshot["accounts"]) == 1
    account_ref = snapshot["accounts"][0]["account_ref"]
    assert account_ref != "PROVIDER-ACCOUNT-987654"

    selected = service.select_account(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
        snapshot_id=snapshot["snapshot_id"],
        revision=snapshot["revision"],
        account_ref=account_ref,
    )
    assert selected["status"] == "account_selected"
    assert selected["selected_account"]["account_ref"] == account_ref

    resolved_identity = service.selected_account_identity(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
    )
    assert resolved_identity == "PROVIDER-ACCOUNT-987654"


def test_account_discovery_reuses_fresh_snapshot_and_revisions_expired_refresh(enrollment_context):
    service, db = enrollment_context
    created = _create(service, db)
    enrollment_id = created["enrollment_id"]
    _authorize(service, db, enrollment_id)
    accounts = [
        {
            "account_id": "STABLE-ACCOUNT-001",
            "account_name": "Stable Demo",
            "account_type": "cash",
            "currency": "USD",
            "status": "active",
            "environment": "demo",
            "eligible": True,
        }
    ]

    first = service.persist_discovery_snapshot(
        db, workspace_id=41, enrollment_id=enrollment_id, user_id=72, accounts=accounts
    )
    repeated = service.persist_discovery_snapshot(
        db, workspace_id=41, enrollment_id=enrollment_id, user_id=72, accounts=accounts
    )
    assert repeated["snapshot_id"] == first["snapshot_id"]
    assert repeated["revision"] == first["revision"]

    stored = (
        db.query(ProviderAccountDiscoverySnapshotModel)
        .filter_by(id=first["snapshot_id"], workspace_id=41, enrollment_id=enrollment_id)
        .one()
    )
    original_hash = stored.snapshot_sha256
    stored.expires_at = stored.observed_at - timedelta(seconds=1)
    db.flush()

    refreshed = service.persist_discovery_snapshot(
        db, workspace_id=41, enrollment_id=enrollment_id, user_id=72, accounts=accounts
    )
    assert refreshed["snapshot_id"] != first["snapshot_id"]
    assert refreshed["revision"] != first["revision"]
    assert refreshed["expires_at"] > refreshed["observed_at"]
    refreshed_row = (
        db.query(ProviderAccountDiscoverySnapshotModel)
        .filter_by(id=refreshed["snapshot_id"], workspace_id=41, enrollment_id=enrollment_id)
        .one()
    )
    assert refreshed_row.snapshot_sha256 == original_hash


def test_selection_and_finalization_lock_mutable_rows_only(enrollment_context, monkeypatch):
    service, db = enrollment_context
    created = _create(
        service,
        db,
        idempotency_key="enrollment-row-lock-boundary-0001",
    )
    enrollment_id = created["enrollment_id"]
    _authorize(service, db, enrollment_id)
    snapshot = service.persist_discovery_snapshot(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
        accounts=[
            {
                "account_id": "RUNTIME-PRIVILEGE-ACCOUNT",
                "account_name": "Runtime privilege demo",
                "environment": "demo",
                "eligible": True,
            }
        ],
    )
    account_ref = snapshot["accounts"][0]["account_ref"]
    locked_entities = []
    original_with_for_update = Query.with_for_update

    def track_row_lock(query, *args, **kwargs):
        entity = query.column_descriptions[0].get("entity")
        locked_entities.append(entity)
        return original_with_for_update(query, *args, **kwargs)

    monkeypatch.setattr(Query, "with_for_update", track_row_lock)

    selected = service.select_account(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
        snapshot_id=snapshot["snapshot_id"],
        revision=snapshot["revision"],
        account_ref=account_ref,
    )
    assert selected["status"] == "account_selected"
    assert ProviderEnrollmentModel in locked_entities
    assert ProviderAuthorizationModel in locked_entities
    assert ProviderAccountDiscoverySnapshotModel not in locked_entities

    locked_entities.clear()
    finalized = service.finalize_enrollment(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
        provider_connection_id="41:TestOAuth:Runtime privilege demo",
    )
    assert finalized["status"] == "completed"
    assert ProviderEnrollmentModel in locked_entities
    assert ProviderAuthorizationModel in locked_entities
    assert ProviderAccountDiscoverySnapshotModel not in locked_entities
    assert ProviderConnectionAccountBindingModel not in locked_entities


def test_account_selection_replay_is_idempotent_but_cannot_change_approved_account(enrollment_context):
    service, db = enrollment_context
    created = _create(service, db)
    enrollment_id = created["enrollment_id"]
    _authorize(service, db, enrollment_id)
    snapshot = service.persist_discovery_snapshot(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
        accounts=[
            {"account_id": "ACCOUNT-A", "account_name": "Alpha", "environment": "demo", "eligible": True},
            {"account_id": "ACCOUNT-B", "account_name": "Beta", "environment": "demo", "eligible": True},
        ],
    )
    refs = {row["account_name"]: row["account_ref"] for row in snapshot["accounts"]}

    first = service.select_account(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
        snapshot_id=snapshot["snapshot_id"],
        revision=snapshot["revision"],
        account_ref=refs["Alpha"],
    )
    replay = service.select_account(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
        snapshot_id=snapshot["snapshot_id"],
        revision=snapshot["revision"],
        account_ref=refs["Alpha"],
    )
    assert first["status"] == "account_selected"
    assert replay["status"] == "account_selected"
    assert replay["selected_account"]["account_ref"] == refs["Alpha"]

    with pytest.raises(ProviderEnrollmentError) as conflict:
        service.select_account(
            db,
            workspace_id=41,
            enrollment_id=enrollment_id,
            user_id=72,
            snapshot_id=snapshot["snapshot_id"],
            revision=snapshot["revision"],
            account_ref=refs["Beta"],
        )
    assert conflict.value.code == "account_selection_conflict"


def test_account_selection_rejects_an_account_not_in_current_snapshot(enrollment_context):
    service, db = enrollment_context
    created = _create(service, db)
    _authorize(service, db, created["enrollment_id"])
    snapshot = service.persist_discovery_snapshot(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        accounts=[{"account_id": "ACCOUNT-A", "account_name": "Alpha"}],
    )

    with pytest.raises(ProviderEnrollmentError) as error:
        service.select_account(
            db,
            workspace_id=41,
            enrollment_id=created["enrollment_id"],
            user_id=72,
            snapshot_id=snapshot["snapshot_id"],
            revision=snapshot["revision"],
            account_ref="f" * 64,
        )
    assert error.value.code == "account_not_in_snapshot"


def test_only_enrollment_owner_can_persist_authorization_or_select_account(enrollment_context):
    service, db = enrollment_context
    created = _create(service, db)

    with pytest.raises(ProviderEnrollmentError) as error:
        _authorize(service, db, created["enrollment_id"], user_id=73)
    assert error.value.code == "enrollment_owner_mismatch"


def test_trade_scope_is_rejected_by_the_shared_enrollment_service(enrollment_context, monkeypatch):
    service, db = enrollment_context
    monkeypatch.setitem(
        PROVIDER_ENROLLMENT_CATALOG,
        "tradestation",
        {
            "label": "TradeStation",
            "authorization_method": "oauth",
            "availability": "available",
            "connector_required": False,
            "notes": "Synthetic test-only approval.",
        },
    )
    created = _create(
        service,
        db,
        provider_key="tradestation",
        idempotency_key="enrollment-tradestation-scope-01",
    )

    with pytest.raises(ProviderEnrollmentError) as error:
        service.persist_authorization(
            db,
            workspace_id=41,
            enrollment_id=created["enrollment_id"],
            user_id=72,
            access_token="access",
            refresh_token="refresh",
            scopes=["ReadAccount", "Trade"],
        )
    assert error.value.code == "authorization_scope_forbidden"


def test_agent_connector_discovery_keeps_finalized_live_connector_and_excludes_expired_or_revoked(enrollment_context):
    service, db = enrollment_context

    private_key = Ed25519PrivateKey.generate()
    public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")

    created = _create(
        service,
        db,
        provider_key="test_native",
        idempotency_key="agent-discovery-finalized-connector-0001",
    )
    attached = service.attach_connector(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        public_key=public_key_pem,
        software_name="TTL Windows Agent",
        software_version="1.0.0",
        device_label="Customer workstation",
    )
    proof_message = base64.urlsafe_b64decode(
        attached["proof_message"] + "=" * (-len(attached["proof_message"]) % 4)
    )
    signature = base64.urlsafe_b64encode(private_key.sign(proof_message)).decode("ascii").rstrip("=")
    paired = service.pair_connector(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        challenge=attached["challenge"],
        signature=signature,
    )
    enrollment_row = db.query(ProviderEnrollmentModel).filter_by(id=created["enrollment_id"]).one()
    connector_row = db.query(ProviderConnectorModel).filter_by(id=attached["connector_id"]).one()

    # A finalized connection remains discoverable beyond the original short
    # enrollment TTL so its independently credentialed connector can heartbeat.
    selected_account_ref = "a" * 64
    enrollment_row.status = "completed"
    enrollment_row.selected_account_ref = selected_account_ref
    enrollment_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    connector_row.credential_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    db.add(ProviderConnectionAccountBindingModel(
        id="binding-native-discovery-0001",
        workspace_id=41,
        provider_connection_id="41:TestNative:canonical-connection-0001",
        enrollment_id=created["enrollment_id"],
        connector_id=attached["connector_id"],
        snapshot_id="snapshot-native-discovery-0001",
        account_ref=selected_account_ref,
        account_identity_ciphertext="encrypted-selected-account-identity",
        account_projection_json={"account_name": "Demo Main", "currency": "USD"},
        approved_by_user_id=72,
        approved_at=datetime.now(timezone.utc),
    ))
    db.flush()

    visible = service.list_agent_connector_enrollments(
        db, workspace_id=41, user_id=72, limit=50
    )
    assert [item["enrollment_id"] for item in visible] == [created["enrollment_id"]]
    assert visible[0]["connector_id"] == attached["connector_id"]
    assert visible[0]["status"] == "completed"
    assert service.list_agent_connector_enrollments(
        db, workspace_id=41, user_id=73, limit=50
    ) == []

    # Revocation immediately removes a completed enrollment from Agent polling.
    connector_row.status = "revoked"
    connector_row.revoked_at = datetime.now(timezone.utc)
    connector_row.credential_token_hash = None
    db.flush()
    assert service.list_agent_connector_enrollments(
        db, workspace_id=41, user_id=72, limit=50
    ) == []

    # Non-finalized enrollments still obey their original 20-minute expiry.
    expired = _create(
        service,
        db,
        provider_key="test_native",
        idempotency_key="agent-discovery-expired-pending-0001",
    )
    expired_row = db.query(ProviderEnrollmentModel).filter_by(id=expired["enrollment_id"]).one()
    expired_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.flush()
    assert service.list_agent_connector_enrollments(
        db, workspace_id=41, user_id=72, limit=50
    ) == []


def test_finalized_connector_expired_credential_can_repair_same_key_without_reopening_enrollment(enrollment_context):
    service, db = enrollment_context

    private_key = Ed25519PrivateKey.generate()
    public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    created = _create(
        service,
        db,
        provider_key="test_native",
        idempotency_key="finalized-connector-renewal-0001",
    )
    attached = service.attach_connector(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        public_key=public_key_pem,
        software_name="TTL Windows Agent",
        software_version="1.0.0",
        device_label="Customer workstation",
    )
    proof_message = base64.urlsafe_b64decode(
        attached["proof_message"] + "=" * (-len(attached["proof_message"]) % 4)
    )
    signature = base64.urlsafe_b64encode(private_key.sign(proof_message)).decode("ascii").rstrip("=")
    original_pair = service.pair_connector(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        challenge=attached["challenge"],
        signature=signature,
    )
    connector = db.query(ProviderConnectorModel).filter_by(id=attached["connector_id"]).one()
    enrollment = db.query(ProviderEnrollmentModel).filter_by(id=created["enrollment_id"]).one()

    selected_account_ref = "b" * 64
    binding = ProviderConnectionAccountBindingModel(
        id="binding-finalized-renewal-0001",
        workspace_id=41,
        provider_connection_id="41:TestNative:renewal-connection",
        enrollment_id=created["enrollment_id"],
        connector_id=attached["connector_id"],
        snapshot_id="snapshot-finalized-renewal-0001",
        account_ref=selected_account_ref,
        account_identity_ciphertext="encrypted-renewal-account-identity",
        account_projection_json={"account_name": "Demo Main", "currency": "USD"},
        approved_by_user_id=72,
        approved_at=datetime.now(timezone.utc),
    )
    db.add(binding)
    enrollment.status = "completed"
    enrollment.selected_account_ref = selected_account_ref
    enrollment.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    connector.credential_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.flush()

    with pytest.raises(ProviderEnrollmentError) as expired:
        service.heartbeat_connector(
            db,
            workspace_id=41,
            connector_id=attached["connector_id"],
            credential_token=original_pair["credential_token"],
        )
    assert expired.value.code == "connector_credential_expired"
    assert connector.status == "reauth_required"

    # Same public key gets a fresh one-time challenge and token. Re-pairing
    # must not change the selected account or reopen the completed enrollment.
    renewed_challenge = service.attach_connector(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        public_key=public_key_pem,
        software_name="TTL Windows Agent",
        software_version="1.0.1",
        device_label="Customer workstation",
    )
    assert renewed_challenge["connector_id"] == attached["connector_id"]
    assert connector.status == "pending"
    renewed_message = base64.urlsafe_b64decode(
        renewed_challenge["proof_message"] + "=" * (-len(renewed_challenge["proof_message"]) % 4)
    )
    renewed_signature = base64.urlsafe_b64encode(private_key.sign(renewed_message)).decode("ascii").rstrip("=")
    renewed_pair = service.pair_connector(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        challenge=renewed_challenge["challenge"],
        signature=renewed_signature,
    )

    assert renewed_pair["credential_token"] != original_pair["credential_token"]
    assert enrollment.status == "completed"
    assert enrollment.selected_account_ref == selected_account_ref
    assert binding.account_ref == selected_account_ref
    assert binding.connector_id == attached["connector_id"]
    assert binding.provider_connection_id == "41:TestNative:renewal-connection"

    heartbeat = service.heartbeat_connector(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        credential_token=renewed_pair["credential_token"],
    )
    assert heartbeat["status"] == "connected"


def test_native_connector_enrollment_revokes_connector_on_cancel(enrollment_context):
    service, db = enrollment_context
    private_key = Ed25519PrivateKey.generate()
    public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    created = _create(
        service,
        db,
        provider_key="test_native",
        idempotency_key="enrollment-native-0001",
    )
    connector = service.attach_connector(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        public_key=public_key_pem,
        software_name="TTL Native Connector",
        software_version="1.0.0",
        device_label="Test workstation",
    )
    row = db.query(ProviderConnectorModel).filter_by(id=connector["connector_id"]).one()
    assert row.status == "pending"

    cancelled = service.cancel_enrollment(
        db,
        workspace_id=41,
        user_id=72,
        enrollment_id=created["enrollment_id"],
    )
    assert cancelled["status"] == "cancelled"
    assert row.status == "revoked"
    assert row.revocation_reason == "enrollment_cancelled"



def test_native_connector_pairing_heartbeat_commands_and_revocation(enrollment_context):
    service, db = enrollment_context
    private_key = Ed25519PrivateKey.generate()
    public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    created = _create(
        service,
        db,
        provider_key="test_native",
        idempotency_key="enrollment-native-pairing-0001",
    )
    attached = service.attach_connector(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        public_key=public_key_pem,
        software_name="TTL Native Connector",
        software_version="1.2.0",
        device_label="Test workstation",
    )
    connector_row = (
        db.query(ProviderConnectorModel)
        .filter_by(workspace_id=41, id=attached["connector_id"])
        .one()
    )
    assert connector_row.status == "pending"
    assert connector_row.credential_token_hash is None
    assert connector_row.pairing_challenge_hash
    assert connector_row.pairing_expires_at is not None

    proof_message = base64.urlsafe_b64decode(
        attached["proof_message"] + "=" * (-len(attached["proof_message"]) % 4)
    )
    signature = base64.urlsafe_b64encode(private_key.sign(proof_message)).decode("ascii").rstrip("=")
    paired = service.pair_connector(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        challenge=attached["challenge"],
        signature=signature,
    )
    token = paired["credential_token"]
    assert paired["status"] == "paired"
    assert token
    assert connector_row.credential_token_hash == hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert token not in str(connector_row.__dict__)
    assert connector_row.pairing_challenge_hash is None
    assert connector_row.pairing_expires_at is None

    enrollment_after_pair = service.get_enrollment(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
    )
    assert enrollment_after_pair["status"] == "account_discovery_required"

    connector_detail = service.get_enrollment(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
    )["connectors"][0]
    assert connector_detail["connector_id"] == attached["connector_id"]
    assert connector_detail["status"] == "paired"
    assert connector_detail["fingerprint"] == attached["fingerprint"]
    assert "credential_token_hash" not in connector_detail
    assert "pairing_challenge_hash" not in connector_detail
    assert "public_key" not in connector_detail

    heartbeat = service.heartbeat_connector(
        db, workspace_id=41, connector_id=attached["connector_id"], credential_token=token
    )
    assert heartbeat["status"] == "connected"
    assert heartbeat["connector_id"] == attached["connector_id"]

    command = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        connector_id=attached["connector_id"],
        user_id=72,
        command_type="verify_connection",
        idempotency_key="connector-command-verification-0001",
        payload={"requested_environment": "demo", "maximum_accounts": 25},
    )
    replay = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        connector_id=attached["connector_id"],
        user_id=72,
        command_type="verify_connection",
        idempotency_key="connector-command-verification-0001",
        payload={"requested_environment": "demo", "maximum_accounts": 25},
    )
    assert replay["command_id"] == command["command_id"]

    with pytest.raises(ProviderEnrollmentError) as secret_payload:
        service.enqueue_connector_command(
            db,
            workspace_id=41,
            enrollment_id=created["enrollment_id"],
            connector_id=attached["connector_id"],
            user_id=72,
            command_type="verify_connection",
            idempotency_key="connector-command-secret-0001",
            payload={"access_token": "must-not-enter-command-queue"},
        )
    assert secret_payload.value.code == "connector_payload_secret_field"

    claimed = service.claim_connector_commands(
        db, workspace_id=41, connector_id=attached["connector_id"], credential_token=token
    )
    assert len(claimed["commands"]) == 1
    assert claimed["commands"][0]["command_id"] == command["command_id"]
    assert claimed["commands"][0]["status"] == "claimed"

    completed = service.complete_connector_command(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        credential_token=token,
        command_id=command["command_id"],
        response={"discovered_accounts": 1, "environment": "demo"},
    )
    assert completed["status"] == "completed"
    assert completed["response"]["discovered_accounts"] == 1

    pending = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        connector_id=attached["connector_id"],
        user_id=72,
        command_type="verify_connection",
        idempotency_key="connector-command-revoke-pending-0001",
        payload={"environment": "demo"},
    )
    revoked = service.revoke_connector(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        connector_id=attached["connector_id"],
        user_id=72,
        reason="operator_revocation_test",
    )
    assert revoked["status"] == "revoked"
    assert connector_row.credential_token_hash is None
    assert connector_row.revocation_reason == "operator_revocation_test"
    pending_row = (
        db.query(ProviderConnectorCommandModel)
        .filter_by(workspace_id=41, id=pending["command_id"])
        .one()
    )
    assert pending_row.status == "cancelled"

    with pytest.raises(ProviderEnrollmentError) as revoked_auth:
        service.heartbeat_connector(
            db, workspace_id=41, connector_id=attached["connector_id"], credential_token=token
        )
    assert revoked_auth.value.code == "connector_credential_invalid"

    # Defence in depth: even an inconsistent row retaining the old token/status
    # must stay revoked when the authoritative revocation timestamp is present.
    connector_row.status = "connected"
    connector_row.credential_token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert connector_row.revoked_at is not None
    db.flush()
    with pytest.raises(ProviderEnrollmentError) as stale_revoked_auth:
        service.heartbeat_connector(
            db, workspace_id=41, connector_id=attached["connector_id"], credential_token=token
        )
    assert stale_revoked_auth.value.code == "connector_credential_invalid"


def test_native_connector_discovery_materializes_encrypted_snapshot_and_human_finalization(enrollment_context):
    service, db = enrollment_context
    private_key = Ed25519PrivateKey.generate()
    public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    created = _create(
        service,
        db,
        provider_key="test_native",
        idempotency_key="enrollment-native-discovery-0001",
    )
    attached = service.attach_connector(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        public_key=public_key_pem,
        software_name="TTL Native Connector",
        software_version="1.2.0",
        device_label="Discovery workstation",
    )
    proof_message = base64.urlsafe_b64decode(
        attached["proof_message"] + "=" * (-len(attached["proof_message"]) % 4)
    )
    signature = base64.urlsafe_b64encode(private_key.sign(proof_message)).decode("ascii").rstrip("=")
    paired = service.pair_connector(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        challenge=attached["challenge"],
        signature=signature,
    )
    token = paired["credential_token"]

    command = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        connector_id=attached["connector_id"],
        user_id=72,
        command_type="discover_accounts",
        idempotency_key="native-discovery-workflow-0001",
        payload={"environment": "demo", "include_inactive": False},
    )
    claimed = service.claim_connector_commands(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        credential_token=token,
    )
    assert [item["command_id"] for item in claimed["commands"]] == [command["command_id"]]

    provider_account_id = "RAW-NATIVE-ACCOUNT-987654321"
    completed = service.complete_connector_command(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        credential_token=token,
        command_id=command["command_id"],
        response={
            "accounts": [
                {
                    "account_id": provider_account_id,
                    "account_name": "Demo Main",
                    "account_type": "netting",
                    "currency": "USD",
                    "status": "active",
                    "environment": "demo",
                    "eligible": True,
                }
            ]
        },
    )
    assert completed["status"] == "completed"
    assert len(completed["response"]["accounts"]) == 1
    projected = completed["response"]["accounts"][0]
    assert projected["account_ref"]
    assert projected["account_ref"] != provider_account_id
    assert provider_account_id not in str(completed["response"])
    assert "account_identity_ciphertext" not in projected

    snapshot = (
        db.query(ProviderAccountDiscoverySnapshotModel)
        .filter_by(
            workspace_id=41,
            enrollment_id=created["enrollment_id"],
            connector_id=attached["connector_id"],
        )
        .one()
    )
    assert snapshot.authorization_id is None
    assert snapshot.snapshot_sha256
    assert snapshot.accounts_json[0]["account_identity_ciphertext"]
    assert provider_account_id not in str(snapshot.accounts_json)

    # The device discovers; a human workspace operator explicitly selects.
    selected = service.select_account(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        snapshot_id=completed["response"]["snapshot_id"],
        revision=completed["response"]["revision"],
        account_ref=projected["account_ref"],
    )
    assert selected["status"] == "account_selected"
    assert selected["selected_account"]["account_ref"] == projected["account_ref"]

    finalized = service.finalize_enrollment(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        provider_connection_id="41:cTrader:test-native-desktop-connection",
    )
    assert finalized["status"] == "completed"
    binding = (
        db.query(ProviderConnectionAccountBindingModel)
        .filter_by(workspace_id=41, enrollment_id=created["enrollment_id"])
        .one()
    )
    assert binding.provider_connection_id == "41:cTrader:test-native-desktop-connection"
    assert binding.connector_id == attached["connector_id"]
    assert binding.authorization_id is None
    assert binding.account_ref == projected["account_ref"]
    assert binding.account_identity_ciphertext
    assert provider_account_id not in str(binding.account_projection_json)


def test_native_connector_finalizer_creates_canonical_disconnected_connection(enrollment_context, monkeypatch):
    service, db = enrollment_context
    private_key = Ed25519PrivateKey.generate()
    public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    created = _create(
        service,
        db,
        provider_key="test_native",
        idempotency_key="native-canonical-finalizer-0001",
    )
    attached = service.attach_connector(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        public_key=public_key_pem,
        software_name="TTL Native Connector",
        software_version="1.2.0",
        device_label="Finalization workstation",
    )
    proof_message = base64.urlsafe_b64decode(
        attached["proof_message"] + "=" * (-len(attached["proof_message"]) % 4)
    )
    signature = base64.urlsafe_b64encode(private_key.sign(proof_message)).decode("ascii").rstrip("=")
    paired = service.pair_connector(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        challenge=attached["challenge"],
        signature=signature,
    )

    command = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        connector_id=attached["connector_id"],
        user_id=72,
        command_type="discover_accounts",
        idempotency_key="native-finalizer-discovery-0001",
        payload={"environment": "demo"},
    )
    service.claim_connector_commands(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        credential_token=paired["credential_token"],
    )
    completed = service.complete_connector_command(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        credential_token=paired["credential_token"],
        command_id=command["command_id"],
        response={
            "accounts": [
                {
                    "account_id": "RAW-NATIVE-ID-00042",
                    "account_name": "Paper Main",
                    "account_type": "netting",
                    "currency": "USD",
                    "status": "active",
                    "environment": "demo",
                    "eligible": True,
                }
            ]
        },
    )
    account_ref = completed["response"]["accounts"][0]["account_ref"]
    service.select_account(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        snapshot_id=completed["response"]["snapshot_id"],
        revision=completed["response"]["revision"],
        account_ref=account_ref,
    )

    connections = []
    captured = {}

    class FakePersistence:
        @staticmethod
        def workspace_connections(workspace_id):
            assert workspace_id == 41
            return list(connections)

    class FakeProviderConnectionsService:
        persistence = FakePersistence()

        @staticmethod
        def create_desktop_connection(**kwargs):
            captured.update(kwargs)
            connection_id = f"41:{kwargs['provider']}:{kwargs['connection_name']}"
            connection = SimpleNamespace(
                id=connection_id,
                provider=kwargs["provider"],
                connection_name=kwargs["connection_name"],
                environment=SimpleNamespace(value=kwargs["environment"]),
                status=SimpleNamespace(value="disconnected"),
                verified=False,
                configuration={
                    "native_connector_enrollment": {
                        "enrollment_id": kwargs["native_connector_enrollment_id"],
                        "connector_id": kwargs["native_connector_id"],
                        "account_ref": kwargs["native_account_ref"],
                        "account_identity_ciphertext": kwargs["native_account_identity_ciphertext"],
                    }
                },
            )
            connections.append(connection)
            return SimpleNamespace(id=connection_id)

    monkeypatch.setattr(native_connector_enrollment_module, "provider_enrollment_service", service)
    monkeypatch.setattr(
        native_connector_enrollment_module,
        "provider_connections_service",
        FakeProviderConnectionsService(),
    )

    finalized = native_connector_enrollment_module.native_connector_enrollment_adapter.finalize(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
    )

    assert finalized["status"] == "completed"
    assert finalized["connection"]["status"] == "disconnected"
    assert finalized["connection"]["verified"] is False
    assert finalized["connection"]["connector_id"] == attached["connector_id"]
    assert captured["provider"] == "Test Native"
    assert captured["credentials"] == {}
    assert captured["credential_reference"] is None
    assert captured["defer_runtime_activation"] is True
    assert captured["native_connector_enrollment_id"] == created["enrollment_id"]
    assert captured["native_connector_id"] == attached["connector_id"]
    assert captured["native_account_ref"] == account_ref
    assert captured["native_account_identity_ciphertext"]
    assert "ctrader_enrollment_token_bundle" not in captured
    assert "access_token" not in str(connections[0].configuration)
    assert "refresh_token" not in str(connections[0].configuration)
    assert "RAW-NATIVE-ID-00042" not in str(connections[0].configuration)

    binding = (
        db.query(ProviderConnectionAccountBindingModel)
        .filter_by(workspace_id=41, enrollment_id=created["enrollment_id"])
        .one()
    )
    assert binding.provider_connection_id == finalized["provider_connection_id"]
    assert binding.connector_id == attached["connector_id"]
    assert binding.authorization_id is None
    assert binding.account_ref == account_ref

    # Runtime synchronization is available only after the human-approved
    # account is bound to this exact connector and canonical connection.
    history_command = service.enqueue_connector_command(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        connector_id=attached["connector_id"],
        user_id=72,
        command_type="synchronize_history",
        idempotency_key="native-history-after-finalize-0001",
        account_ref=account_ref,
        payload={"range_days": 365, "environment": "demo"},
    )
    assert history_command["status"] == "queued"
    assert history_command["account_ref"] == account_ref

    with pytest.raises(ProviderEnrollmentError) as wrong_account:
        service.enqueue_connector_command(
            db,
            workspace_id=41,
            enrollment_id=created["enrollment_id"],
            connector_id=attached["connector_id"],
            user_id=72,
            command_type="synchronize_incremental",
            idempotency_key="native-incremental-wrong-account-0001",
            account_ref="f" * 64,
            payload={"environment": "demo"},
        )
    assert wrong_account.value.code == "connector_account_binding_mismatch"

    # The enrollment projection exposes command lifecycle to the workspace UI,
    # but never exposes bearer hashes, public-key material or encrypted IDs.
    enrollment_detail = service.get_enrollment(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
    )
    connector_detail = next(
        item for item in enrollment_detail["connectors"]
        if item["connector_id"] == attached["connector_id"]
    )
    assert any(
        item["command_id"] == history_command["command_id"]
        and item["status"] == "queued"
        and item["command_type"] == "synchronize_history"
        for item in connector_detail["commands"]
    )
    for forbidden in (
        "credential_token",
        "credential_token_hash",
        "pairing_challenge_hash",
        "public_key",
        "account_identity_ciphertext",
        "RAW-NATIVE-ID-00042",
    ):
        assert forbidden not in str(connector_detail)


def test_native_connector_pairing_rejects_invalid_signature_and_replay(enrollment_context):
    service, db = enrollment_context
    private_key = Ed25519PrivateKey.generate()
    other_key = Ed25519PrivateKey.generate()
    public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    created = _create(
        service,
        db,
        provider_key="test_native",
        idempotency_key="enrollment-native-pairing-replay-0001",
    )
    attached = service.attach_connector(
        db,
        workspace_id=41,
        enrollment_id=created["enrollment_id"],
        user_id=72,
        public_key=public_key_pem,
        software_name="TTL Native Connector",
        software_version="1.2.0",
        device_label="Test workstation",
    )
    signed_payload = base64.urlsafe_b64decode(
        attached["proof_message"] + "=" * (-len(attached["proof_message"]) % 4)
    )
    invalid_signature = base64.urlsafe_b64encode(other_key.sign(signed_payload)).decode("ascii").rstrip("=")
    with pytest.raises(ProviderEnrollmentError) as invalid:
        service.pair_connector(
            db,
            workspace_id=41,
            connector_id=attached["connector_id"],
            challenge=attached["challenge"],
            signature=invalid_signature,
        )
    assert invalid.value.code == "connector_pairing_proof_invalid"

    valid_signature = base64.urlsafe_b64encode(private_key.sign(signed_payload)).decode("ascii").rstrip("=")
    paired = service.pair_connector(
        db,
        workspace_id=41,
        connector_id=attached["connector_id"],
        challenge=attached["challenge"],
        signature=valid_signature,
    )
    assert paired["status"] == "paired"
    with pytest.raises(ProviderEnrollmentError) as replay:
        service.pair_connector(
            db,
            workspace_id=41,
            connector_id=attached["connector_id"],
            challenge=attached["challenge"],
            signature=valid_signature,
        )
    assert replay.value.code == "connector_pairing_not_pending"


def test_expired_enrollment_revokes_authorization_and_clears_ciphertext(enrollment_context):
    service, db = enrollment_context
    created = _create(service, db)
    _authorize(service, db, created["enrollment_id"])
    authorization = (
        db.query(ProviderAuthorizationModel)
        .filter_by(enrollment_id=created["enrollment_id"])
        .one()
    )
    assert authorization.credential_ciphertext

    enrollment = (
        db.query(ProviderEnrollmentModel)
        .filter_by(id=created["enrollment_id"])
        .one()
    )
    enrollment.expires_at = enrollment.expires_at - timedelta(days=1)
    db.flush()

    with pytest.raises(ProviderEnrollmentError) as error:
        service.get_authorization_credentials(
            db,
            workspace_id=41,
            enrollment_id=created["enrollment_id"],
            user_id=72,
        )
    assert error.value.code == "enrollment_not_active"
    assert authorization.credential_ciphertext is None
    assert authorization.status == "revoked"


def test_enrollment_credential_sealer_rejects_partial_token_pairs(enrollment_context):
    with pytest.raises(CredentialReferenceError):
        seal_provider_enrollment_credentials({"refresh_token": "refresh-only"})


def test_ctrader_enrollment_adapter_completes_oauth_discovery_selection_and_finalization(
    enrollment_context,
    monkeypatch,
):
    service, db = enrollment_context
    monkeypatch.setattr(ctrader_enrollment_module, "provider_enrollment_service", service)
    monkeypatch.setattr(settings, "CTRADER_CLIENT_ID", "ttl-test-client")
    monkeypatch.setattr(settings, "CTRADER_CLIENT_SECRET", SecretStr("ttl-test-client-secret"))
    monkeypatch.setattr(settings, "CTRADER_OAUTH_STATE_SIGNING_KEY", SecretStr("ctrader-test-state-signing-key-at-least-32"))
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(
        ctrader_enrollment_module.provider_connections_service,
        "_ctrader_oauth_redirect_uri",
        lambda *, browser_origin=None: "https://tradingtruthlayer.com/ctrader/oauth/callback",
    )

    enrollment = service.create_enrollment(
        db,
        workspace_id=41,
        user_id=72,
        provider_key="ctrader",
        connection_name="cTrader primary demo",
        environment="demo",
        synchronization_profile="complete_verification",
        evidence_categories=["trades", "orders", "deals", "positions", "account", "balance", "equity", "margin", "history", "symbols"],
        idempotency_key="ctrader-e2e-enrollment-0001",
        metadata={},
    )
    enrollment_id = enrollment["enrollment_id"]

    started = ctrader_enrollment_module.ctrader_enrollment_adapter.start_authorization(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
        browser_origin="https://tradingtruthlayer.com",
    )
    state = (parse_qs(urlparse(started["authorization_url"]).query).get("state") or [None])[0]
    assert state
    assert started["authorization_url"].startswith("https://id.ctrader.com/")
    assert started["_oauth_cookie_secure"] is True

    authorization = (
        db.query(ProviderAuthorizationModel)
        .filter_by(workspace_id=41, enrollment_id=enrollment_id)
        .one()
    )
    assert authorization.status == "pending"
    assert authorization.state_hash
    assert authorization.credential_ciphertext is None

    def fake_exchange(**kwargs):
        assert kwargs["code"] == "synthetic-one-time-code"
        assert kwargs["client_id"] == "ttl-test-client"
        assert kwargs["client_secret"] == "ttl-test-client-secret"
        assert kwargs["redirect_uri"] == "https://tradingtruthlayer.com/ctrader/oauth/callback"
        return {
            "access_token": "synthetic-ctrader-access-token",
            "refresh_token": "synthetic-ctrader-refresh-token",
            "expires_in": 3600,
            "scope": "accounts",
        }

    monkeypatch.setattr(ctrader_enrollment_module, "exchange_ctrader_authorization_code", fake_exchange)
    completed = ctrader_enrollment_module.ctrader_enrollment_adapter.complete_authorization(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
        code="synthetic-one-time-code",
        state=state,
    )
    assert completed["status"] == "ACCOUNT_DISCOVERY_REQUIRED"
    assert completed["scope"] == "accounts"

    db.refresh(authorization)
    assert authorization.status == "authorized"
    assert authorization.state_hash is None
    assert "synthetic-ctrader-access-token" not in str(authorization.credential_ciphertext)
    assert open_provider_enrollment_credentials(authorization.credential_ciphertext) == {
        "access_token": "synthetic-ctrader-access-token",
        "refresh_token": "synthetic-ctrader-refresh-token",
    }

    def fake_discovery(**kwargs):
        assert kwargs["access_token"] == "synthetic-ctrader-access-token"
        assert kwargs["environment"] == "demo"
        return [{"provider_account_id": "987654321"}]

    monkeypatch.setattr(
        ctrader_enrollment_module,
        "CTraderAdapter",
        SimpleNamespace(discover_authorized_accounts=staticmethod(fake_discovery)),
    )
    monkeypatch.setattr(
        ctrader_enrollment_module,
        "normalize_authorized_accounts",
        lambda raw_accounts, *, environment: [
            {
                "account_id": "987654321",
                "broker_title_short": "Demo Broker",
                "trader_login": "700001",
                "environment": "demo",
                "eligible": True,
            }
        ],
    )

    discovered = ctrader_enrollment_module.ctrader_enrollment_adapter.discover_accounts(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
    )
    assert len(discovered["accounts"]) == 1
    selected_account = discovered["accounts"][0]
    assert selected_account["account_ref"] != "987654321"
    assert "987654321" not in str(selected_account)
    assert selected_account["eligible"] is True
    assert selected_account["environment"] == "demo"

    selected = ctrader_enrollment_module.ctrader_enrollment_adapter.select_account(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
        snapshot_id=discovered["snapshot_id"],
        revision=discovered["revision"],
        account_ref=selected_account["account_ref"],
    )
    assert selected["status"] == "account_selected"

    connection_id = "41:cTrader:cTrader primary demo"
    from app.services.evidence_registry_v2.persistence import database as registry_database
    from app.services.provider_source_context.service import provider_source_context_service

    def persist_test_authentication_evidence(
        record,
        *,
        canonical_payload=None,
        provenance_payload=None,
        payload_hash=None,
        evidence_payload_size=None,
        db_session=None,
    ):
        db_session.add(
            EvidenceRegistryModel(
                canonical_evidence_id=record.canonical_evidence_id,
                workspace_id=record.workspace_id,
                provider_id=record.provider_id,
                evidence_type=record.evidence_type,
                evidence_hash=record.evidence_hash,
                evidence_version=record.evidence_version,
                lifecycle=record.lifecycle.value if hasattr(record.lifecycle, "value") else record.lifecycle,
                synchronization_batch=record.synchronization_batch,
                synchronization_session=record.synchronization_session,
                registered_at=record.registered_at,
                provider_name=record.provider.provider_name,
                provider_platform=record.provider.provider_platform,
                broker_server=record.provider.broker_server,
                broker_account_id=record.provider.broker_account_id,
                broker_account_name=record.provider.broker_account_name,
                account_state=record.provider.account_state,
                account_currency=record.provider.account_currency,
                metadata_payload=record.metadata,
                canonical_payload=canonical_payload,
                provenance_payload=provenance_payload,
                payload_hash=payload_hash,
                evidence_payload_size=evidence_payload_size,
            )
        )
        db_session.flush()

    monkeypatch.setattr(
        registry_database.database_evidence_registry_persistence,
        "save",
        persist_test_authentication_evidence,
    )
    monkeypatch.setattr(
        provider_source_context_service,
        "get_connection_binding",
        lambda **_kwargs: {
            "psc_id": "psc:test-ctrader-source-context",
            "state": "ACTIVE",
        },
    )
    monkeypatch.setattr(
        ctrader_enrollment_module.provider_connections_service.persistence,
        "workspace_connections",
        lambda workspace_id: [],
    )
    captured = {}

    def fake_create_connection(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(id=connection_id)

    monkeypatch.setattr(
        ctrader_enrollment_module.provider_connections_service,
        "create_desktop_connection",
        fake_create_connection,
    )

    finalized = ctrader_enrollment_module.ctrader_enrollment_adapter.finalize(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
    )
    assert finalized["status"] == "completed"
    assert finalized["provider_connection_id"] == connection_id
    assert finalized["connection"]["status"] == "disconnected"
    assert finalized["connection"]["verified"] is False
    assert captured["provider"] == "cTrader"
    assert captured["credentials"]["account_id"] == "987654321"
    assert 0 < captured["credentials"]["expires_in"] <= 3600
    assert "access_token" not in captured["credentials"]
    assert "refresh_token" not in captured["credentials"]
    assert captured["ctrader_enrollment_token_bundle"] == {
        "access_token": "synthetic-ctrader-access-token",
        "refresh_token": "synthetic-ctrader-refresh-token",
    }

    binding = (
        db.query(ProviderConnectionAccountBindingModel)
        .filter_by(workspace_id=41, enrollment_id=enrollment_id)
        .one()
    )
    assert binding.provider_connection_id == connection_id
    assert binding.account_ref == selected_account["account_ref"]
    assert binding.account_identity_ciphertext
    db.refresh(authorization)
    assert authorization.credential_ciphertext is None
    assert authorization.credential_vault_ref == f"provider_connection:{connection_id}"

    authentication = (
        db.query(EvidenceRegistryModel)
        .filter_by(workspace_id=41, evidence_type="AUTHENTICATION")
        .one()
    )
    assert authentication.broker_account_id == "987654321"
    assert authentication.metadata_payload["source_engine"] == "DESKTOP_TRADING_ENGINE"
    assert authentication.metadata_payload["provider_source_context_id"] == "psc:test-ctrader-source-context"
    assert authentication.metadata_payload["authentication_state"] == "AUTHORIZED"
    assert authentication.metadata_payload["permissions"] == ["accounts"]
    expected_authorized_at = authorization.authorized_at
    if expected_authorized_at.tzinfo is None or expected_authorized_at.utcoffset() is None:
        expected_authorized_at = expected_authorized_at.replace(tzinfo=timezone.utc)
    else:
        expected_authorized_at = expected_authorized_at.astimezone(timezone.utc)
    assert authentication.metadata_payload["observed_at"] == expected_authorized_at.isoformat()
    assert authentication.metadata_payload["token_expiration"]
    assert authentication.metadata_payload["credential_material_exposed"] is False
    assert "synthetic-ctrader-access-token" not in str(authentication.metadata_payload)
    assert "synthetic-ctrader-refresh-token" not in str(authentication.metadata_payload)
    assert "ciphertext" not in str(authentication.canonical_payload).lower()
    assert authentication.canonical_payload["provenance"]["provider_enrollment_id"] == enrollment_id

    # Repeating completed finalization is idempotent and does not trigger a
    # separate reconciliation action or rematerialize authentication evidence.
    repeated = ctrader_enrollment_module.ctrader_enrollment_adapter.finalize(
        db,
        workspace_id=41,
        enrollment_id=enrollment_id,
        user_id=72,
    )
    assert repeated["status"] == "completed"
    assert repeated["provider_connection_id"] == connection_id
    assert "authentication_evidence" not in repeated
    assert (
        db.query(EvidenceRegistryModel)
        .filter_by(workspace_id=41, evidence_type="AUTHENTICATION")
        .count()
        == 1
    )

    with pytest.raises(ctrader_enrollment_module.CTraderOAuthAuthorizationError):
        ctrader_enrollment_module.ctrader_enrollment_adapter.complete_authorization(
            db,
            workspace_id=41,
            enrollment_id=enrollment_id,
            user_id=72,
            code="synthetic-one-time-code",
            state=state,
        )



def test_native_connector_desktop_creation_skips_legacy_bridge_and_oauth(enrollment_context, monkeypatch):
    _enrollment_service, db = enrollment_context
    captured = {}
    registry = ConnectionRegistry()
    persistence = MemoryConnectionPersistence()
    desktop_service = ProviderConnectionsService(registry=registry, persistence=persistence)

    monkeypatch.setattr(
        "app.services.entitlements_v2.provider_connection_capacity.provider_connection_metering_enabled",
        lambda: False,
    )
    monkeypatch.setattr(
        desktop_service,
        "_find_existing_connection_for_create",
        lambda **_kwargs: None,
    )

    def fail_legacy_bridge_lookup(_provider):
        raise AssertionError("Native connector finalization must not resolve a legacy bridge.")

    monkeypatch.setattr(
        provider_connections_service_module,
        "get_bridge_definition",
        fail_legacy_bridge_lookup,
    )

    def fake_build_desktop_provider(**kwargs):
        captured["runtime_credentials"] = dict(kwargs["credentials"])
        captured["require_runtime"] = kwargs["require_runtime"]
        return SimpleNamespace(connected=False)

    monkeypatch.setattr(desktop_service, "_build_desktop_provider", fake_build_desktop_provider)
    monkeypatch.setattr(
        desktop_service,
        "_stage_provider_connection_create",
        lambda runtime_connection, **_kwargs: (False, None),
    )

    registered = {}

    def fake_register(runtime, **_kwargs):
        registered["connection"] = runtime.connection
        return runtime.connection

    monkeypatch.setattr(desktop_service, "_register_connection", fake_register)

    result = desktop_service.create_desktop_connection(
        workspace_id=41,
        provider="Test Native",
        connection_name="Native connector controlled connection",
        environment="demo",
        synchronization_profile="complete_verification",
        evidence_categories=["trades", "orders", "positions", "account"],
        credentials={},
        credential_reference=None,
        db=db,
        actor_user_id=72,
        defer_runtime_activation=True,
        native_connector_enrollment_id="native-enrollment-controlled",
        native_connector_id="9fdf5524-2ac2-4ae7-a46a-13746b5aa8c3",
        native_account_identity_ciphertext="authenticated-encrypted-native-account",
        native_account_ref="b" * 64,
        native_account_projection={
            "account_ref": "b" * 64,
            "account_name": "Demo Account",
            "account_type": "netting",
            "currency": "USD",
            "status": "active",
            "environment": "demo",
        },
    )

    connection = registered["connection"]
    configuration = connection.configuration
    native_metadata = configuration["native_connector_enrollment"]
    assert result.id == connection.id
    assert connection.status.value == "disconnected"
    assert connection.connected is False
    assert connection.verified is False
    assert configuration["bridge"] == {
        "mode": "native_connector",
        "name": None,
        "version": None,
        "pairing_supported": False,
        "pairing_state": "not_applicable",
    }
    assert result.bridge_required is False
    assert result.bridge_download_url is None
    assert result.bridge_pairing_token is None
    assert captured["require_runtime"] is False
    assert captured["runtime_credentials"] == {}
    assert native_metadata["enrollment_id"] == "native-enrollment-controlled"
    assert native_metadata["connector_id"] == "9fdf5524-2ac2-4ae7-a46a-13746b5aa8c3"
    assert native_metadata["account_identity_ciphertext"] == "authenticated-encrypted-native-account"
    assert native_metadata["account_ref"] == "b" * 64
    assert "access_token" not in str(configuration)
    assert "refresh_token" not in str(configuration)
    assert "password" not in str(configuration)


def test_ctrader_desktop_finalization_uses_server_only_tokens_and_persists_ciphertext(
    monkeypatch,
):
    captured = {}
    registry = ConnectionRegistry()
    persistence = MemoryConnectionPersistence()
    service = ProviderConnectionsService(registry=registry, persistence=persistence)
    token_encryption_key = Fernet.generate_key().decode("ascii")
    account_identity_key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY", account_identity_key)
    monkeypatch.setattr(settings, "CTRADER_TOKEN_ENCRYPTION_KEY", SecretStr(token_encryption_key))
    monkeypatch.setattr(settings, "CTRADER_CLIENT_ID", "ttl-test-client")
    monkeypatch.setattr(settings, "CTRADER_CLIENT_SECRET", SecretStr("ttl-test-client-secret"))

    monkeypatch.setattr(
        "app.services.entitlements_v2.provider_connection_capacity.provider_connection_metering_enabled",
        lambda: False,
    )
    monkeypatch.setattr(
        service,
        "_find_existing_connection_for_create",
        lambda **_kwargs: None,
    )
    def fake_build_desktop_provider(**kwargs):
        captured["runtime_credentials"] = dict(kwargs["credentials"])
        return SimpleNamespace(connected=False)

    monkeypatch.setattr(
        service,
        "_build_desktop_provider",
        fake_build_desktop_provider,
    )
    monkeypatch.setattr(
        service,
        "_stage_provider_connection_create",
        lambda runtime_connection, **_kwargs: (False, None),
    )

    registered = {}

    def fake_register(runtime, **_kwargs):
        registered["connection"] = runtime.connection
        return runtime.connection

    monkeypatch.setattr(service, "_register_connection", fake_register)

    account_identity_ciphertext = seal_provider_account_identity("987654321")
    result = service.create_desktop_connection(
        workspace_id=41,
        provider="cTrader",
        connection_name="Enrollment handoff test",
        environment="demo",
        synchronization_profile="complete_verification",
        evidence_categories=["trades", "orders", "deals", "positions", "account", "balance", "equity", "margin", "history", "symbols"],
        # This is the safe ordinary settings payload. OAuth token values are
        # supplied separately through the internal server-only argument.
        credentials={"account_id": "987654321", "expires_in": 3600},
        credential_reference=None,
        actor_user_id=72,
        defer_runtime_activation=True,
        ctrader_enrollment_token_bundle={
            "access_token": "server-only-access-token",
            "refresh_token": "server-only-refresh-token",
        },
        ctrader_account_identity_ciphertext=account_identity_ciphertext,
        ctrader_account_ref="a" * 64,
        ctrader_enrollment_id="enrollment-handoff-test",
        ctrader_account_projection={
            "account_ref": "a" * 64,
            "account_name": "Demo portfolio",
            "account_type": "Cash",
            "currency": "USD",
            "status": "active",
            "environment": "demo",
        },
    )

    persisted = registered["connection"].configuration
    assert result.id == registered["connection"].id
    assert registered["connection"].status.value == "disconnected"
    assert captured["runtime_credentials"]["access_token"] == "server-only-access-token"
    assert captured["runtime_credentials"]["refresh_token"] == "server-only-refresh-token"
    token_envelope = persisted[provider_connections_service_module.CTRADER_OAUTH_VAULT_KEY]
    assert token_envelope["status"] == "ACTIVE"
    assert token_envelope["ciphertext"] != "server-only-access-token"
    assert token_envelope["ciphertext"] != "server-only-refresh-token"
    assert open_token_bundle(
        encryption_key=token_encryption_key,
        workspace_id=41,
        connection_id=registered["connection"].id,
        envelope=token_envelope,
    ) == {
        "access_token": "server-only-access-token",
        "refresh_token": "server-only-refresh-token",
    }
    assert persisted["ctrader_account_identity_ciphertext"] == account_identity_ciphertext
    assert persisted["ctrader_account_ref"] == "a" * 64
    assert persisted["ctrader_enrollment_id"] == "enrollment-handoff-test"
    assert "account_id" not in persisted.get("credentials", {})
    assert "access_token" not in persisted.get("credentials", {})

    # Rehydrate the persisted connection through the normal runtime boundary.
    # Account identity and OAuth tokens must be recovered only in process memory.
    hydrated = {}

    def capture_hydrated_credentials(**kwargs):
        hydrated.update(kwargs)
        return SimpleNamespace(connected=False)

    monkeypatch.setattr(service, "_build_desktop_provider", capture_hydrated_credentials)
    runtime = service._hydrate_runtime_connection(registered["connection"], connect=False)
    assert runtime.connection.id == result.id
    assert hydrated["credentials"]["account_id"] == "987654321"
    assert hydrated["credentials"]["access_token"] == "server-only-access-token"
    assert hydrated["credentials"]["refresh_token"] == "server-only-refresh-token"
    assert "987654321" not in str(persisted)
    assert "server-only-access-token" not in str(persisted)
    assert "server-only-refresh-token" not in str(persisted)

    # The canonical adapter obtains application credentials from TTL backend
    # settings while using the decrypted account/token material in memory.
    adapter = service._resolve_desktop_adapter(
        provider="cTrader",
        environment="demo",
        credentials=hydrated["credentials"],
        require_runtime=False,
    )
    assert adapter.client_id == "ttl-test-client"
    assert adapter.client_secret == "ttl-test-client-secret"
    assert adapter.access_token == "server-only-access-token"
    assert adapter.refresh_token == "server-only-refresh-token"
    assert adapter.requested_account_id == "987654321"
    assert adapter.environment == "demo"
    assert "refresh_token" not in persisted.get("credentials", {})
    assert "987654321" not in str(persisted)
    assert "server-only-access-token" not in str(persisted)
    assert "server-only-refresh-token" not in str(persisted)



def _native_evidence_context(**overrides):
    values = {
        "workspace_id": 41,
        "provider_key": "test_native",
        "provider_label": "Test Native",
        "provider_connection_id": "connection-native-0001",
        "account_ref": "a" * 64,
        "account_projection": {
            "account_name": "Demo portfolio",
            "account_type": "Cash",
            "currency": "USD",
            "status": "active",
        },
        "environment": "demo",
        "synchronization_id": "native:connector-1:command-1",
        "synchronization_session": "connector-1",
        "synchronization_batch": "command-1",
        "sequence": 1,
        "connector_id": "connector-1",
        "connector_version": "1.2.0",
        "connector_fingerprint": "b" * 64,
        "enrollment_id": "enrollment-native-0001",
        "provider_source_context_id": "psc-native-0001",
        "command_id": "command-1",
        "synchronization_method": "synchronize_history",
    }
    values.update(overrides)
    return values


def _native_trade_record(**overrides):
    record = {
        "evidence_type": "TRADE",
        "status": "CLOSED",
        "provider_ids": {"trade_id": "broker-trade-123"},
        "instrument": {"symbol": "EURUSD", "asset_class": "FX"},
        "trading": {
            "side": "BUY",
            "volume": 0.1,
            "entry_price": 1.085,
            "exit_price": 1.092,
            "net_pnl": 70.0,
            "currency": "USD",
        },
        "timing": {"opened_at": "2026-12-20T10:00:00Z", "closed_at": "2026-12-20T11:00:00Z"},
        "raw_payload": {
            "ticket": 123,
            "accountId": "987654321",
            "nested": {"broker_account_id": "987654321", "providerField": "preserved"},
        },
        "custom_fields": {"trade_status": "closed", "broker_trade_id": "broker-trade-123"},
        "tags": ["native", "history"],
    }
    record.update(overrides)
    return record


def test_native_evidence_conversion_preserves_opaque_account_and_redacts_raw_identity():
    record = _native_trade_record()
    evidence = _native_raw_evidence(record, **_native_evidence_context())

    assert evidence.evidence_type.value == "TRADE"
    assert evidence.metadata.account.broker_account_id == "a" * 64
    assert evidence.provider_ids.trade_id == "broker-trade-123"
    assert evidence.instrument.symbol == "EURUSD"
    assert evidence.trading.net_pnl == 70.0
    assert evidence.timing.opened_at.isoformat() == "2026-12-20T10:00:00+00:00"
    assert evidence.raw_payload == {
        "ticket": 123,
        "nested": {"providerField": "preserved"},
    }
    assert "987654321" not in str(evidence.to_dict())


def test_native_evidence_hash_is_stable_across_history_and_incremental_replays():
    record = _native_trade_record()
    history = _native_raw_evidence(
        record,
        **_native_evidence_context(
            synchronization_id="native:connector-1:history-1",
            synchronization_batch="history-1",
            command_id="history-1",
            synchronization_method="synchronize_history",
            sequence=1,
        ),
    )
    incremental = _native_raw_evidence(
        record,
        **_native_evidence_context(
            synchronization_id="native:connector-1:incremental-2",
            synchronization_batch="incremental-2",
            command_id="incremental-2",
            synchronization_method="synchronize_incremental",
            sequence=9,
        ),
    )

    assert history.evidence_hash == incremental.evidence_hash
    assert history.synchronization_id != incremental.synchronization_id


@pytest.mark.parametrize(
    ("record", "expected_code"),
    [
        (
            {"evidence_type": "CUSTOM", "raw_payload": {}},
            "native_evidence_type_not_supported",
        ),
        (
            {
                "evidence_type": "TRADE",
                "provider_ids": {"trade_id": "trade-1"},
                "timing": {"opened_at": "2026-12-20T10:00:00"},
            },
            "native_evidence_timestamp_timezone_required",
        ),
        (
            {
                "evidence_type": "TRADE",
                "provider_ids": {"trade_id": "trade-1"},
                "timing": {"opened_at": "2026-12-20T10:00:00Z"},
                "trading": {"net_pnl": float("inf")},
            },
            "native_evidence_numeric_invalid",
        ),
    ],
)
def test_native_evidence_rejects_unsupported_or_malformed_records(record, expected_code):
    with pytest.raises(ProviderEnrollmentError) as error:
        _native_raw_evidence(record, **_native_evidence_context())
    assert error.value.code == expected_code


def test_native_command_response_redaction_removes_nested_account_ids_but_keeps_trade_ids():
    sanitized = ProviderEnrollmentService._redact_native_records_for_storage([
        {
            "evidence_type": "TRADE",
            "provider_ids": {"trade_id": "broker-trade-123"},
            "raw_payload": {
                "account_id": "987654321",
                "accountId": "987654321",
                "brokerAccountId": "987654321",
                "nested": {
                    "provider_account_id": "987654321",
                    "providerField": "preserved",
                },
            },
        }
    ])

    assert sanitized[0]["provider_ids"]["trade_id"] == "broker-trade-123"
    assert sanitized[0]["raw_payload"] == {
        "nested": {"providerField": "preserved"},
    }
    assert "987654321" not in str(sanitized)


def test_native_connector_discovery_summary_exposes_only_opaque_account_projection():
    row = ProviderConnectorCommandModel(
        id="command-discovery-0001",
        connector_id="connector-native-0001",
        provider_key="metatrader_5",
        account_ref=None,
        command_type="discover_accounts",
        idempotency_key="native-discovery-summary-0001",
        payload_json={},
        response_json={
            "snapshot_id": "snapshot-safe-0001",
            "revision": "revision-safe-0001",
            "observed_at": "2026-12-26T06:00:00Z",
            "expires_at": "2026-12-26T06:15:00Z",
            "accounts": [{
                "account_ref": "a" * 64,
                "account_name": "Demo account",
                "account_type": "MetaTrader 5",
                "currency": "USD",
                "status": "connected",
                "environment": "demo",
                "eligible": True,
                "account_identity_ciphertext": "encrypted-identity-must-not-be-exposed",
                "agent_account_ref": "b" * 64,
                "agent_installation_ref": "c" * 64,
                "agent_inventory_sha256": "d" * 64,
                "account_id": "987654321",
                "access_token": "must-not-be-exposed",
            }],
            "private_key": "must-not-be-exposed",
        },
        status="completed",
        expires_at=None,
        claimed_at=None,
        completed_at=None,
    )

    summary = ProviderEnrollmentService._serialize_connector_command_summary(row)
    response = summary["response_summary"]
    assert response["snapshot_id"] == "snapshot-safe-0001"
    assert response["revision"] == "revision-safe-0001"
    assert response["accounts"] == [{
        "account_ref": "a" * 64,
        "account_name": "Demo account",
        "account_type": "MetaTrader 5",
        "currency": "USD",
        "status": "connected",
        "environment": "demo",
        "eligible": True,
    }]
    serialized = str(summary)
    assert "encrypted-identity-must-not-be-exposed" not in serialized
    assert "987654321" not in serialized
    assert "access_token" not in serialized
    assert "private_key" not in serialized
    assert "agent_account_ref" not in serialized


def test_native_connector_command_summary_exposes_ingestion_receipt_only():
    row = ProviderConnectorCommandModel(
        id="command-native-0001",
        connector_id="connector-native-0001",
        provider_key="test_native",
        account_ref="a" * 64,
        command_type="synchronize_history",
        idempotency_key="native-summary-test-0001",
        payload_json={},
        response_json={
            "records": [{"raw_payload": {"provider_account_id": "987654321"}}],
            "ingestion": {
                "status": "completed",
                "uea_status": "SUCCESS",
                "raw_evidence_count": 2,
                "processed": 2,
                "registered": 1,
                "duplicates": 1,
                "registry_receipt_count": 1,
                "provider_source_context_id": "psc-native-0001",
                "private_key": "must-not-be-exposed",
            },
            "access_token": "must-not-be-exposed",
        },
        status="completed",
        expires_at=None,
        claimed_at=None,
        completed_at=None,
    )

    summary = ProviderEnrollmentService._serialize_connector_command_summary(row)
    ingestion = summary["response_summary"]["ingestion"]
    assert ingestion["status"] == "completed"
    assert ingestion["raw_evidence_count"] == 2
    assert ingestion["registry_receipt_count"] == 1
    assert "private_key" not in ingestion
    assert "records" not in summary["response_summary"]
    assert "access_token" not in str(summary)
    assert "987654321" not in str(summary)


def test_identity_authentication_requirement_accepts_desktop_oauth_and_gateway_handshake():
    from app.services.claim_operations_v2.models import (
        CLAIM_EVIDENCE_MATRIX,
        ClaimType,
        normalize_lifecycle_requirement_profile,
    )

    requirement = next(
        item for item in CLAIM_EVIDENCE_MATRIX[ClaimType.IDENTITY]
        if str(item.evidence_type).strip().lower() == "authentication"
    )
    assert requirement.is_lifecycle_required is True
    assert set(requirement.source_engines) == {
        "DESKTOP_TRADING_ENGINE",
        "GATEWAY_ENGINE",
    }

    # Saved claims carrying the previous Gateway-only profile are normalized
    # without changing the REQUIRED lifecycle obligation.
    from dataclasses import replace
    from app.services.claim_operations_v2.models import EvidenceRequirementProfile

    legacy_profile = EvidenceRequirementProfile(
        claim_type=ClaimType.IDENTITY,
        requirements=(replace(requirement, source_engines=("GATEWAY_ENGINE",)),),
    )
    normalized = normalize_lifecycle_requirement_profile(legacy_profile)
    normalized_authentication = normalized.requirements[0]
    assert set(normalized_authentication.source_engines) == {
        "DESKTOP_TRADING_ENGINE",
        "GATEWAY_ENGINE",
    }
    assert normalized_authentication.is_lifecycle_required is True


def test_oauth_authentication_projection_is_idempotent_and_credential_free(
    enrollment_context,
    monkeypatch,
):
    service, db = enrollment_context
    from app.models.evidence_registry import EvidenceRegistryModel
    from app.services.evidence_registry_v2.persistence import database as registry_database
    from app.services.provider_source_context.service import provider_source_context_service

    created = _create(service, db, provider_key="ctrader", metadata={"provider_region": "eu"})
    row = service._get(db, workspace_id=41, enrollment_id=created["enrollment_id"], lock=False)
    row.status = "completed"
    binding = SimpleNamespace(
        id="binding-id",
        workspace_id=41,
        enrollment_id=row.id,
        provider_connection_id="41:cTrader:Demo",
        authorization_id="authorization-id",
        account_identity_ciphertext=seal_provider_account_identity("123456789"),
        account_projection_json={
            "account_name": "Test Demo Account",
            "account_type": "HEDGED",
            "currency": "USD",
            "environment": "demo",
        },
    )
    authorized_at = datetime(2026, 12, 28, 7, 53, 44, tzinfo=timezone.utc)
    authorization = SimpleNamespace(
        id="authorization-id",
        status="authorized",
        authorized_at=authorized_at,
        scopes=["accounts"],
        authorization_context_json={
            "environment": "demo",
            "access_token_expires_at": "2027-01-27T17:53:44.424382+00:00",
        },
        provider_subject_ref_hash=None,
        expires_at=None,
    )
    captured = []
    monkeypatch.setattr(
        provider_source_context_service,
        "get_connection_binding",
        lambda **_kwargs: {"psc_id": "psc:unit-test"},
    )

    def save(record, **kwargs):
        captured.append((record, kwargs))
        kwargs["db_session"].add(
            EvidenceRegistryModel(
                canonical_evidence_id=record.canonical_evidence_id,
                workspace_id=record.workspace_id,
                provider_id=record.provider_id,
                evidence_type=record.evidence_type,
                evidence_hash=record.evidence_hash,
                evidence_version=record.evidence_version,
                lifecycle=record.lifecycle.value,
                synchronization_batch=record.synchronization_batch,
                synchronization_session=record.synchronization_session,
                registered_at=record.registered_at,
                provider_name=record.provider.provider_name,
                provider_platform=record.provider.provider_platform,
                broker_account_id=record.provider.broker_account_id,
                broker_account_name=record.provider.broker_account_name,
                account_state=record.provider.account_state,
                account_currency=record.provider.account_currency,
                metadata_payload=record.metadata,
                canonical_payload=kwargs["canonical_payload"],
                provenance_payload=kwargs["provenance_payload"],
                payload_hash=kwargs["payload_hash"],
                evidence_payload_size=kwargs["evidence_payload_size"],
            )
        )
        kwargs["db_session"].flush()

    monkeypatch.setattr(registry_database.database_evidence_registry_persistence, "save", save)

    evidence_id, created_first = service._ensure_oauth_authentication_evidence(
        db,
        row=row,
        binding=binding,
        authorization=authorization,
    )
    assert created_first is True
    assert evidence_id.startswith("CE-")
    evidence = db.query(EvidenceRegistryModel).filter_by(canonical_evidence_id=evidence_id).one()
    assert evidence.evidence_type == "AUTHENTICATION"
    normalized_authorized_at = authorized_at
    if normalized_authorized_at.tzinfo is None or normalized_authorized_at.utcoffset() is None:
        normalized_authorized_at = normalized_authorized_at.replace(tzinfo=timezone.utc)
    else:
        normalized_authorized_at = normalized_authorized_at.astimezone(timezone.utc)
    normalized_registered_at = evidence.registered_at
    if normalized_registered_at.tzinfo is None or normalized_registered_at.utcoffset() is None:
        normalized_registered_at = normalized_registered_at.replace(tzinfo=timezone.utc)
    else:
        normalized_registered_at = normalized_registered_at.astimezone(timezone.utc)
    assert normalized_registered_at > normalized_authorized_at
    assert evidence.canonical_payload["timing"]["observed_at"] == normalized_authorized_at.isoformat()
    assert evidence.metadata_payload["provider_source_context_id"] == "psc:unit-test"
    assert evidence.metadata_payload["token_expiration"] == "2027-01-27T17:53:44.424382+00:00"
    assert evidence.metadata_payload["permissions"] == ["accounts"]
    assert evidence.metadata_payload["credential_material_exposed"] is False
    serialized = str(evidence.canonical_payload) + str(evidence.metadata_payload) + str(evidence.provenance_payload)
    assert "synthetic-access-token-do-not-log" not in serialized
    assert "synthetic-refresh-token-do-not-log" not in serialized
    assert "ciphertext" not in serialized.lower()

    evidence_id_again, created_again = service._ensure_oauth_authentication_evidence(
        db,
        row=row,
        binding=binding,
        authorization=authorization,
    )
    assert evidence_id_again == evidence_id
    assert created_again is False
    assert len(captured) == 1


def test_oauth_authentication_projection_rejects_mismatched_account_binding(
    enrollment_context,
    monkeypatch,
):
    service, db = enrollment_context
    from app.services.provider_source_context.service import provider_source_context_service

    created = _create(service, db, provider_key="ctrader")
    row = service._get(db, workspace_id=41, enrollment_id=created["enrollment_id"], lock=False)
    binding = SimpleNamespace(
        id="binding-id",
        workspace_id=42,
        enrollment_id=row.id,
        provider_connection_id="42:cTrader:Demo",
        authorization_id="authorization-id",
        account_identity_ciphertext=seal_provider_account_identity("123456789"),
        account_projection_json={"environment": "demo"},
    )
    authorization = SimpleNamespace(
        id="authorization-id",
        status="authorized",
        authorized_at=datetime(2026, 12, 28, tzinfo=timezone.utc),
        scopes=["accounts"],
        authorization_context_json={"environment": "demo"},
        provider_subject_ref_hash=None,
        expires_at=None,
    )
    with pytest.raises(ProviderEnrollmentError) as error:
        service._ensure_oauth_authentication_evidence(
            db,
            row=row,
            binding=binding,
            authorization=authorization,
        )
    assert error.value.code == "authentication_evidence_binding_mismatch"
