from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from typing import Any, Mapping

from time import perf_counter

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.services.entitlements_v2.contracts import EntitlementError, EntitlementNotGranted
from app.services.entitlements_v2.evaluator import evaluate_feature_entitlement

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_ucs_service

from app.api.routes.claim_operations_v2 import (

    get_ucs_claim,

)

from app.api.authorization_v2_deps import (

    require_v2_intelligence_access,
    require_v2_domain_access,
    require_v2_operating_domain_access,
    require_v2_optional_entitlement,
    require_v2_optional_mapped_entitlement,

)

from app.services.claim_operations_v2 import ClaimOperationsService, ClaimType
from app.services.claim_operations_v2.analytical_change_observations import build_analytical_change_observations
from app.services.temporal_trust_v2 import TemporalTrustService
from app.services.dashboard_v2.diagnostics import timed_stage
from app.services.trust_intelligence_v2.graph_projection import TIEliteGraphProjector
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotAvailable, UCSClaimSnapshotCurrent

logger = logging.getLogger(__name__)


from app.services.trust_intelligence_v2.analytical_projection import (
    build_analytical_profile,
    build_metric_history,
    source_metric_history_key,
)

from app.services.trust_intelligence_v2.pillar_intelligence import (
    CLAIM_TYPE_TO_PILLAR,
    _claim_metadata,
    build_workspace_pillar_claim_history,
)

from app.services.trust_intelligence_v2.domain_contract import (

    build_public_subdomain_payload,

    resolve_public_subdomain,

)

from app.services.trust_intelligence_v2.commercial_projection import build_core_ti_overview_projection
from app.services.trust_intelligence_v2.workspace_projection import (
    load_workspace_market_context_projection,
    load_workspace_projection_transport,
)
from app.services.market_environment.api.dependencies import require_market_environment_page_access

from app.services.trust_intelligence_v2.domain_resolver import (
    load_workspace_claim_inventory,
    resolve_trust_intelligence_workspace_claim_page,
    DomainResolutionNotFound,
    resolve_trust_intelligence_domain,
)

router = APIRouter(

    prefix="/workspaces/{workspace_id}/trust-intelligence",

    tags=["trust-intelligence"],

)

def _load_pillar_scoped_workspace_ti_projections(
    *,
    workspace_id: int,
    pillar: str,
    claims: tuple[Any, ...],
    available_snapshot_identities: tuple[tuple[int, int], ...],
    ucs: ClaimOperationsService,
    batch_size: int = 100,
) -> tuple[dict[tuple[int, int], Mapping[str, Any]], dict[str, Any]]:
    """Load full TI analytics only for the requested pillar.

    The workspace claim inventory and snapshot-availability identity set remain
    workspace-wide. Non-requested materialized versions receive an availability
    sentinel so the existing lineage builder can preserve exact materialized /
    unresolved monitoring counts without hydrating their analytics projections.
    """
    if workspace_id < 1:
        raise ValueError("workspace_id must be positive.")
    normalized_pillar = str(pillar or "").strip().upper()
    if not normalized_pillar:
        raise ValueError("pillar must be supplied.")
    if batch_size < 1 or batch_size > 100:
        raise ValueError("batch_size must be between 1 and 100.")

    available: set[tuple[int, int]] = set()
    for pair in available_snapshot_identities:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError("available_snapshot_identities must contain (claim_id, version_number) pairs.")
        claim_id_value, version_value = int(pair[0]), int(pair[1])
        if claim_id_value < 1 or version_value < 1:
            raise ValueError("snapshot identity values must be positive.")
        available.add((claim_id_value, version_value))

    requested: set[tuple[int, int]] = set()
    for claim in claims:
        metadata = _claim_metadata(claim)
        claim_type = str(metadata.get("claim_type") or "").strip().upper()
        if CLAIM_TYPE_TO_PILLAR.get(claim_type) != normalized_pillar:
            continue
        try:
            claim_id_value = int(metadata.get("claim_id"))
            version_value = int(metadata.get("version_number"))
        except (TypeError, ValueError):
            continue
        identity = (claim_id_value, version_value)
        if claim_id_value > 0 and version_value > 0 and identity in available:
            requested.add(identity)

    # Truthy sentinels preserve workspace-wide snapshot-availability counts in
    # build_workspace_pillar_claim_history without selecting any JSONB payload.
    projections: dict[tuple[int, int], Mapping[str, Any]] = {
        identity: {"_snapshot_availability_only": True}
        for identity in available
    }
    ordered_requested = tuple(sorted(requested))
    batch_count = 0
    projection_started = perf_counter()

    loader = getattr(ucs, "load_workspace_trust_intelligence_claim_projections", None)
    if ordered_requested and not callable(loader):
        raise RuntimeError("Claim Operations does not expose the workspace TI projection loader.")

    for offset in range(0, len(ordered_requested), batch_size):
        batch = ordered_requested[offset : offset + batch_size]
        loaded = loader(workspace_id=workspace_id, claim_versions=batch)
        if not isinstance(loaded, Mapping):
            raise TypeError("Workspace TI projection loader must return a mapping.")
        batch_set = set(batch)
        for raw_identity, projection in loaded.items():
            if not isinstance(raw_identity, (tuple, list)) or len(raw_identity) != 2:
                raise ValueError("Workspace TI projection loader returned an invalid identity.")
            identity = (int(raw_identity[0]), int(raw_identity[1]))
            if identity not in batch_set:
                raise ValueError("Workspace TI projection loader returned an identity outside the requested batch.")
            if not isinstance(projection, Mapping):
                raise TypeError("Workspace TI projection values must be mappings.")
            projections[identity] = projection
        missing_batch_identities = batch_set.difference(loaded.keys())
        if missing_batch_identities:
            raise RuntimeError(
                f"Workspace TI projection loader omitted requested materialized identities: {sorted(missing_batch_identities)}"
            )
        batch_count += 1

    metrics = {
        "snapshot_identity_count": len(available),
        "requested_claim_version_count": len(ordered_requested),
        "full_projection_count": sum(
            1 for identity in ordered_requested
            if identity in projections and not projections[identity].get("_snapshot_availability_only")
        ),
        "projection_batch_count": batch_count,
        "projection_batch_size": batch_size,
        "projection_read_seconds": round(perf_counter() - projection_started, 6),
    }
    return projections, metrics

def _model_dump(value: Any) -> Any:

    if hasattr(value, "model_dump") and callable(value.model_dump):

        return value.model_dump(mode="json")

    if isinstance(value, Mapping):

        return dict(value)

    return value

def _record(value: Any) -> dict[str, Any]:

    dumped = _model_dump(value)

    return dict(dumped) if isinstance(dumped, Mapping) else {}


def _timezone_aware_timestamp(value: Any) -> bool:
    if value is None or value == "":
        return False
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        )
    except (TypeError, ValueError):
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def _build_ti05_stability_timeline_fallback(
    *,
    institutional_timeline: Mapping[str, Any] | None,
    canonical_state: Mapping[str, Any] | None,
    projection_generated_at: Any = None,
    claim_id: int | None = None,
    version_number: int | None = None,
) -> dict[str, Any] | None:
    """Expose inspectable canonical TI state when an older read model lacks TI-05.

    This is deliberately a point/history carrier, not a replacement stability
    projector: it never derives intervals, transitions, formal events or market
    context.  The graph remains NOT_ESTABLISHED for connection/transition
    purposes until the full canonical TI-05 graph is materialized.
    """
    timeline = dict(institutional_timeline or {})
    state = dict(canonical_state or {})
    raw_series = timeline.get("series")
    series = [dict(item) for item in raw_series if isinstance(item, Mapping)] if isinstance(raw_series, (list, tuple)) else []

    has_current = any(
        str(item.get("observation_role") or "").upper() == "CURRENT_CANONICAL_SNAPSHOT"
        for item in series
    )
    current_state = state.get("current_state")
    current_timestamp = state.get("generated_at") or projection_generated_at
    if has_current:
        for item in series:
            if str(item.get("observation_role") or "").upper() == "CURRENT_CANONICAL_SNAPSHOT":
                if item.get("claim_id") is None:
                    item["claim_id"] = claim_id
                if item.get("version_number") is None:
                    item["version_number"] = version_number
    if current_state and not has_current:
        timestamp_valid = _timezone_aware_timestamp(current_timestamp)
        state_id = state.get("state_id")
        series.append(
            {
                "observation_id": f"CURRENT:{state_id or 'TI'}:{state.get('version_number') or 'NA'}",
                "event_id": None,
                "observation_role": "CURRENT_CANONICAL_SNAPSHOT",
                "timestamp": current_timestamp,
                "timestamp_basis": (
                    "CANONICAL_TI_SNAPSHOT_GENERATED_AT"
                    if current_timestamp is not None
                    else "NOT_SUPPLIED"
                ),
                "time_axis_eligible": bool(timestamp_valid),
                "time_axis_exclusion_reasons": (
                    () if timestamp_valid else ("CANONICAL_SNAPSHOT_TIME_NOT_TIMEZONE_AWARE_OR_NOT_SUPPLIED",)
                ),
                "ledger_recorded_at": None,
                "ledger_timestamp_basis": "NOT_APPLICABLE_CURRENT_SNAPSHOT",
                "state": current_state,
                "confidence": state.get("confidence"),
                "readiness": state.get("readiness", {}).get("state")
                if isinstance(state.get("readiness"), Mapping)
                else state.get("readiness"),
                "stability": state.get("stability"),
                "trend": state.get("trend"),
                "state_id": state_id,
                "claim_id": state.get("claim_id") or claim_id,
                "version_number": state.get("version_number") or version_number,
                "methodology_version": state.get("methodology_version"),
                "source": "TRUST_INTELLIGENCE",
                "owner": "TRUST_INTELLIGENCE",
                "historical": False,
                "basis": "CANONICAL_TI_STATE_SNAPSHOT",
                "sequence_index": None,
            }
        )

    if not series:
        return None

    retained_count = sum(
        1
        for item in series
        if str(item.get("observation_role") or "").upper() == "RETAINED_TI_STATE_OBSERVATION"
        or item.get("historical") is True
    )
    current_count = sum(
        1
        for item in series
        if str(item.get("observation_role") or "").upper() == "CURRENT_CANONICAL_SNAPSHOT"
    )
    eligible_count = sum(
        1
        for item in series
        if item.get("time_axis_eligible") is True
        and _timezone_aware_timestamp(item.get("timestamp"))
        and bool(item.get("state"))
    )
    unplaced_count = max(len(series) - eligible_count, 0)
    source_manifest = dict(timeline.get("history_manifest") or {})
    history_manifest = {
        **source_manifest,
        "retained_history_event_count": retained_count,
        "retained_history_record_count": retained_count,
        "current_snapshot_count": current_count,
        "total_record_count": len(series),
        "historical_time_axis_eligible_count": sum(
            1
            for item in series
            if item.get("historical") is True
            and item.get("time_axis_eligible") is True
            and _timezone_aware_timestamp(item.get("timestamp"))
            and bool(item.get("state"))
        ),
        "current_snapshot_time_axis_eligible": any(
            str(item.get("observation_role") or "").upper() == "CURRENT_CANONICAL_SNAPSHOT"
            and item.get("time_axis_eligible") is True
            and _timezone_aware_timestamp(item.get("timestamp"))
            and bool(item.get("state"))
            for item in series
        ),
        "current_state_observation_included": current_count > 0,
        "total_time_axis_eligible_count": eligible_count,
        "not_placed_on_time_axis_count": unplaced_count,
    }
    reasons = ["TI05_STABILITY_GRAPH_NOT_PRESENT_IN_MATERIALIZED_PROJECTION"]
    if retained_count == 0:
        reasons.append("NO_RETAINED_TI_HISTORY_SUPPLIED_TO_FALLBACK")
    return {
        "graph_id": "TI_INSTITUTIONAL_STABILITY_TREND_MULTI_PANEL",
        "graph_type": "INSTITUTIONAL_CATEGORICAL_STEP_LINE_WITH_STABILITY_AND_EVENT_TRACKS",
        "semantic": "CANONICAL_TI_STATE_VISUALIZATION",
        "source_system": "TRUST_INTELLIGENCE",
        "owner": "TRUST_INTELLIGENCE",
        "contract_version": "TI-ELITE-V2-GRAPHS-1.0",
        "basis": "CANONICAL_TI_STATE_TIMELINE_FALLBACK_WITHOUT_STABILITY_DETERMINATION",
        "limitations": (
            "This fallback preserves only canonical state records already present in the materialized read model.",
            "It does not calculate stability intervals, state transitions, formal Temporal Trust events or Market Environment context.",
            "Re-materialize the Trust Intelligence claim to persist the full TI-05 graph from canonical TI state and retained Temporal Trust history.",
        ),
        "x_field": "timestamp",
        "value_field": "state",
        "not_a_numeric_score": True,
        "state_lanes": ("DEVELOPING", "ESTABLISHED", "INSUFFICIENT", "LIMITED", "SUPPORTED"),
        "series": tuple(series),
        "history_manifest": history_manifest,
        "connection_eligibility": {
            "status": "NOT_ESTABLISHED",
            "methodology_version": None,
            "basis": "FULL_CANONICAL_TI05_STABILITY_GRAPH_NOT_MATERIALIZED",
            "reasons": tuple(reasons),
        },
        "stability_intervals": (),
        "transition_register": (),
        "transition_eligibility": {
            "status": "NOT_ESTABLISHED",
            "transition_count": None,
            "basis": "FULL_CANONICAL_TI05_STABILITY_GRAPH_NOT_MATERIALIZED",
        },
        "temporal_events": (),
        "event_markers": (),
        "unplaced_temporal_events": (),
        "market_environment": {
            "status": "NOT_SUPPLIED_BY_CURRENT_FALLBACK_SOURCE",
            "observations": (),
            "unplaced_observations": (),
            "owner": "MARKET_ENVIRONMENT",
        },
        "revalidation_required": None,
        "revalidation_status": "NOT_ESTABLISHED",
        "revalidation_owner": "TEMPORAL_TRUST",
        "fallback": True,
    }


def _canonical_ti_payload(response: Any) -> dict[str, Any]:

    payload = _record(response)

    state = _record(payload.get("state"))

    ti = _record(state.get("trust_intelligence"))

    # Canonical TI projection currently exposes elite_analytics and

    # canonical_state as siblings inside the Trust Intelligence projection.

    elite = _record(ti.get("elite_analytics"))

    if not elite:

        analytics = _record(state.get("analytics"))

        elite = _record(analytics.get("trust_intelligence_elite"))

    metadata = _record(payload.get("metadata"))

    return {

        "claim": payload.get("claim"),

        "definition": payload.get("definition"),

        "workspace_id": metadata.get("workspace_id"),

        "claim_id": metadata.get("claim_id"),

        "version_number": metadata.get("version_number"),

        "trust_intelligence": ti,

        "elite_analytics": elite,

        "canonical_state": (

            ti.get("canonical_state")

            or elite.get("canonical_state")

            or state.get("canonical_state")

            or {}

        ),

        "subdomains": (

            ti.get("subdomains")

            or elite.get("subdomains")

            or state.get("subdomains")

            or {}

        ),

        "metadata": {

            "source": "CANONICAL_UCS_V2_CLAIM_READ_MODEL",

            "owner": "TRUST_INTELLIGENCE",

            "verification_owner": "TVS",

            "analytics_owner": "DAS",

            "performance_owner": "TPS",

            "temporal_owner": "TEMPORAL_TRUST",

            "workspace_id": metadata.get("workspace_id"),

            "claim_id": metadata.get("claim_id"),

            "version_number": metadata.get("version_number"),

            "domain_status": "MATERIALIZED",

            "state_origin": "MATERIALIZED_TRUST_INTELLIGENCE_CLAIM",

        },

    }

TRUST_INTELLIGENCE_GRAPH_KEYS = (

    "institutional_trust_state_timeline",

    "trust_pillar_matrix",

    "trust_composition_graph",

    "trust_layer_composition_graph",

    "trust_verification_composition_graph",

    "trust_analytical_composition_graph",

    "trust_driver_graph",

    "trust_state_determination_trace_graph",

    "trust_driver_interaction_graph",

    "trust_layer_driver_heatmap",

    "trust_stability_timeline",

    "verification_coverage_graph",

    "pillar_coverage_heatmap_graph",

    "capital_allocation_readiness_state_graph",

    "confidence_evidence_quality_graph",

    "cross_pillar_dependency_graph",

    "trust_intelligence_dependency_graph",

    "pillar_intelligence_relationship_graph",

    "revalidation_graph",

)

