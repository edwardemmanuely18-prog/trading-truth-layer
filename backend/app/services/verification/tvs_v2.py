from __future__ import annotations

"""
Trading Truth Layer — Trading Verification System V2.

Canonical TVS V2 engine.

The engine:
- consumes V2 Evidence Registry evidence;
- consumes TPS V2 derived metrics where allowed;
- evaluates claim-specific UCS requirements when provided;
- keeps authority, sufficiency, independence, reconciliation and freshness
  separate;
- never treats record count as institutional truth;
- never talks to provider adapters.
"""

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from app.services.evidence_registry_v2_context import (
    EvidenceContext,
    EvidenceRegistryContextReader,
    RegistryEvidence,
    _deep_value,
    _norm,
    _parse_datetime,
)
from app.services.performance.tps_v2 import TradingPerformanceSystemV2
from .tvs_models_v2 import TVSComponentV2, TVSVerificationResultV2


# Local helpers kept here to avoid a new micro-module.
def _payload_value(record: RegistryEvidence, *keys: str) -> Any:
    value = _deep_value(record.canonical_payload, *keys)
    if value is not None:
        return value
    value = _deep_value(record.metadata, *keys)
    if value is not None:
        return value
    return _deep_value(record.provenance_payload, *keys)


def _required_types(requirements: Mapping[str, Any] | None) -> set[str]:
    if not requirements:
        return set()
    values = requirements.get("required_evidence_types") or requirements.get(
        "required_evidence_classes"
    ) or []
    return {_norm(value) for value in values}


def _required_sources(requirements: Mapping[str, Any] | None) -> set[str]:
    if not requirements:
        return set()
    values = requirements.get("required_source_classes") or requirements.get(
        "required_providers"
    ) or []
    return {_norm(value) for value in values}


def _min_independent(requirements: Mapping[str, Any] | None) -> int | None:
    if not requirements:
        return None
    value = requirements.get("minimum_independent_sources")
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _freshness_seconds(requirements: Mapping[str, Any] | None) -> int | None:
    if not requirements:
        return None
    value = requirements.get("expected_freshness_seconds")
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _component(
    name: str,
    state: str,
    *,
    observed: bool,
    score: float | None = None,
    reason: str = "",
    details: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
) -> TVSComponentV2:
    return TVSComponentV2(
        name=name,
        state=state,
        observed=observed,
        score=score,
        reason=reason,
        details=details or {},
        warnings=warnings or [],
    )


def _coverage(
    context: EvidenceContext,
    requirements: Mapping[str, Any] | None,
) -> TVSComponentV2:
    required = _required_types(requirements)
    if not required:
        return _component(
            "Coverage",
            "NOT_ASSESSED",
            observed=context.evidence_count > 0,
            score=None,
            reason="No claim-specific evidence requirement profile was supplied.",
            details={
                "observed_evidence_types": sorted(context.evidence_types),
            },
        )

    observed = context.evidence_types
    matched = required.intersection(observed)
    ratio = len(matched) / len(required) if required else 0.0

    if ratio == 1.0:
        state = "SUFFICIENT_SCOPE_COVERAGE"
    elif ratio > 0:
        state = "PARTIAL"
    else:
        state = "INSUFFICIENT"

    return _component(
        "Coverage",
        state,
        observed=bool(observed),
        score=round(ratio * 100, 2),
        reason="Claim evidence requirement profile evaluated against registry evidence.",
        details={
            "required_types": sorted(required),
            "observed_types": sorted(observed),
            "matched_types": sorted(matched),
            "coverage_ratio": ratio,
        },
    )


def _authority(
    context: EvidenceContext,
    requirements: Mapping[str, Any] | None,
) -> TVSComponentV2:
    providers = {
        _norm(r.provider_name or r.provider_platform)
        for r in context.records
        if r.provider_name or r.provider_platform
    }
    required_sources = _required_sources(requirements)

    if required_sources:
        matched = providers.intersection(required_sources)
        if not matched:
            state = "REQUIRED_AUTHORITY_UNOBSERVED"
            score = 0.0
        else:
            state = "REQUIRED_AUTHORITY_OBSERVED"
            score = 100.0 * len(matched) / len(required_sources)
    else:
        state = "OBSERVED" if providers else "UNOBSERVED"
        score = None

    return _component(
        "Authority",
        state,
        observed=bool(providers),
        score=score,
        reason="Authority is reported from registered source/provider identity; it is not inferred from record count.",
        details={
            "observed_providers": sorted(providers),
            "required_source_classes": sorted(required_sources),
        },
    )


