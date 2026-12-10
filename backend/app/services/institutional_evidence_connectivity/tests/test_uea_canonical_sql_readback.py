"""SQLite-file integration tests for the real UEA -> canonical SQL Registry boundary.

These tests create an isolated temporary SQLite file per test. They exercise the
production UniversalEvidenceSynchronizer and DatabaseEvidenceRegistryPersistence;
no in-memory Registry/UEA doubles or application .env are used.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker

from app.core.db import Base
from app.models.evidence_registry import EvidenceRegistryModel
from app.services.evidence_registry_v2.persistence.database import (
    DatabaseEvidenceRegistryPersistence,
    database_evidence_registry_persistence,
)
from app.services.institutional_evidence_connectivity.contracts.common import (
    AcquisitionDispatchFamily,
    AcquisitionPurpose,
    MetricPolicy,
    Pillar,
    RegistrationOutcome,
    RouteSelectionMode,
    TransportOutcome,
)
from app.services.institutional_evidence_connectivity.contracts.request import (
    EvidenceAcquisitionRequest,
    EvidenceRequirement,
    EvidenceScope,
    RoutePolicy,
    TimeScope,
)
from app.services.institutional_evidence_connectivity.contracts.route import AcquisitionRoute
from app.services.institutional_evidence_connectivity.integrations.institutional_uea_adapter import (
    InstitutionalRawEvidenceAdapter,
)
from app.services.institutional_evidence_connectivity.integrations.uea_registration import (
    UEARegistryRegistrationPort,
)
from app.services.institutional_evidence_connectivity.integrations.uea_metric_registry import (
    UEASourceMetricRegistry,
)
from app.services.institutional_evidence_connectivity.services.engine_dispatch import (
    EngineAcquisitionPayload,
)
from app.services.universal_evidence_adapter.synchronization.synchronizer import (
    UniversalEvidenceSynchronizer,
)


WORKSPACE_ID = 76123
PROFILE_ID = "iec-sql-integration-profile"
SOURCE_NODE_ID = "iec-sql-integration-node"
PSC_ID = "iec-sql-integration-psc"
CONNECTION_ID = "iec-sql-integration-connection"
SOURCE_SYSTEM_ID = "synthetic-institutional-source"
SCHEMA_VERSION = "1.1"
ACCOUNT_ID = "synthetic-account-001"


def _build_test_context(event_time: datetime):
    required_fields = (
        "deal_id",
        "account_id",
        "deal_time",
        "symbol",
        "realized_pnl",
    )
    optional_fields = ("commission",)
    scope = EvidenceScope(account_ids=(ACCOUNT_ID,))
    time_scope = TimeScope(
        start=event_time - timedelta(days=1),
        end=event_time + timedelta(days=1),
    )
    requirement = EvidenceRequirement(
        requirement_id="trading.deal.synthetic.sql-readback.v1",
        pillar_refs=(Pillar.TRADING,),
        claim_family="TRADING_PERFORMANCE",
        evidence_family="TRADING_ACTIVITY",
        record_types=("DEAL",),
        required_fields=required_fields,
        optional_fields=optional_fields,
        granularity="transaction",
        evidence_role="SUPPORTING",
        scope=scope,
        time_scope=time_scope,
        minimum_coverage_ratio=1.0,
        minimum_independent_sources=1,
        source_metric_policy=MetricPolicy.RAW_EVIDENCE_REQUIRED,
    )
    request = EvidenceAcquisitionRequest(
        workspace_id=WORKSPACE_ID,
        institutional_profile_id=PROFILE_ID,
        purpose=AcquisitionPurpose.CLAIM_EVIDENCE,
        requirements=(requirement,),
        request_id="iec-sql-readback-request",
        idempotency_key="iec-sql-readback-idempotency-v1",
        correlation_id="iec-sql-readback-correlation-v1",
        scope=scope,
        claim_ref="ucs-claim:synthetic-only:76123:1",
        requirement_profile_ref="ucs-profile:synthetic-deal-support-v1",
        requirement_profile_version="test-only-1",
        route_policy=RoutePolicy(selection_mode=RouteSelectionMode.ALL_ELIGIBLE),
        metadata={"test_marker": "SYNTHETIC_FIXTURE_ONLY"},
    )
    route = AcquisitionRoute(
        route_id="iec-sql-readback-route",
        workspace_id=WORKSPACE_ID,
        institutional_profile_id=PROFILE_ID,
        request_id=request.request_id,
        requirement_id=requirement.requirement_id,
        source_node_id=SOURCE_NODE_ID,
        psc_id=PSC_ID,
        connection_id=CONNECTION_ID,
        engine_name=None,
        adapter_ref="institutional-https-json-v1",
        authorization_grant_ref="synthetic-grant-readonly",
        capability_ref="synthetic-capability-test-only",
        capability_evidence_basis="TESTED",
        selected_by_policy="ALL_ELIGIBLE",
        selection_explanation=("isolated SQL persistence integration test",),
        requested_scope={"account_ids": [ACCOUNT_ID]},
        requested_time_scope=time_scope,
        requested_fields=tuple(sorted(set(required_fields) | set(optional_fields))),
        requested_record_types=("DEAL",),
        dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
        metadata={"test_marker": "SYNTHETIC_FIXTURE_ONLY"},
    )
    source_record = {
        "record_type": "DEAL",
        "source_record_id": "deal-synthetic-sql-0001",
        "observed_at": event_time,
        "effective_at": event_time,
        "scope": {"account_id": ACCOUNT_ID},
        "fields": {
            "deal_id": "deal-synthetic-sql-0001",
            "account_id": ACCOUNT_ID,
            "deal_time": event_time.isoformat().replace("+00:00", "Z"),
            "symbol": "EURUSD",
            "realized_pnl": 12.5,
            "commission": 0.8,
        },
        "raw_payload": {
            "deal_id": "deal-synthetic-sql-0001",
            "account_id": ACCOUNT_ID,
            "deal_time": event_time.isoformat().replace("+00:00", "Z"),
            "symbol": "EURUSD",
            "realized_pnl": 12.5,
            "commission": 0.8,
            "raw_preservation_marker": "SYNTHETIC_FIXTURE_ONLY",
        },
    }
    evidence = InstitutionalRawEvidenceAdapter().adapt_records(
        records=(source_record,),
        workspace_id=WORKSPACE_ID,
        institutional_profile_id=PROFILE_ID,
        source_node_id=SOURCE_NODE_ID,
        psc_id=PSC_ID,
        connection_id=CONNECTION_ID,
        source_system_id=SOURCE_SYSTEM_ID,
        source_schema_version=SCHEMA_VERSION,
        acquired_at=event_time + timedelta(seconds=1),
        source_environment="TEST",
        source_environment_label="SYNTHETIC_FIXTURE_ONLY",
    )
    payload = EngineAcquisitionPayload(
        transport_outcome=TransportOutcome.SUCCEEDED,
        availability_state="AVAILABLE",
        requested_scope={"account_ids": [ACCOUNT_ID]},
        returned_scope={"account_ids": [ACCOUNT_ID]},
        registration_payload=evidence,
        metadata={"test_marker": "SYNTHETIC_FIXTURE_ONLY"},
    )
    return request, route, evidence, payload, source_record


@pytest.fixture
def canonical_sql_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Bind the canonical Registry owner to a temporary SQLite file."""
    database_file = tmp_path / "isolated_iec_registry.sqlite3"
    engine = create_engine(
        f"sqlite:///{database_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    # Importing EvidenceRegistryModel registers the table on this application's
    # canonical Base. Only this temporary engine is initialized.
    Base.metadata.create_all(bind=engine, tables=[EvidenceRegistryModel.__table__])
    session_factory = sessionmaker(
        bind=engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )
    monkeypatch.setattr(
        database_evidence_registry_persistence,
        "session_factory",
        session_factory,
    )
    repository = DatabaseEvidenceRegistryPersistence(session_factory=session_factory)
    try:
        yield repository, database_file, session_factory
    finally:
        engine.dispose()


def _register_with_real_uea(request, route, payload):
    port = UEARegistryRegistrationPort(
        synchronizer_factory=UniversalEvidenceSynchronizer,
        registry_persistence=database_evidence_registry_persistence,
    )
    return port.register(request=request, route=route, payload=payload)


def test_real_uea_pipeline_writes_and_reads_canonical_sql_registry(canonical_sql_registry):
    repository, database_file, session_factory = canonical_sql_registry
    event_time = datetime.now(timezone.utc).replace(microsecond=0)
    request, route, evidence, payload, source_record = _build_test_context(event_time)

    receipt = _register_with_real_uea(request, route, payload)

    assert receipt.outcome == RegistrationOutcome.REGISTERED, receipt.errors
    assert len(receipt.registered_evidence_refs) == 1
    assert receipt.metadata["raw_evidence_registration_outcome"] == "REGISTERED"
    assert receipt.metadata["raw_evidence_reference_count"] == 1

    # Read the receipt through a new persistence object/session factory rather
    # than trusting an adapter's insert acknowledgement or the UEA in-memory map.
    persisted = repository.get_by_evidence_hash(
        evidence[0].evidence_hash,
        workspace_id=WORKSPACE_ID,
    )
    assert persisted is not None
    assert persisted.workspace_id == WORKSPACE_ID
    assert persisted.canonical_evidence_id == receipt.registered_evidence_refs[0]
    assert persisted.evidence_hash == evidence[0].evidence_hash
    assert str(getattr(persisted.evidence_type, "value", persisted.evidence_type)) == "INSTITUTIONAL_SOURCE_RECORD"
    assert persisted.metadata["institutional_source_record_id"] == source_record["source_record_id"]
    assert persisted.metadata["institutional_source_record_type"] == "DEAL"
    assert persisted.metadata["provider_source_context_id"] == PSC_ID
    assert persisted.metadata["institutional_source_connection_id"] == CONNECTION_ID

    # The canonical payload and provenance were persisted by the UEA's existing
    # DatabaseEvidenceRegistryPersistence implementation.
    from app.services.evidence_registry_v2.persistence.database import EvidenceRegistryModel

    with session_factory() as session:
        row = session.query(EvidenceRegistryModel).filter_by(
            workspace_id=WORKSPACE_ID,
            evidence_hash=evidence[0].evidence_hash,
        ).one()
        assert row.payload_hash == evidence[0].metadata.transport.payload_hash
        assert row.canonical_payload is not None
        assert row.provenance_payload is not None
        canonical_metadata = row.canonical_payload["metadata"]
        assert canonical_metadata["institutional_source_raw_payload"]["raw_preservation_marker"] == "SYNTHETIC_FIXTURE_ONLY"
        assert canonical_metadata["institutional_source_record_id"] == source_record["source_record_id"]
        assert canonical_metadata["institutional_source_environment"] == "TEST"
        assert canonical_metadata["institutional_source_environment_label"] == "SYNTHETIC_FIXTURE_ONLY"
        assert canonical_metadata["institutional_source_schema_version"] == SCHEMA_VERSION
        assert canonical_metadata["institutional_source_scope"] == {"account_id": ACCOUNT_ID}
        assert canonical_metadata["institutional_source_fields"]["realized_pnl"] == 12.5
        assert canonical_metadata["psc_id"] == PSC_ID
        assert canonical_metadata["source_node_id"] == SOURCE_NODE_ID
        assert canonical_metadata["institutional_profile_id"] == PROFILE_ID
        assert row.synchronization_session == f"iec-connection:{CONNECTION_ID}"
        assert session.query(func.count(EvidenceRegistryModel.canonical_evidence_id)).filter_by(
            workspace_id=WORKSPACE_ID
        ).scalar() == 1

    # Rehydrate the raw institutional record through the real canonical SQL
    # detail-read API after registration, not from the original adapter object.
    canonical_reader = UEASourceMetricRegistry(
        synchronizer_factory=UniversalEvidenceSynchronizer,
        registry_persistence=repository,
    )
    rehydrated = canonical_reader.read_institutional_raw_evidence_by_canonical_refs(
        workspace_id=WORKSPACE_ID,
        canonical_refs=receipt.registered_evidence_refs,
    )
    assert len(rehydrated) == 1
    raw_record = rehydrated[0]
    assert raw_record.canonical_evidence_id == receipt.registered_evidence_refs[0]
    assert raw_record.workspace_id == WORKSPACE_ID
    assert raw_record.evidence_hash == evidence[0].evidence_hash
    assert raw_record.payload_hash == evidence[0].metadata.transport.payload_hash
    assert raw_record.raw_payload_hash == evidence[0].metadata.transport.payload_hash
    assert raw_record.source_system_id == SOURCE_SYSTEM_ID
    assert raw_record.source_record_id == source_record["source_record_id"]
    assert raw_record.record_type == "DEAL"
    assert raw_record.schema_version == SCHEMA_VERSION
    assert raw_record.source_environment == "TEST"
    assert raw_record.institutional_profile_id == PROFILE_ID
    assert raw_record.source_node_id == SOURCE_NODE_ID
    assert raw_record.psc_id == PSC_ID
    assert raw_record.connection_id == CONNECTION_ID
    assert raw_record.scope == {"account_id": ACCOUNT_ID}
    assert raw_record.fields["realized_pnl"] == 12.5
    assert raw_record.raw_payload["raw_preservation_marker"] == "SYNTHETIC_FIXTURE_ONLY"
    assert raw_record.provenance_payload is not None

    assert database_file.is_file()
    assert repository.get_by_evidence_hash(
        evidence[0].evidence_hash,
        workspace_id=WORKSPACE_ID + 1,
    ) is None


def test_real_uea_idempotent_retry_returns_existing_durable_record_without_duplicate(canonical_sql_registry):
    repository, _database_file, session_factory = canonical_sql_registry
    event_time = datetime.now(timezone.utc).replace(microsecond=0)
    request, route, evidence, payload, _source_record = _build_test_context(event_time)

    first = _register_with_real_uea(request, route, payload)
    assert first.outcome == RegistrationOutcome.REGISTERED, first.errors

    # Re-adapt the same observation: identity material is stable across a retry,
    # while its acquisition timestamp may differ.
    request2, route2, evidence2, payload2, _ = _build_test_context(event_time)
    second = _register_with_real_uea(request2, route2, payload2)

    assert second.outcome == RegistrationOutcome.REGISTERED, second.errors
    assert second.registered_evidence_refs == first.registered_evidence_refs
    assert evidence2[0].evidence_hash == evidence[0].evidence_hash

    from app.services.evidence_registry_v2.persistence.database import EvidenceRegistryModel

    with session_factory() as session:
        count = session.query(func.count(EvidenceRegistryModel.canonical_evidence_id)).filter_by(
            workspace_id=WORKSPACE_ID,
            evidence_hash=evidence[0].evidence_hash,
        ).scalar()
    assert count == 1
    assert repository.get_by_evidence_hash(
        evidence[0].evidence_hash,
        workspace_id=WORKSPACE_ID,
    ).canonical_evidence_id == first.registered_evidence_refs[0]