def _extract_ti_graphs(

    *,

    trust_intelligence: Mapping[str, Any],

    elite: Mapping[str, Any],

    projection: Mapping[str, Any] | None = None,

) -> dict[str, Any]:

    """Expose canonical TI graphs through the public materialized read model.

    Graphs may be located at the compact projection root, in elite analytics,

    or in the bounded semantic subdomain object depending on which materializer

    generation produced the snapshot. This adapter normalizes those locations

    without recalculating any graph.

    """

    candidates: list[Mapping[str, Any]] = []

    if isinstance(projection, Mapping):

        root_graphs = _record(projection.get("graphs"))

        if root_graphs:

            candidates.append(root_graphs)

    # Current elite projections publish canonical graph keys as direct
    # siblings (for example ``trust_stability_timeline``), while older
    # generations nest them under ``graphs``. Inspect both shapes.
    if elite:

        candidates.append(elite)

    elite_graphs = _record(elite.get("graphs"))

    if elite_graphs:

        candidates.append(elite_graphs)

    subdomains = _record(trust_intelligence.get("subdomains"))

    ti04 = _record(

        subdomains.get("coverage-confidence-readiness")

        or subdomains.get("TI-04")

    )

    ti04_graphs = _record(ti04.get("graphs"))

    if ti04_graphs:

        candidates.append(ti04_graphs)

    # Some projections expose TI-04 monitoring graph keys directly on the

    # subdomain object rather than under a nested graphs object.

    if ti04:

        candidates.append(ti04)

    resolved: dict[str, Any] = {}

    for source in candidates:

        for key in TRUST_INTELLIGENCE_GRAPH_KEYS:

            if key not in resolved and key in source:

                resolved[key] = source[key]

    return resolved

def _materialized_ti_projection_payload(

    *,

    claim: Any,

    projection: Mapping[str, Any],

    workspace_id: int,

    claim_id: int,

    version_number: int,

) -> dict[str, Any]:

    trust_intelligence = _record(projection.get("trust_intelligence"))

    elite = _record(trust_intelligence.get("elite_analytics"))

    canonical_state = (

        trust_intelligence.get("canonical_state")

        or elite.get("canonical_state")

        or {}

    )

    graphs = _extract_ti_graphs(

        trust_intelligence=trust_intelligence,

        elite=elite,

        projection=projection,

    )

    return {

        "claim": {

            "id": claim_id,

            "workspace_id": workspace_id,

            "version_number": version_number,

            "type": ClaimType.TRUST_INTELLIGENCE.value,

        },

        "definition": None,

        "workspace_id": workspace_id,

        "claim_id": claim_id,

        "version_number": version_number,

        "trust_intelligence": trust_intelligence,

        "elite_analytics": elite,

        "canonical_state": canonical_state,

        "graphs": graphs,

        "subdomains": (

            trust_intelligence.get("subdomains")

            or elite.get("subdomains")

            or {}

        ),

        "metadata": {

            "source": "CANONICAL_UCS_TI_MATERIALIZED_PROJECTION",

            "owner": "TRUST_INTELLIGENCE",

            "verification_owner": "TVS",

            "analytics_owner": "DAS",

            "performance_owner": "TPS",

            "temporal_owner": "TEMPORAL_TRUST",

            "workspace_id": workspace_id,

            "claim_id": claim_id,

            "version_number": version_number,

            "domain_status": "MATERIALIZED",

            "state_origin": "MATERIALIZED_TRUST_INTELLIGENCE_COMPACT_PROJECTION",

            "snapshot_id": projection.get("composite_snapshot_id"),

            "generated_at": projection.get("generated_at"),

            "projection_version": projection.get("projection_version"),

        },

    }

def _load_materialized_ti_claim(

    *,

    workspace_id: int,

    claim_id: int,

    version_number: int | None,

    access: Any,

    db: Session,

    ucs: ClaimOperationsService,

    overview_read_model: bool = False,
) -> dict[str, Any]:

    """

    Load one materialized TI claim through the compact canonical projection.

    The preferred path reads Plane-A identity without the snapshot followed by

    the dedicated TI materialized projection. Only older snapshots that predate

    this projection fall back to the compatibility UCS route.

    """

    result = ucs.load_claim_state(

        workspace_id=workspace_id,

        claim_id=claim_id,

        version_number=version_number,

        claim_type=ClaimType.TRUST_INTELLIGENCE,

        load_snapshot=False,

    )

    if not result.found or result.claim is None:

        raise HTTPException(

            status_code=404,

            detail="Canonical Trust Intelligence claim/version not found.",

        )

    resolved_version = int(

        version_number

        or result.claim.specification.identity.version_number

    )

    if overview_read_model:
        compact = ucs.load_materialized_trust_intelligence_overview(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=resolved_version,
        )
    else:
        # Detailed claim compatibility reads retain the original complete
        # projection contract. Only the institutional Overview uses the
        # bounded overview projection introduced in Batch 1.
        compact = ucs.load_materialized_trust_intelligence_projection(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=resolved_version,
        )

    if compact is not None:

        payload = _materialized_ti_projection_payload(

            claim=result.claim,

            projection=compact,

            workspace_id=workspace_id,

            claim_id=claim_id,

            version_number=resolved_version,

        )

        trust_intelligence = _record(payload.get("trust_intelligence"))

        canonical_state = _record(payload.get("canonical_state"))

        if trust_intelligence and canonical_state.get("state_id"):

            return payload

    # Compatibility path for snapshots materialized before the compact TI

    # projection was added. This preserves existing claims while allowing new

    # materializations to use the fast read path.

    response = get_ucs_claim(

        workspace_id=workspace_id,

        claim_id=claim_id,

        claim_type=ClaimType.TRUST_INTELLIGENCE,

        version_number=resolved_version,

        include_state=True,

        _=access,

        db=db,

        ucs=ucs,

    )

    payload = _canonical_ti_payload(response)

    if not payload["trust_intelligence"]:

        raise HTTPException(

            status_code=409,

            detail=(

                "Canonical Trust Intelligence state is not materialized "

                "for this claim version."

            ),

        )

    return payload

# TTL_TI_BATCH3_CORRECTIVE_HOTFIX_V1_0_4
def _load_materialized_ti_subdomain_domain(

    *,

    workspace_id: int,

    claim_id: int | None,

    version_number: int | None,

    subdomain_slug: str,

    db: Session,

    ucs: ClaimOperationsService,

) -> dict[str, Any]:

    """Resolve one TI subdomain without workspace monitoring or full TI JSONB hydration."""

    definition = resolve_public_subdomain(subdomain_slug)

    if definition is None:

        raise HTTPException(status_code=404, detail=f"Trust Intelligence subdomain '{subdomain_slug}' is not available.")

    # The semantic workspace route does not receive a claim_id by design.

    # Resolve the latest canonical Trust Intelligence claim exactly as the

    # existing domain resolver does, but without hydrating the full TI domain.

    if claim_id is None:
        selected_identity = ucs.load_latest_claim_identity_for_type(
            workspace_id=workspace_id,
            claim_type=ClaimType.TRUST_INTELLIGENCE,
        )
        if selected_identity is None:
            raise HTTPException(
                status_code=404,
                detail="Canonical Trust Intelligence claim/version not found.",
            )
        resolved_claim_id = int(selected_identity[0])
        resolved_version = int(version_number or selected_identity[1])
    else:
        result = ucs.load_claim_state(

            workspace_id=workspace_id,

            claim_id=claim_id,

            version_number=version_number,

            claim_type=ClaimType.TRUST_INTELLIGENCE,

            load_snapshot=False,

        )

        if not result.found or result.claim is None:

            raise HTTPException(

                status_code=404,

                detail="Canonical Trust Intelligence claim/version not found.",

            )

        resolved_claim_id = int(result.claim.specification.identity.claim_id)

        resolved_version = int(

            version_number or result.claim.specification.identity.version_number

        )

    projection = ucs.load_materialized_trust_intelligence_subdomain(

        workspace_id=workspace_id,

        claim_id=resolved_claim_id,

        version_number=resolved_version,

        internal_subdomain_key=str(definition["internal_key"]),

    )

    if projection is None or not isinstance(projection.get("subdomain"), Mapping):

        raise HTTPException(status_code=409, detail="The requested Trust Intelligence subdomain is defined but not materialized.")

    elite_analytics = projection.get("elite_analytics")

    elite_analytics = dict(elite_analytics) if isinstance(elite_analytics, Mapping) else {}

    canonical_state = projection.get("canonical_state")

    canonical_state = dict(canonical_state) if isinstance(canonical_state, Mapping) else {}

    # Preserve only the bounded context required by the TI-01 presentation.

    # The persistence query already selected these JSONB children explicitly;

    # do not re-hydrate the full trust_projection_json document.

    graph_keys = (

        "institutional_trust_state_timeline",

        "dependency_graph",

        "cross_pillar_dependency_graph",

        "trust_pillar_matrix",

        "trust_composition_graph",

        "trust_layer_composition_graph",

        "trust_verification_composition_graph",

        "trust_analytical_composition_graph",

        "trust_driver_graph",

        "trust_state_determination_trace_graph",

        "trust_driver_interaction_graph",

        "trust_layer_driver_heatmap",

        "trust_stability_timeline",

        "verification_coverage_graph",

        "capital_allocation_readiness_state_graph",

        "confidence_evidence_quality_graph",

        "revalidation_graph",

    )

    public_subdomain_source = (

        dict(projection.get("subdomain"))

        if isinstance(projection.get("subdomain"), Mapping)

        else {}

    )

    if str(definition.get("key")) == "coverage-confidence-readiness":

        graph_keys = (

            "verification_coverage_graph",

            "pillar_coverage_heatmap_graph",

            "capital_allocation_readiness_state_graph",

            "confidence_evidence_quality_graph",

        )

    nested_elite_graphs = _record(elite_analytics.get("graphs"))
    nested_subdomain_graphs = _record(public_subdomain_source.get("graphs"))

    bounded_graphs: dict[str, Any] = {}

    for key in graph_keys:
        if key in elite_analytics:
            bounded_graphs[key] = elite_analytics[key]
        elif key in nested_elite_graphs:
            bounded_graphs[key] = nested_elite_graphs[key]
        elif key in nested_subdomain_graphs:
            bounded_graphs[key] = nested_subdomain_graphs[key]
        elif key in public_subdomain_source:
            bounded_graphs[key] = public_subdomain_source[key]

    if str(definition.get("key")) == "coverage-confidence-readiness":

        monitoring = _record(public_subdomain_source.get("monitoring"))

        for key, monitoring_key in (

            ("verification_coverage_graph", "verification_coverage"),

            ("pillar_coverage_heatmap_graph", "pillar_coverage_heatmap"),

            ("capital_allocation_readiness_state_graph", "readiness_state"),

            ("confidence_evidence_quality_graph", "confidence_quality"),

        ):

            if key not in bounded_graphs and isinstance(monitoring.get(monitoring_key), Mapping):

                bounded_graphs[key] = dict(monitoring[monitoring_key])

    # A materialized projection produced before the elite graph payload was

    # persisted may legitimately lack the institutional timeline. Preserve the

    # canonical graph contract by exposing a current-state snapshot visualization

    # from canonical TI state rather than fabricating historical observations.

    if "institutional_trust_state_timeline" not in bounded_graphs:

        current_state = canonical_state.get("current_state")

        generated_at = canonical_state.get("generated_at") or projection.get("generated_at")

        state_id = canonical_state.get("state_id")

        if current_state:

            timestamp_valid = _timezone_aware_timestamp(generated_at)
            bounded_graphs["institutional_trust_state_timeline"] = {

                "graph_id": "TI_INSTITUTIONAL_TRUST_STATE_TIMELINE",

                "graph_type": "STATE_TIMELINE",

                "semantic": "CANONICAL_TI_STATE_VISUALIZATION",

                "source_system": "TRUST_INTELLIGENCE",

                "owner": "TRUST_INTELLIGENCE",

                "contract_version": "TI-ELITE-V2-GRAPHS-1.0",

                "methodology_version": canonical_state.get("methodology_version"),

                "basis": "CANONICAL_TI_STATE_SNAPSHOT",

                "limitations": (

                    "Only the current canonical institutional state is available in this materialized read path; retained historical observations are not inferred.",

                    "This visualization is not a universal numeric trust-score series.",

                ),

                "x_field": "timestamp",

                "value_field": "state",

                "not_a_numeric_score": True,

                "current_snapshot_only": True,

                "series": (

                    {

                        "observation_id": f"CURRENT:{state_id or 'TI'}:{canonical_state.get('version_number') or 'NA'}",


                        "timestamp": generated_at,

                        "timestamp_basis": (
                            "CANONICAL_TI_STATE_GENERATED_AT"
                            if generated_at is not None
                            else "NOT_SUPPLIED"
                        ),

                        "time_axis_eligible": bool(timestamp_valid),

                        "time_axis_exclusion_reasons": (
                            () if timestamp_valid else ("CANONICAL_SNAPSHOT_TIME_NOT_TIMEZONE_AWARE_OR_NOT_SUPPLIED",)
                        ),

                        "state": current_state,









                        "confidence": canonical_state.get("confidence"),

                        "readiness": canonical_state.get("readiness", {}).get("state") if isinstance(canonical_state.get("readiness"), Mapping) else canonical_state.get("readiness"),

                        "state_id": state_id,

                        "claim_id": resolved_claim_id,

                        "version_number": resolved_version,

                        "methodology_version": canonical_state.get("methodology_version"),

                        "observation_role": "CURRENT_CANONICAL_SNAPSHOT",


                        "basis": "CANONICAL_TI_STATE_SNAPSHOT",

                        "source": "TRUST_INTELLIGENCE",

                        "owner": "TRUST_INTELLIGENCE",

                        "historical": False,

                    },

                ),

            }

    # TI-01 now carries the canonical dependency graph directly in its compact

    # subdomain projection. Prefer that bounded source so the semantic

    # subdomain endpoint does not require the broader elite-analytics object.

    ti01_dependency_graph = projection.get("subdomain", {}).get("dependency_graph")

    if isinstance(ti01_dependency_graph, Mapping):

        bounded_graphs["cross_pillar_dependency_graph"] = dict(ti01_dependency_graph)

    # Older materialized TI claim projections may predate persistence of the
    # full TI-05 stability graph. Do not leave the monitor empty: expose the
    # canonical institutional state timeline (or current canonical snapshot)
    # as inspectable points, while explicitly withholding stability intervals,
    # transitions, Temporal Trust events and market context until the full
    # graph is materialized by Claim Operations.
    if "trust_stability_timeline" not in bounded_graphs:
        stability_fallback = _build_ti05_stability_timeline_fallback(
            institutional_timeline=_record(
                bounded_graphs.get("institutional_trust_state_timeline")
            ),
            canonical_state=canonical_state,
            projection_generated_at=projection.get("generated_at"),
            claim_id=resolved_claim_id,
            version_number=resolved_version,
        )
        if stability_fallback is not None:
            bounded_graphs["trust_stability_timeline"] = stability_fallback

    # TI-01 continuity belongs to the workspace-wide canonical claim population.
    # Do not scan workspace claims from this claim-scoped subdomain request; the
    # authenticated workspace-claims endpoint supplies complete series through
    # keyset pagination.

    continuity = None
    if str(definition.get("key")) == "cross-pillar-state":
        continuity = {
            "status": "NOT_LOADED",
            "read_mode": "KEYSET_PAGINATED_CANONICAL_CLAIM_SERIES",
            "population_scope": "WORKSPACE_CANONICAL_CLAIM_POPULATION",
            "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
            "owner": "CLAIM_OPERATIONS",
            "continuity_complete": False,
            "page_endpoint": f"/workspaces/{workspace_id}/trust-intelligence/workspace-claims",
            "page_limit": 5,
            "limitations": (
                "Workspace continuity is not hydrated by this claim-scoped subdomain request.",
                "Workspace-wide counts and lineage conclusions must only be published after all canonical series pages have been retrieved.",
                "Each page preserves complete canonical claim series and exact version identity.",
            ),
        }

    public_subdomain = dict(projection["subdomain"])

    if continuity is not None:

        public_subdomain["continuity"] = continuity

    payload = {

        "workspace_id": workspace_id,

        "claim_id": resolved_claim_id,

        "version_number": resolved_version,

        "subdomain": public_subdomain,

        "canonical_state": canonical_state,

        "decision_context_support": (
            {
                "state_determination": elite_analytics.get("state_determination"),
                "confidence_dimensions": (
                    canonical_state.get("confidence_dimensions")
                    or elite_analytics.get("institutional_confidence_index")
                ),
                "readiness_context": elite_analytics.get("allocation_readiness"),
                "contextual_reconsideration_signals": elite_analytics.get("contextual_reconsideration_signals"),
                "formal_temporal_trigger_references": elite_analytics.get("formal_temporal_trigger_references"),
                "formal_temporal_trigger_reasons": elite_analytics.get("formal_temporal_trigger_reasons"),
                "revalidation_plan": elite_analytics.get("revalidation_plan"),
                "legacy_combined_revalidation_reasons": (
                    _record(public_subdomain_source.get("decision_context")).get("revalidation_reasons")
                    or public_subdomain_source.get("revalidation_reasons")
                ),
            }
            if str(definition.get("key")) == "decision-context" else {}
        ),

        "graphs": bounded_graphs,

        "monitoring_graphs": (

            {

                key: bounded_graphs[key]

                for key in (

                    "verification_coverage_graph",

                    "pillar_coverage_heatmap_graph",

                    "capital_allocation_readiness_state_graph",

                    "confidence_evidence_quality_graph",

                )

                if key in bounded_graphs

            }

            if str(definition.get("key")) == "coverage-confidence-readiness"

            else {}

        ),

        "metadata": {

            "source": "CANONICAL_UCS_TI_SUBDOMAIN_PROJECTION",

            "source_system": "CANONICAL_UCS_TI_SUBDOMAIN_PROJECTION",

            "owner": "TRUST_INTELLIGENCE",

            "verification_owner": "TVS",

            "analytics_owner": "DAS",

            "performance_owner": "TPS",

            "temporal_owner": "TEMPORAL_TRUST",

            "workspace_id": workspace_id,

            "claim_id": resolved_claim_id,

            "version_number": resolved_version,

            "domain_status": "MATERIALIZED",

            "state_origin": "MATERIALIZED_TRUST_INTELLIGENCE_SUBDOMAIN_PROJECTION",

            "snapshot_id": projection.get("composite_snapshot_id"),

            "generated_at": projection.get("generated_at"),

            "projection_version": projection.get("projection_version"),

        },

    }

    return build_public_subdomain_payload(

        payload=payload,

        subdomain_slug=str(definition["key"]),

    )

