from __future__ import annotations

import logging
from time import perf_counter
from typing import Any, Mapping

from app.services.claim_operations_v2 import ClaimOperationsService, ClaimType
from app.services.trust_intelligence_v2.domain_contract import (
    build_institutional_domain_payload,
    build_not_established_domain_payload,
)
from app.services.trust_intelligence_v2.service import TrustIntelligenceService
from app.services.trust_intelligence_v2.pillar_intelligence import (
    build_workspace_pillar_claim_history,
    build_workspace_claim_series_directory,
)
from app.services.trust_intelligence_v2.analytical_projection import (
    build_analytical_profile,
    build_workspace_analytical_summary,
    build_workspace_analytical_monitoring_timeline,
)


logger = logging.getLogger(__name__)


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



def load_workspace_claim_inventory(
    *,
    workspace_id: int,
    ucs: ClaimOperationsService,
) -> tuple[Any, ...]:
    """Load the lean canonical claim inventory when the adapter supports it.

    The compatibility fallback preserves older Claim Operations adapters. The
    returned records retain the nested specification/lifecycle/lineage shape
    consumed by the canonical TI history builder.
    """
    normalized_workspace_id = int(workspace_id)
    if normalized_workspace_id < 1:
        raise ValueError("workspace_id must be positive.")

    from app.services.trust_intelligence_v2.workspace_inventory_cache import (
        WORKSPACE_CLAIM_INVENTORY_CACHE,
    )

    inventory_loader = getattr(ucs, "list_claim_inventory", None)

    def load_inventory() -> tuple[Any, ...]:
        if callable(inventory_loader):
            inventory = inventory_loader(workspace_id=normalized_workspace_id)
            if isinstance(inventory, (tuple, list)):
                return tuple(inventory)
        return tuple(ucs.list_claims(workspace_id=normalized_workspace_id))

    persistence = getattr(ucs, "persistence", None)
    db = getattr(persistence, "db", None)
    database_engine = WORKSPACE_CLAIM_INVENTORY_CACHE.database_engine(db)
    return WORKSPACE_CLAIM_INVENTORY_CACHE.get_or_load(
        database_engine=database_engine,
        workspace_id=normalized_workspace_id,
        loader=load_inventory,
    )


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
    """Attach one complete live workspace history read to the TI Overview.

    Canonical Institutional Trust posture remains owned by the selected TI claim.
    Workspace claim hierarchy and workspace analytical coverage are separate
    Claim Operations read models. The live canonical inventory is read once and
    compact analytics/verification projections are retrieved in bounded batches
    within this Overview request; the existing keyset page route remains available for
    explicit drill-down consumers.

    The response keeps the complete hierarchy in one top-level pillar
    population. Large internal structures are not copied into canonical_state,
    elite_analytics, or nested monitoring envelopes.
    """
    started = perf_counter()
    result = dict(payload)

    trust_intelligence_value = result.get("trust_intelligence")
    trust_intelligence = (
        dict(trust_intelligence_value)
        if isinstance(trust_intelligence_value, Mapping)
        else {}
    )

    existing_pillars_value = result.get("pillar_intelligence")
    if not isinstance(existing_pillars_value, Mapping):
        existing_pillars_value = trust_intelligence.get("pillar_intelligence")
    if not isinstance(existing_pillars_value, Mapping):
        existing_pillars_value = {}
    existing_pillars = dict(existing_pillars_value)

    claim_read_seconds = 0.0
    projection_read_seconds = 0.0
    history_build_seconds = 0.0
    analytics_build_seconds = 0.0
    graph_build_seconds = 0.0
    claims: tuple[Any, ...] = ()
    projections: Mapping[tuple[int, int], Mapping[str, Any]] = {}
    claim_versions: tuple[tuple[int, int], ...] = ()
    projection_batch_size = 100
    projection_batch_count = 0
    history_error_code: str | None = None
    history_error_message: str | None = None

    try:
        phase_started = perf_counter()
        claims = load_workspace_claim_inventory(workspace_id=int(workspace_id), ucs=ucs)
        claim_read_seconds = perf_counter() - phase_started

        # Read every non-TI canonical identity so unmapped claim types retain
        # their accurate snapshot/materialization status in the workspace
        # inventory. The Claim Operations reader excludes the TI claim itself
        # and enforces a maximum of 100 identities per call.
        claim_versions = tuple(
            dict.fromkeys(
                identity
                for claim in claims
                if _claim_type(claim) != ClaimType.TRUST_INTELLIGENCE.value
                for identity in (_claim_identity(claim),)
                if identity[0] is not None and identity[1] is not None
            )
        )
        # The current v13 Claim Operations reader selects individual canonical
        # analytics/performance JSONB paths from bundle_json while obtaining the
        # sanitized source inventory, TVS verification and Claim Intelligence
        # values from the compact trust_projection_json manifest. It does not
        # select or hydrate the complete bundle_json document. Legacy v12
        # projection paths remain supported by its COALESCE read contract.
        phase_started = perf_counter()
        projection_rows: dict[tuple[int, int], Mapping[str, Any]] = {}
        for batch_start in range(0, len(claim_versions), projection_batch_size):
            claim_version_batch = claim_versions[
                batch_start : batch_start + projection_batch_size
            ]
            batch_projections = ucs.load_workspace_trust_intelligence_claim_projections(
                workspace_id=int(workspace_id),
                claim_versions=claim_version_batch,
            )
            if not isinstance(batch_projections, Mapping):
                raise RuntimeError(
                    "The compact Claim Operations projection reader returned an invalid batch."
                )
            projection_rows.update(batch_projections)
            projection_batch_count += 1
        projections = projection_rows
        projection_read_seconds = perf_counter() - phase_started

        phase_started = perf_counter()
        pillar_profiles_value, monitoring_value = build_workspace_pillar_claim_history(
            claims=claims,
            projections=projections,
        )
        history_build_seconds = perf_counter() - phase_started

        if not isinstance(pillar_profiles_value, Mapping):
            raise RuntimeError(
                "The canonical workspace claim builder returned an invalid pillar population."
            )
        if not isinstance(monitoring_value, Mapping):
            raise RuntimeError(
                "The canonical workspace claim builder returned invalid monitoring metadata."
            )

        pillar_profiles = dict(pillar_profiles_value)
        monitoring = dict(monitoring_value)

        required_monitoring_fields = {
            "total_workspace_claims",
            "lower_pillar_claim_versions",
            "claim_series_count",
            "materialized_claim_versions",
            "unresolved_claim_versions",
        }
        if not required_monitoring_fields.issubset(monitoring.keys()):
            raise RuntimeError(
                "The canonical workspace claim builder omitted required population counters."
            )

        complete_pillar_set = all(
            isinstance(pillar_profiles.get(pillar), Mapping)
            for pillar in TRUST_INTELLIGENCE_PILLARS
        )
        if not complete_pillar_set:
            raise RuntimeError(
                "The canonical workspace claim builder did not return all eleven lower-pillar populations."
            )

        total_workspace_claims = int(monitoring["total_workspace_claims"])
        lower_version_count = int(monitoring["lower_pillar_claim_versions"])
        claim_series_count = int(monitoring["claim_series_count"])
        materialized_version_count = int(monitoring["materialized_claim_versions"])
        unresolved_version_count = int(monitoring["unresolved_claim_versions"])

        profile_version_count = sum(
            int(pillar_profiles[pillar].get("version_count") or 0)
            for pillar in TRUST_INTELLIGENCE_PILLARS
        )
        profile_series_count = sum(
            int(pillar_profiles[pillar].get("claim_series_count") or 0)
            for pillar in TRUST_INTELLIGENCE_PILLARS
        )

        if total_workspace_claims != len(claims):
            raise RuntimeError(
                "The workspace monitoring claim total does not match the live canonical inventory."
            )
        if profile_version_count != lower_version_count:
            raise RuntimeError(
                "The lower-pillar version profiles do not reconcile to the complete workspace total."
            )
        if profile_series_count != claim_series_count:
            raise RuntimeError(
                "The pillar claim-series profiles do not reconcile to the workspace series total."
            )
        if materialized_version_count + unresolved_version_count != lower_version_count:
            raise RuntimeError(
                "Materialized and unresolved versions do not reconcile to the lower-pillar version population."
            )

        monitoring["workspace_id"] = int(workspace_id)
        monitoring["resolution_mode"] = "LIVE_WORKSPACE_PROJECTION"
        monitoring["read_mode"] = "LIVE_CANONICAL_WORKSPACE_COMPACT_PROJECTION"
        monitoring["owner"] = "CLAIM_OPERATIONS"
        monitoring["status"] = "AVAILABLE"
        monitoring["population_scope"] = "WORKSPACE_CANONICAL_CLAIM_POPULATION"
        monitoring["projection_population_status"] = "COMPLETE"
        monitoring["projection_population_complete"] = True
        monitoring["projection_identity_count"] = len(claim_versions)
        monitoring["projection_batch_count"] = projection_batch_count
        monitoring["projection_batch_size"] = projection_batch_size

    except Exception as exc:
        logger.exception(
            "Trust Intelligence Overview workspace-history population failed",
            extra={"workspace_id": int(workspace_id)},
        )
        history_error_code = "WORKSPACE_HISTORY_UNAVAILABLE"
        history_error_message = (
            "The complete live workspace claim population is temporarily unavailable. "
            "Canonical institutional state remains available, but workspace-wide "
            "history, analytical coverage and dependent monitoring graphs are withheld."
        )
        pillar_profiles = {}
        monitoring = {
            "workspace_id": int(workspace_id),
            "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
            "owner": "CLAIM_OPERATIONS",
            "status": "UNAVAILABLE",
            "read_mode": "LIVE_CANONICAL_WORKSPACE_COMPACT_PROJECTION",
            "error_code": history_error_code,
            "error": history_error_message,
            "resolution_mode": "LIVE_WORKSPACE_PROJECTION",
            "population_scope": "WORKSPACE_CANONICAL_CLAIM_POPULATION",
            "projection_population_status": "UNAVAILABLE",
            "projection_population_complete": False,
            "projection_identity_count": len(claim_versions),
            "projection_batch_count": projection_batch_count,
            "projection_batch_size": projection_batch_size,
        }

    # The builders and server-side graph constructors need the full pillar
    # profiles. These stay in this local monitoring structure until all
    # dependent read models have been built.
    monitoring["pillar_intelligence"] = pillar_profiles
    monitoring["mode"] = "LIVE_WORKSPACE_CANONICAL_CLAIM_MONITORING"

    merged_pillars: dict[str, Any] = {}
    for pillar in TRUST_INTELLIGENCE_PILLARS:
        existing = existing_pillars.get(pillar)
        workspace_profile = pillar_profiles.get(pillar)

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

    analytics_error_code: str | None = None
    if history_error_code is None:
        phase_started = perf_counter()
        try:
            analytical_summary_value = build_workspace_analytical_summary(
                pillar_profiles,
                monitoring=monitoring,
            )
            timeline_value = build_workspace_analytical_monitoring_timeline(
                pillar_profiles,
                monitoring=monitoring,
            )
            if not isinstance(analytical_summary_value, Mapping):
                raise RuntimeError(
                    "The workspace analytical summary builder returned an invalid result."
                )
            if not isinstance(timeline_value, Mapping):
                raise RuntimeError(
                    "The workspace analytical monitoring timeline builder returned an invalid result."
                )
            analytical_intelligence = dict(analytical_summary_value)
            analytical_monitoring_timeline = dict(timeline_value)
            analytical_intelligence["monitoring_timeline"] = analytical_monitoring_timeline
        except Exception:
            logger.exception(
                "Trust Intelligence Overview workspace analytical summary failed",
                extra={"workspace_id": int(workspace_id)},
            )
            analytics_error_code = "WORKSPACE_ANALYTICS_UNAVAILABLE"
            analytical_intelligence = {
                "status": "UNAVAILABLE",
                "population_scope": "WORKSPACE_LOWER_PILLAR_CLAIM_VERSIONS",
                "projection_population_complete": True,
                "error_code": analytics_error_code,
                "error": (
                    "The complete canonical claim hierarchy is available, but its "
                    "workspace analytical summary could not be prepared."
                ),
            }
            analytical_monitoring_timeline = {
                "status": "UNAVAILABLE",
                "population_scope": "WORKSPACE_LOWER_PILLAR_CLAIM_VERSIONS",
                "projection_population_complete": True,
                "points": (),
                "pillars": (),
                "error_code": analytics_error_code,
                "error": (
                    "The workspace analytical monitoring timeline is temporarily unavailable."
                ),
            }
        analytics_build_seconds = perf_counter() - phase_started
    else:
        analytical_intelligence = {
            "status": "UNAVAILABLE",
            "population_scope": "WORKSPACE_LOWER_PILLAR_CLAIM_VERSIONS",
            "projection_population_complete": False,
            "error_code": history_error_code,
            "error": history_error_message,
        }
        analytical_monitoring_timeline = {
            "status": "UNAVAILABLE",
            "population_scope": "WORKSPACE_LOWER_PILLAR_CLAIM_VERSIONS",
            "projection_population_complete": False,
            "points": (),
            "pillars": (),
            "error_code": history_error_code,
            "error": history_error_message,
        }

    phase_started = perf_counter()
    graphs_value = result.get("graphs")
    graphs = dict(graphs_value) if isinstance(graphs_value, Mapping) else {}
    graph_errors: dict[str, str] = {}
    if history_error_code is None:
        graph_builders = (
            (
                "workspace_claim_lineage_graph",
                TrustIntelligenceService.workspace_claim_lineage_graph,
            ),
            (
                "pillar_trust_state_evolution_graph",
                TrustIntelligenceService.pillar_trust_state_evolution_graph,
            ),
        )
        for graph_key, graph_builder in graph_builders:
            try:
                graph_value = graph_builder(monitoring)
                if not isinstance(graph_value, Mapping):
                    raise RuntimeError("The canonical workspace graph builder returned an invalid result.")
                graphs[graph_key] = dict(graph_value)
            except Exception:
                logger.exception(
                    "Trust Intelligence Overview workspace graph projection failed",
                    extra={"workspace_id": int(workspace_id), "graph_key": graph_key},
                )
                graph_errors[graph_key] = "WORKSPACE_GRAPH_UNAVAILABLE"
        if analytics_error_code is None:
            graphs["institutional_analytical_monitoring_timeline"] = analytical_monitoring_timeline
    graph_build_seconds = perf_counter() - phase_started

    # Return a compact monitoring envelope. The full pillar profiles are exposed
    # once through the canonical top-level pillar_intelligence field; the
    # frontend supplies that same object to graph components that need it.
    response_monitoring = {
        key: value
        for key, value in monitoring.items()
        if key not in {
            "pillar_intelligence",
            "analytical_intelligence",
            "analytical_monitoring_timeline",
        }
    }
    if graph_errors:
        response_monitoring["graph_projection_status"] = "PARTIALLY_UNAVAILABLE"
        response_monitoring["graph_projection_errors"] = dict(graph_errors)
    else:
        response_monitoring["graph_projection_status"] = (
            "AVAILABLE" if history_error_code is None else "UNAVAILABLE"
        )
    if analytics_error_code is not None:
        response_monitoring["analytical_projection_status"] = "UNAVAILABLE"
        response_monitoring["analytical_error_code"] = analytics_error_code
    else:
        response_monitoring["analytical_projection_status"] = (
            "AVAILABLE" if history_error_code is None else "UNAVAILABLE"
        )

    result["analytical_monitoring_timeline"] = analytical_monitoring_timeline
    result["analytical_intelligence"] = analytical_intelligence
    result["workspace_claim_monitoring"] = response_monitoring
    result["pillar_intelligence"] = merged_pillars
    result["graphs"] = graphs

    # Keep the compact monitoring manifest in established compatibility
    # locations, but never copy the complete workspace history or analytical
    # population into the canonical Institutional Trust state.
    if trust_intelligence_value is not None:
        ti = dict(trust_intelligence)
        ti.pop("pillar_intelligence", None)
        ti.pop("analytical_intelligence", None)
        ti["workspace_claim_monitoring"] = response_monitoring
        result["trust_intelligence"] = ti

    elite_value = result.get("elite_analytics")
    if isinstance(elite_value, Mapping):
        elite = dict(elite_value)
        elite.pop("pillar_intelligence", None)
        elite.pop("analytical_intelligence", None)
        elite["workspace_claim_monitoring"] = response_monitoring
        result["elite_analytics"] = elite

    canonical_value = result.get("canonical_state")
    if isinstance(canonical_value, Mapping):
        canonical_state = dict(canonical_value)
        canonical_state.pop("pillar_intelligence", None)
        canonical_state["workspace_claim_monitoring"] = response_monitoring
        result["canonical_state"] = canonical_state

    # Refresh the Overview manifest only after the live canonical inventory and
    # all eleven lower-pillar population profiles have been validated.
    overview_contract_value = result.get("overview_contract")
    overview_contract = (
        dict(overview_contract_value)
        if isinstance(overview_contract_value, Mapping)
        else {}
    )
    overview_contract["contract_version"] = "TI-OVERVIEW-2.0"
    overview_contract["workspace_monitoring"] = {
        "population_scope": "WORKSPACE_CANONICAL_CLAIM_POPULATION",
        "workspace_id": int(workspace_id),
        "source": response_monitoring.get("source"),
        "owner": "CLAIM_OPERATIONS",
        "resolution_mode": response_monitoring.get("resolution_mode"),
        "read_mode": "LIVE_CANONICAL_WORKSPACE_COMPACT_PROJECTION",
        "claim_count": response_monitoring.get("total_workspace_claims"),
        "claim_series_count": response_monitoring.get("claim_series_count"),
        "materialized_claim_versions": response_monitoring.get("materialized_claim_versions"),
        "projection_population_status": response_monitoring.get("projection_population_status"),
        "projection_population_complete": response_monitoring.get("projection_population_complete"),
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

    total_seconds = perf_counter() - started
    if total_seconds >= 0.25:
        print(
            "[TI DEBUG][OVERVIEW_WORKSPACE_POPULATION]",
            {
                "workspace_id": int(workspace_id),
                "claim_count": len(claims),
                "projection_count": len(projections),
                "projection_identity_count": len(claim_versions),
                "projection_batch_count": projection_batch_count,
                "projection_batch_size": projection_batch_size,
                "claim_series_count": response_monitoring.get("claim_series_count"),
                "lower_pillar_claim_versions": response_monitoring.get("lower_pillar_claim_versions"),
                "population_status": response_monitoring.get("projection_population_status"),
                "history_error_code": history_error_code,
                "analytics_error_code": analytics_error_code,
                "graph_projection_errors": dict(graph_errors),
                "claim_inventory_seconds": round(claim_read_seconds, 6),
                "compact_projection_read_seconds": round(projection_read_seconds, 6),
                "history_projection_seconds": round(history_build_seconds, 6),
                "analytical_summary_seconds": round(analytics_build_seconds, 6),
                "graph_projection_seconds": round(graph_build_seconds, 6),
                "total_seconds": round(total_seconds, 6),
            },
            flush=True,
        )

    return result


def _normalize_materialized_ti_overview_payload(
    *,
    payload: Mapping[str, Any],
    workspace_id: int,
    claim_id: int,
    version_number: int,
) -> dict[str, Any]:
    """Normalize the bounded UCS TI read into the existing domain-resolver envelope.

    This is a transport adapter only. It does not calculate or infer institutional
    state, analytics, verification, pillar posture, history, or temporal decisions.
    It preserves supplied canonical values and makes their established locations
    explicit for the product-facing domain contract.
    """
    if not isinstance(payload, Mapping):
        raise TypeError("The bounded Trust Intelligence Overview loader must return a mapping.")

    result = dict(payload)
    metadata_value = result.get("metadata")
    metadata = dict(metadata_value) if isinstance(metadata_value, Mapping) else {}

    expected_identity = {
        "workspace_id": int(workspace_id),
        "claim_id": int(claim_id),
        "version_number": int(version_number),
    }
    for key, expected in expected_identity.items():
        supplied = result.get(key)
        if supplied is None:
            supplied = metadata.get(key)
        if supplied is not None:
            try:
                observed = int(supplied)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Bounded TI Overview payload has an invalid {key}.") from exc
            if observed != expected:
                raise ValueError(
                    f"Bounded TI Overview identity mismatch for {key}: "
                    f"expected {expected}, received {observed}."
                )
        result[key] = expected
        metadata.setdefault(key, expected)

    def first_mapping(*values: Any) -> dict[str, Any]:
        for value in values:
            if isinstance(value, Mapping) and value:
                return dict(value)
        return {}

    trust_intelligence = first_mapping(result.get("trust_intelligence"))
    elite = first_mapping(
        result.get("elite_analytics"),
        trust_intelligence.get("elite_analytics"),
    )
    if not trust_intelligence:
        raise ValueError("Bounded TI Overview payload is missing canonical trust_intelligence.")

    canonical_state = first_mapping(
        result.get("canonical_state"),
        trust_intelligence.get("canonical_state"),
        elite.get("canonical_state"),
    )
    if not canonical_state.get("state_id"):
        raise ValueError("Bounded TI Overview payload is missing canonical_state.state_id.")

    subdomains = first_mapping(
        result.get("subdomains"),
        trust_intelligence.get("subdomains"),
        elite.get("subdomains"),
    )
    graphs = first_mapping(result.get("graphs"))
    analytical_relationship_graph = trust_intelligence.get("analytical_relationship_graph")
    if analytical_relationship_graph is not None:
        graphs.setdefault("analytical_relationship_graph", analytical_relationship_graph)
    analytical_intelligence = first_mapping(
        result.get("analytical_intelligence"),
        trust_intelligence.get("analytical_intelligence"),
        elite.get("analytical_intelligence"),
    )
    decision_context_support = first_mapping(
        result.get("decision_context_support"),
        trust_intelligence.get("decision_context"),
        elite.get("decision_context_support"),
        canonical_state.get("decision_context_support"),
    )
    temporal_context = first_mapping(
        result.get("temporal_context"),
        trust_intelligence.get("temporal_context"),
        elite.get("temporal_context"),
        canonical_state.get("temporal_context"),
    )

    relationships_value = (
        result.get("pillar_relationships")
        if isinstance(result.get("pillar_relationships"), (list, tuple))
        else trust_intelligence.get("pillar_relationships")
        if isinstance(trust_intelligence.get("pillar_relationships"), (list, tuple))
        else elite.get("pillar_relationships")
        if isinstance(elite.get("pillar_relationships"), (list, tuple))
        else canonical_state.get("pillar_relationships")
        if isinstance(canonical_state.get("pillar_relationships"), (list, tuple))
        else ()
    )

    # Preserve the same canonical objects at the documented read-model paths;
    # no field is reconstructed from metrics or replaced with a synthetic value.
    trust_intelligence["canonical_state"] = canonical_state
    if subdomains:
        trust_intelligence["subdomains"] = subdomains
        elite.setdefault("subdomains", subdomains)
    if relationships_value:
        trust_intelligence["pillar_relationships"] = relationships_value
        canonical_state["pillar_relationships"] = relationships_value
    if analytical_intelligence:
        trust_intelligence["analytical_intelligence"] = analytical_intelligence
        elite.setdefault("analytical_intelligence", analytical_intelligence)
    if temporal_context:
        trust_intelligence["temporal_context"] = temporal_context
        canonical_state.setdefault("temporal_context", temporal_context)

    result["trust_intelligence"] = trust_intelligence
    result["elite_analytics"] = elite
    result["canonical_state"] = canonical_state
    result["subdomains"] = subdomains
    result["graphs"] = graphs
    result["pillar_relationships"] = relationships_value
    if analytical_intelligence:
        result["analytical_intelligence"] = analytical_intelligence
    if decision_context_support:
        result["decision_context_support"] = decision_context_support
    if temporal_context:
        result["temporal_context"] = temporal_context

    projection_version = (
        result.get("projection_version")
        or metadata.get("projection_version")
        or trust_intelligence.get("projection_version")
        or elite.get("projection_version")
    )
    if projection_version is not None:
        result["projection_version"] = projection_version
        metadata.setdefault("projection_version", projection_version)

    snapshot_id = (
        metadata.get("snapshot_id")
        or result.get("snapshot_id")
        or result.get("composite_snapshot_id")
        or canonical_state.get("snapshot_id")
    )
    if snapshot_id is not None:
        result["snapshot_id"] = snapshot_id
        metadata.setdefault("snapshot_id", snapshot_id)

    generated_at = result.get("generated_at") or metadata.get("generated_at") or canonical_state.get("generated_at")
    if generated_at is not None:
        result["generated_at"] = generated_at
        metadata.setdefault("generated_at", generated_at)

    result["metadata"] = metadata
    return result

def resolve_trust_intelligence_workspace_claim_page(
    *,
    workspace_id: int,
    ucs: ClaimOperationsService,
    limit: int = 5,
    cursor_pillar: str | None = None,
    cursor_series_id: int | None = None,
) -> dict[str, Any]:
    """Return a page of complete canonical workspace claim series.

    The claim inventory is used only to establish canonical series identity and
    lineage. Compact verification/analytics projections are fetched only for the
    exact claim/version identities in the selected complete series. The existing
    history builder remains authoritative for root/revision continuity.
    """
    if int(workspace_id) < 1:
        raise ValueError("workspace_id must be positive.")
    safe_limit = int(limit)
    if safe_limit < 1 or safe_limit > 10:
        raise ValueError("limit must be between 1 and 10.")
    if (cursor_pillar is None) != (cursor_series_id is None):
        raise ValueError("cursor_pillar and cursor_series_id must be supplied together.")

    normalized_cursor_pillar = str(cursor_pillar or "").strip().upper() or None
    if normalized_cursor_pillar is not None and normalized_cursor_pillar not in TRUST_INTELLIGENCE_PILLARS:
        raise ValueError("cursor_pillar is not a recognized lower-pillar key.")
    normalized_cursor_series_id = int(cursor_series_id) if cursor_series_id is not None else None
    if normalized_cursor_series_id is not None and normalized_cursor_series_id < 1:
        raise ValueError("cursor_series_id must be positive.")

    from app.services.trust_intelligence_v2.workspace_inventory_cache import (
        WORKSPACE_CLAIM_DIRECTORY_CACHE,
    )

    persistence = getattr(ucs, "persistence", None)
    db = getattr(persistence, "db", None)
    database_engine = WORKSPACE_CLAIM_DIRECTORY_CACHE.database_engine(db)

    directory_loader = getattr(ucs, "list_claim_inventory_directory", None)

    def build_workspace_directory():
        directory_claims = (
            tuple(directory_loader(workspace_id=int(workspace_id)))
            if callable(directory_loader)
            else load_workspace_claim_inventory(workspace_id=int(workspace_id), ucs=ucs)
        )
        return build_workspace_claim_series_directory(claims=directory_claims)

    directory = WORKSPACE_CLAIM_DIRECTORY_CACHE.get_or_load(
        database_engine=database_engine,
        workspace_id=int(workspace_id),
        loader=build_workspace_directory,
    )
    directory = directory if isinstance(directory, Mapping) else {}
    directory_monitoring = directory.get("monitoring")
    directory_monitoring = directory_monitoring if isinstance(directory_monitoring, Mapping) else {}
    series_rows = directory.get("series_rows")
    series_rows = series_rows if isinstance(series_rows, Mapping) else {}

    pillar_order = {pillar: index for index, pillar in enumerate(TRUST_INTELLIGENCE_PILLARS)}
    ordered_series = sorted(
        series_rows.keys(),
        key=lambda item: (pillar_order[item[0]], item[1]),
    )
    if normalized_cursor_pillar is not None and normalized_cursor_series_id is not None:
        cursor_key = (pillar_order[normalized_cursor_pillar], normalized_cursor_series_id)
        ordered_series = [
            item for item in ordered_series
            if (pillar_order[item[0]], item[1]) > cursor_key
        ]

    candidate_series = ordered_series[: safe_limit + 1]
    selected_series = candidate_series[:safe_limit]
    has_more = len(candidate_series) > safe_limit

    selected_pairs: set[tuple[int, int]] = set()
    for series_key in selected_series:
        for row in series_rows.get(series_key, ()):
            selected_pairs.add((int(row["claim_id"]), int(row["version_number"])))

    ordered_pairs = tuple(sorted(selected_pairs))
    detailed_inventory_loader = getattr(ucs, "list_claim_inventory", None)
    if callable(detailed_inventory_loader):
        selected_inventory: list[Any] = []
        for batch_start in range(0, len(ordered_pairs), 100):
            identity_batch = ordered_pairs[batch_start:batch_start + 100]
            selected_inventory.extend(
                detailed_inventory_loader(
                    workspace_id=int(workspace_id),
                    claim_versions=identity_batch,
                )
            )
        selected_claims = tuple(selected_inventory)
    else:
        # Compatibility for external adapters that have not yet implemented
        # the filtered inventory contract. Production SQLAlchemy persistence
        # uses the bounded selected-identity reader above.
        all_inventory = load_workspace_claim_inventory(workspace_id=int(workspace_id), ucs=ucs)
        selected_keys = set(ordered_pairs)
        selected_claims = tuple(
            claim for claim in all_inventory
            if _claim_identity(claim) in selected_keys
        )

    selected_claim_identities = {
        identity
        for claim in selected_claims
        if (identity := _claim_identity(claim))[0] is not None and identity[1] is not None
    }
    missing_claims = set(ordered_pairs).difference(selected_claim_identities)
    if missing_claims:
        raise RuntimeError(
            "Canonical workspace claim inventory changed while resolving a complete series page."
        )
    projections: dict[tuple[int, int], Mapping[str, Any]] = {}
    projection_batch_size = 25
    for batch_start in range(0, len(ordered_pairs), projection_batch_size):
        batch_pairs = ordered_pairs[batch_start:batch_start + projection_batch_size]
        # Use the compact workspace history projection reader with an exact
        # identity filter. It selects analytics, verification and claim
        # intelligence JSONB children; it never hydrates the full projection.
        batch_projections = ucs.load_workspace_trust_intelligence_claim_projections(
            workspace_id=int(workspace_id),
            claim_versions=batch_pairs,
        )
        if isinstance(batch_projections, Mapping):
            projections.update(batch_projections)
    page_profiles_raw, page_monitoring_raw = build_workspace_pillar_claim_history(
        claims=selected_claims,
        projections=projections,
    )
    page_profiles_raw = page_profiles_raw if isinstance(page_profiles_raw, Mapping) else {}
    page_monitoring_raw = page_monitoring_raw if isinstance(page_monitoring_raw, Mapping) else {}

    # Reuse canonical workspace projection builders for this page's exact
    # selected claim/version population. The browser only presents these values.
    page_analytical_intelligence = build_workspace_analytical_summary(
        page_profiles_raw,
        monitoring=page_monitoring_raw,
    )
    page_analytical_timeline = build_workspace_analytical_monitoring_timeline(
        page_profiles_raw,
        monitoring=page_monitoring_raw,
    )
    page_analytical_intelligence["monitoring_timeline"] = page_analytical_timeline

    page_profiles: dict[str, Any] = {}
    for pillar in TRUST_INTELLIGENCE_PILLARS:
        selected_for_pillar = [item for item in selected_series if item[0] == pillar]
        if not selected_for_pillar:
            continue
        page_profile_value = page_profiles_raw.get(pillar)
        if not isinstance(page_profile_value, Mapping):
            continue
        page_profile = dict(page_profile_value)
        global_profiles = directory_monitoring.get("per_pillar")
        global_profile = (
            global_profiles.get(pillar)
            if isinstance(global_profiles, Mapping)
            else None
        )
        global_profile = global_profile if isinstance(global_profile, Mapping) else {}
        for key in (
            "claim_series_count",
            "linked_succession_series_count",
            "independent_series_count",
            "historical_version_count",
        ):
            if key in global_profile:
                page_profile[key] = global_profile.get(key)
        page_claim_rows = page_profile.get("claims")
        page_claim_rows = page_claim_rows if isinstance(page_claim_rows, (list, tuple)) else ()
        page_series_rows = page_profile.get("claim_series")
        page_series_rows = page_series_rows if isinstance(page_series_rows, (list, tuple)) else ()
        page_profile["page_claim_series_count"] = len(selected_for_pillar)
        page_profile["page_version_count"] = len(page_claim_rows)
        page_profile["page_claim_count"] = len({int(row.get("claim_id")) for row in page_claim_rows if isinstance(row, Mapping) and row.get("claim_id") is not None})
        page_profile["page_series_count"] = len(page_series_rows)
        page_profiles[pillar] = page_profile

    monitoring = dict(directory_monitoring)
    page_monitoring = dict(page_monitoring_raw)
    monitoring.update({
        "workspace_id": int(workspace_id),
        "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
        "owner": "CLAIM_OPERATIONS",
        "status": "AVAILABLE",
        "resolution_mode": "ON_DEMAND_PAGINATED",
        "read_mode": "KEYSET_PAGINATED_CANONICAL_CLAIM_SERIES",
        "population_scope": "WORKSPACE_CANONICAL_CLAIM_POPULATION",
        "projection_population_status": "PAGE_LOADED",
        "materialized_claim_versions": None,
        "unresolved_claim_versions": None,
        "revalidation_required_claim_versions": None,
        "latest_observed_at": None,
        "page_series_count": len(selected_series),
        "page_version_count": len(ordered_pairs),
        "page_claim_count": len({claim_id for claim_id, _version in ordered_pairs}),
        "page_materialized_claim_versions": page_monitoring.get("materialized_claim_versions"),
        "page_unresolved_claim_versions": page_monitoring.get("unresolved_claim_versions"),
        "page_revalidation_required_claim_versions": page_monitoring.get("revalidation_required_claim_versions"),
        "page_latest_observed_at": page_monitoring.get("latest_observed_at"),
        "pillar_intelligence": page_profiles,
    })
    next_cursor = None
    if has_more and selected_series:
        last_pillar, last_series_id = selected_series[-1]
        next_cursor = {"pillar": last_pillar, "series_id": last_series_id}

    page = {
        "limit": safe_limit,
        "count": len(selected_series),
        "has_more": has_more,
        "next_cursor": next_cursor,
        "series_count_total": directory_monitoring.get("claim_series_count"),
        "version_count_total": directory_monitoring.get("lower_pillar_claim_versions"),
        "series_count_loaded": len(selected_series),
        "version_count_loaded": len(ordered_pairs),
    }
    return {
        "workspace_id": int(workspace_id),
        "pillar_intelligence": page_profiles,
        "workspace_claim_monitoring": monitoring,
        "analytical_intelligence": page_analytical_intelligence,
        "analytical_monitoring_timeline": page_analytical_timeline,
        "page": page,
        "count": page["count"],
        "limit": safe_limit,
        "has_more": has_more,
        "next_cursor": next_cursor,
        "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
        "owner": "CLAIM_OPERATIONS",
        "read_mode": "KEYSET_PAGINATED_CANONICAL_CLAIM_SERIES",
    }


def resolve_trust_intelligence_domain(
    *,
    workspace_id: int,
    ucs: ClaimOperationsService,
    claim_id: int | None = None,
    version_number: int | None = None,
    materialized_loader,
    include_workspace_claim_monitoring: bool = True,
) -> dict[str, Any]:
    """Resolve a production Trust Intelligence domain without a 404 for absence.

    Preference order:
    1. Explicit TI claim/version when requested.
    2. Latest canonical TI claim.
    3. Live read-only synthesis from lower-pillar compact projections.
    4. Explicit NOT_ESTABLISHED domain boundary when no lower claims exist.
    """
    # Exact claim reads are already authorized and version-scoped by the caller.
    # Resolve them directly through the canonical materialized loader; enumerating
    # every TI claim in the workspace first is unnecessary for this request.
    if claim_id is not None:
        requested_version = int(version_number) if version_number is not None else None
        payload = materialized_loader(
            workspace_id=workspace_id,
            claim_id=int(claim_id),
            version_number=requested_version,
        )
        resolved_version = int(payload.get("version_number") or requested_version or 1)
        payload = _normalize_materialized_ti_overview_payload(
            payload=payload,
            workspace_id=workspace_id,
            claim_id=int(claim_id),
            version_number=resolved_version,
        )
        if include_workspace_claim_monitoring:
            payload = _attach_workspace_claim_monitoring(
                payload=payload,
                workspace_id=workspace_id,
                ucs=ucs,
            )
        return build_institutional_domain_payload(payload=payload)

    ti_claims = _materialized_ti_claims(workspace_id=workspace_id, ucs=ucs)
    selected_claim = (
        max(
            ti_claims,
            key=lambda claim: (
                _claim_identity(claim)[1] or 0,
                _claim_identity(claim)[0] or 0,
            ),
        )
        if ti_claims
        else None
    )

    if selected_claim is not None:
        selected_claim_id, selected_version = _claim_identity(selected_claim)
        resolved_version = int(selected_version or 1)
        payload = materialized_loader(
            workspace_id=workspace_id,
            claim_id=int(selected_claim_id),
            version_number=resolved_version,
        )
        payload = _normalize_materialized_ti_overview_payload(
            payload=payload,
            workspace_id=workspace_id,
            claim_id=int(selected_claim_id),
            version_number=resolved_version,
        )
        if include_workspace_claim_monitoring:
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
    if not include_workspace_claim_monitoring:
        return live_payload
    return _attach_workspace_claim_monitoring(
        payload=live_payload,
        workspace_id=workspace_id,
        ucs=ucs,
    )
