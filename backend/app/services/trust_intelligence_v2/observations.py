from __future__ import annotations

from typing import Any, Mapping, Sequence

from .models import CanonicalTrustIntelligenceState

SUBDOMAIN_ID = "TI-06"
SUBDOMAIN_NAME = "Material Change & Trust Event Observation"
OWNER = "TRUST_INTELLIGENCE"
_ANALYTICAL_SOURCES = {"TPS", "DAS", "ANALYTICS", "TRADING_PERFORMANCE", "DOMAIN_ANALYTICS", "PERFORMANCE"}
_METRIC_FIELDS = ("metric", "metric_key", "analytical_metric", "output_key", "metric_id")


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _has_metric_identity(item: Mapping[str, Any]) -> bool:
    metadata = _mapping(item.get("metadata"))
    if any(item.get(key) not in (None, "") for key in _METRIC_FIELDS):
        return True
    if any(metadata.get(key) not in (None, "") for key in _METRIC_FIELDS):
        return True
    # dependency_key is an identity, not sufficient on its own. Only count it
    # when the event type explicitly indicates an analytical/metric change.
    event_type = str(item.get("event_type") or "").upper()
    dependency = str(item.get("dependency_key") or "").lower()
    return ("METRIC" in event_type or "ANALYTIC" in event_type) and bool(dependency)


def project(
    state: CanonicalTrustIntelligenceState,
    observations: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    canonical_observations = tuple(item for item in observations if isinstance(item, Mapping))
    analytical_change_count = 0
    for item in canonical_observations:
        metadata = _mapping(item.get("metadata"))
        source = str(
            item.get("source_domain")
            or item.get("source_system")
            or item.get("source_type")
            or item.get("source")
            or metadata.get("source_domain")
            or metadata.get("source_system")
            or metadata.get("source_type")
            or ""
        ).upper()
        if source in _ANALYTICAL_SOURCES and _has_metric_identity(item):
            analytical_change_count += 1

    return {
        "subdomain_id": SUBDOMAIN_ID,
        "subdomain": SUBDOMAIN_NAME,
        "owner": OWNER,
        "count": len(canonical_observations),
        "observations": canonical_observations,
        "material_event_count": sum(
            1 for item in canonical_observations
            if str(item.get("materiality", "")).upper() == "MATERIAL"
        ),
        "analytical_change_count": analytical_change_count,
        "analytical_context_basis": "TEMPORAL_TRUST_OBSERVATION_LEDGER_WHERE_SUPPLIED",
        "basis": "TEMPORAL_TRUST_OBSERVATION_LEDGER",
        "limitations": state.limitations,
    }