def _independence(
    context: EvidenceContext,
    requirements: Mapping[str, Any] | None,
) -> TVSComponentV2:
    entities: set[str] = set()

    for record in context.records:
        control_entity = _payload_value(
            record,
            "control_entity", "origin_control_entity", "legal_entity",
        )
        if control_entity:
            entities.add(_norm(control_entity))
        elif record.provider_name:
            entities.add(_norm(record.provider_name))
        elif record.provider_platform:
            entities.add(_norm(record.provider_platform))

    minimum = _min_independent(requirements)
    count = len(entities)

    if count == 0:
        state = "UNOBSERVED"
    elif minimum is not None and count < minimum:
        state = "INSUFFICIENT"
    elif count == 1:
        state = "SINGLE_SOURCE"
    else:
        state = "CORROBORATED"

    score = None
    if minimum is not None:
        score = min(100.0, (count / max(minimum, 1)) * 100)

    return _component(
        "Independence",
        state,
        observed=count > 0,
        score=score,
        reason="Independence is assessed from distinct observable control/source identities; shared entities are not counted as independent.",
        details={
            "observable_sources": sorted(entities),
            "observable_source_count": count,
            "minimum_required": minimum,
        },
    )


def _reconciliation(context: EvidenceContext) -> TVSComponentV2:
    grouped: dict[tuple[str, str], list[RegistryEvidence]] = defaultdict(list)

    for record in context.records:
        key = (record.normalized_type, record.business_key)
        grouped[key].append(record)

    conflict_groups = 0
    compared_groups = 0

    for _, records in grouped.items():
        values = []
        for record in records:
            value = _payload_value(
                record,
                "net_pnl", "net_profit", "profit", "balance",
                "equity", "margin", "quantity", "volume", "status",
            )
            if value is not None:
                values.append(str(value))
        distinct = set(values)
        if len(records) > 1 and len(distinct) > 1:
            compared_groups += 1
            conflict_groups += 1
        elif len(records) > 1:
            compared_groups += 1

    if conflict_groups:
        state = "UNRECONCILED"
    elif compared_groups:
        state = "RECONCILED"
    else:
        state = "NOT_ASSESSED"

    return _component(
        "Reconciliation",
        state,
        observed=compared_groups > 0,
        score=None,
        reason="Cross-record conflicts are surfaced; original evidence is never overwritten.",
        details={
            "compared_groups": compared_groups,
            "conflict_groups": conflict_groups,
        },
    )


def _freshness(
    context: EvidenceContext,
    requirements: Mapping[str, Any] | None,
) -> TVSComponentV2:
    now = datetime.now(timezone.utc)
    observations = [
        r.observation_time()
        for r in context.records
        if r.observation_time() is not None
    ]

    if not observations:
        return _component(
            "Freshness",
            "UNOBSERVED",
            observed=False,
            score=None,
            reason="No usable observation timestamps were available.",
        )

    latest = max(observations)
    age_seconds = max(0.0, (now - latest).total_seconds())
    required = _freshness_seconds(requirements)

    if required is None:
        state = "OBSERVED"
        score = None
    elif age_seconds <= required:
        state = "FRESH"
        score = 100.0
    else:
        state = "STALE"
        score = 0.0

    return _component(
        "Freshness",
        state,
        observed=True,
        score=score,
        reason="Freshness is evaluated against the claim/profile freshness policy when supplied.",
        details={
            "latest_observation": latest.isoformat(),
            "age_seconds": age_seconds,
            "required_freshness_seconds": required,
        },
    )


def _integrity(context: EvidenceContext) -> TVSComponentV2:
    if not context.records:
        return _component(
            "Integrity",
            "UNOBSERVED",
            observed=False,
            score=None,
            reason="No registry records are available.",
        )

    hashed = sum(1 for r in context.records if r.evidence_hash)
    ratio = hashed / len(context.records)
    if ratio == 1.0:
        state = "HASHED"
    elif ratio > 0:
        state = "PARTIAL"
    else:
        state = "UNHASHED"

    return _component(
        "Integrity",
        state,
        observed=True,
        score=round(ratio * 100, 2),
        reason="Registry evidence hash presence is evaluated; cryptographic verification remains owned by the integrity infrastructure.",
        details={
            "hashed_records": hashed,
            "total_records": len(context.records),
            "hash_coverage": ratio,
        },
    )