def _profile_projection_state_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return value.get("state") or value.get("current") or value.get("status")
    return value


def _build_institutional_profile_ti_response(
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    projection: Mapping[str, Any],
    advanced: bool,
) -> dict[str, Any]:
    """Build the deliberately bounded TI response consumed by the PTL profile.

    The profile receives canonical state, 11 pillar summaries and small scalar
    subdomain summaries. Relationship graphs, full assessment traces, complete
    analytical observation values and duplicate nested relationship arrays stay
    on the detailed Trust Intelligence surfaces.
    """
    canonical_state = _record(projection.get("canonical_state"))
    state_id = canonical_state.get("state_id")
    if not state_id:
        raise HTTPException(
            status_code=409,
            detail="Canonical Trust Intelligence state is not materialized for this exact claim version.",
        )

    def safe_int(value: Any) -> int | None:
        try:
            result = int(value)
        except (TypeError, ValueError):
            return None
        return result if result >= 0 else None

    pillar_intelligence: dict[str, dict[str, Any]] = {}
    raw_pillars = projection.get("pillar_summaries")
    if isinstance(raw_pillars, (list, tuple)):
        for item in raw_pillars:
            if not isinstance(item, Mapping):
                continue
            pillar_name = str(item.get("pillar") or "").strip().upper()
            if not pillar_name:
                continue
            summary = _record(item.get("analytical_summary"))
            observation_count = safe_int(summary.get("observation_count"))
            computed_count = safe_int(summary.get("computed_observation_count"))
            coverage_ratio = summary.get("analytical_coverage_ratio")
            if not isinstance(coverage_ratio, (int, float)) or isinstance(coverage_ratio, bool):
                coverage_ratio = None
            analytics_available = (
                str(item.get("analytics_state") or "").upper() == "AVAILABLE"
                and bool(item.get("analytics_materialized"))
            )
            pillar_intelligence[pillar_name] = {
                "pillar": pillar_name,
                "state": {"current": item.get("pillar_posture")},
                "claim_id": safe_int(item.get("claim_id")),
                "version_number": safe_int(item.get("version_number")),
                "lifecycle": item.get("lifecycle"),
                "snapshot_id": item.get("snapshot_id"),
                "snapshot_generated_at": item.get("snapshot_generated_at"),
                "verified_at": item.get("verified_at"),
                "certificate_id": item.get("certificate_id"),
                "coverage_state": item.get("coverage_state"),
                "freshness_state": item.get("freshness_state"),
                "verification_state": item.get("verification_state"),
                "verification_band": item.get("verification_band"),
                "claim_verdict": item.get("verification_state"),
                "analytics": {
                    "available": analytics_available,
                    "observation_count": observation_count,
                    "computed_observation_count": computed_count,
                    "coverage_ratio": coverage_ratio,
                    # The institutional profile is a summary surface. Detailed
                    # analytics remain available in the canonical TI domain.
                    "signals": [],
                },
                "limitations": list(item.get("limitations") or []),
                "source": "CANONICAL_UCS_CROSS_PILLAR_PROJECTION",
            }

    source_subdomains = _record(projection.get("subdomains"))
    compact_subdomains: dict[str, Any] = {}
    if advanced:
        for key, value in source_subdomains.items():
            if isinstance(value, Mapping):
                compact_subdomains[str(key)] = dict(value)

    readiness = _profile_projection_state_value(canonical_state.get("readiness"))
    current_state = canonical_state.get("current_state")
    generated_at = projection.get("generated_at")
    methodology_version = (
        projection.get("methodology_version")
        or canonical_state.get("methodology_version")
    )
    snapshot_id = projection.get("composite_snapshot_id")
    projection_version = projection.get("projection_version")
    limitations = [str(value) for value in (projection.get("limitations") or canonical_state.get("limitations") or []) if str(value).strip()]

    return {
        "domain": "trust-intelligence",
        "contract_version": "2.0.0",
        "workspace_id": int(workspace_id),
        "claim_id": int(claim_id),
        "version_number": int(version_number),
        "availability": {
            "status": "AVAILABLE",
            "materialized": True,
            "reason": "CANONICAL_TI_READ_MODEL",
            "message": "Trust Intelligence canonical state is materialized and available.",
        },
        "state": {
            "current": current_state,
            "historical": canonical_state.get("historical_state"),
            "confidence": canonical_state.get("confidence"),
            "readiness": readiness,
            "stability": canonical_state.get("stability"),
            "trend": canonical_state.get("trend"),
            "state_id": state_id,
        },
        "canonical_state": canonical_state,
        "pillar_intelligence": pillar_intelligence,
        "subdomains": compact_subdomains,
        "limitations": limitations,
        "provenance": {
            "source_system": "CANONICAL_UCS_V2_CLAIM_READ_MODEL",
            "owner": "TRUST_INTELLIGENCE",
            "verification_owner": "TVS",
            "analytics_owner": "DAS",
            "performance_owner": "TPS",
            "temporal_owner": "TEMPORAL_TRUST",
            "methodology_version": methodology_version,
            "snapshot_contract_version": canonical_state.get("snapshot_contract_version"),
            "snapshot_id": snapshot_id,
            "workspace_id": int(workspace_id),
            "claim_id": int(claim_id),
            "version_number": int(version_number),
            "generated_at": generated_at,
            "basis": projection.get("basis") or canonical_state.get("basis") or "CANONICAL_UCS_CROSS_PILLAR_PROJECTION",
        },
        "metadata": {
            "source": "CANONICAL_UCS_V2_CLAIM_READ_MODEL",
            "owner": "TRUST_INTELLIGENCE",
            "verification_owner": "TVS",
            "analytics_owner": "DAS",
            "performance_owner": "TPS",
            "temporal_owner": "TEMPORAL_TRUST",
            "methodology_version": methodology_version,
            "snapshot_contract_version": canonical_state.get("snapshot_contract_version"),
            "snapshot_id": snapshot_id,
            "generated_at": generated_at,
            "projection_version": projection_version,
            "materialization_status": "MATERIALIZED",
            "profile_projection": "BOUNDED_V1",
        },
    }


def _get_institutional_profile_ti_projection(
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    access: Any,
    db: Session,
    ucs: ClaimOperationsService,
) -> JSONResponse:
    """Read one exact P12 version through the bounded database profile projection."""
    if getattr(access, "workspace_id", None) != workspace_id:
        raise HTTPException(status_code=403, detail="The Trust Intelligence workspace scope is not authorized.")

    request_started = perf_counter()
    identity_started = perf_counter()
    claim_result = ucs.load_claim_state(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        claim_type=ClaimType.TRUST_INTELLIGENCE,
        load_snapshot=False,
    )
    identity_ms = (perf_counter() - identity_started) * 1000.0
    if not claim_result.found or claim_result.claim is None:
        raise HTTPException(status_code=404, detail="Canonical Trust Intelligence claim/version not found.")

    identity = claim_result.claim.specification.identity
    if (
        int(identity.workspace_id) != int(workspace_id)
        or int(identity.claim_id) != int(claim_id)
        or int(identity.version_number) != int(version_number)
    ):
        raise HTTPException(status_code=404, detail="Canonical Trust Intelligence claim/version not found.")

    projection_started = perf_counter()
    compact = ucs.load_materialized_trust_intelligence_profile(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    projection_ms = (perf_counter() - projection_started) * 1000.0
    if compact is None:
        # Compatibility only for legacy snapshots which do not yet have a
        # structured TI projection. Newer materializations use the bounded SQL.
        legacy = _load_materialized_ti_claim(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            access=access,
            db=db,
            ucs=ucs,
            overview_read_model=True,
        )
        compact = {
            "canonical_state": _record(legacy.get("canonical_state")),
            "pillar_summaries": (
                _record(legacy.get("subdomains")).get("cross-pillar-state", {}).get("pillars", [])
                if isinstance(_record(legacy.get("subdomains")).get("cross-pillar-state"), Mapping)
                else []
            ),
            "subdomains": _record(legacy.get("subdomains")),
            "generated_at": legacy.get("generated_at"),
            "composite_snapshot_id": legacy.get("composite_snapshot_id"),
            "projection_version": legacy.get("projection_version"),
            "methodology_version": _record(legacy.get("elite_analytics")).get("methodology_version"),
            "basis": _record(legacy.get("elite_analytics")).get("basis"),
            "limitations": _record(legacy.get("elite_analytics")).get("limitations", []),
        }
        projection_mode = "LEGACY_COMPATIBILITY_FALLBACK"
    else:
        projection_mode = "BOUNDED_DATABASE_PROFILE_V1"

    advanced = _has_advanced_ti_entitlement(workspace_id=workspace_id, db=db)
    map_started = perf_counter()
    body = _build_institutional_profile_ti_response(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        projection=compact,
        advanced=advanced,
    )
    map_ms = (perf_counter() - map_started) * 1000.0
    body["metadata"]["profile_projection"] = projection_mode

    serialization_started = perf_counter()
    response = JSONResponse(
        content=jsonable_encoder(body),
        headers={
            "Cache-Control": "no-store",
            "X-TTL-TI-Profile-Projection": projection_mode,
        },
    )
    serialization_ms = (perf_counter() - serialization_started) * 1000.0
    total_ms = (perf_counter() - request_started) * 1000.0
    response.headers["Server-Timing"] = (
        f"ti_identity;dur={identity_ms:.2f}, "
        f"ti_projection;dur={projection_ms:.2f}, "
        f"ti_profile_map;dur={map_ms:.2f}, "
        f"ti_json;dur={serialization_ms:.2f}, "
        f"ti_total;dur={total_ms:.2f}"
    )
    logger.info(
        "ttl.ti_profile_projection workspace_id=%s claim_id=%s version_number=%s mode=%s "
        "identity_ms=%.2f projection_ms=%.2f map_ms=%.2f json_ms=%.2f total_ms=%.2f response_bytes=%s",
        workspace_id, claim_id, version_number, projection_mode,
        identity_ms, projection_ms, map_ms, serialization_ms, total_ms, len(response.body),
    )
    return response


def _build_revalidation_workspace_dashboard_summary(
    *,
    workspace_id: int,
    db: Session,
) -> dict[str, Any]:
    """Build the bounded Dashboard TI-07 summary without loading specialist registers.

    This path reads only workspace aggregates from the Temporal Trust owner.
    It deliberately does not hydrate event/request pages, state-record rows,
    relationship graphs, case groupings, evidence obligations or lineage.
    Detailed records remain available through the owning Temporal Trust routes.
    """
    temporal = TemporalTrustService(db)

    with timed_stage("trust_intelligence.assessment.temporal.event_aggregates"):
        event_diagnostics = dict(
            temporal.get_workspace_event_diagnostics(workspace_id=workspace_id)
        )
    with timed_stage("trust_intelligence.assessment.temporal.request_aggregates"):
        request_diagnostics = dict(
            temporal.get_workspace_revalidation_request_diagnostics(
                workspace_id=workspace_id
            )
        )
    with timed_stage("trust_intelligence.assessment.temporal.state_aggregates"):
        state_summary = temporal.get_workspace_dashboard_state_summary(
            workspace_id=workspace_id
        )

    temporal_state = dict(state_summary.get("determination") or {})
    temporal_distribution = dict(
        state_summary.get("temporal_state_distribution") or {}
    )
    status_counts = {
        str(key).upper(): int(value or 0)
        for key, value in (request_diagnostics.get("status_counts") or {}).items()
    }
    open_request_count = int(status_counts.get("OPEN", 0))

    # Preserve the established Temporal Trust rule: a persisted OPEN request
    # is sufficient to establish a required revalidation determination.
    if open_request_count > 0:
        temporal_state.update({
            "state": "REQUIRED",
            "required": True,
            "determination_established": True,
            "basis": "OPEN_CANONICAL_REVALIDATION_REQUESTS",
        })

    total_event_count = int(event_diagnostics.get("total_event_count") or 0)
    total_request_count = int(request_diagnostics.get("total_count") or 0)
    temporal_state_count = int(temporal_distribution.get("population_count") or 0)
    has_source_records = bool(
        total_event_count or total_request_count or temporal_state_count
    )

    return {
        "workspace_id": int(workspace_id),
        "source": "TTL_TEMPORAL_TRUST_CANONICAL_LEDGER",
        "owner": "TEMPORAL_TRUST",
        "status": "AVAILABLE" if has_source_records else "NOT_ESTABLISHED",
        "read_mode": "DASHBOARD_WORKSPACE_AGGREGATE_SUMMARY",
        "determination": temporal_state,
        "temporal_state_distribution": temporal_distribution,
        "required": temporal_state.get("required"),
        "determination_state": temporal_state.get("state", "NOT_ESTABLISHED"),
        "trigger_event_count": int(event_diagnostics.get("formal_event_count") or 0),
        "material_event_count": int(event_diagnostics.get("material_event_count") or 0),
        "request_count": total_request_count,
        "open_request_count": open_request_count,
        "request_status_counts": status_counts,
        "latest_state_updated_at": temporal_distribution.get("latest_state_updated_at"),
        "analytical_observations_excluded": int(
            event_diagnostics.get("analytical_observation_count") or 0
        ),
        "state_observations_excluded": int(
            event_diagnostics.get("state_observation_count") or 0
        ),
        "observation_records_excluded": (
            int(event_diagnostics.get("analytical_observation_count") or 0)
            + int(event_diagnostics.get("state_observation_count") or 0)
        ),
        "limitations": [
            "Dashboard uses aggregate-only Temporal Trust reads. Individual events, requests, relationship graphs, case groupings, evidence obligations and lineage remain in the owning Temporal Trust domain.",
            "Affected claim and pillar relationship counts are not materialized by this aggregate summary and are therefore not reported as workspace totals.",
        ],
    }


def _resolve_domain(
    *,
    workspace_id: int,
    claim_id: int | None,
    version_number: int | None,
    access: Any,
    db: Session,
    ucs: ClaimOperationsService,
    include_workspace_claim_monitoring: bool = True,
    include_workspace_temporal_monitoring: bool = True,
    workspace_temporal_summary_only: bool = False,
) -> dict[str, Any]:

    def materialized_loader(

        *,

        workspace_id: int,

        claim_id: int,

        version_number: int | None,

    ) -> dict[str, Any]:

        return _load_materialized_ti_claim(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            access=access,
            db=db,
            ucs=ucs,
            overview_read_model=True,
        )

    try:

        with timed_stage("trust_intelligence.assessment.canonical_resolver"):
            resolved = resolve_trust_intelligence_domain(
                workspace_id=workspace_id,
                ucs=ucs,
                claim_id=claim_id,
                version_number=version_number,
                materialized_loader=materialized_loader,
                include_workspace_claim_monitoring=include_workspace_claim_monitoring,
            )
        # Workspace Temporal Trust is useful on the full Overview/Revalidation
        # surfaces, but it is not required for an exact institutional P12 claim
        # presentation. Avoid loading that workspace-wide register in that mode.
        if include_workspace_temporal_monitoring:
            try:
                if workspace_temporal_summary_only:
                    with timed_stage("trust_intelligence.assessment.temporal_dashboard_summary"):
                        resolved["workspace_temporal_monitoring"] = (
                            _build_revalidation_workspace_dashboard_summary(
                                workspace_id=workspace_id,
                                db=db,
                            )
                        )
                else:
                    with timed_stage("trust_intelligence.assessment.temporal_full_register"):
                        resolved["workspace_temporal_monitoring"] = (
                            _build_revalidation_workspace_operations(
                                workspace_id=workspace_id,
                                db=db,
                            )
                        )
            except Exception as temporal_error:
                resolved["workspace_temporal_monitoring"] = {
                    "workspace_id": int(workspace_id),
                    "source": "TTL_TEMPORAL_TRUST_CANONICAL_LEDGER",
                    "owner": "TEMPORAL_TRUST",
                    "status": "UNAVAILABLE",
                    "determination_state": "UNAVAILABLE",
                    "unavailable_reason": "Workspace Temporal Trust projection could not be loaded. Inspect the backend log for diagnostic detail.",
                }
        return resolved

    except DomainResolutionNotFound as exc:

        raise HTTPException(

            status_code=404,

            detail=str(exc),

        ) from exc


TI_CORE_ENTITLEMENT_KEY = "feature.trust_intelligence.core"
TI_ADVANCED_ENTITLEMENT_KEY = "feature.trust_intelligence.advanced"

_TI_CORE_MAPPED_ACCESS = require_v2_optional_mapped_entitlement(
    TI_CORE_ENTITLEMENT_KEY, "subdomain", "trust_intelligence:overview"
)
_TI_ADVANCED_MAPPED_ACCESS = require_v2_optional_mapped_entitlement(
    TI_ADVANCED_ENTITLEMENT_KEY, "operation", TI_ADVANCED_ENTITLEMENT_KEY
)
_TI_TRUST_EVENTS_MAPPED_ACCESS = require_v2_optional_mapped_entitlement(
    "feature.trust_intelligence.page.trust_events.access",
    "subdomain",
    "trust_intelligence:material_change",
)


_TI_MARKET_CONTEXT_PAGE_ACCESS = require_market_environment_page_access(
    "claim_context",
    operation_entitlements=("feature.market_environment.claim_context.read",),
    requires_market_data=True,
    requires_advanced_mode=False,
)

def _has_advanced_ti_entitlement(*, workspace_id: int, db: Session) -> bool:
    """Return the advanced-tier decision without changing canonical TI state.

    An absent/denied advanced grant selects the Professional Overview projection.
    Integrity or evaluator failures remain fail-closed rather than being treated
    as a valid Professional grant.
    """
    if not bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)):
        return True
    try:
        decision = evaluate_feature_entitlement(
            db,
            workspace_id=int(workspace_id),
            entitlement_key=TI_ADVANCED_ENTITLEMENT_KEY,
        )
    except EntitlementNotGranted:
        return False
    except EntitlementError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    return bool(decision.allowed)


