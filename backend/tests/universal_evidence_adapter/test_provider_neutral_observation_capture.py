from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json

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


def _raw_evidence(
    evidence_type: EvidenceType,
    *,
    payload_hash: str = "provider-payload-hash",
    observed_at: datetime | None = None,
    observation_basis: str | None = None,
    broker_account_id: str = "native-account-1",
    provider_name: str = "Future Provider",
    provider_platform: str = "future-provider-api",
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
            provider_name=provider_name,
            provider_platform=provider_platform,
        ),
        account=BrokerAccountInformation(
            broker_account_id=broker_account_id,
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
    fingerprint_material = json.dumps(
        [
            "UEA_POINT_IN_TIME_SNAPSHOT_V1",
            "ACCOUNT",
            "42",
            "Future Provider",
            "future-provider-api",
            "native-account-1",
            None,
            "provider-payload-hash",
            "2026-12-29T04:15:30.123456+00:00",
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    assert evidence.metadata.transport.evidence_hash == sha256(
        fingerprint_material.encode("utf-8")
    ).hexdigest()

    canonical_timing = EvidenceCanonicalizer._timing_from_raw(evidence)
    assert canonical_timing.observed_at == captured_at
    registration_metadata = EvidenceRegistry._build_registration_metadata(evidence)
    assert registration_metadata["source_observation_basis"] == (
        "UEA_INGESTION_RESULT_CAPTURE"
    )
    assert registration_metadata["observation_capture_version"] == (
        "UEA_POINT_IN_TIME_CAPTURE_V1"
    )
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
        EvidenceType.POSITION,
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


def test_same_payload_and_capture_time_remain_distinct_across_provider_accounts():
    captured_at = datetime(2026, 12, 29, 4, 18, tzinfo=timezone.utc)
    first = _raw_evidence(
        EvidenceType.ACCOUNT,
        broker_account_id="account-A",
    )
    second = _raw_evidence(
        EvidenceType.ACCOUNT,
        broker_account_id="account-B",
    )
    first_payload_hash = first.metadata.transport.payload_hash
    second_payload_hash = second.metadata.transport.payload_hash
    assert first_payload_hash == second_payload_hash

    assert capture_point_in_time_observation(first, captured_at=captured_at)
    assert capture_point_in_time_observation(second, captured_at=captured_at)

    assert first.metadata.transport.evidence_hash != second.metadata.transport.evidence_hash


def test_time_series_price_quote_and_market_data_are_not_stamped_with_capture_time():
    captured_at = datetime(2026, 12, 29, 4, 19, tzinfo=timezone.utc)
    for evidence_type in (EvidenceType.PRICE, EvidenceType.QUOTE, EvidenceType.MARKET_DATA):
        evidence = _raw_evidence(evidence_type)
        original_hash = evidence.metadata.transport.evidence_hash

        assert not capture_point_in_time_observation(evidence, captured_at=captured_at)
        assert evidence.timing.observed_at is None
        assert evidence.metadata.transport.evidence_hash == original_hash


def test_snapshot_fingerprint_recomputes_after_source_context_enrichment():
    evidence = _raw_evidence(EvidenceType.ACCOUNT)
    captured_at = datetime(2026, 12, 29, 4, 20, tzinfo=timezone.utc)

    assert capture_point_in_time_observation(evidence, captured_at=captured_at)
    initial_fingerprint = evidence.metadata.transport.evidence_hash

    # Financial adapters can capture before the common UEA boundary attaches
    # the canonical PSC identity. Re-evaluation must incorporate that context.
    evidence.custom_fields["provider_source_context_id"] = "psc:context-A"
    assert capture_point_in_time_observation(evidence, captured_at=captured_at)
    context_fingerprint = evidence.metadata.transport.evidence_hash
    assert context_fingerprint != initial_fingerprint

    # Once the same provider/workspace/account/PSC identity is present, retry
    # remains deterministic and does not alter the original payload hash.
    assert capture_point_in_time_observation(evidence, captured_at=captured_at)
    assert evidence.metadata.transport.evidence_hash == context_fingerprint
    assert evidence.metadata.transport.payload_hash == "provider-payload-hash"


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
