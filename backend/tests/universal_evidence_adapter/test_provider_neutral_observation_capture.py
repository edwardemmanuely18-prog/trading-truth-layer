from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    EvidenceTiming,
    EvidenceType,
    RawEvidence,
)
from app.services.universal_evidence_adapter.domain.transport.raw_metadata import (
    BrokerAccountInformation,
    ProviderInformation,
    RawMetadata,
    SynchronizationInformation,
    TransportInformation,
    WorkspaceInformation,
)
from app.services.universal_evidence_adapter.domain.transport.observation_capture import (
    capture_point_in_time_observation,
)
from app.services.universal_evidence_adapter.synchronization.canonicalizer import (
    EvidenceCanonicalizer,
)
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceRegistry,
)
from app.services.universal_evidence_adapter.synchronization.synchronizer import (
    EvidenceSynchronizer,
)


def _raw_evidence(
    evidence_type: EvidenceType,
    *,
    payload_hash: str = "provider-payload-hash",
    observed_at: datetime | None = None,
    observation_basis: str | None = None,
) -> RawEvidence:
    metadata = RawMetadata(
        synchronization=SynchronizationInformation(
            synchronization_id="sync-provider-neutral",
            synchronization_session="session-provider-neutral",
            synchronization_batch="batch-provider-neutral",
            synchronization_sequence=1,
            synchronization_method="provider_native",
        ),
        provider=ProviderInformation(
            provider_name="Future Provider",
            provider_platform="future-provider-api",
        ),
        account=BrokerAccountInformation(
            broker_account_id="native-account-1",
            account_state="demo",
        ),
        workspace=WorkspaceInformation(workspace_id=42),
        transport=TransportInformation(
            evidence_hash=payload_hash,
            payload_hash=payload_hash,
        ),
    )
    custom_fields = {}
    if observation_basis is not None:
        custom_fields["source_observation_basis"] = observation_basis
    return RawEvidence(
        evidence_type=evidence_type,
        metadata=metadata,
        timing=EvidenceTiming(
            observed_at=observed_at,
            synchronized_at=datetime(2026, 12, 29, 4, 0, tzinfo=timezone.utc),
        ),
        raw_payload={"account": {"balance": 1250.50}},
        custom_fields=custom_fields,
    )


def test_account_snapshot_without_provider_observed_at_gets_shared_capture_time():
    captured_at = datetime(2026, 12, 29, 4, 15, 30, 123456, tzinfo=timezone.utc)
    evidence = _raw_evidence(EvidenceType.ACCOUNT)

    assert capture_point_in_time_observation(
        evidence,
        captured_at=captured_at,
    )

    assert evidence.timing.observed_at == captured_at
    assert evidence.custom_fields["source_observation_basis"] == (
        "UEA_INGESTION_RESULT_CAPTURE"
    )
    assert evidence.custom_fields["observation_capture_version"] == (
        "UEA_POINT_IN_TIME_CAPTURE_V1"
    )
    assert evidence.metadata.transport.payload_hash == "provider-payload-hash"
    assert evidence.metadata.transport.evidence_hash == sha256(
        (
            "UEA_POINT_IN_TIME_SNAPSHOT_V1|ACCOUNT|provider-payload-hash|"
            "2026-12-29T04:15:30.123456+00:00"
        ).encode("utf-8")
    ).hexdigest()

    canonical_timing = EvidenceCanonicalizer._timing_from_raw(evidence)
    assert canonical_timing.observed_at == captured_at
    registration_metadata = EvidenceRegistry._build_registration_metadata(evidence)
    assert registration_metadata["observed_at"] == captured_at
    assert registration_metadata["synchronized_at"] == (
        datetime(2026, 12, 29, 4, 0, tzinfo=timezone.utc)
    )


def test_provider_observation_timestamp_and_basis_are_preserved():
    provider_observed_at = datetime(2026, 12, 29, 3, 35, 3, 441388, tzinfo=timezone.utc)
    later_capture = datetime(2026, 12, 29, 4, 15, tzinfo=timezone.utc)
    evidence = _raw_evidence(
        EvidenceType.USER,
        observed_at=provider_observed_at,
        observation_basis="CONNECTOR_ACQUISITION_RESULT_CAPTURE",
    )

    assert capture_point_in_time_observation(
        evidence,
        captured_at=later_capture,
    )

    assert evidence.timing.observed_at == provider_observed_at
    assert evidence.custom_fields["source_observation_basis"] == (
        "CONNECTOR_ACQUISITION_RESULT_CAPTURE"
    )
    assert evidence.custom_fields["observation_capture_version"] == (
        "UEA_POINT_IN_TIME_CAPTURE_V1"
    )


def test_event_and_history_records_are_not_given_snapshot_observation_times():
    captured_at = datetime(2026, 12, 29, 4, 15, tzinfo=timezone.utc)
    for evidence_type in (
        EvidenceType.TRADE,
        EvidenceType.DEAL,
        EvidenceType.ORDER,
        EvidenceType.EXECUTION,
        EvidenceType.ACTIVITY,
        EvidenceType.HISTORY,
    ):
        evidence = _raw_evidence(evidence_type)
        original_hash = evidence.metadata.transport.evidence_hash

        assert not capture_point_in_time_observation(
            evidence,
            captured_at=captured_at,
        )
        assert evidence.timing.observed_at is None
        assert "source_observation_basis" not in evidence.custom_fields
        assert evidence.metadata.transport.evidence_hash == original_hash


def test_identical_snapshots_at_different_observation_times_have_distinct_fingerprints():
    first = _raw_evidence(EvidenceType.BALANCE)
    second = _raw_evidence(EvidenceType.BALANCE)
    same_capture = _raw_evidence(EvidenceType.BALANCE)

    t1 = datetime(2026, 12, 29, 4, 15, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 29, 4, 16, tzinfo=timezone.utc)

    for evidence, timestamp in ((first, t1), (second, t2), (same_capture, t1)):
        assert capture_point_in_time_observation(
            evidence,
            captured_at=timestamp,
        )

    assert first.metadata.transport.payload_hash == second.metadata.transport.payload_hash
    assert first.metadata.transport.evidence_hash != second.metadata.transport.evidence_hash
    assert first.metadata.transport.evidence_hash == same_capture.metadata.transport.evidence_hash


def test_position_snapshot_without_provider_observation_gets_capture_time():
    evidence = _raw_evidence(EvidenceType.POSITION)
    captured_at = datetime(2026, 12, 29, 4, 17, tzinfo=timezone.utc)

    assert capture_point_in_time_observation(evidence, captured_at=captured_at)
    assert evidence.timing.observed_at == captured_at
    assert evidence.custom_fields["source_observation_basis"] == (
        "UEA_INGESTION_RESULT_CAPTURE"
    )


def test_existing_provider_observed_at_without_basis_is_labelled_adapter_supplied():
    provider_observed_at = datetime(2026, 12, 29, 3, 35, tzinfo=timezone.utc)
    evidence = _raw_evidence(EvidenceType.EQUITY, observed_at=provider_observed_at)

    assert capture_point_in_time_observation(
        evidence,
        captured_at=datetime(2026, 12, 29, 4, 15, tzinfo=timezone.utc),
    )

    assert evidence.timing.observed_at == provider_observed_at
    assert evidence.custom_fields["source_observation_basis"] == (
        "ADAPTER_SUPPLIED_OBSERVATION_TIMESTAMP"
    )