def _evidence_state(context: EvidenceContext) -> str:
    if not context.records:
        return "UNOBSERVED"
    if any(_norm(r.lifecycle) in {"verified", "published"} for r in context.records):
        return "VERIFIED_REGISTRY_STATE"
    if any(_norm(r.lifecycle) == "canonicalized" for r in context.records):
        return "CANONICALIZED"
    return "REGISTERED"


def _verification_status(
    *,
    evidence_state: str,
    coverage: TVSComponentV2,
    authority: TVSComponentV2,
    independence: TVSComponentV2,
    reconciliation: TVSComponentV2,
    freshness: TVSComponentV2,
    integrity: TVSComponentV2,
    requirements: Mapping[str, Any] | None,
) -> tuple[str, list[str]]:
    warnings: list[str] = []

    if evidence_state == "UNOBSERVED":
        return "UNOBSERVED", ["No canonical evidence was observed in the V2 registry."]

    if reconciliation.state == "UNRECONCILED":
        return "UNRESOLVED", ["Conflicting canonical evidence requires adjudication."]

    if coverage.state == "INSUFFICIENT":
        return "INSUFFICIENT_EVIDENCE", ["Required evidence classes are missing."]

    if coverage.state == "PARTIAL":
        warnings.append("Evidence coverage is partial.")

    if authority.state in {
        "REQUIRED_AUTHORITY_UNOBSERVED",
        "UNOBSERVED",
    }:
        if requirements:
            return "INSUFFICIENT_EVIDENCE", ["Required authority is not observed."]
        warnings.append("Authority has not been assessed against a claim profile.")

    if independence.state == "INSUFFICIENT":
        warnings.append("Required independent sources are not observed.")
        if requirements:
            return "INSUFFICIENT_EVIDENCE", warnings

    if freshness.state == "STALE":
        return "REVALIDATION_REQUIRED", ["Latest evidence is outside the required freshness window."]

    if integrity.state == "UNHASHED":
        warnings.append("Registry evidence has no observable hash coverage.")
    elif integrity.state == "PARTIAL":
        warnings.append("Registry evidence hash coverage is partial.")

    if coverage.state == "SUFFICIENT_SCOPE_COVERAGE":
        if (
            integrity.state == "HASHED"
            and reconciliation.state in {"RECONCILED", "NOT_ASSESSED"}
            and (freshness.state in {"FRESH", "OBSERVED"})
            and (
                independence.state in {"CORROBORATED", "SINGLE_SOURCE", "NOT_ASSESSED", "OBSERVED"}
            )
        ):
            return "VERIFIED", warnings

        return "CONDITIONALLY_VERIFIED", warnings

    return "CONDITIONALLY_VERIFIED", warnings


def _compatibility_score(
    components: dict[str, TVSComponentV2],
    status: str,
) -> float | None:
    """
    Compatibility projection for legacy consumers.

    The score is NOT the authoritative V2 decision rule.
    """
    if status == "UNOBSERVED":
        return 0.0
    if status == "INSUFFICIENT_EVIDENCE":
        return 40.0
    if status == "UNRESOLVED":
        return 45.0
    if status == "REVALIDATION_REQUIRED":
        return 60.0

    scores = [
        component.score
        for component in components.values()
        if component.score is not None
    ]
    if not scores:
        return None

    return round(sum(scores) / len(scores), 2)


def _compatibility_band(score: float | None, status: str) -> str:
    if status in {"UNOBSERVED", "INSUFFICIENT_EVIDENCE", "UNRESOLVED"}:
        return "UNAVAILABLE"
    if score is None:
        return "OBSERVED"
    if score >= 85:
        return "STRONG"
    if score >= 70:
        return "MODERATE"
    return "WEAK"


