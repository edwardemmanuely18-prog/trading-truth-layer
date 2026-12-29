"""Provider-neutral observation-time capture for point-in-time evidence."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    EvidenceType,
    RawEvidence,
)


POINT_IN_TIME_SNAPSHOT_TYPES = frozenset({
    EvidenceType.USER,
    EvidenceType.ACCOUNT,
    EvidenceType.BALANCE,
    EvidenceType.EQUITY,
    EvidenceType.MARGIN,
    EvidenceType.BUYING_POWER,
    EvidenceType.COLLATERAL,
    EvidenceType.SYMBOL,
    EvidenceType.INSTRUMENT,
    EvidenceType.GATEWAY,
    EvidenceType.SESSION,
    EvidenceType.AUTHENTICATION,
    EvidenceType.ENDPOINT,
    EvidenceType.CONNECTION,
})

UEA_OBSERVATION_CAPTURE_BASIS = "UEA_INGESTION_RESULT_CAPTURE"
ADAPTER_OBSERVATION_BASIS = "ADAPTER_SUPPLIED_OBSERVATION_TIMESTAMP"
OBSERVATION_CAPTURE_VERSION = "UEA_POINT_IN_TIME_CAPTURE_V1"
SNAPSHOT_FINGERPRINT_VERSION = "UEA_POINT_IN_TIME_SNAPSHOT_V1"


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def capture_point_in_time_observation(
    evidence: RawEvidence,
    *,
    captured_at: datetime | None = None,
    capture_basis: str = UEA_OBSERVATION_CAPTURE_BASIS,
) -> bool:
    """Ensure snapshot-like RawEvidence has an auditable observation timestamp.

    Provider-supplied observation times are preserved. When absent, the
    acquisition result's arrival at the shared adapter boundary is captured
    explicitly as UEA_INGESTION_RESULT_CAPTURE. This is a timestamp for when
    TTL received the result, not a claim that the provider generated the data
    at that exact instant.

    Event evidence and HISTORY coverage records are intentionally excluded.
    Their event timestamps and provider-declared coverage intervals have
    separate semantics and must never be replaced with a capture time.

    The payload hash remains a hash of the untouched provider payload. Snapshot
    evidence_hash is an observation-aware identity, so equal payloads observed
    at different instants are distinct snapshots while retries of the same
    observation remain idempotent.
    """
    raw_type = getattr(evidence, "evidence_type", None)
    try:
        evidence_type = EvidenceType(getattr(raw_type, "value", raw_type))
    except (TypeError, ValueError):
        return False

    if evidence_type not in POINT_IN_TIME_SNAPSHOT_TYPES:
        return False

    timing = getattr(evidence, "timing", None)
    if timing is None:
        return False

    custom_fields = getattr(evidence, "custom_fields", None)
    if not isinstance(custom_fields, dict):
        custom_fields = {}
        evidence.custom_fields = custom_fields

    observed_at = getattr(timing, "observed_at", None)
    if observed_at is None:
        observed_at = captured_at or datetime.now(timezone.utc)
        if not isinstance(observed_at, datetime):
            return False
        observed_at = _utc_datetime(observed_at)
        timing.observed_at = observed_at
        custom_fields.setdefault(
            "source_observation_basis",
            str(capture_basis).strip() or UEA_OBSERVATION_CAPTURE_BASIS,
        )
    elif isinstance(observed_at, datetime):
        observed_at = _utc_datetime(observed_at)
        timing.observed_at = observed_at
        custom_fields.setdefault(
            "source_observation_basis",
            ADAPTER_OBSERVATION_BASIS,
        )
    else:
        # Adapter contracts must normalize provider time values to datetime
        # before creating RawEvidence; do not silently parse ambiguous values.
        return False

    transport = getattr(getattr(evidence, "metadata", None), "transport", None)
    if transport is None:
        return False

    payload_hash = getattr(transport, "payload_hash", None)
    if not payload_hash:
        payload_hash = getattr(evidence, "evidence_hash", None)
        if payload_hash:
            # Preserve the original content fingerprint before replacing the
            # identity fingerprint with its timestamp-aware snapshot form.
            transport.payload_hash = str(payload_hash).strip()
    if not payload_hash or not str(payload_hash).strip():
        return False

    transport_metadata = getattr(evidence, "metadata", None)
    provider = getattr(transport_metadata, "provider", None)
    account = getattr(transport_metadata, "account", None)
    workspace = getattr(transport_metadata, "workspace", None)
    additional_metadata = getattr(transport_metadata, "additional_metadata", None)
    additional_metadata = additional_metadata if isinstance(additional_metadata, dict) else {}
    provider_custom = custom_fields

    identity_components = (
        getattr(workspace, "workspace_id", None),
        getattr(provider, "provider_name", None),
        getattr(provider, "provider_platform", None),
        getattr(account, "broker_account_id", None),
        additional_metadata.get("provider_source_context_id")
        or additional_metadata.get("psc_id")
        or provider_custom.get("provider_source_context_id")
        or provider_custom.get("psc_id"),
    )
    # Encode identity components as a structured array rather than
    # delimiter-joining strings. Provider/account/context identifiers are
    # external values and may themselves contain the chosen delimiter.
    fingerprint_material = json.dumps(
        [
            SNAPSHOT_FINGERPRINT_VERSION,
            evidence_type.value,
            *(str(value).strip() if value is not None else None for value in identity_components),
            str(payload_hash).strip(),
            observed_at.isoformat(timespec="microseconds"),
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    transport.evidence_hash = hashlib.sha256(
        fingerprint_material.encode("utf-8")
    ).hexdigest()
    custom_fields["observation_capture_version"] = OBSERVATION_CAPTURE_VERSION
    return True


__all__ = [
    "POINT_IN_TIME_SNAPSHOT_TYPES",
    "UEA_OBSERVATION_CAPTURE_BASIS",
    "ADAPTER_OBSERVATION_BASIS",
    "OBSERVATION_CAPTURE_VERSION",
    "SNAPSHOT_FINGERPRINT_VERSION",
    "capture_point_in_time_observation",
]
