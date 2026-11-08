from __future__ import annotations

from typing import Any, Mapping

from app.services.claim_operations_v2 import ClaimOperationsService, ClaimType
from app.services.trust_intelligence_v2.domain_contract import (
    build_institutional_domain_payload,
    build_not_established_domain_payload,
)
from app.services.trust_intelligence_v2.service import TrustIntelligenceService
from app.services.trust_intelligence_v2.pillar_intelligence import build_workspace_pillar_claim_history
from app.services.trust_intelligence_v2.analytical_projection import (
    build_analytical_profile,
    build_workspace_analytical_summary,
    build_workspace_analytical_monitoring_timeline,
)


class DomainResolutionNotFound(Exception):
    """Raised when an explicitly requested canonical TI claim is absent."""


LOWER_PILLAR_TYPES: tuple[ClaimType, ...] = (
    ClaimType.IDENTITY,
    ClaimType.INFRASTRUCTURE,
    ClaimType.FINANCIAL,
    ClaimType.TRADING,
    ClaimType.RISK,
    ClaimType.GOVERNANCE,
    ClaimType.DUE_DILIGENCE,
    ClaimType.TRANSPARENCY,
    ClaimType.INTEGRITY,
    ClaimType.COMPLIANCE,
    ClaimType.REPUTATION,
)

TRUST_INTELLIGENCE_PILLARS: tuple[str, ...] = tuple(item.value for item in LOWER_PILLAR_TYPES)