class TradingVerificationSystemV2:
    VERSION = "2.0"

    def __init__(
        self,
        reader: EvidenceRegistryContextReader | None = None,
        tps: TradingPerformanceSystemV2 | None = None,
    ):
        self.reader = reader or EvidenceRegistryContextReader()
        self.tps = tps or TradingPerformanceSystemV2(self.reader)

    def _verify(
        self,
        context: EvidenceContext,
        *,
        claim_spec: Mapping[str, Any] | None = None,
        performance: Any | None = None,
    ) -> TVSVerificationResultV2:
        requirements = {}
        if claim_spec:
            requirements = (
                claim_spec.get("evidence_requirement_profile")
                or claim_spec.get("evidence_requirements")
                or claim_spec
            )

        components = {
            "evidence": _component(
                "Evidence",
                _evidence_state(context),
                observed=context.evidence_count > 0,
                score=None,
                reason="Derived from V2 Evidence Registry state.",
                details=context.summary(),
            ),
        }

        components["authority"] = _authority(context, requirements)
        components["coverage"] = _coverage(context, requirements)
        components["independence"] = _independence(context, requirements)
        components["reconciliation"] = _reconciliation(context)
        components["freshness"] = _freshness(context, requirements)
        components["integrity"] = _integrity(context)

        status, warnings = _verification_status(
            evidence_state=components["evidence"].state,
            coverage=components["coverage"],
            authority=components["authority"],
            independence=components["independence"],
            reconciliation=components["reconciliation"],
            freshness=components["freshness"],
            integrity=components["integrity"],
            requirements=requirements,
        )

        score = _compatibility_score(components, status)
        band = _compatibility_band(score, status)

        return TVSVerificationResultV2(
            scope=context.scope.kind,
            workspace_id=context.scope.workspace_id,
            claim_id=context.scope.claim_id,
            evaluation_id=str(uuid4()),
            generated_at=datetime.now(timezone.utc),
            tvs_version=self.VERSION,
            verification_status=status,
            verification_band=band,
            verification_score=score,
            evidence_state=components["evidence"].state,
            authority_state=components["authority"].state,
            coverage_state=components["coverage"].state,
            independence_state=components["independence"].state,
            reconciliation_state=components["reconciliation"].state,
            freshness_state=components["freshness"].state,
            integrity_state=components["integrity"].state,
            components=components,
            warnings=warnings,
            recommendations=[
                "Resolve outstanding evidence requirements before final institutional reliance."
                for _ in [0]
            ] if status in {"INSUFFICIENT_EVIDENCE", "UNRESOLVED", "REVALIDATION_REQUIRED"} else [],
            decision=(
                "VERIFY"
                if status == "VERIFIED"
                else "CONDITIONAL"
                if status == "CONDITIONALLY_VERIFIED"
                else "DO_NOT_RELY"
            ),
            evidence_profile=context.summary(),
            performance_metrics=(
                performance.as_dict()
                if hasattr(performance, "as_dict")
                else {}
            ),
            temporal_context={
                "latest_observation": (
                    context.latest_observation.isoformat()
                    if context.latest_observation else None
                ),
                "oldest_observation": (
                    context.oldest_observation.isoformat()
                    if context.oldest_observation else None
                ),
            },
            metadata={
                "verification_engine": "TVS",
                "source_of_truth": "V2_CANONICAL_EVIDENCE_REGISTRY",
                "numeric_score_is_compatibility_projection": True,
                "claim_spec_present": bool(claim_spec),
            },
        )

    def verify_claim(
        self,
        db: Any,
        claim: Any,
        *,
        claim_spec: Mapping[str, Any] | None = None,
    ) -> TVSVerificationResultV2:
        context = self.reader.claim_context(claim)
        performance = self.tps.get_claim_metrics(db=db, claim=claim)
        return self._verify(
            context,
            claim_spec=claim_spec,
            performance=performance,
        )

    def verify_workspace(
        self,
        db: Any,
        workspace_id: int,
        *,
        claim_spec: Mapping[str, Any] | None = None,
    ) -> TVSVerificationResultV2:
        context = self.reader.workspace_context(workspace_id)
        performance = self.tps.get_workspace_metrics(
            db=db,
            workspace_id=workspace_id,
        )
        return self._verify(
            context,
            claim_spec=claim_spec,
            performance=performance,
        )


tvs_v2 = TradingVerificationSystemV2()
