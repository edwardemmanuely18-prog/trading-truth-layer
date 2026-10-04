from __future__ import annotations

"""Claim-specific evidence assessment for TVS V2.

The Evidence component is derived from the canonical UCS evidence requirement
contract and claim-scoped evidence state. Acquisition tiers are descriptive
provenance metadata only; they never contribute points to the canonical TVS
Evidence component.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.claim_operations_v2.evidence_taxonomy import canonical_evidence_type

MAXIMUM = 30.0


def _read(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(obj, Mapping):
            if name in obj and obj[name] is not None:
                return obj[name]
        else:
            value = getattr(obj, name, None)
            if value is not None:
                return value
    return default


def _upper(value: Any) -> str:
    return str(value or "").strip().upper()


def _semantic_key(value: Any) -> str:
    """Normalize requirement/profile evidence names to one canonical class."""
    token = str(value or "").strip()
    if not token:
        return ""
    canonical = canonical_evidence_type(token)
    return str(canonical or token).strip().lower()


def _contract_requirements(context: Any) -> list[dict[str, Any]]:
    metadata = _read(_read(context, "evidence_profile"), "metadata", default={}) or {}
    contract = metadata.get("v2_claim_analytical_contract") if isinstance(metadata, Mapping) else None
    if not isinstance(contract, Mapping):
        return []
    candidates: Any = contract.get("requirements")
    if candidates is None:
        # Some registry projections group requirements by evidence role.
        candidates = []
        for role_key in ("primary", "supporting", "corroborating", "registry", "subsystem", "cross_pillar"):
            value = contract.get(role_key)
            if isinstance(value, (list, tuple)):
                for item in value:
                    if isinstance(item, Mapping):
                        candidates.append(dict(item))
                    elif item is not None:
                        candidates.append({"evidence_type": str(item), "role": role_key})
    output: list[dict[str, Any]] = []
    for item in candidates or ():
        if isinstance(item, Mapping):
            output.append(dict(item))
    return output


def _evidence_counts(context: Any) -> dict[str, int]:
    profile = _read(context, "evidence_profile")
    counts = _read(profile, "evidence_type_counts", default={}) or {}
    if isinstance(counts, Mapping) and counts:
        normalized: dict[str, int] = {}
        for key, value in counts.items():
            semantic = _semantic_key(key)
            if not semantic:
                continue
            normalized[semantic] = normalized.get(semantic, 0) + int(value or 0)
        return normalized

    # Some compatibility contexts expose only the observed evidence-type list.
    # Preserve those observations rather than collapsing the evidence dimension
    # to zero merely because detailed counts were not supplied.
    evidence_types = _read(profile, "evidence_types", default=()) or ()
    normalized: dict[str, int] = {}
    for item in evidence_types:
        semantic = _semantic_key(item)
        if not semantic:
            continue
        normalized[semantic] = normalized.get(semantic, 0) + 1
    return normalized


def _records(context: Any) -> tuple[Any, ...]:
    values = _read(context, "eligible_evidence_records", default=()) or ()
    return tuple(values)


def _has_source(record: Any) -> bool:
    candidates = (
        "evidence_source",
        "source",
        "source_system",
        "provider_source",
        "provider_name",
        "provider_platform",
        "source_id",
        "source_node_id",
        "provider",
        "metadata",
    )
    for key in candidates:
        value = _read(record, key)
        if isinstance(value, Mapping):
            nested = _read(
                value,
                "source",
                "evidence_source",
                "provider",
                "provider_name",
                "provider_platform",
                "source_system",
                "source_id",
                "source_node_id",
            )
            if nested:
                return True
        elif value not in (None, ""):
            return True
    return False


def _ratio(numerator: float, denominator: float) -> float:
    if denominator <= 0:
        return 0.0
    return max(0.0, min(numerator / denominator, 1.0))


def _context_state(context: Any, name: str) -> str:
    value = _read(context, name, default={}) or {}
    if isinstance(value, Mapping):
        return _upper(value.get("state") or value.get("status"))
    return _upper(value)


def _claim_type(context: Any) -> str:
    scope = _read(context, "scope")
    metadata = _read(scope, "metadata", default={}) or {}
    return _upper(metadata.get("claim_type"))


def _required_groups(requirements: Sequence[Mapping[str, Any]]) -> tuple[set[str], set[str], set[str], set[str]]:
    required: set[str] = set()
    supporting: set[str] = set()
    corroborating: set[str] = set()
    cross_pillar: set[str] = set()
    for req in requirements:
        kind = _semantic_key(req.get("evidence_type") or req.get("type"))
        if not kind:
            continue
        role = _upper(req.get("role"))
        origin = _upper(req.get("origin"))
        level = _upper(req.get("level"))
        if role == "PRIMARY" or level == "REQUIRED":
            required.add(kind)
        elif role == "SUPPORTING":
            supporting.add(kind)
        elif role == "CORROBORATING":
            corroborating.add(kind)
        if origin == "CROSS_PILLAR" or kind.endswith("_claim"):
            cross_pillar.add(kind)
    return required, supporting, corroborating, cross_pillar


def score_claim_evidence(context: Any) -> dict[str, Any]:
    """Return a claim-specific compatibility score and explanation."""
    claim_type = _claim_type(context)
    counts = _evidence_counts(context)
    records = _records(context)
    requirements = _contract_requirements(context)
    required, supporting, corroborating, cross_pillar = _required_groups(requirements)

    observed = set(counts)
    required_ratio = _ratio(len(required & observed), len(required)) if required else _ratio(len(observed), max(len(required | supporting | corroborating), 1))
    supporting_ratio = _ratio(len(supporting & observed), len(supporting)) if supporting else None
    corroborating_ratio = _ratio(len(corroborating & observed), len(corroborating)) if corroborating else None

    # Traceability is semantic and source-linked. A canonical record remains
    # assessable even when no acquisition-tier field exists.
    traceable_ratio = _ratio(sum(1 for record in records if _has_source(record)), len(records)) if records else 0.0

    profile = _read(_read(context, "evidence_profile"), "metadata", default={}) or {}
    inventory = profile.get("v2_evidence_inventory", {}) if isinstance(profile, Mapping) else {}
    independent_sources = inventory.get("independent_source_count")
    if independent_sources is None:
        independent_sources = _read(_read(context, "evidence_profile"), "metadata", default={}).get("independent_source_count") if isinstance(_read(_read(context, "evidence_profile"), "metadata", default={}), Mapping) else None

    max_independent_required = max(
        [int(req.get("min_independent_sources") or 0) for req in requirements] or [0]
    )
    independence_ratio: float | None
    if max_independent_required > 0 and independent_sources is not None:
        independence_ratio = _ratio(
            float(independent_sources),
            float(max_independent_required),
        )
    else:
        # Absence of an independently-established count is an unresolved state,
        # not an observed zero. Keep the dimension N/A until the Registry or
        # Evidence Reasoning layer supplies the explicit count.
        independence_ratio = None

    authority_required = any(_upper(req.get("authority")) == "REQUIRED" for req in requirements)
    authority_state = _context_state(context, "authority_context")
    authority_ratio: float | None = None
    if authority_required:
        authority_ratio = 1.0 if authority_state in {"AVAILABLE", "DEFINED", "ESTABLISHED", "VERIFIED", "COMPUTED", "MATERIALIZED"} else 0.0

    freshness_required = any(bool(req.get("freshness_required")) for req in requirements)
    freshness_state = _context_state(context, "freshness_context")
    freshness_ratio: float | None = None
    if freshness_required:
        freshness_ratio = 1.0 if freshness_state in {"FRESH", "AVAILABLE", "CURRENT", "VERIFIED", "OBSERVED", "DEFINED"} else 0.0

    reconciliation_required = any(bool(req.get("reconciliation_required")) for req in requirements)
    reconciliation_state = _context_state(context, "reconciliation_context")
    reconciliation_ratio: float | None = None
    if reconciliation_required:
        reconciliation_ratio = 1.0 if reconciliation_state in {"RECONCILED", "MATCHED", "CLEAR", "AVAILABLE", "COMPUTED", "VERIFIED"} else 0.0

    if claim_type == "TRUST_INTELLIGENCE":
        expected = cross_pillar or {
            "identity_claim", "infrastructure_claim", "financial_claim", "trading_claim",
            "risk_claim", "governance_claim", "due_diligence_claim", "transparency_claim",
            "integrity_claim", "compliance_claim", "reputation_claim",
        }
        cross_pillar_ratio = _ratio(len(expected & observed), len(expected))
    else:
        cross_pillar_ratio = None

    # Compatibility diagnostic weights. Components marked N/A are excluded
    # from the denominator so a non-required dimension is never scored as zero.
    dimension_values: list[tuple[str, float, float]] = [
        ("required_evidence_coverage", required_ratio, 15.0),
        ("semantic_evidence_coverage", (
            _ratio(
                len((required | supporting | corroborating) & observed),
                len(required | supporting | corroborating),
            ) if (required | supporting | corroborating) else 0.0
        ), 5.0),
        ("source_traceability", traceable_ratio, 5.0),
    ]

    special: list[tuple[str, float, float]] = []
    if independence_ratio is not None:
        special.append(("independence", independence_ratio, 2.5))
    if authority_ratio is not None:
        special.append(("authority", authority_ratio, 2.5))
    if freshness_ratio is not None:
        special.append(("freshness", freshness_ratio, 2.5))
    if reconciliation_ratio is not None:
        special.append(("reconciliation", reconciliation_ratio, 2.5))
    if cross_pillar_ratio is not None:
        special.append(("cross_pillar_coverage", cross_pillar_ratio, 10.0))

    if special:
        # Base dimensions provide 25 points, with claim-specific assurance
        # dimensions replacing part of the generic traceability weight.
        available_max = sum(weight for _, _, weight in dimension_values) + sum(weight for _, _, weight in special)
        raw = sum(value * weight for _, value, weight in dimension_values) + sum(value * weight for _, value, weight in special)
        score = (raw / available_max) * MAXIMUM if available_max > 0 else 0.0
    else:
        raw = sum(value * weight for _, value, weight in dimension_values)
        score = (raw / sum(weight for _, _, weight in dimension_values)) * MAXIMUM

    score = round(max(0.0, min(score, MAXIMUM)), 2)
    dimensions = {
        name: round(value, 4)
        for name, value, _ in dimension_values + special
    }
    not_applicable = [name for name, value in (
        ("independence", independence_ratio),
        ("authority", authority_ratio),
        ("freshness", freshness_ratio),
        ("reconciliation", reconciliation_ratio),
        ("cross_pillar_coverage", cross_pillar_ratio),
    ) if value is None]

    return {
        "earned_points": score,
        "raw_subscore": score,
        "claim_type": claim_type,
        "scoring_profile": "CLAIM_SPECIFIC_EVIDENCE_V2",
        "scoring_semantics": "CLAIM_SPECIFIC_EVIDENCE_CONTRACT",
        "tier_scoring": False,
        "component_maximum": MAXIMUM,
        "dimensions": dimensions,
        "not_applicable_dimensions": not_applicable,
        "required_evidence_types": sorted(required),
        "supporting_evidence_types": sorted(supporting),
        "corroborating_evidence_types": sorted(corroborating),
        "observed_evidence_types": sorted(observed),
        "observed_evidence_count": len(records),
        "source_traceable_count": sum(1 for record in records if _has_source(record)),
        "independent_source_count": int(independent_sources or 0),
        "independence_required": max_independent_required,
        "authority_required": authority_required,
        "freshness_required": freshness_required,
        "reconciliation_required": reconciliation_required,
        "interpretation": (
            "Evidence is claim-specific and derived from the UCS evidence contract. "
            "Non-applicable dimensions are excluded rather than treated as zero; acquisition tiers do not affect the score."
        ),
    }


__all__ = ["MAXIMUM", "score_claim_evidence"]
