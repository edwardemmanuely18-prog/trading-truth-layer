from __future__ import annotations

"""Claim-scoped evidence provenance resolution for TVS V2.

This module resolves provenance for any canonical evidence object, not only
trades. It intentionally relies on explicit canonical source/origin metadata
and never upgrades an object merely because it was routed through Claim
Operations.
"""

from dataclasses import dataclass
from typing import Any

from app.services.verification.verification_constants import (
    LIVE_SOURCES,
    SOURCE_BROKER_CSV,
    SOURCE_BROKER_FLEX,
    SOURCE_MANUAL,
    TIER_1,
    TIER_2,
    TIER_3,
)


AUTHENTICITY_POINTS: dict[str, float] = {
    TIER_1: 30.0,
    TIER_2: 22.0,
    TIER_3: 12.0,
}


@dataclass(frozen=True, slots=True)
class EvidenceProvenance:
    evidence_id: str | None
    source: str | None
    verification_tier: str | None
    authenticity_points: float
    manually_modified: bool
    resolvable: bool
    reason: str


def _read(obj: Any, *paths: str) -> Any:
    for path in paths:
        current = obj
        for part in path.split("."):
            if isinstance(current, dict):
                if part not in current:
                    current = None
                    break
                current = current.get(part)
            else:
                current = getattr(current, part, None)
            if current is None:
                break
        if current is not None:
            return current
    return None


def _normalize(value: Any) -> str:
    return str(value).strip().lower() if value is not None else ""


def _source(obj: Any) -> str | None:
    value = _read(
        obj,
        "evidence_source",
        "source",
        "source_system",
        "provider_source",
        "provenance.source",
        "provenance.origin",
        "origin.source",
        "origin",
        "metadata.evidence_source",
        "metadata.source",
        "metadata.provider_source",
    )
    text = _normalize(value)
    return text or None


def _canonical_tier(obj: Any) -> str | None:
    value = _read(
        obj,
        "verification_tier",
        "provenance.verification_tier",
        "provenance.tier",
        "metadata.verification_tier",
    )
    text = _normalize(value)
    return text or None


def _manually_modified(obj: Any) -> bool:
    value = _read(
        obj,
        "manually_modified",
        "provenance.manually_modified",
        "metadata.manually_modified",
    )
    return bool(value)


def determine_evidence_tier(obj: Any) -> tuple[str | None, str | None]:
    """Return (tier, source) only when canonical provenance is resolvable."""

    source = _source(obj)
    canonical_tier = _canonical_tier(obj)
    manually_modified = _manually_modified(obj)

    # Manual edits are an immutable downgrade regardless of the original
    # source. This mirrors the existing trading provenance rule.
    if manually_modified:
        return TIER_3, source

    if source in LIVE_SOURCES:
        return TIER_1, source

    if source in {SOURCE_BROKER_CSV, SOURCE_BROKER_FLEX}:
        return TIER_2, source

    # Accept an explicit canonical tier only when it is already carried by the
    # evidence object. This prevents a missing source from being silently
    # converted into Tier I merely because a caller says it is provider data.
    if canonical_tier in {TIER_1, TIER_2, TIER_3}:
        return canonical_tier, source

    # Known manual/import channels are Tier III. Other absent/unknown sources
    # remain unresolved and therefore must not receive a fabricated score.
    if source in {
        SOURCE_MANUAL,
        "manual",
        "imported",
        "user_import",
    }:
        return TIER_3, source

    return None, source


def resolve_evidence_provenance(obj: Any) -> EvidenceProvenance:
    tier, source = determine_evidence_tier(obj)
    evidence_id = _read(obj, "id", "evidence_id", "record_id", "metadata.id")
    manually_modified = _manually_modified(obj)

    if tier is None:
        return EvidenceProvenance(
            evidence_id=str(evidence_id) if evidence_id is not None else None,
            source=source,
            verification_tier=None,
            authenticity_points=0.0,
            manually_modified=manually_modified,
            resolvable=False,
            reason="Canonical evidence provenance is missing or unrecognized.",
        )

    return EvidenceProvenance(
        evidence_id=str(evidence_id) if evidence_id is not None else None,
        source=source,
        verification_tier=tier,
        authenticity_points=AUTHENTICITY_POINTS[tier],
        manually_modified=manually_modified,
        resolvable=True,
        reason="Canonical evidence provenance resolved.",
    )


def resolve_claim_evidence(records: list[Any] | tuple[Any, ...]) -> tuple[EvidenceProvenance, ...]:
    return tuple(resolve_evidence_provenance(record) for record in records)


__all__ = [
    "AUTHENTICITY_POINTS",
    "EvidenceProvenance",
    "determine_evidence_tier",
    "resolve_claim_evidence",
    "resolve_evidence_provenance",
]