def _value(obj: Any, *names: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj:
                return obj[name]
        return default
    for name in names:
        candidate = getattr(obj, name, None)
        if candidate is not None:
            return candidate
    return default



def _claim_identity(claim: Any) -> tuple[int | None, int | None]:
    specification = _value(claim, "specification")
    identity = _value(specification, "identity")
    claim_id = _value(identity, "claim_id")
    version_number = _value(identity, "version_number")
    try:
        claim_id = int(claim_id) if claim_id is not None else None
    except (TypeError, ValueError):
        claim_id = None
    try:
        version_number = int(version_number) if version_number is not None else None
    except (TypeError, ValueError):
        version_number = None
    return claim_id, version_number



def _claim_type(claim: Any) -> str | None:
    specification = _value(claim, "specification")
    value = _value(specification, "claim_type")
    value = _value(value, "value", default=value)
    return str(value).strip().upper() if value else None



def _claim_lifecycle(claim: Any) -> str:
    lifecycle = _value(claim, "lifecycle")
    value = _value(lifecycle, "lifecycle", default=lifecycle)
    value = _value(value, "value", default=value)
    return str(value).strip().upper() if value else "UNKNOWN"



def _dependency_state(
    *,
    claim: Any,
    projection: Mapping[str, Any] | None,
) -> dict[str, Any]:
    claim_id, version_number = _claim_identity(claim)
    verification = dict((projection or {}).get("verification") or {})
    analytics = dict((projection or {}).get("analytics") or {})
    claim_intelligence = dict((projection or {}).get("claim_intelligence") or {})
    performance = dict((projection or {}).get("performance") or {})

    if projection is None:
        snapshot_state = "UNRESOLVED"
        snapshot_id = None
        generated_at = None
    else:
        snapshot_state = "CURRENT"
        snapshot_id = projection.get("composite_snapshot_id")
        generated_at = projection.get("generated_at")

    verification_state = str(verification.get("verification_state") or "NOT_REPORTED").strip().upper()
    verification_band = str(verification.get("verification_band") or "NOT_REPORTED").strip().upper()

    analytical_profile = build_analytical_profile({
        "claim_id": claim_id,
        "version_number": version_number,
        "claim_type": claim_intelligence.get("claim_type"),
        "analytics": analytics,
        "performance": performance,
        "verification": verification,
        "claim_intelligence": claim_intelligence,
    })
    analytics = dict(analytics)
    analytics["analytical_profile"] = analytical_profile
    temporal_posture = claim_intelligence.get("temporal_posture") if isinstance(claim_intelligence.get("temporal_posture"), Mapping) else {}
    authority_model = _value(_value(claim, "specification"), "authority_model", default=None)
    authority_status = _value(authority_model, "status", default="NOT_REQUIRED")
    authority_status = _value(authority_status, "value", default=authority_status)
    revalidation_state = (
        "REVALIDATION_REQUIRED"
        if bool(temporal_posture.get("revalidation_required"))
        else str(temporal_posture.get("current_state") or "NOT_ESTABLISHED").strip().upper()
    )
    freshness_state = {
        "CURRENT": "CURRENT",
        "STALE": "STALE",
        "MISSING": "MISSING",
        "PROJECTION_ERROR": "ERROR",
        "UNRESOLVED": "UNRESOLVED",
    }.get(snapshot_state, snapshot_state)
    analytics_state = "AVAILABLE" if bool(analytical_profile.get("observation_count") or analytics.get("available")) else "UNAVAILABLE"
    evidence_posture = claim_intelligence.get("evidence_posture") if isinstance(claim_intelligence.get("evidence_posture"), Mapping) else {}
    required_coverage = evidence_posture.get("required_coverage")
    if snapshot_state != "CURRENT":
        coverage_state = snapshot_state
    elif isinstance(required_coverage, (int, float)):
        coverage_state = "COMPLETE" if float(required_coverage) >= 1.0 else "PARTIAL"
    elif analytics_state == "AVAILABLE" or verification_state != "NOT_REPORTED":
        coverage_state = "SUPPORTED"
    else:
        coverage_state = "NOT_REPORTED"

    return {
        "claim_id": claim_id,
        "version_number": version_number,
        "claim_status": _claim_lifecycle(claim),
        "lifecycle": _claim_lifecycle(claim),
        "snapshot_id": snapshot_id,
        "snapshot_generated_at": generated_at,
        "snapshot_state": snapshot_state,
        "verification_state": verification_state,
        "verification_band": verification_band,
        "certificate_id": verification.get("certificate_id"),
        "verification_verified_at": verification.get("verified_at"),
        "analytics_materialized": bool(analytics),
        "analytics_state": analytics_state,
        "freshness_state": freshness_state,
        "dependency_state": ("UNRESOLVED" if snapshot_state == "UNRESOLVED" else "CURRENT" if snapshot_state == "CURRENT" else snapshot_state),
        "coverage_state": coverage_state,
        "authority_state": str(authority_status or "NOT_REQUIRED").strip().upper(),
        "revalidation_state": revalidation_state,
        "provenance": {
            "source_system": "CANONICAL_UCS_TRUST_PROJECTION",
            "source_projection_version": (projection or {}).get("projection_version"),
            "snapshot_id": snapshot_id,
            "generated_at": generated_at,
            "claim_state_owner": "CLAIM_OPERATIONS",
            "verification_owner": "TVS",
            "analytics_owner": "DAS / TPS",
            "temporal_owner": "TEMPORAL_TRUST",
        },
        "analytics": analytics,
        "verification": verification,
        "claim_intelligence": claim_intelligence,
        "scope": (
            dict(claim_intelligence.get("context", {}).get("scope") or {})
            if isinstance(claim_intelligence.get("context"), Mapping)
            and isinstance(claim_intelligence.get("context", {}).get("scope"), Mapping)
            else {}
        ),
        "source": "CANONICAL_UCS_TRUST_PROJECTION",
    }



def _materialized_ti_claims(
    *,
    workspace_id: int,
    ucs: ClaimOperationsService,
) -> tuple[Any, ...]:
    return tuple(
        ucs.list_claims_for_types(
            workspace_id=workspace_id,
            claim_types=(ClaimType.TRUST_INTELLIGENCE,),
        )
    )



def _build_live_lower_pillar_payload(
    *,
    workspace_id: int,
    ucs: ClaimOperationsService,
) -> dict[str, Any]:
    claims = tuple(
        ucs.list_claims_for_types(
            workspace_id=workspace_id,
            claim_types=LOWER_PILLAR_TYPES,
        )
    )

    claim_by_type = {
        key: claim
        for claim in claims
        if (key := _claim_type(claim))
    }

    claim_versions = tuple(
        pair
        for claim in claims
        for pair in [_claim_identity(claim)]
        if pair[0] is not None and pair[1] is not None
    )
    projections = (
        ucs.load_trust_intelligence_dependency_projections(
            workspace_id=workspace_id,
            claim_versions=claim_versions,
        )
        if claim_versions
        else {}
    )

    dependency_states: dict[str, Mapping[str, Any]] = {}
    for claim_type in LOWER_PILLAR_TYPES:
        key = claim_type.value
        claim = claim_by_type.get(key)
        if claim is None:
            continue
        identity = _claim_identity(claim)
        projection = projections.get(identity)
        dependency_states[key] = _dependency_state(
            claim=claim,
            projection=projection,
        )

    if not dependency_states:
        return build_not_established_domain_payload(
            workspace_id=workspace_id,
            dependency_count=len(LOWER_PILLAR_TYPES),
            available_dependency_count=0,
        )

    result = TrustIntelligenceService.from_dependency_projection(
        dependency_states=dependency_states,
        historical_states=(),
        events=(),
        temporal_state=None,
        generated_at=None,
        workspace_id=workspace_id,
        claim_id=None,
        version_number=None,
    )
    claim_projection = TrustIntelligenceService.to_claim_projection(
        result,
        workspace_id=workspace_id,
        claim_id=None,
        version_number=None,
        generated_at=None,
    )
    claim_projection["metadata"] = {
        "source": "LIVE_LOWER_PILLAR_TRUST_PROJECTION",
        "workspace_id": workspace_id,
        "domain_status": "LIVE_SYNTHESIS",
        "state_origin": "LIVE_LOWER_PILLAR_DEPENDENCIES",
        "methodology_version": result.state.methodology_version,
    }
    return build_institutional_domain_payload(payload=claim_projection)



def _attach_workspace_claim_monitoring(
    *,
    payload: Mapping[str, Any],
    workspace_id: int,
    ucs: ClaimOperationsService,
) -> dict[str, Any]:
    """Attach workspace monitoring while preferring the canonical materialized TI envelope."""
    result = dict(payload)
    trust_intelligence = result.get("trust_intelligence")
    trust_intelligence = dict(trust_intelligence) if isinstance(trust_intelligence, Mapping) else {}
    existing_monitoring = result.get("workspace_claim_monitoring")
    if not isinstance(existing_monitoring, Mapping) or not existing_monitoring.get("pillar_intelligence"):
        existing_monitoring = trust_intelligence.get("workspace_claim_monitoring")
    if isinstance(existing_monitoring, Mapping) and existing_monitoring.get("pillar_intelligence"):
        monitoring = dict(existing_monitoring)
        monitoring["resolution_mode"] = "MATERIALIZED_CANONICAL_TI"
        pillar_profiles = monitoring.get("pillar_intelligence")
        pillar_profiles = dict(pillar_profiles) if isinstance(pillar_profiles, Mapping) else {}
    else:
        try:
            claims = ucs.list_claims(workspace_id=workspace_id)
            projections = ucs.load_workspace_trust_intelligence_claim_projections(workspace_id=workspace_id)
            pillar_profiles, monitoring = build_workspace_pillar_claim_history(
                claims=claims,
                projections=projections,
            )
            monitoring = dict(monitoring)
            monitoring["resolution_mode"] = "LIVE_WORKSPACE_PROJECTION"
        except Exception as exc:
            monitoring = {
                "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
                "status": "UNAVAILABLE",
                "error": str(exc),
                "resolution_mode": "LIVE_WORKSPACE_PROJECTION",
            }
            pillar_profiles = {}

    existing_pillars = result.get("pillar_intelligence")
    existing_pillars = dict(existing_pillars) if isinstance(existing_pillars, Mapping) else {}
    merged_pillars: dict[str, Any] = {}
    for pillar in TRUST_INTELLIGENCE_PILLARS:
        existing = existing_pillars.get(pillar)
        workspace_profile = pillar_profiles.get(pillar)

        # Workspace monitoring is the primary pillar-intelligence population view.
        # The canonical TI claim remains separately available under `canonical_ti`;
        # it must never be overwritten or mistaken for the workspace aggregate.
        if isinstance(workspace_profile, Mapping):
            merged = dict(workspace_profile)
            if isinstance(existing, Mapping):
                merged["canonical_ti"] = dict(existing)
        elif isinstance(existing, Mapping):
            merged = {
                "canonical_ti": dict(existing),
                "monitoring_basis": "CANONICAL_TI_CLAIM_ONLY",
            }
        else:
            merged = {}
        merged_pillars[pillar] = merged

    monitoring = dict(monitoring)
    monitoring["pillar_intelligence"] = pillar_profiles
    analytical_intelligence = build_workspace_analytical_summary(
        pillar_profiles,
        monitoring=monitoring,
    )
    analytical_monitoring_timeline = build_workspace_analytical_monitoring_timeline(
        pillar_profiles,
        monitoring=monitoring,
    )
    analytical_intelligence["monitoring_timeline"] = analytical_monitoring_timeline
    monitoring["analytical_intelligence"] = analytical_intelligence
    monitoring["analytical_monitoring_timeline"] = analytical_monitoring_timeline
    result["analytical_monitoring_timeline"] = analytical_monitoring_timeline
    result["analytical_intelligence"] = analytical_intelligence
    result["workspace_claim_monitoring"] = monitoring

    monitoring["mode"] = (
        "MATERIALIZED_CANONICAL_TI_MONITORING"
        if monitoring.get("resolution_mode") == "MATERIALIZED_CANONICAL_TI"
        else "LIVE_WORKSPACE_CANONICAL_CLAIM_MONITORING"
    )
    result["pillar_intelligence"] = merged_pillars

    trust_intelligence = result.get("trust_intelligence")
    if isinstance(trust_intelligence, Mapping):
        ti = dict(trust_intelligence)
        ti["pillar_intelligence"] = merged_pillars
        ti["workspace_claim_monitoring"] = monitoring
        ti["analytical_intelligence"] = analytical_intelligence
        result["trust_intelligence"] = ti

    elite = result.get("elite_analytics")
    if isinstance(elite, Mapping):
        ea = dict(elite)
        ea["pillar_intelligence"] = merged_pillars
        ea["workspace_claim_monitoring"] = monitoring
        ea["analytical_intelligence"] = analytical_intelligence
        result["elite_analytics"] = ea

    canonical_state = result.get("canonical_state")
    if isinstance(canonical_state, Mapping):
        cs = dict(canonical_state)
        cs["pillar_intelligence"] = merged_pillars
        cs["workspace_claim_monitoring"] = monitoring
        result["canonical_state"] = cs

    graphs = result.get("graphs")
    if not isinstance(graphs, Mapping):
        graphs = {}
    graphs = dict(graphs)
    graphs["workspace_claim_lineage_graph"] = TrustIntelligenceService.workspace_claim_lineage_graph(
        monitoring
    )
    graphs["pillar_trust_state_evolution_graph"] = TrustIntelligenceService.pillar_trust_state_evolution_graph(
        monitoring
    )
    graphs["institutional_analytical_monitoring_timeline"] = analytical_monitoring_timeline
    result["graphs"] = graphs
    # The canonical institutional claim/version and workspace claim population
    # are different read-model scopes. Refresh the explicit Overview manifest
    # after attaching the workspace population so live and materialized paths
    # expose the same contract shape without merging their identities.
    overview_contract = result.get("overview_contract")
    if isinstance(overview_contract, Mapping):
        overview_contract = dict(overview_contract)
    else:
        overview_contract = {}
    overview_contract["contract_version"] = "TI-OVERVIEW-2.0"
    overview_contract["workspace_monitoring"] = {
        "population_scope": "WORKSPACE_CANONICAL_CLAIM_POPULATION",
        "workspace_id": workspace_id,
        "source": monitoring.get("source"),
        "resolution_mode": monitoring.get("resolution_mode"),
        "claim_count": monitoring.get("total_workspace_claims"),
        "claim_series_count": monitoring.get("claim_series_count"),
        "materialized_claim_versions": monitoring.get("materialized_claim_versions"),
    }
    overview_contract.setdefault("analytical_intelligence", {
        "population_scope": "WORKSPACE_LOWER_PILLAR_CLAIM_VERSIONS",
        "source_owners": ["TPS", "DAS"],
        "calculation_owner": "SPECIALIST_ANALYTICS_DOMAINS",
        "institutional_trust_recalculates": False,
    })
    overview_contract.setdefault("coverage_topology", {
        "population_scope": "WORKSPACE_PILLAR_PROFILE",
        "dimensions_are_independent": True,
        "missingness_is_not_negative_truth": True,
    })
    result["overview_contract"] = overview_contract
    return result


def resolve_trust_intelligence_domain(
    *,
    workspace_id: int,
    ucs: ClaimOperationsService,
    claim_id: int | None = None,
    version_number: int | None = None,
    materialized_loader,
) -> dict[str, Any]:
    """Resolve a production Trust Intelligence domain without a 404 for absence.

    Preference order:
    1. Explicit TI claim/version when requested.
    2. Latest canonical TI claim.
    3. Live read-only synthesis from lower-pillar compact projections.
    4. Explicit NOT_ESTABLISHED domain boundary when no lower claims exist.
    """
    ti_claims = _materialized_ti_claims(workspace_id=workspace_id, ucs=ucs)

    selected_claim = None
    if claim_id is not None:
        selected_claim = next(
            (
                claim
                for claim in ti_claims
                if _claim_identity(claim)[0] == int(claim_id)
            ),
            None,
        )
        if selected_claim is None:
            raise DomainResolutionNotFound(
                "The requested Trust Intelligence claim does not exist in the canonical workspace claim inventory."
            )
    elif ti_claims:
        selected_claim = max(
            ti_claims,
            key=lambda claim: (
                _claim_identity(claim)[1] or 0,
                _claim_identity(claim)[0] or 0,
            ),
        )

    if selected_claim is not None:
        selected_claim_id, selected_version = _claim_identity(selected_claim)
        resolved_version = int(version_number or selected_version or 1)
        payload = materialized_loader(
            workspace_id=workspace_id,
            claim_id=int(selected_claim_id),
            version_number=resolved_version,
        )
        payload = _attach_workspace_claim_monitoring(
            payload=payload,
            workspace_id=workspace_id,
            ucs=ucs,
        )
        return build_institutional_domain_payload(payload=payload)

    live_payload = _build_live_lower_pillar_payload(
        workspace_id=workspace_id,
        ucs=ucs,
    )
    return _attach_workspace_claim_monitoring(
        payload=live_payload,
        workspace_id=workspace_id,
        ucs=ucs,
    )