def get_trust_intelligence_dashboard_overview(
    *,
    workspace_id: int,
    access: Any,
    db: Session,
    ucs: ClaimOperationsService,
) -> dict[str, Any]:
    """Return the bounded canonical TI fields consumed by Dashboard Overview.

    The detailed TI API retains complete workspace claim-history and analytics
    expansion. Dashboard does not display that population, so this private helper
    omits only that expansion while preserving the selected canonical TI state,
    source-owned pillar labels, Temporal Trust workspace status, and the existing
    commercial-tier projection.
    """
    if getattr(access, "workspace_id", None) != workspace_id:
        raise HTTPException(
            status_code=403,
            detail="The Dashboard Trust Intelligence workspace scope is not authorized.",
        )
    resolved = _resolve_domain(
        workspace_id=workspace_id,
        claim_id=None,
        version_number=None,
        access=access,
        db=db,
        ucs=ucs,
        include_workspace_claim_monitoring=False,
        workspace_temporal_summary_only=True,
    )
    advanced_subdomain_models_included = _has_advanced_ti_entitlement(
        workspace_id=workspace_id,
        db=db,
    )
    if advanced_subdomain_models_included:
        # This Dashboard-specific resolver returns a fresh workspace projection.
        # Attach tier metadata without changing its established object-identity
        # contract for advanced-tier consumers.
        resolved["dashboard_projection"] = {
            "mode": "ADVANCED",
            "subdomain_read_models_included": True,
        }
        return resolved

    projection = build_core_ti_overview_projection(resolved)
    projection["dashboard_projection"] = {
        "mode": "CORE",
        "subdomain_read_models_included": False,
    }
    return projection


@router.get("")

def get_trust_intelligence_domain(

    workspace_id: int,

    claim_id: int | None = Query(default=None, ge=1),

    version_number: int | None = Query(default=None, ge=1),

    profile_projection: bool = Query(default=False),

    access: Any = Depends(require_v2_intelligence_access),
    commercial_access: Any = Depends(_TI_CORE_MAPPED_ACCESS), 

    db: Session = Depends(get_db),

    ucs: ClaimOperationsService = Depends(get_ucs_service),

):

    """Read the canonical institutional Trust Intelligence domain."""

    if profile_projection and (claim_id is None or version_number is None):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "EXACT_CLAIM_VERSION_REQUIRED",
                "message": "Institutional profile Trust Intelligence requires an exact canonical claim ID and version.",
            },
        )

    if profile_projection:
        return _get_institutional_profile_ti_projection(
            workspace_id=workspace_id,
            claim_id=int(claim_id),
            version_number=int(version_number),
            access=access,
            db=db,
            ucs=ucs,
        )

    # The interactive Overview must not rebuild the entire lower-pillar
    # workspace history on every page load. The complete claim hierarchy and
    # analytical history remain available through the bounded keyset-paginated
    # /workspace-claims endpoint. Temporal Trust is read through its compact
    # dashboard summary rather than the full event/request register.
    resolved = _resolve_domain(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        access=access,
        db=db,
        ucs=ucs,
        include_workspace_claim_monitoring=False,
        include_workspace_temporal_monitoring=True,
        workspace_temporal_summary_only=True,
    )
    resolved["workspace_claim_monitoring"] = {
        "workspace_id": int(workspace_id),
        "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
        "owner": "CLAIM_OPERATIONS",
        "status": "DEFERRED",
        "read_mode": "KEYSET_PAGINATED_CANONICAL_CLAIM_SERIES",
        "population_scope": "WORKSPACE_CANONICAL_CLAIM_POPULATION",
        "projection_population_status": "DEFERRED_TO_PAGINATED_READ",
        "projection_population_complete": False,
        "error_code": "WORKSPACE_HISTORY_PAGINATED",
        "error": (
            "Workspace-wide claim history is intentionally loaded through bounded "
            "keyset-paginated reads, not expanded in the interactive Overview request."
        ),
    }
    resolved["overview_performance"] = {
        "mode": "BOUNDED_CANONICAL_OVERVIEW",
        "workspace_history_inline": False,
        "workspace_history_read_mode": "KEYSET_PAGINATED_CANONICAL_CLAIM_SERIES",
    }
    if not _has_advanced_ti_entitlement(workspace_id=workspace_id, db=db):
        return build_core_ti_overview_projection(resolved)
    return resolved

@router.get("/workspace-projection")
def get_trust_intelligence_workspace_projection(
    workspace_id: int,
    access: Any = Depends(require_v2_intelligence_access),
    commercial_access: Any = Depends(_TI_CORE_MAPPED_ACCESS),
    db: Session = Depends(get_db),
):
    """Read the last complete workspace-level TI Overview projection.

    The projection is a prepared, tenant-scoped read model. Missing or disabled
    projections are reported explicitly so the frontend can retain the existing
    bounded keyset-pagination fallback without changing canonical data.
    """
    try:
        return load_workspace_projection_transport(db, workspace_id=workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(
            "Trust Intelligence workspace projection read failed",
            extra={"workspace_id": workspace_id, "exception_type": type(exc).__name__},
        )
        raise HTTPException(
            status_code=503,
            detail="Trust Intelligence workspace projection is temporarily unavailable.",
        ) from exc


@router.get("/workspace-market-context")
def get_trust_intelligence_workspace_market_context(
    workspace_id: int,
    access: Any = Depends(require_v2_intelligence_access),
    claim_operations_access: Any = Depends(require_v2_domain_access("claim_operations", "read_only")),
    market_context_access: Any = Depends(_TI_MARKET_CONTEXT_PAGE_ACCESS),
    commercial_access: Any = Depends(_TI_CORE_MAPPED_ACCESS),
    db: Session = Depends(get_db),
):
    """Read compact Market Context metadata only under its own domain boundary.

    Market Environment retains ownership of observations, scope, snapshots,
    point-in-time eligibility and limitations. TI does not bypass the Market
    Environment page/operation entitlements or Claim Operations access.
    """
    try:
        return load_workspace_market_context_projection(db, workspace_id=workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(
            "Trust Intelligence workspace Market Context read failed",
            extra={"workspace_id": workspace_id, "exception_type": type(exc).__name__},
        )
        raise HTTPException(
            status_code=503,
            detail="Market Context metadata is temporarily unavailable.",
        ) from exc


@router.get("/workspace-claims")
def get_trust_intelligence_workspace_claim_page(
    workspace_id: int,
    limit: int = Query(default=5, ge=1, le=10),
    cursor_pillar: str | None = Query(default=None),
    cursor_series_id: int | None = Query(default=None, ge=1),
    access: Any = Depends(require_v2_intelligence_access),
    commercial_access: Any = Depends(_TI_CORE_MAPPED_ACCESS), 
    db: Session = Depends(get_db),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
):
    """Read one bounded page of complete canonical workspace claim series."""
    if (cursor_pillar is None) != (cursor_series_id is None):
        raise HTTPException(
            status_code=422,
            detail="cursor_pillar and cursor_series_id must be supplied together.",
        )
    try:
        return resolve_trust_intelligence_workspace_claim_page(
            workspace_id=workspace_id,
            ucs=ucs,
            limit=limit,
            cursor_pillar=cursor_pillar,
            cursor_series_id=cursor_series_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.get("/claims/{claim_id}")

def get_trust_intelligence_claim(

    workspace_id: int,

    claim_id: int,

    version_number: int | None = Query(default=None, ge=1),

    access: Any = Depends(require_v2_intelligence_access),
    commercial_access: Any = Depends(_TI_ADVANCED_MAPPED_ACCESS), 

    db: Session = Depends(get_db),

    ucs: ClaimOperationsService = Depends(get_ucs_service),

):

    """Compatibility read for the materialized TI claim surface."""

    return _load_materialized_ti_claim(

        workspace_id=workspace_id,

        claim_id=claim_id,

        version_number=version_number,

        access=access,

        db=db,

        ucs=ucs,

    )

def _iso_temporal_value(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _revalidation_request_payload(request: Any) -> dict[str, Any]:
    metadata = getattr(request, "metadata", {})
    reasons = getattr(request, "reasons", ())
    return {
        "request_id": str(getattr(request, "request_id", "")),
        "event_id": str(getattr(request, "event_id", "")),
        "workspace_id": int(getattr(request, "workspace_id", 0) or 0),
        "claim_id": int(getattr(request, "claim_id", 0) or 0),
        "version_number": int(getattr(request, "version_number", 0) or 0),
        "scope": getattr(request, "scope", None),
        "status": str(getattr(request, "status", "UNKNOWN") or "UNKNOWN").upper(),
        "reasons": [str(value) for value in (reasons or ())],
        "created_at": _iso_temporal_value(getattr(request, "created_at", None)),
        "completed_at": _iso_temporal_value(getattr(request, "completed_at", None)),
        "scope_key": getattr(request, "scope_key", None),
        "metadata": dict(metadata) if isinstance(metadata, Mapping) else {},
    }


def _build_revalidation_workspace_operations(
    *,
    workspace_id: int,
    db: Session,
    event_limit: int = 100,
    event_offset: int = 0,
    request_limit: int = 100,
    request_offset: int = 0,
) -> dict[str, Any]:
    """Build a paginated TI-07 read model from Temporal Trust canonical records.

    Event and request totals are workspace-wide aggregates. Relationship graphs
    are explicitly page-scoped; the UI must not present a paged graph as a full
    workspace dependency graph.
    """
    temporal = TemporalTrustService(db)
    event_limit = max(1, min(int(event_limit), 500))
    request_limit = max(1, min(int(request_limit), 500))
    event_offset = max(0, int(event_offset))
    request_offset = max(0, int(request_offset))

    event_diagnostics = dict(temporal.get_workspace_event_diagnostics(workspace_id=workspace_id))
    request_diagnostics = dict(temporal.get_workspace_revalidation_request_diagnostics(workspace_id=workspace_id))
    event_total = int(event_diagnostics.get("formal_event_count") or 0)
    request_total = int(request_diagnostics.get("total_count") or 0)
    status_counts = {
        str(key).upper(): int(value or 0)
        for key, value in (request_diagnostics.get("status_counts") or {}).items()
    }

    all_events = temporal.list_trust_intelligence_events(
        workspace_id=workspace_id,
        claim_id=None,
        version_number=None,
        limit=event_limit,
        offset=event_offset,
        scope="workspace",
        formal_only=True,
    )
    raw_requests = temporal.list_revalidation_requests(
        workspace_id=workspace_id,
        limit=request_limit,
        offset=request_offset,
    )

    def scope_identity(resolution: Mapping[str, Any]) -> str:
        supplied = str(resolution.get("scope_key") or "").strip()
        dependency_type = str(resolution.get("dependency_type") or "").strip()
        dependency_key = str(resolution.get("dependency_key") or "").strip()
        minimum_scope = str(resolution.get("minimum_scope") or resolution.get("scope") or "").strip()
        # Prefer the canonical dependency tuple when available. Legacy rows are
        # migrated with a deterministic SQL-side key; normalising both event and
        # request projections from the tuple keeps their graph identity aligned.
        if dependency_type and dependency_key and minimum_scope:
            identity = "\0".join((dependency_type, dependency_key, minimum_scope))
            return hashlib.sha256(identity.encode("utf-8")).hexdigest()
        if supplied:
            return supplied
        identity = "\0".join((dependency_type, dependency_key, minimum_scope))
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()

    trigger_events: list[dict[str, Any]] = []
    excluded_observation_count = (
        int(event_diagnostics.get("state_observation_count") or 0)
        + int(event_diagnostics.get("analytical_observation_count") or 0)
    )
    affected_pillars: set[str] = set()
    trigger_families: set[str] = set()
    impacts: dict[tuple[int, int, str, str], dict[str, Any]] = {}

    for source_event in all_events:
        event = dict(source_event) if isinstance(source_event, Mapping) else {}
        metadata = event.get("metadata") if isinstance(event.get("metadata"), Mapping) else {}
        if (
            metadata.get("observation_only") is True
            or str(metadata.get("event_mode") or "").upper() == "OBSERVATION_ONLY"
            or str(metadata.get("materiality_assessment") or "").upper() == "NOT_ASSESSED"
        ):
            continue

        resolutions = event.get("revalidation_resolutions") or ()
        if not isinstance(resolutions, (list, tuple)):
            resolutions = ()
        event_pillars = {
            str(pillar).strip().upper()
            for pillar in (event.get("affected_pillars") or ())
            if str(pillar).strip()
        }
        normalized_resolutions: list[dict[str, Any]] = []
        event_id = str(event.get("event_id") or "")
        for resolution_source in resolutions:
            if not isinstance(resolution_source, Mapping):
                continue
            resolution = dict(resolution_source)
            resolution["scope_key"] = scope_identity(resolution)
            normalized_resolutions.append(resolution)
            for pillar in (resolution.get("affected_pillars") or ()):
                if str(pillar).strip():
                    event_pillars.add(str(pillar).strip().upper())
            family = str(resolution.get("trigger_family") or "").strip().upper()
            if family:
                trigger_families.add(family)
            try:
                claim_id = int(resolution.get("claim_id"))
                version_number = int(resolution.get("version_number"))
            except (TypeError, ValueError):
                continue
            scope_key = str(resolution["scope_key"])
            key = (claim_id, version_number, event_id, scope_key)
            resolution_metadata = resolution.get("metadata") if isinstance(resolution.get("metadata"), Mapping) else {}
            requirement_candidates = (
                resolution.get("revalidation_required"),
                resolution_metadata.get("revalidation_required"),
                event.get("revalidation_required"),
                metadata.get("revalidation_required"),
            )
            explicit_requirement = next(
                (value for value in requirement_candidates if isinstance(value, bool)),
                None,
            )
            if isinstance(resolution.get("revalidation_required"), bool) or isinstance(resolution_metadata.get("revalidation_required"), bool):
                requirement_basis = "EXPLICIT_SCOPE_DETERMINATION"
            elif isinstance(event.get("revalidation_required"), bool) or isinstance(metadata.get("revalidation_required"), bool):
                requirement_basis = "EXPLICIT_EVENT_DETERMINATION"
            else:
                requirement_basis = "NOT_ESTABLISHED"
            impacts[key] = {
                "claim_id": claim_id,
                "version_number": version_number,
                "event_id": event_id,
                "scope_key": scope_key,
                "event_type": event.get("event_type"),
                "materiality": event.get("materiality"),
                "trigger_family": family or None,
                "affected_pillars": list(dict.fromkeys(
                    str(value).strip().upper()
                    for value in (resolution.get("affected_pillars") or ())
                    if str(value).strip()
                )),
                "minimum_scope": resolution.get("minimum_scope"),
                "revalidation_required": explicit_requirement,
                "requirement_basis": requirement_basis,
                "scope_relationship_type": "RECORDED_DEPENDENCY_IMPACT",
                "priority": resolution.get("priority") or metadata.get("priority"),
                "dependency_type": resolution.get("dependency_type"),
                "dependency_key": resolution.get("dependency_key"),
                "request_ids": [],
                "basis": "TEMPORAL_TRUST_EVENT_RESOLUTION",
            }
        affected_pillars.update(event_pillars)
        event["revalidation_resolutions"] = normalized_resolutions
        event["affected_pillars"] = sorted(event_pillars)
        families = {
            str(item.get("trigger_family") or "").strip().upper()
            for item in normalized_resolutions
            if str(item.get("trigger_family") or "").strip()
        }
        metadata_family = str(metadata.get("trigger_family") or "").strip().upper()
        event["trigger_family"] = (
            next(iter(families)) if len(families) == 1
            else "MULTIPLE" if families
            else metadata_family or None
        )
        event["priority"] = metadata.get("priority")
        if event["trigger_family"]:
            trigger_families.add(event["trigger_family"])
        trigger_events.append(event)

    requests = [_revalidation_request_payload(item) for item in raw_requests]
    # The aggregate status counts are authoritative for the entire workspace;
    # this list contains only the current request page.
    for request in requests:
        status = str(request.get("status") or "UNKNOWN").upper()
        metadata = request.get("metadata") if isinstance(request.get("metadata"), Mapping) else {}
        pillars = list(dict.fromkeys(
            str(value).strip().upper()
            for value in (metadata.get("affected_pillars") or ())
            if str(value).strip()
        ))
        affected_pillars.update(pillars)
        try:
            claim_id = int(request.get("claim_id"))
            version_number = int(request.get("version_number"))
        except (TypeError, ValueError):
            continue
        event_id = str(request.get("event_id") or "")
        scope_payload = {
            "scope_key": request.get("scope_key") or metadata.get("scope_key"),
            "dependency_type": metadata.get("dependency_type"),
            "dependency_key": metadata.get("dependency_key"),
            "minimum_scope": request.get("scope") or metadata.get("minimum_scope"),
        }
        scope_key = scope_identity(scope_payload)
        request["scope_key"] = scope_key
        key = (claim_id, version_number, event_id, scope_key)
        row = impacts.setdefault(key, {
            "claim_id": claim_id,
            "version_number": version_number,
            "event_id": event_id,
            "scope_key": scope_key,
            "event_type": None,
            "trigger_family": metadata.get("trigger_family"),
            "affected_pillars": pillars,
            "minimum_scope": request.get("scope"),
            "priority": metadata.get("priority"),
            "dependency_type": metadata.get("dependency_type"),
            "dependency_key": metadata.get("dependency_key"),
            "request_ids": [],
            "revalidation_required": True,
            "requirement_basis": "PERSISTED_TEMPORAL_TRUST_REQUEST",
            "scope_relationship_type": "PERSISTED_REVALIDATION_OBLIGATION",
            "basis": "PERSISTED_TEMPORAL_TRUST_REQUEST",
        })
        if row.get("revalidation_required") is not True:
            row["revalidation_required"] = True
            row["requirement_basis"] = "PERSISTED_TEMPORAL_TRUST_REQUEST"
            row["scope_relationship_type"] = "PERSISTED_REVALIDATION_OBLIGATION"
        if request.get("request_id"):
            row.setdefault("request_ids", []).append(str(request["request_id"]))
        row["request_status"] = status
        if not row.get("minimum_scope"):
            row["minimum_scope"] = request.get("scope")
        if not row.get("trigger_family") and metadata.get("trigger_family"):
            row["trigger_family"] = metadata.get("trigger_family")
        if pillars:
            row["affected_pillars"] = sorted(set(row.get("affected_pillars") or ()) | set(pillars))
        family = str(metadata.get("trigger_family") or "").strip().upper()
        if family:
            trigger_families.add(family)

    temporal_state = dict(temporal.get_workspace_revalidation_state(workspace_id=workspace_id))
    temporal_distribution = dict(temporal.get_workspace_temporal_state_distribution(workspace_id=workspace_id))
    open_request_count = status_counts.get("OPEN", 0)
    if open_request_count > 0:
        temporal_state.update({
            "state": "REQUIRED",
            "required": True,
            "determination_established": True,
            "basis": "OPEN_CANONICAL_REVALIDATION_REQUESTS",
        })

    affected_claim_keys = {(row["claim_id"], row["version_number"]) for row in impacts.values()}
    material_event_count = int(event_diagnostics.get("material_event_count") or 0)
    resolutions_count = sum(len(event.get("revalidation_resolutions") or ()) for event in trigger_events)
    unresolved_trigger_count = sum(1 for event in trigger_events if not event.get("revalidation_resolutions"))

    graph_nodes: dict[str, dict[str, Any]] = {}
    graph_edges: list[dict[str, Any]] = []
    for event in trigger_events:
        event_id = str(event.get("event_id") or "")
        if not event_id:
            continue
        event_node_id = f"EVENT:{event_id}"
        graph_nodes[event_node_id] = {
            "id": event_node_id,
            "kind": "RECORDED_TEMPORAL_EVENT",
            "label": str(event.get("event_type") or "Temporal event").replace("_", " ").title(),
            "event_id": event_id,
            "status": event.get("materiality"),
            "timestamp": event.get("effective_at") or event.get("observed_at"),
        }
        for resolution in event.get("revalidation_resolutions") or ():
            pillar_values = [str(v).strip().upper() for v in (resolution.get("affected_pillars") or ()) if str(v).strip()]
            try:
                claim_id = int(resolution.get("claim_id"))
                version_number = int(resolution.get("version_number"))
            except (TypeError, ValueError):
                continue
            claim_node_id = f"CLAIM:{claim_id}:V{version_number}"
            graph_nodes[claim_node_id] = {
                "id": claim_node_id,
                "kind": "AFFECTED_CLAIM",
                "label": f"Claim {claim_id} · Version {version_number}",
                "claim_id": claim_id,
                "version_number": version_number,
                "minimum_scope": resolution.get("minimum_scope"),
            }
            graph_edges.append({"source": event_node_id, "relation": "AFFECTS", "target": claim_node_id, "basis": "TEMPORAL_TRUST_EVENT_RESOLUTION"})
            scope_key = str(resolution.get("scope_key") or scope_identity(resolution))
            scope_node_id = f"SCOPE:{scope_key}"
            graph_nodes[scope_node_id] = {
                "id": scope_node_id,
                "kind": "RECORDED_SCOPE_RELATIONSHIP",
                "label": str(resolution.get("minimum_scope") or "Recorded scope not established").replace("_", " ").title(),
                "scope_key": scope_key,
                "dependency_type": resolution.get("dependency_type"),
                "dependency_key": resolution.get("dependency_key"),
                "claim_id": claim_id,
                "version_number": version_number,
            }
            graph_edges.append({"source": claim_node_id, "relation": "HAS_RECORDED_SCOPE_RELATIONSHIP", "target": scope_node_id, "basis": "TEMPORAL_TRUST_DEPENDENCY_RESOLUTION"})
            for pillar in pillar_values:
                pillar_node_id = f"PILLAR:{pillar}"
                graph_nodes.setdefault(pillar_node_id, {"id": pillar_node_id, "kind": "AFFECTED_PILLAR", "label": pillar.replace("_", " ").title(), "pillar": pillar})
                graph_edges.append({"source": event_node_id, "relation": "AFFECTS_PILLAR", "target": pillar_node_id, "basis": "TEMPORAL_TRUST_EVENT_RESOLUTION"})
                graph_edges.append({"source": pillar_node_id, "relation": "CONTAINS_AFFECTED_CLAIM", "target": claim_node_id, "basis": "TEMPORAL_TRUST_EVENT_RESOLUTION"})

    for request in requests:
        request_id = str(request.get("request_id") or "")
        if not request_id:
            continue
        request_node_id = f"REQUEST:{request_id}"
        graph_nodes[request_node_id] = {
            "id": request_node_id,
            "kind": "REVALIDATION_REQUEST",
            "label": f"Request · {request_id}",
            "request_id": request_id,
            "status": request.get("status"),
            "scope": request.get("scope"),
            "timestamp": request.get("created_at"),
        }
        try:
            claim_node_id = f"CLAIM:{int(request.get('claim_id'))}:V{int(request.get('version_number'))}"
        except (TypeError, ValueError):
            claim_node_id = ""
        metadata = request.get("metadata") if isinstance(request.get("metadata"), Mapping) else {}
        scope_key = str(request.get("scope_key") or metadata.get("scope_key") or "")
        scope_node_id = f"SCOPE:{scope_key}" if scope_key else ""
        if claim_node_id:
            graph_nodes.setdefault(claim_node_id, {
                "id": claim_node_id,
                "kind": "AFFECTED_CLAIM",
                "label": f"Claim {request.get('claim_id')} · Version {request.get('version_number')}",
                "claim_id": request.get("claim_id"),
                "version_number": request.get("version_number"),
            })
            if scope_node_id and scope_node_id in graph_nodes:
                graph_edges.append({"source": scope_node_id, "relation": "GENERATES_REQUEST", "target": request_node_id, "basis": "PERSISTED_TEMPORAL_TRUST_REQUEST"})
            else:
                graph_edges.append({"source": claim_node_id, "relation": "HAS_REQUEST", "target": request_node_id, "basis": "PERSISTED_TEMPORAL_TRUST_REQUEST"})
        event_node_id = f"EVENT:{request.get('event_id')}" if request.get("event_id") else ""
        if event_node_id and event_node_id in graph_nodes:
            graph_edges.append({"source": event_node_id, "relation": "GENERATED_REQUEST", "target": request_node_id, "basis": "PERSISTED_EVENT_REFERENCE"})

    temporal_lineage = []
    for event in trigger_events:
        before = event.get("before_state") if isinstance(event.get("before_state"), Mapping) else {}
        after = event.get("after_state") if isinstance(event.get("after_state"), Mapping) else {}
        event_id = str(event.get("event_id") or "")
        after_snapshot_id = (
            after.get("canonical_snapshot_id") or after.get("snapshot_id")
            or after.get("resulting_snapshot_id")
        )
        before_snapshot_id = (
            before.get("canonical_snapshot_id") or before.get("snapshot_id")
            or before.get("prior_snapshot_id")
        )
        temporal_lineage.append({
            "event_id": event_id,
            "event_type": event.get("event_type"),
            "effective_at": event.get("effective_at"),
            "observed_at": event.get("observed_at"),
            "prior_state": before.get("current_state") or before.get("state") or before.get("verification_state"),
            "observed_state": after.get("current_state") or after.get("state") or after.get("verification_state"),
            "prior_snapshot_id": before_snapshot_id,
            "resulting_snapshot_id": after_snapshot_id,
            "snapshot_lineage_status": "REFERENCE_SUPPLIED" if after_snapshot_id else "NOT_ESTABLISHED",
            "affected_scope_count": len(event.get("revalidation_resolutions") or ()),
            "request_ids_on_page": [
                str(item.get("request_id")) for item in requests
                if str(item.get("event_id") or "") == event_id and item.get("request_id")
            ],
            "basis": "SOURCE_EVENT_BEFORE_AFTER_PAYLOAD_AND_REVALIDATION_REFERENCES",
        })

    # An event-led case grouping is a derived read-model convenience only; no
    # canonical persisted case entity exists in the current schema.
    requests_by_event: dict[str, list[dict[str, Any]]] = {}
    for item in requests:
        requests_by_event.setdefault(str(item.get("event_id") or ""), []).append(item)
    impacts_by_event: dict[str, list[dict[str, Any]]] = {}
    for item in impacts.values():
        impacts_by_event.setdefault(str(item.get("event_id") or ""), []).append(item)
    case_register = []
    for event in trigger_events:
        event_id = str(event.get("event_id") or "")
        case_requests = requests_by_event.get(event_id, [])
        case_impacts = impacts_by_event.get(event_id, [])
        case_statuses = sorted({str(item.get("status") or "UNKNOWN").upper() for item in case_requests})
        case_register.append({
            "case_reference": event_id,
            "record_type": "EVENT_LED_DERIVED_GROUPING",
            "canonical_case_persisted": False,
            "event_type": event.get("event_type"),
            "materiality": event.get("materiality"),
            "effective_at": event.get("effective_at"),
            "observed_at": event.get("observed_at"),
            "affected_scope_count": len(case_impacts),
            "request_count_on_page": len(case_requests),
            "request_statuses_on_page": case_statuses,
            "lifecycle_state": (
                "OPEN_OBLIGATIONS" if "OPEN" in case_statuses
                else "REQUESTS_COMPLETED_DETERMINATION_NOT_ESTABLISHED" if case_statuses and set(case_statuses) == {"COMPLETED"}
                else "EVENT_RECORDED_CASE_LIFECYCLE_NOT_ESTABLISHED"
            ),
            "basis": "EVENT_ID_GROUPING_ONLY_NOT_A_PERSISTED_CASE",
        })

    evidence_obligations: list[dict[str, Any]] = []
    assessment_records: list[dict[str, Any]] = []
    for request in requests:
        metadata = request.get("metadata") if isinstance(request.get("metadata"), Mapping) else {}
        obligations = metadata.get("evidence_obligations") or metadata.get("required_evidence") or ()
        if isinstance(obligations, Mapping):
            obligations = [obligations]
        if isinstance(obligations, (list, tuple)):
            for obligation in obligations:
                if isinstance(obligation, Mapping):
                    evidence_obligations.append({"request_id": request.get("request_id"), **dict(obligation)})
        reassessment = metadata.get("canonical_reassessment") or metadata.get("reassessment")
        if isinstance(reassessment, Mapping):
            assessment_records.append({"request_id": request.get("request_id"), **dict(reassessment)})

    return {
        "workspace_id": int(workspace_id),
        "source": "TTL_TEMPORAL_TRUST_CANONICAL_LEDGER",
        "owner": "TEMPORAL_TRUST",
        "read_mode": "LIVE_WORKSPACE_TEMPORAL_STATE_EVENT_AND_REQUEST_READ",
        "determination": temporal_state,
        "temporal_state_distribution": temporal_distribution,
        "required": temporal_state.get("required"),
        "determination_state": temporal_state.get("state", "NOT_ESTABLISHED"),
        "trigger_events": trigger_events,
        "trigger_event_count": event_total,
        "material_event_count": material_event_count,
        "event_page_count": len(trigger_events),
        "event_pagination": {"limit": event_limit, "offset": event_offset, "total": event_total, "has_more": event_offset + len(trigger_events) < event_total},
        "affected_claims": sorted(
            list(impacts.values()),
            key=lambda row: (int(row.get("claim_id") or 0), int(row.get("version_number") or 0), str(row.get("event_id") or ""), str(row.get("scope_key") or "")),
        ),
        "affected_claim_count": len(affected_claim_keys),
        "affected_scope_count": len(impacts),
        "affected_pillars": sorted(affected_pillars),
        "affected_pillar_count": len(affected_pillars),
        "trigger_families": sorted(trigger_families),
        "unresolved_trigger_count": unresolved_trigger_count,
        "resolution_count": resolutions_count,
        "requests": requests,
        "request_count": request_total,
        "request_page_count": len(requests),
        "request_pagination": {"limit": request_limit, "offset": request_offset, "total": request_total, "has_more": request_offset + len(requests) < request_total},
        "open_request_count": open_request_count,
        "request_status_counts": status_counts,
        "case_register": case_register,
        "case_register_record_type": "EVENT_LED_DERIVED_GROUPING_NOT_CANONICAL_CASE_PERSISTENCE",
        "evidence_obligations": evidence_obligations,
        "evidence_obligation_count": len(evidence_obligations),
        "assessment_records": assessment_records,
        "assessment_record_count": len(assessment_records),
        "temporal_lineage": temporal_lineage,
        "temporal_lineage_count": len(temporal_lineage),
        "assessment_determination_status": "AVAILABLE" if assessment_records else "NOT_ESTABLISHED",
        "analytical_observations_excluded": int(event_diagnostics.get("analytical_observation_count") or 0),
        "state_observations_excluded": int(event_diagnostics.get("state_observation_count") or 0),
        "observation_records_excluded": excluded_observation_count,
        "event_ledger_diagnostics": event_diagnostics,
        "events_may_be_truncated": event_offset + len(trigger_events) < event_total,
        "requests_may_be_truncated": request_offset + len(requests) < request_total,
        "graph": {
            "graph_id": "TEMPORAL_TRUST_REVALIDATION_IMPACT_GRAPH",
            "graph_type": "EVENT_CLAIM_SCOPE_REQUEST_RELATIONSHIP_GRAPH",
            "owner": "TEMPORAL_TRUST",
            "source": "TTL_TEMPORAL_TRUST_CANONICAL_LEDGER",
            "nodes": list(graph_nodes.values()),
            "edges": graph_edges,
            "page_scoped": True,
            "event_offset": event_offset,
            "request_offset": request_offset,
            "basis": "EXPLICIT_EVENT_RESOLUTIONS_SCOPE_IDENTITIES_AND_PERSISTED_REQUEST_RELATIONSHIPS",
            "limitations": [
                "Graph relationships cover the currently returned event and request pages only.",
                "Only recorded event resolutions and persisted request references produce graph relationships.",
                "An absent edge is not evidence that a claim is unaffected when source resolution is incomplete.",
            ],
        },
        "limitations": [
            "The register shows persisted Temporal Trust events and requests only.",
            "Observation-only analytical records are excluded from formal revalidation triggers.",
            "Event-led case groupings are derived read-model groupings, not persisted canonical cases.",
            "Evidence obligations and reassessment records appear only when structured source metadata supplies them.",
            "Historical verification is not overwritten by a trigger or open request.",
            "Priority, materiality and scope are displayed only when established by Temporal Trust.",
        ],
    }


@router.get("/subdomains/{subdomain_slug}")

def get_trust_intelligence_subdomain(

    workspace_id: int,

    subdomain_slug: str,

    claim_id: int | None = Query(default=None, ge=1),

    version_number: int | None = Query(default=None, ge=1),

    event_limit: int = Query(default=100, ge=1, le=500),

    event_offset: int = Query(default=0, ge=0),

    request_limit: int = Query(default=100, ge=1, le=500),

    request_offset: int = Query(default=0, ge=0),


    access: Any = Depends(require_v2_intelligence_access),
    commercial_access: Any = Depends(_TI_ADVANCED_MAPPED_ACCESS), 

    db: Session = Depends(get_db),

    ucs: ClaimOperationsService = Depends(get_ucs_service),

):

    """Read one semantic Trust Intelligence subdomain projection."""

    definition = resolve_public_subdomain(subdomain_slug)

    if definition is None:

        raise HTTPException(

            status_code=404,

            detail=(

                f"Trust Intelligence subdomain "

                f"'{subdomain_slug}' is not available."

            ),

        )

    result = _load_materialized_ti_subdomain_domain(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        subdomain_slug=definition["key"],
        db=db,
        ucs=ucs,
    )

    # TI-05 reads the already-retained state-observation ledger on demand.
    # This repairs older materialized graph payloads without writing new events,
    # rebuilding the claim or creating a duplicate TI_STATE_OBSERVED record.
    if str(definition.get("key")) == "stability-trend":
        try:
            history = TemporalTrustService(db).list_trust_intelligence_state_history(
                workspace_id=workspace_id,
                claim_id=int(result.get("claim_id") or claim_id or 0),
                version_number=int(result.get("version_number") or version_number or 0),
                limit=500,
            )
            if history:
                # The compact canonical_state payload intentionally omits claim,
                # version and generation metadata. Reattach those already-supplied
                # identities from this same canonical subdomain response so the
                # projector can reconcile (not duplicate) the current snapshot.
                live_canonical_state = dict(_record(result.get("canonical_state")))
                live_metadata = _record(result.get("metadata"))
                if not live_canonical_state.get("generated_at"):
                    live_canonical_state["generated_at"] = (
                        live_metadata.get("generated_at") or result.get("generated_at")
                    )
                if not live_canonical_state.get("claim_id"):
                    live_canonical_state["claim_id"] = result.get("claim_id") or claim_id
                if not live_canonical_state.get("version_number"):
                    live_canonical_state["version_number"] = result.get("version_number") or version_number
                live_graph = TIEliteGraphProjector.project_ti05_stability_timeline_from_history(
                    canonical_state=live_canonical_state,
                    historical_states=history,
                    claim_id=int(result.get("claim_id") or claim_id or 0),
                    version_number=int(result.get("version_number") or version_number or 0),
                )
                live_graphs = dict(result.get("graphs") or {})
                live_graphs["trust_stability_timeline"] = live_graph
                result["graphs"] = live_graphs

                # Keep the five summary cards and the graph on the same live
                # determination, while leaving the persisted read model intact.
                live_subdomain = dict(result.get("subdomain") or {})
                if live_graph.get("stability_summary"):
                    live_subdomain["stability"] = live_graph["stability_summary"]
                if live_graph.get("trend_summary"):
                    live_subdomain["trend"] = live_graph["trend_summary"]
                if live_graph.get("state_transition"):
                    live_subdomain["state_transition"] = live_graph["state_transition"]
                result["subdomain"] = live_subdomain
        except Exception as exc:
            logger.exception(
                "TI-05 live retained-history projection unavailable; preserving materialized fallback",
                extra={"workspace_id": workspace_id, "claim_id": claim_id, "version_number": version_number, "error_type": type(exc).__name__},
            )

    # Revalidation is workspace-operational: a single materialized TI claim
    # projection cannot stand in for the live Temporal Trust trigger/request ledger.
    # Enrich this bounded read with canonical workspace records on every request.
    if str(definition.get("key")) == "revalidation":
        operations = _build_revalidation_workspace_operations(
            workspace_id=workspace_id,
            db=db,
            event_limit=event_limit,
            event_offset=event_offset,
            request_limit=request_limit,
            request_offset=request_offset,
        )
        public_subdomain = dict(result.get("subdomain") or {})
        public_subdomain["operations"] = operations
        # Override the ambiguous legacy boolean only with the explicit workspace
        # determination. None remains NOT_ESTABLISHED, never False.
        public_subdomain["required"] = operations.get("required")
        public_subdomain["determination_state"] = operations.get("determination_state")
        public_subdomain["determination_established"] = bool(
            (operations.get("determination") or {}).get("determination_established")
        )
        public_subdomain["trigger_events"] = operations.get("trigger_events", [])
        public_subdomain["affected_claims"] = operations.get("affected_claims", [])
        public_subdomain["requests"] = operations.get("requests", [])
        result["subdomain"] = public_subdomain
        public_graphs = dict(result.get("graphs") or {})
        public_graphs["revalidation_graph"] = operations.get("graph", {})
        result["graphs"] = public_graphs
        public_metadata = dict(result.get("metadata") or {})
        public_metadata["temporal_owner"] = "TEMPORAL_TRUST"
        public_metadata["temporal_read_mode"] = operations.get("read_mode")
        result["metadata"] = public_metadata

    return result

@router.get("/subdomains/{subdomain_slug}/analytics")

def get_trust_intelligence_subdomain_analytics(

    workspace_id: int,

    subdomain_slug: str,

    pillar: str = Query(..., min_length=1),

    metric: str | None = Query(default=None, min_length=1),

    owner: str | None = Query(default=None, min_length=1),

    limit: int = Query(default=240, ge=1, le=1000),

    access: Any = Depends(require_v2_intelligence_access),
    commercial_access: Any = Depends(_TI_ADVANCED_MAPPED_ACCESS), 

    db: Session = Depends(get_db),

    ucs: ClaimOperationsService = Depends(get_ucs_service),

):

    """Expose the metric catalogue/history for TI-01, TI-05 and TI-06 from materialized ClaimOps data."""

    definition = resolve_public_subdomain(subdomain_slug)

    allowed_subdomains = {"cross-pillar-state", "stability-trend", "material-change"}

    if definition is None or str(definition.get("key")) not in allowed_subdomains:

        raise HTTPException(status_code=404, detail="Analytical history is available for Cross-Pillar State, Stability & Trend, and Material Change.")

    normalized_pillar = str(pillar).strip().upper().replace("-", "_").replace(" ", "_")

    claim_inventory_started = perf_counter()
    workspace_claims = load_workspace_claim_inventory(workspace_id=workspace_id, ucs=ucs)
    claim_inventory_seconds = perf_counter() - claim_inventory_started

    snapshot_availability_started = perf_counter()
    snapshot_identity_rows = (
        db.query(
            UCSClaimSnapshotAvailable.claim_id,
            UCSClaimSnapshotAvailable.version_number,
        )
        .filter(UCSClaimSnapshotAvailable.workspace_id == workspace_id)
        .all()
    )
    available_snapshot_identities = tuple(
        (int(row[0]), int(row[1]))
        for row in snapshot_identity_rows
        if row[0] is not None and row[1] is not None
    )
    snapshot_availability_seconds = perf_counter() - snapshot_availability_started

    workspace_projections, population_metrics = _load_pillar_scoped_workspace_ti_projections(
        workspace_id=workspace_id,
        pillar=normalized_pillar,
        claims=workspace_claims,
        available_snapshot_identities=available_snapshot_identities,
        ucs=ucs,
        batch_size=100,
    )
    pillar_profiles, monitoring = build_workspace_pillar_claim_history(
        claims=workspace_claims,
        projections=workspace_projections,
    )

    print(
        "[TI DEBUG][PILLAR_SCOPED_ANALYTICS_POPULATION]",
        {
            "workspace_id": workspace_id,
            "requested_pillar": normalized_pillar,
            "claim_count": len(workspace_claims),
            "projection_identity_count": population_metrics["snapshot_identity_count"],
            "requested_claim_version_count": population_metrics["requested_claim_version_count"],
            "projection_count": population_metrics["full_projection_count"],
            "projection_batch_count": population_metrics["projection_batch_count"],
            "projection_batch_size": population_metrics["projection_batch_size"],
            "lower_pillar_claim_versions": monitoring["lower_pillar_claim_versions"],
            "materialized_claim_versions": monitoring["materialized_claim_versions"],
            "unresolved_claim_versions": monitoring["unresolved_claim_versions"],
            "population_status": "COMPLETE",
            "claim_inventory_seconds": round(claim_inventory_seconds, 6),
            "snapshot_availability_seconds": round(snapshot_availability_seconds, 6),
            "compact_projection_read_seconds": population_metrics["projection_read_seconds"],
        },
        flush=True,
    )

    profile = pillar_profiles.get(normalized_pillar)

    if not isinstance(profile, Mapping):

        raise HTTPException(status_code=404, detail=f"Pillar '{pillar}' is not present in the canonical workspace projection.")

    # \`build_workspace_pillar_claim_history\` presents a user-facing wrapper in

    # row.analytics. Join each row back to its exact compact ClaimOps projection

    # so the history reader can inspect the materialized native values, including

    # TPS arrays that are intentionally omitted from the compact TI profile.

    enriched_rows = []

    for source_row in profile.get("claims") or ():

        if not isinstance(source_row, Mapping):

            continue

        row = dict(source_row)

        wrapped_analytics = row.get("analytics") if isinstance(row.get("analytics"), Mapping) else {}

        row["_ti_read_analytics"] = dict(wrapped_analytics)

        try:

            identity = (int(row.get("claim_id")), int(row.get("version_number")))

        except (TypeError, ValueError):

            identity = None

        source_projection = workspace_projections.get(identity) if identity is not None else None

        if isinstance(source_projection, Mapping):

            for field in ("analytics", "performance", "verification", "claim_intelligence"):

                if isinstance(source_projection.get(field), Mapping):

                    row[field] = source_projection[field]

            row["generated_at"] = source_projection.get("generated_at") or row.get("snapshot_generated_at")

            row["composite_snapshot_id"] = source_projection.get("composite_snapshot_id") or row.get("snapshot_id")

        # Preserve IEC inventory across the compact TI projection boundary.
        # The original workspace claim wrapper remains an authoritative
        # transport source when a compact projection predates the serializer.
        row_analytics = dict(row.get("analytics") or {}) if isinstance(row.get("analytics"), Mapping) else {}
        wrapped_inventory = wrapped_analytics.get("source_metric_inventory") if isinstance(wrapped_analytics.get("source_metric_inventory"), Mapping) else None
        projected_inventory = row_analytics.get("source_metric_inventory") if isinstance(row_analytics.get("source_metric_inventory"), Mapping) else None
        if not projected_inventory and wrapped_inventory:
            row_analytics["source_metric_inventory"] = wrapped_inventory
        row["analytics"] = row_analytics

        enriched_rows.append(row)

    rows = tuple(enriched_rows)

    current_claims = tuple(row for row in rows if row.get("is_latest_version"))

    metric_catalog: dict[tuple[str, str], dict[str, Any]] = {}

    def register_metric(item: Mapping[str, Any], *, fallback_owner: str | None = None) -> None:

        key_value = item.get("key")

        owner_value = str(item.get("owner") or fallback_owner or "UNKNOWN").upper()

        if not key_value:

            return

        key_string = str(key_value)

        identity = (owner_value, key_string.lower())

        claim_type_value = str(item.get("claim_type") or "").strip().upper()
        declared_claim_types = item.get("claim_types")
        if not isinstance(declared_claim_types, (list, tuple, set, frozenset)):
            declared_claim_types = ()
        claim_types = sorted({
            str(value).strip().upper()
            for value in (*declared_claim_types, claim_type_value)
            if str(value).strip()
        })
        claim_name_value = str(item.get("claim_name") or "").strip()
        is_iec_source_metric = owner_value == "IEC"
        value_disclosed = item.get("value_disclosed") is True
        scope_eligible = item.get("scope_eligible") is True
        source_record = is_iec_source_metric

        candidate = {

            "key": key_string,

            "label": item.get("label") or item.get("title") or key_string.replace("_", " "),

            "owner": owner_value,

            # Claim-type membership is retained in the catalogue so native IEC
            # metrics can be discovered in the exact claim type that supplied them.
            "claim_type": claim_type_value or None,
            "claim_types": claim_types,
            "claim_name": claim_name_value or None,
            "claim_names": [claim_name_value] if claim_name_value else [],
            "source_evidence_record_count": 1 if source_record else 0,
            "disclosed_source_record_count": 1 if source_record and value_disclosed and scope_eligible else 0,
            "withheld_source_record_count": 1 if source_record and not (value_disclosed and scope_eligible) else 0,
            "scope_eligible_source_record_count": 1 if source_record and scope_eligible else 0,
            "claim_eligible_source_record_count": 1 if source_record and item.get("eligible_for_claim") is True else 0,
            "diagnostic_graphable_source_record_count": 1 if source_record and item.get("diagnostic_visualization_graphable") is True else 0,
            "mapping_statuses": [str(item.get("mapping_status")).strip().upper()] if source_record and item.get("mapping_status") else [],
            "claim_dispositions": [str(item.get("claim_disposition")).strip().upper()] if source_record and item.get("claim_disposition") else [],

            "state": item.get("state") or "UNKNOWN",

            "unit": item.get("unit"),

            "display_unit": item.get("display_unit"),

            "currency_code": item.get("currency_code") or item.get("currency"),

            "precision": item.get("precision"),

            "decimal_places": item.get("decimal_places"),

            "display_format": item.get("display_format"),

            "value_format": item.get("value_format"),

            "number_format": item.get("number_format"),

            "methodology": item.get("methodology") or item.get("calculation_basis"),

            "value_kind": item.get("value_kind") or "SCALAR",

            "temporal_eligibility": item.get("temporal_eligibility") or "CLAIM_VERSION_HISTORY_IF_COMPARABLE",

            "point_count": item.get("point_count"),

            "source": item.get("source") or owner_value,

            "domain": item.get("domain"),

            "required_inputs": tuple(item.get("required_inputs") or ()),

            "source_evidence": tuple(item.get("source_evidence") or ()),

            "limitations": tuple(item.get("limitations") or ()),

            # Source identity/provenance fields are populated for IEC records and
            # remain absent for specialist metrics that do not supply them.
            "evidence_id": item.get("evidence_id"),
            "source_system_id": item.get("source_system_id"),
            "source_schema_version": item.get("source_schema_version"),
            "metric_definition_id": item.get("metric_definition_id"),
            "native_key": item.get("native_key"),
            "source_metric_key": item.get("source_metric_key"),
            "mapping_status": item.get("mapping_status"),
            "mapping_version": item.get("mapping_version"),
            "mapping_fingerprint": item.get("mapping_fingerprint"),
            "claim_disposition": item.get("claim_disposition"),
            "scope_status": item.get("scope_status"),
            "scope_eligible": item.get("scope_eligible"),
            "value_disclosed": item.get("value_disclosed"),
            "eligible_for_claim": item.get("eligible_for_claim"),
            "quantity_dimension": item.get("quantity_dimension"),
            "period_semantics": item.get("period_semantics"),
            "reported_at": item.get("reported_at"),
            "period_start": item.get("period_start"),
            "period_end": item.get("period_end"),
            "methodology_version": item.get("methodology_version"),
            "source_reported_not_independently_verified": bool(
                source_record or item.get("source_reported_not_independently_verified") is True
            ),
            "claim_id": item.get("claim_id"),
            "version_number": item.get("version_number"),
            "claim_is_current_version": item.get("claim_is_current_version") is True,
        }

        claim_version_key = (
            f"{candidate.get('claim_id')}:{candidate.get('version_number')}"
            if candidate.get("claim_id") is not None and candidate.get("version_number") is not None
            else None
        )
        existing = metric_catalog.get(identity)

        if existing is None:
            metric_catalog[identity] = {
                **candidate,
                "observed_claim_versions": 1 if claim_version_key else 0,
                "current_claim_versions": 1 if claim_version_key and candidate["claim_is_current_version"] else 0,
                "_claim_version_keys": [claim_version_key] if claim_version_key else [],
            }
            return

        seen_claim_versions = list(existing.get("_claim_version_keys") or ())
        if claim_version_key and claim_version_key not in seen_claim_versions:
            seen_claim_versions.append(claim_version_key)
            existing["_claim_version_keys"] = seen_claim_versions
            existing["observed_claim_versions"] = len(seen_claim_versions)
            if candidate["claim_is_current_version"]:
                existing["current_claim_versions"] = int(existing.get("current_claim_versions") or 0) + 1

        # Never imply one state/reason applies uniformly when claim versions disagree.

        if str(existing.get("state") or "UNKNOWN").upper() != str(candidate.get("state") or "UNKNOWN").upper():

            existing["state"] = "VARIES"

        # Preserve every exact claim-type association when a stable source metric
        # appears in multiple retained claim versions. The metric identity itself
        # remains owner-qualified and does not merge providers or definitions.
        existing["claim_types"] = sorted(set(existing.get("claim_types") or ()) | set(candidate.get("claim_types") or ()))
        existing["claim_names"] = sorted(set(existing.get("claim_names") or ()) | set(candidate.get("claim_names") or ()))
        existing["claim_type"] = (
            existing["claim_types"][0]
            if len(existing["claim_types"]) == 1
            else "MULTIPLE" if existing["claim_types"] else None
        )
        existing["claim_name"] = existing["claim_names"][0] if len(existing["claim_names"]) == 1 else None
        for count_field in (
            "source_evidence_record_count",
            "disclosed_source_record_count",
            "withheld_source_record_count",
            "scope_eligible_source_record_count",
            "claim_eligible_source_record_count",
            "diagnostic_graphable_source_record_count",
        ):
            existing[count_field] = int(existing.get(count_field) or 0) + int(candidate.get(count_field) or 0)
        for values_field in ("mapping_statuses", "claim_dispositions"):
            existing[values_field] = sorted(set(existing.get(values_field) or ()) | set(candidate.get(values_field) or ()))
        existing["source_reported_not_independently_verified"] = bool(
            existing.get("source_reported_not_independently_verified")
            or candidate.get("source_reported_not_independently_verified")
        )

        for field in (
            "scope_eligible", "value_disclosed", "eligible_for_claim",
            "source_system_id", "source_schema_version", "metric_definition_id",
            "native_key", "source_metric_key", "quantity_dimension", "period_semantics",
            "mapping_status", "mapping_version", "mapping_fingerprint", "methodology_version",
            "scope_status", "claim_disposition",
        ):
            if existing.get(field) != candidate.get(field):
                existing[field] = None
                existing[f"{field}_consistent"] = False

        for field in ("unit", "display_unit", "currency_code", "precision", "decimal_places", "display_format", "value_format", "number_format", "methodology", "domain"):

            if existing.get(field) != candidate.get(field):

                existing[field] = None

                existing[f"{field}_consistent"] = False

        existing["limitations"] = tuple(dict.fromkeys((

            *tuple(existing.get("limitations") or ()),

            *tuple(candidate.get("limitations") or ()),

        )))

        existing["required_inputs"] = tuple(dict.fromkeys((

            *tuple(existing.get("required_inputs") or ()),

            *tuple(candidate.get("required_inputs") or ()),

        )))

        existing["source_evidence"] = tuple(dict.fromkeys((

            *tuple(existing.get("source_evidence") or ()),

            *tuple(candidate.get("source_evidence") or ()),

        )))

    for row in rows:

        analytics = row.get("analytics") if isinstance(row.get("analytics"), Mapping) else {}
        wrapped_analytics = row.get("_ti_read_analytics") if isinstance(row.get("_ti_read_analytics"), Mapping) else {}

        persisted_profile = analytics.get("analytical_profile") if isinstance(analytics.get("analytical_profile"), Mapping) else {}

        profile_raw = persisted_profile if isinstance(persisted_profile.get("observations"), (list, tuple)) else build_analytical_profile({

            "analytics": analytics,

            "performance": row.get("performance") or {},

            "verification": row.get("verification") or {},

            "claim_intelligence": row.get("claim_intelligence") or {},

            "claim_type": normalized_pillar,

            "claim_id": row.get("claim_id"),

            "version_number": row.get("version_number"),

            "root_claim_id": row.get("root_claim_id"),

            "snapshot_generated_at": row.get("snapshot_generated_at") or row.get("generated_at"),

        })

        for observation in profile_raw.get("observations") or ():

            if isinstance(observation, Mapping):

                register_metric({
                    **dict(observation),
                    "claim_id": row.get("claim_id"),
                    "version_number": row.get("version_number"),
                    "claim_is_current_version": row.get("is_latest_version") is True,
                    "claim_type": row.get("claim_type"),
                    "claim_name": row.get("name"),
                })

        for series_item in profile_raw.get("series") or ():

            if isinstance(series_item, Mapping):

                register_metric({
                    **dict(series_item),
                    "claim_id": row.get("claim_id"),
                    "version_number": row.get("version_number"),
                    "claim_is_current_version": row.get("is_latest_version") is True,
                    "claim_type": row.get("claim_type"),
                    "claim_name": row.get("name"),
                })

        # IEC source-reported records are catalogued separately from TPS/DAS
        # observations. Their stable identity retains source, schema, metric
        # definition, dimension and period semantics; display names never merge
        # different providers or definitions.
        source_inventory = analytics.get("source_metric_inventory") if isinstance(analytics.get("source_metric_inventory"), Mapping) else {}
        if not source_inventory:
            source_inventory = wrapped_analytics.get("source_metric_inventory") if isinstance(wrapped_analytics.get("source_metric_inventory"), Mapping) else {}
        source_items = source_inventory.get("items") if isinstance(source_inventory.get("items"), (list, tuple)) else ()
        for source_item in source_items:
            if not isinstance(source_item, Mapping):
                continue
            value_disclosed = source_item.get("value_disclosed") is True and source_item.get("scope_eligible") is True
            metric_identity = source_metric_history_key(source_item)
            register_metric({
                "key": metric_identity,
                "claim_id": row.get("claim_id"),
                "version_number": row.get("version_number"),
                "claim_is_current_version": row.get("is_latest_version") is True,
                "claim_type": row.get("claim_type"),
                "claim_name": row.get("name"),
                "label": source_item.get("label") or source_item.get("native_key") or metric_identity,
                "owner": "IEC",
                "state": source_item.get("claim_disposition") or "SOURCE_REPORTED",
                "unit": source_item.get("source_reported_unit"),
                "display_unit": source_item.get("source_reported_unit"),
                "currency_code": source_item.get("source_reported_currency"),
                "methodology": source_item.get("methodology_name") or source_item.get("methodology_version"),
                "methodology_version": source_item.get("methodology_version"),
                "value_kind": "SCALAR" if value_disclosed and isinstance(source_item.get("source_reported_value"), (int, float)) else "STRUCTURED_OR_WITHHELD",
                "temporal_eligibility": source_item.get("diagnostic_visualization_time_basis") or "SOURCE_TIMESTAMP_ONLY",
                "diagnostic_visualization_graphable": source_item.get("diagnostic_visualization_graphable") is True,
                "source": "IEC_SOURCE_METRIC_INVENTORY",
                "evidence_id": source_item.get("evidence_id"),
                "source_system_id": source_item.get("source_system_id"),
                "source_schema_version": source_item.get("source_schema_version"),
                "metric_definition_id": source_item.get("metric_definition_id"),
                "native_key": source_item.get("native_key"),
                "source_metric_key": source_item.get("source_metric_key"),
                "mapping_status": source_item.get("mapping_status"),
                "mapping_version": source_item.get("mapping_version"),
                "mapping_fingerprint": source_item.get("mapping_fingerprint"),
                "claim_disposition": source_item.get("claim_disposition"),
                "scope_status": source_item.get("scope_status"),
                "scope_eligible": source_item.get("scope_eligible"),
                "value_disclosed": value_disclosed,
                "eligible_for_claim": source_item.get("eligible_for_claim") is True,
                "quantity_dimension": source_item.get("quantity_dimension"),
                "period_semantics": source_item.get("period_semantics"),
                "reported_at": source_item.get("reported_at"),
                "period_start": source_item.get("period_start"),
                "period_end": source_item.get("period_end"),
                "source_reported_not_independently_verified": True,
                "limitations": tuple(source_item.get("limitations") or source_item.get("exclusion_reasons") or ()),
            })

        # The workspace read model keeps owner-qualified signal details beside

        # the persisted compact profile. Normalize those values for the catalogue

        # so historic materializations remain discoverable too.

        signal_profile = build_analytical_profile({

            "analytics": {"claim_type": normalized_pillar, "metrics": tuple(wrapped_analytics.get("signals") or ())},

            "claim_type": normalized_pillar,

            "claim_id": row.get("claim_id"),

            "version_number": row.get("version_number"),

            "root_claim_id": row.get("root_claim_id"),

            "snapshot_generated_at": row.get("snapshot_generated_at"),

        })

        for observation in signal_profile.get("observations") or ():

            if isinstance(observation, Mapping):

                register_metric({
                    **dict(observation),
                    "claim_id": row.get("claim_id"),
                    "version_number": row.get("version_number"),
                    "claim_is_current_version": row.get("is_latest_version") is True,
                    "claim_type": row.get("claim_type"),
                    "claim_name": row.get("name"),
                })

    history = build_metric_history(

        rows=rows,

        metric_key=metric or "",

        owner=owner,

        limit=limit,

    ) if metric else {

        "metric": None,

        "owner": owner,

        "series": (),

        "series_count": 0,

        "observation_count": 0,

        "returned_observation_count": 0,

        "value_kinds": (),

        "basis": "EXPLICIT_CANONICAL_CLAIM_VERSION_ANALYTICAL_OBSERVATIONS",

        "limitations": (

            "Select a metric to load its retained history.",

            "The metric catalogue includes retained materialized claim versions for the selected pillar; current and historical claim-version counts are distinguished.",

        ),

    }

    for catalogue_item in metric_catalog.values():
        catalogue_item.pop("_claim_version_keys", None)

    return {

        "workspace_id": workspace_id,

        "pillar": normalized_pillar,

        "metric": metric,

        "owner": history.get("owner") or owner,

        "rows_considered": len(rows),

        "current_rows": len(current_claims),

        "monitoring": {

            "claim_version_count": monitoring.get("lower_pillar_claim_versions", 0),

            "materialized_claim_versions": monitoring.get("materialized_claim_versions", 0),

            "unresolved_claim_versions": monitoring.get("unresolved_claim_versions", 0),

        },

        "metric_catalog": tuple(sorted(metric_catalog.values(), key=lambda item: (str(item.get("owner")), str(item.get("label") or item.get("key"))))),
        "metric_catalog_basis": "ALL_RETAINED_CLAIM_VERSIONS_FOR_SELECTED_PILLAR; RECORDS_RETAIN_EXACT_CLAIM_VERSION_IDENTITY",

        "source_reported_metric_catalog_count": sum(1 for item in metric_catalog.values() if item.get("owner") == "IEC"),

        "source_reported_inventory_record_count": sum(
            len((
                (row.get("analytics") or {}).get("source_metric_inventory")
                if isinstance(row.get("analytics"), Mapping)
                and isinstance((row.get("analytics") or {}).get("source_metric_inventory"), Mapping)
                else (row.get("_ti_read_analytics") or {}).get("source_metric_inventory")
            ) .get("items") or ())
            for row in rows
            if isinstance(row.get("analytics"), Mapping) or isinstance(row.get("_ti_read_analytics"), Mapping)
        ),

        "history": history,

        "source": "CANONICAL_UCS_CLAIM_OPERATIONS_ANALYTICS_VERIFICATION",

        "owners": {

            "TPS": "Trading Performance System",

            "DAS": "Domain Analytics System",

            "IEC": "Institutional Evidence Connectivity — source-reported metrics",

            "TVS": "Trading Verification System",

            "TEMPORAL_TRUST": "Temporal Trust",

            "CLAIM_OPERATIONS": "Claim Operations",

        },

        "limitations": (

            "Metric values are read from materialized Claim Operations projections; Trust Intelligence does not recalculate them.",

            "Version-linked history is shown only when canonical lineage metadata establishes continuity.",

            "Numeric arrays without per-point timestamps are inspectable but are not treated as time series.",

            "Independent claim series, units and methodologies are not silently combined.",

        ),

    }

@router.get("/claims/{claim_id}/subdomains/{subdomain_id}")

def get_trust_intelligence_subdomain_compatibility(

    workspace_id: int,

    claim_id: int,

    subdomain_id: str,

    version_number: int | None = Query(default=None, ge=1),

    access: Any = Depends(require_v2_intelligence_access),
    commercial_access: Any = Depends(_TI_ADVANCED_MAPPED_ACCESS), 

    db: Session = Depends(get_db),

    ucs: ClaimOperationsService = Depends(get_ucs_service),

):

    """Compatibility bridge for existing internal subdomain identifiers."""

    aliases = {

        "TI-01": "cross-pillar-state",

        "TI-02": "institutional-state",

        "TI-03": "composition-drivers",

        "TI-04": "coverage-confidence-readiness",

        "TI-05": "stability-trend",

        "TI-06": "material-change",

        "TI-07": "revalidation",

        "TI-08": "decision-context",

    }

    slug = aliases.get(str(subdomain_id or "").strip().upper())

    if slug is None:

        raise HTTPException(

            status_code=404,

            detail=(

                f"Trust Intelligence subdomain "

                f"{subdomain_id} is not available."

            ),

        )

    domain = _load_materialized_ti_subdomain_domain(

        workspace_id=workspace_id,

        claim_id=claim_id,

        version_number=version_number,

        subdomain_slug=slug,

        db=db,

        ucs=ucs,

    )

    return {

        "domain": domain["domain"],

        "contract_version": domain["contract_version"],

        "status": domain.get("status"),

        "workspace_id": domain["workspace_id"],

        "claim_id": domain.get("claim_id"),

        "version_number": domain.get("version_number"),

        "subdomain": (domain.get("subdomains") or {}).get(slug),

        "metadata": domain["metadata"],

    }

@router.get("/subdomains/{subdomain_slug}/events")
def get_trust_intelligence_subdomain_events(
    workspace_id: int,
    subdomain_slug: str,
    claim_id: int | None = Query(default=None, ge=1),
    version_number: int | None = Query(default=None, ge=1),
    limit: int = Query(default=200, ge=1, le=500),
    scope: str = Query(default="claim"),
    access: Any = Depends(require_v2_intelligence_access),
    commercial_access: Any = Depends(_TI_ADVANCED_MAPPED_ACCESS),
    trust_events_access: Any = Depends(_TI_TRUST_EVENTS_MAPPED_ACCESS),
    db: Session = Depends(get_db),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
):
    """Read recorded TI-06 events from the canonical Temporal Trust ledger.

    ``scope=workspace`` is used by the workspace-level change observatory and
    includes recorded non-state-change events in this workspace. ``scope=claim``
    retains the legacy claim-resolved read for materialized TI projections.
    Neither mode creates events, infers materiality, calculates metrics, or
    plans revalidation in Trust Intelligence.
    """
    definition = resolve_public_subdomain(subdomain_slug)
    if definition is None or str(definition.get("key")) != "material-change":
        raise HTTPException(status_code=404, detail="Temporal event history is available for Material Change only.")

    normalized_scope = str(scope or "claim").strip().lower()
    if normalized_scope not in {"workspace", "claim"}:
        raise HTTPException(status_code=422, detail="scope must be either 'workspace' or 'claim'.")

    resolved_claim_id: int | None = None
    resolved_version: int | None = None
    if normalized_scope == "claim":
        if claim_id is None:
            ti_claims = tuple(
                ucs.list_claims_for_types(
                    workspace_id=workspace_id,
                    claim_types=(ClaimType.TRUST_INTELLIGENCE,),
                )
            )
            if not ti_claims:
                raise HTTPException(status_code=404, detail="Canonical Trust Intelligence claim/version not found.")
            selected_claim = max(
                ti_claims,
                key=lambda claim: (
                    int(claim.specification.identity.version_number or 0),
                    int(claim.specification.identity.claim_id or 0),
                ),
            )
            resolved_claim_id = int(selected_claim.specification.identity.claim_id)
            resolved_version = int(version_number or selected_claim.specification.identity.version_number)
        else:
            result = ucs.load_claim_state(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                claim_type=ClaimType.TRUST_INTELLIGENCE,
                load_snapshot=False,
            )
            if not result.found or result.claim is None:
                raise HTTPException(status_code=404, detail="Canonical Trust Intelligence claim/version not found.")
            resolved_claim_id = int(result.claim.specification.identity.claim_id)
            resolved_version = int(version_number or result.claim.specification.identity.version_number)

    events = TemporalTrustService(db).list_trust_intelligence_events(
        workspace_id=workspace_id,
        claim_id=resolved_claim_id,
        version_number=resolved_version,
        limit=limit,
        scope=normalized_scope,
    )
    return {
        "workspace_id": workspace_id,
        "claim_id": resolved_claim_id,
        "version_number": resolved_version,
        "scope": normalized_scope,
        "count": len(events),
        "limit": limit,
        "may_be_truncated": len(events) >= limit,
        "events": events,
        "source": "TTL_TEMPORAL_CHANGE_EVENT_LEDGER",
        "owner": "TEMPORAL_TRUST",
        "read_mode": "LIVE_CANONICAL_LEDGER",
        "materiality_owner": "TEMPORAL_TRUST_EVENT_CLASSIFICATION",
        "limitations": (
            "The response contains already-recorded Temporal Trust events; it does not invent missing history.",
            "Workspace scope is limited to the requested workspace and excludes TI_STATE_OBSERVED state snapshots.",
            "Metric observations and specialist calculations remain owned by TPS/DAS.",
            "Revalidation decisions and affected-scope planning remain owned by Temporal Trust.",
        ),
    }

@router.post("/subdomains/{subdomain_slug}/events/reconcile")
def reconcile_trust_intelligence_analytical_events(
    workspace_id: int,
    subdomain_slug: str,
    cursor_claim_id: int | None = Query(default=None, ge=1),
    cursor_version_number: int | None = Query(default=None, ge=1),
    batch_size: int = Query(default=5, ge=1, le=10),
    access: Any = Depends(require_v2_operating_domain_access("trust_intelligence")),
    commercial_access: Any = Depends(_TI_ADVANCED_MAPPED_ACCESS), 
    db: Session = Depends(get_db),
):
    """Reconcile one bounded page of durable source-observed changes.

    The client requests successive pages using the returned keyset cursor. Each
    request is intentionally bounded so a large workspace cannot hold one HTTP
    request open while every historical snapshot is scanned. Re-running a page
    is safe because the Temporal Trust observation writer is idempotent.

    This records source observations only; it does not assess materiality or
    create revalidation requests.
    """
    reconciliation_started = perf_counter()
    logger.info(
        "TI-06 reconciliation started: batch_size=%s cursor_present=%s",
        batch_size,
        cursor_claim_id is not None,
    )
    definition = resolve_public_subdomain(subdomain_slug)
    if definition is None or str(definition.get("key")) != "material-change":
        raise HTTPException(status_code=404, detail="Historical change reconciliation is available for Material Change only.")
    if (cursor_claim_id is None) != (cursor_version_number is None):
        raise HTTPException(
            status_code=422,
            detail="cursor_claim_id and cursor_version_number must be supplied together.",
        )

    allowed_claim_types = {
        "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK",
        "GOVERNANCE", "DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY",
        "COMPLIANCE", "REPUTATION", "TRUST_INTELLIGENCE",
    }

    def snapshot_bundle(snapshot_row: Any) -> dict[str, Any] | None:
        """Build the source payload from only the JSON paths reconciliation needs.

        Do not hydrate the mapped snapshot entity, full bundle_json, or the whole
        trust projection. The full bundle can include large evidence payloads;
        the projection also contains unrelated TI state. Select only canonical
        analytical outputs/metadata and compact claim identity fields.
        """
        projection_version = getattr(snapshot_row, "projection_version", None)
        domain_outputs = getattr(snapshot_row, "projection_domain_outputs", None)
        domain_output_metadata = getattr(snapshot_row, "projection_domain_output_metadata", None)
        performance_outputs = getattr(snapshot_row, "projection_performance_outputs", None)
        performance_metadata = getattr(snapshot_row, "projection_performance_metadata", None)

        # A missing projection is reported to the operator rather than triggering
        # an unbounded read of the full canonical bundle as a fallback.
        if projection_version is None:
            return None

        def normalize_claim_type(value: Any) -> str | None:
            if isinstance(value, Mapping):
                value = value.get("value") or value.get("name") or value.get("key")
            text_value = str(value or "").strip().upper()
            return text_value or None

        claim_type = (
            normalize_claim_type(getattr(snapshot_row, "claim_type_intelligence", None))
            or normalize_claim_type(getattr(snapshot_row, "claim_type_root", None))
            or normalize_claim_type(getattr(snapshot_row, "claim_type_identity", None))
        )
        generated_at = getattr(snapshot_row, "projection_generated_at", None) or getattr(snapshot_row, "generated_at", None)
        if generated_at is not None and hasattr(generated_at, "isoformat"):
            generated_at = generated_at.isoformat()

        return {
            "composite_snapshot_id": getattr(snapshot_row, "composite_snapshot_id", None),
            "generated_at": generated_at,
            "claim_type": claim_type,
            "claim_intelligence": {"claim_type": claim_type} if claim_type else {},
            "analytics": {
                "domain_outputs": domain_outputs if isinstance(domain_outputs, dict) else {},
                "domain_output_metadata": domain_output_metadata if isinstance(domain_output_metadata, dict) else {},
            },
            "performance": {
                "derived_outputs": performance_outputs if isinstance(performance_outputs, dict) else {},
                "derived_output_metadata": performance_metadata if isinstance(performance_metadata, dict) else {},
            },
        }

    snapshots_scanned = 0
    snapshots_without_projection = 0
    candidate_count = 0
    recorded_or_present_count = 0
    previous_by_claim: dict[int, tuple[int, dict[str, Any]]] = {}

    # Read at most `batch_size + 1` rows to know whether another page exists.
    try:
        # Select only required identity fields plus the compact TI projection
        # from the latest hash-matched immutable revision. The mapped selectable
        # intentionally excludes stale revisions and legacy snapshot rows.
        # Selecting explicit JSON paths avoids hydrating the full bundle.
        snapshot_query = db.query(
            UCSClaimSnapshotCurrent.claim_id.label("claim_id"),
            UCSClaimSnapshotCurrent.version_number.label("version_number"),
            UCSClaimSnapshotCurrent.composite_snapshot_id.label("composite_snapshot_id"),
            UCSClaimSnapshotCurrent.generated_at.label("generated_at"),
            UCSClaimSnapshotCurrent.trust_projection_json["projection_version"].label("projection_version"),
            UCSClaimSnapshotCurrent.trust_projection_json["generated_at"].label("projection_generated_at"),
            UCSClaimSnapshotCurrent.trust_projection_json["analytics"]["domain_outputs"].label("projection_domain_outputs"),
            UCSClaimSnapshotCurrent.trust_projection_json["analytics"]["domain_output_metadata"].label("projection_domain_output_metadata"),
            UCSClaimSnapshotCurrent.trust_projection_json["analytics"]["performance"]["derived_outputs"].label("projection_performance_outputs"),
            UCSClaimSnapshotCurrent.trust_projection_json["analytics"]["performance"]["derived_output_metadata"].label("projection_performance_metadata"),
            # The compact TI projection deliberately omits claim_type. Extract
            # only the three small canonical identity paths instead of loading
            # the full bundle_json into Python.
            UCSClaimSnapshotCurrent.bundle_json["claim_intelligence"]["claim_type"].label("claim_type_intelligence"),
            UCSClaimSnapshotCurrent.bundle_json["claim_type"].label("claim_type_root"),
            UCSClaimSnapshotCurrent.bundle_json["specification"]["identity"]["claim_type"].label("claim_type_identity"),
        ).filter(
            UCSClaimSnapshotCurrent.workspace_id == workspace_id
        )
        if cursor_claim_id is not None and cursor_version_number is not None:
            snapshot_query = snapshot_query.filter(
                or_(
                    UCSClaimSnapshotCurrent.claim_id > cursor_claim_id,
                    and_(
                        UCSClaimSnapshotCurrent.claim_id == cursor_claim_id,
                        UCSClaimSnapshotCurrent.version_number > cursor_version_number,
                    ),
                )
            )
        fetched = (
            snapshot_query
            .order_by(UCSClaimSnapshotCurrent.claim_id.asc(), UCSClaimSnapshotCurrent.version_number.asc())
            .limit(batch_size + 1)
            .all()
        )
        has_more = len(fetched) > batch_size
        batch = fetched[:batch_size]
        logger.info(
            "TI-06 reconciliation snapshot query complete: fetched=%s query_seconds=%.3f",
            len(batch),
            perf_counter() - reconciliation_started,
        )

        batch_candidates: list[dict[str, Any]] = []
        for snapshot in batch:
            snapshots_scanned += 1
            bundle = snapshot_bundle(snapshot)
            if bundle is None:
                snapshots_without_projection += 1
                continue

            claim_intelligence = bundle.get("claim_intelligence")
            claim_intelligence = claim_intelligence if isinstance(claim_intelligence, dict) else {}
            specification = bundle.get("specification")
            specification = specification if isinstance(specification, dict) else {}
            identity = specification.get("identity")
            identity = identity if isinstance(identity, dict) else {}
            raw_claim_type = (
                claim_intelligence.get("claim_type")
                or bundle.get("claim_type")
                or identity.get("claim_type")
            )
            if isinstance(raw_claim_type, dict):
                raw_claim_type = raw_claim_type.get("value") or raw_claim_type.get("name")
            claim_type = str(raw_claim_type or "").strip().upper()
            if claim_type not in allowed_claim_types:
                continue

            claim_id = int(snapshot.claim_id)
            version_number = int(snapshot.version_number)
            previous = previous_by_claim.get(claim_id)

            # A page boundary (or a missing earlier version in this batch) must
            # not sever a valid adjacent-version comparison. Fetch only the exact
            # predecessor claim version through the same latest hash-matched
            # revision projection. Legacy or stale rows are never substituted.
            if previous is None and version_number > 1:
                prior_snapshot = (
                    db.query(
                        UCSClaimSnapshotCurrent.claim_id.label("claim_id"),
                        UCSClaimSnapshotCurrent.version_number.label("version_number"),
                        UCSClaimSnapshotCurrent.composite_snapshot_id.label("composite_snapshot_id"),
                        UCSClaimSnapshotCurrent.generated_at.label("generated_at"),
                        UCSClaimSnapshotCurrent.trust_projection_json["projection_version"].label("projection_version"),
                        UCSClaimSnapshotCurrent.trust_projection_json["generated_at"].label("projection_generated_at"),
                        UCSClaimSnapshotCurrent.trust_projection_json["analytics"]["domain_outputs"].label("projection_domain_outputs"),
                        UCSClaimSnapshotCurrent.trust_projection_json["analytics"]["domain_output_metadata"].label("projection_domain_output_metadata"),
                        UCSClaimSnapshotCurrent.trust_projection_json["analytics"]["performance"]["derived_outputs"].label("projection_performance_outputs"),
                        UCSClaimSnapshotCurrent.trust_projection_json["analytics"]["performance"]["derived_output_metadata"].label("projection_performance_metadata"),
                        UCSClaimSnapshotCurrent.bundle_json["claim_intelligence"]["claim_type"].label("claim_type_intelligence"),
                        UCSClaimSnapshotCurrent.bundle_json["claim_type"].label("claim_type_root"),
                        UCSClaimSnapshotCurrent.bundle_json["specification"]["identity"]["claim_type"].label("claim_type_identity"),
                    )
                    .filter(
                        UCSClaimSnapshotCurrent.workspace_id == workspace_id,
                        UCSClaimSnapshotCurrent.claim_id == claim_id,
                        UCSClaimSnapshotCurrent.version_number == version_number - 1,
                    )
                    .first()
                )
                if prior_snapshot is not None:
                    prior_payload = snapshot_bundle(prior_snapshot)
                    if prior_payload is not None:
                        previous = (version_number - 1, prior_payload)
                        previous_by_claim[claim_id] = previous

            prior_bundle = previous[1] if previous and previous[0] == version_number - 1 else None
            batch_candidates.extend(
                build_analytical_change_observations(
                    workspace_id=int(workspace_id),
                    claim_id=claim_id,
                    version_number=version_number,
                    claim_type=claim_type,
                    bundle=bundle,
                    prior_bundle=prior_bundle,
                )
            )
            previous_by_claim[claim_id] = (version_number, bundle)

        # Capture the keyset cursor before the writer commits and expires ORM
        # attributes in the current session.
        last_snapshot = batch[-1] if batch else None
        last_claim_id = int(last_snapshot.claim_id) if last_snapshot is not None else None
        last_version_number = int(last_snapshot.version_number) if last_snapshot is not None else None

        # All snapshots for this page are loaded before the writer commits.
        candidate_count = len(batch_candidates)
        logger.info(
            "TI-06 reconciliation candidate generation complete: snapshots=%s candidates=%s elapsed_seconds=%.3f",
            snapshots_scanned,
            candidate_count,
            perf_counter() - reconciliation_started,
        )
        if batch_candidates:
            recorded_or_present = TemporalTrustService(db).record_observed_analytical_changes(
                workspace_id=int(workspace_id),
                observations=batch_candidates,
            )
            recorded_or_present_count = len(recorded_or_present)
        logger.info(
            "TI-06 reconciliation page complete: snapshots=%s candidates=%s written_or_present=%s elapsed_seconds=%.3f",
            snapshots_scanned,
            candidate_count,
            recorded_or_present_count,
            perf_counter() - reconciliation_started,
        )

    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Historical analytical-change reconciliation failed for this bounded page. Inspect the backend log for the underlying cause.",
        ) from exc

    next_cursor = (
        {
            "claim_id": last_claim_id,
            "version_number": last_version_number,
        }
        if has_more and last_claim_id is not None and last_version_number is not None
        else None
    )
    return {
        "workspace_id": int(workspace_id),
        "snapshots_scanned": snapshots_scanned,
        "snapshots_without_projection": snapshots_without_projection,
        "candidate_observations": candidate_count,
        "recorded_or_already_present": recorded_or_present_count,
        "batch_size": int(batch_size),
        "has_more": bool(has_more),
        "next_cursor": next_cursor,
        "reconciliation_complete": not has_more,
        "event_mode": "OBSERVATION_ONLY",
        "materiality_assessment": "NOT_ASSESSED",
        "revalidation_triggered": False,
        "source": "CANONICAL_UCS_CLAIM_SNAPSHOT_REVISIONS",
        "limitations": [
            "Each request scans at most the requested bounded page of current hash-matched durable revisions.",
            "Reconciliation reads the compact TI projection rather than the full bundle_json document.",
            "Snapshots without a trust projection are counted and skipped; no full-bundle fallback is performed in this bounded path.",
            "Only source-observed changes with explicit numeric values and timestamps are eligible.",
            "Independent lineages are not joined into revision sequences.",
            "This action does not assign materiality or initiate revalidation.",
        ],
    }

__all__ = ["router"]
