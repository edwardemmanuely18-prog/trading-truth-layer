from __future__ import annotations

from typing import Any, Mapping

from .read_models import (

    PUBLIC_READ_MODEL_CONTRACT_VERSION,

    READ_MODEL_FAMILY,

    TIAvailability,

    TIDomainReadModel,

    TIProvenance,

    TISubdomainReadModel,

)

def _as_sequence(value: Any) -> tuple[Any, ...]:
    """Normalize a public-contract collection without exploding strings."""
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, Mapping):
        return (value,)
    if isinstance(value, (list, tuple, set, frozenset)):
        return tuple(value)
    return (value,)


# Public product contract. Internal implementation identifiers are deliberately

# retained only as compatibility mappings; they are never exposed as the

# primary product vocabulary.

PUBLIC_CONTRACT_VERSION = PUBLIC_READ_MODEL_CONTRACT_VERSION

DOMAIN_KEY = "trust-intelligence"

PUBLIC_SUBDOMAINS: tuple[dict[str, Any], ...] = (

    {

        "key": "cross-pillar-state",

        "name": "Cross-Pillar State",

        "internal_key": "TI-01",

        "owner": "TRUST_INTELLIGENCE",

        "required_fields": (
            "pillars",
            "pillar_count",
            "required_pillar_count",
            "complete",
            "state_distribution",
            "coverage_profile",
        ),

    },

    {

        "key": "institutional-state",

        "name": "Institutional Trust State",

        "internal_key": "TI-02",

        "owner": "TRUST_INTELLIGENCE",

        "required_fields": ("state_id", "current_state", "confidence", "readiness", "stability", "trend", "historical_state", "state_basis", "methodology_version", "coverage", "dependency_health", "confidence_dimensions", "pillar_states", "diligence_delta"),

    },

    {

        "key": "composition-drivers",

        "name": "Composition & Drivers",

        "internal_key": "TI-03",

        "owner": "TRUST_INTELLIGENCE",

        "required_fields": (
            "state_summary",
            "state_determination_trace",
            "driver_register",
            "binding_supporting_countervailing",
            "composition_pressure",
            "what_would_change_state",
            "structural_composition",
            "layers",
            "layer_composition",
            "pillar_matrix",
            "posture_distribution",
            "verification_composition",
            "analytical_composition",
            "driver_analysis",
            "methodology",
            "composition_mode",
        ),

    },

    {

        "key": "coverage-confidence-readiness",

        "name": "Coverage, Confidence & Readiness",

        "internal_key": "TI-04",

        "owner": "TRUST_INTELLIGENCE",

        "required_fields": ("coverage", "confidence", "confidence_classification", "readiness", "executive", "methodology", "provenance", "monitoring"),

    },

    {

        "key": "stability-trend",

        "name": "Stability & Trend",

        "internal_key": "TI-05",

        "owner": "TRUST_INTELLIGENCE",

        "required_fields": ("stability", "trend", "current_state"),

    },

    {

        "key": "material-change",

        "name": "Material Change & Trust Events",

        "internal_key": "TI-06",

        "owner": "TRUST_INTELLIGENCE",

        "required_fields": ("observations", "material_event_count"),

    },

    {

        "key": "revalidation",

        "name": "Revalidation",

        "internal_key": "TI-07",

        "owner": "TEMPORAL_TRUST",

        "required_fields": ("state", "required", "triggers", "affected_pillars", "minimum_scopes", "open_requests"),

    },

    {

        "key": "decision-context",

        "name": "Decision Context",

        "internal_key": "TI-08",

        "owner": "TRUST_INTELLIGENCE",

        "required_fields": ("decision_context", "diligence_delta", "institutional_use"),

    },

)

PUBLIC_SUBDOMAIN_BY_KEY = {item["key"]: item for item in PUBLIC_SUBDOMAINS}

PUBLIC_SUBDOMAIN_BY_INTERNAL = {

    item["internal_key"]: item for item in PUBLIC_SUBDOMAINS

}

PUBLIC_GRAPH_KEYS: tuple[str, ...] = (

    "institutional_trust_state_timeline",
    "institutional_analytical_monitoring_timeline",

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

    "cross_pillar_dependency_graph",

    "pillar_intelligence_relationship_graph",

    "analytical_relationship_graph",

    "pillar_trust_state_evolution_graph",

    "workspace_claim_lineage_graph",

    "revalidation_graph",

)

_GRAPH_COMPATIBILITY_ALIASES = {

    "cross_pillar_dependency_graph": "dependency_graph",

}

def _claim_context(payload: Mapping[str, Any]) -> tuple[int | None, int | None, int | None]:

    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), Mapping) else {}

    workspace_id = payload.get("workspace_id") or metadata.get("workspace_id")

    claim_id = payload.get("claim_id") or metadata.get("claim_id")

    version_number = payload.get("version_number") or metadata.get("version_number")

    return (

        int(workspace_id) if workspace_id is not None else None,

        int(claim_id) if claim_id is not None else None,

        int(version_number) if version_number is not None else None,

    )

def _provenance(

    *,

    payload: Mapping[str, Any],

    basis: str,

    owner: str = "TRUST_INTELLIGENCE",

) -> TIProvenance:

    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), Mapping) else {}

    trust_intelligence = payload.get("trust_intelligence") if isinstance(payload.get("trust_intelligence"), Mapping) else {}

    elite = payload.get("elite_analytics") if isinstance(payload.get("elite_analytics"), Mapping) else {}

    workspace_id, claim_id, version_number = _claim_context(payload)

    canonical_state = (

        payload.get("canonical_state")

        if isinstance(payload.get("canonical_state"), Mapping)

        else trust_intelligence.get("canonical_state")

        if isinstance(trust_intelligence.get("canonical_state"), Mapping)

        else elite.get("canonical_state")

        if isinstance(elite.get("canonical_state"), Mapping)

        else {}

    )

    return TIProvenance(

        source_system=str(metadata.get("source_system") or "CANONICAL_UCS_V2_CLAIM_READ_MODEL"),

        owner=owner,

        verification_owner=str(metadata.get("verification_owner") or "TVS"),

        analytics_owner=str(metadata.get("analytics_owner") or "DAS"),

        performance_owner=str(metadata.get("performance_owner") or "TPS"),

        temporal_owner=str(metadata.get("temporal_owner") or "TEMPORAL_TRUST"),

        methodology_version=(

            str(

                elite.get("methodology_version")

                or trust_intelligence.get("methodology_version")

                or canonical_state.get("methodology_version")

            )

            if (

                elite.get("methodology_version") is not None

                or trust_intelligence.get("methodology_version") is not None

                or canonical_state.get("methodology_version") is not None

            )

            else None

        ),

        snapshot_contract_version=(

            str(canonical_state.get("snapshot_contract_version"))

            if canonical_state.get("snapshot_contract_version") is not None

            else None

        ),

        snapshot_id=(

            str(

                metadata.get("snapshot_id")

                or payload.get("snapshot_id")

                or payload.get("composite_snapshot_id")

                or canonical_state.get("snapshot_id")

            )

            if (

                metadata.get("snapshot_id") is not None

                or payload.get("snapshot_id") is not None

                or payload.get("composite_snapshot_id") is not None

                or canonical_state.get("snapshot_id") is not None

            )

            else None

        ),

        workspace_id=workspace_id,

        claim_id=claim_id,

        version_number=version_number,

        generated_at=(payload.get("generated_at") or metadata.get("generated_at") or canonical_state.get("generated_at")),

        basis=basis,

    )

def _string_tuple(value: Any) -> tuple[str, ...]:
    """Normalize governed text collections without iterating strings by character."""
    if value is None:
        return ()
    if isinstance(value, str):
        normalized = value.strip()
        return (normalized,) if normalized else ()
    if isinstance(value, (list, tuple, set)):
        values = []
        for item in value:
            normalized = str(item).strip()
            if normalized:
                values.append(normalized)
        return tuple(values)
    normalized = str(value).strip()
    return (normalized,) if normalized else ()


def _overview_contract(
    *,
    workspace_id: int | None,
    claim_id: int | None,
    version_number: int | None,
    provenance: TIProvenance,
    metadata: Mapping[str, Any],
    workspace_claim_monitoring: Mapping[str, Any],
    temporal_context: Mapping[str, Any],
    materialized: bool,
) -> dict[str, Any]:
    """Expose the distinct populations and owners consumed by Overview.

    This is a read-model manifest only; it never recalculates specialist or
    institutional determinations.
    """
    required_supplied = temporal_context.get("revalidation_required_supplied") is True
    required_value = temporal_context.get("revalidation_required") if required_supplied else None
    status_supplied = temporal_context.get("revalidation_status_supplied") is True
    supplied_status = next(
        (
            str(temporal_context.get(key)).strip().upper().replace("-", "_").replace(" ", "_")
            for key in ("revalidation_status", "revalidation_state", "trigger_state")
            if temporal_context.get(key) not in (None, "")
        ),
        None,
    ) if status_supplied else None
    if required_supplied:
        required_state = "REQUIRED" if required_value is True else "NOT_REQUIRED" if required_value is False else "NOT_ESTABLISHED"
    elif supplied_status in {"REQUIRED", "TRIGGERED", "REVALIDATION_REQUIRED", "REVALIDATION_TRIGGERED"}:
        required_state = "REQUIRED"
    elif supplied_status == "NOT_REQUIRED":
        required_state = "NOT_REQUIRED"
    elif supplied_status in {"REVIEW_RECOMMENDED", "NO_MATERIAL_TRIGGER_OBSERVED"}:
        required_state = supplied_status
    else:
        required_state = "NOT_ESTABLISHED"
    return {
        "contract_version": "TI-OVERVIEW-2.0",
        "canonical_institutional": {
            "population_scope": "CANONICAL_TI_CLAIM_VERSION",
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "snapshot_id": provenance.snapshot_id,
            "projection_version": metadata.get("projection_version"),
            "generated_at": provenance.generated_at,
            "owner": "TRUST_INTELLIGENCE",
            "materialized": bool(materialized),
        },
        "workspace_monitoring": {
            "population_scope": "WORKSPACE_CANONICAL_CLAIM_POPULATION",
            "workspace_id": workspace_id,
            "source": workspace_claim_monitoring.get("source"),
            "resolution_mode": workspace_claim_monitoring.get("resolution_mode"),
            "claim_count": workspace_claim_monitoring.get("total_workspace_claims"),
            "claim_series_count": workspace_claim_monitoring.get("claim_series_count"),
            "materialized_claim_versions": workspace_claim_monitoring.get("materialized_claim_versions"),
        },
        "analytical_intelligence": {
            "population_scope": "WORKSPACE_LOWER_PILLAR_CLAIM_VERSIONS",
            "source_owners": ["TPS", "DAS"],
            "calculation_owner": "SPECIALIST_ANALYTICS_DOMAINS",
            "institutional_trust_recalculates": False,
            "observation_chronology_basis": ["SOURCE_OBSERVATION_OR_REFERENCE_TIME"],
            "chronology_substitutes_excluded": ["INGESTION_TIME", "PROJECTION_GENERATED_AT"],
        },
        "verification_intelligence": {
            "population_scope": "SOURCE_SUPPLIED_TVS_RECORDS",
            "owner": "TVS",
            "observed_is_assessed": False,
            "score_presence_is_assessment": False,
            "count_identity_basis": "CANONICAL_CLAIM_VERSION_WHEN_AVAILABLE",
        },
        "temporal_context": {
            "owner": "TEMPORAL_TRUST",
            "evaluation_status": temporal_context.get("evaluation_status", "NOT_ESTABLISHED"),
            "revalidation_required_supplied": required_supplied,
            "revalidation_status_supplied": status_supplied,
            "revalidation_required": required_value,
            "revalidation_source_status": supplied_status,
            "revalidation_state": required_state,
        },
        "coverage_topology": {
            "population_scope": "WORKSPACE_PILLAR_PROFILE",
            "dimensions_are_independent": True,
            "missingness_is_not_negative_truth": True,
        },
    }

def _availability(

    *,

    value: Mapping[str, Any] | None,

    required_fields: tuple[str, ...],

    domain_available: bool,

    name: str,

) -> TIAvailability:

    if not domain_available:

        return TIAvailability(

            status="NOT_ESTABLISHED",

            materialized=False,

            reason="CANONICAL_TI_STATE_NOT_MATERIALIZED",

            message=(

                f"{name} is defined but no canonical Trust Intelligence synthesis "

                "is currently materialized for this workspace/version."

            ),

        )

    if not isinstance(value, Mapping):

        return TIAvailability(

            status="NOT_MATERIALIZED",

            materialized=False,

            reason="SUBDOMAIN_PROJECTION_NOT_MATERIALIZED",

            message=f"{name} is defined but its canonical projection is unavailable.",

        )

    missing = tuple(field for field in required_fields if field not in value)

    if missing:

        return TIAvailability(

            status="PARTIAL",

            materialized=True,

            reason="SUBDOMAIN_CONTRACT_INCOMPLETE",

            message=(

                f"{name} is materialized but its canonical projection is missing "

                f"required fields: {', '.join(missing)}."

            ),

        )

    return TIAvailability(

        status="AVAILABLE",

        materialized=True,

        reason="CANONICAL_SUBDOMAIN_READ_MODEL",

        message=f"{name} is available from the canonical Trust Intelligence read model.",

    )

def _public_subdomain_projection(

    definition: Mapping[str, Any],

    value: Mapping[str, Any] | None,

    *,

    domain_available: bool,

    payload: Mapping[str, Any],

) -> TISubdomainReadModel:

    value_mapping = dict(value) if isinstance(value, Mapping) else {}

    projection = dict(value_mapping)

    projection.pop("subdomain_id", None)

    projection.pop("subdomain", None)

    availability = _availability(

        value=value,

        required_fields=tuple(definition["required_fields"]),

        domain_available=domain_available,

        name=str(definition["name"]),

    )

    provenance = _provenance(

        payload=payload,

        basis=str(value_mapping.get("basis") or "CANONICAL_TI_STATE_SYNTHESIS"),

        owner=str(definition["owner"]),

    )

    limitation_source = value_mapping.get("limitations")
    if not limitation_source and not domain_available:
        limitation_source = (
            "Canonical Trust Intelligence state is not currently established.",
        )
    limitations = tuple(
        str(item).strip()
        for item in _as_sequence(limitation_source)
        if str(item).strip()
    )

    projection["key"] = str(definition["key"])

    projection["name"] = str(definition["name"])

    projection["availability"] = availability.to_dict()

    projection["provenance"] = provenance.to_dict()

    projection["limitations"] = list(limitations)

    projection["contract_family"] = READ_MODEL_FAMILY
    analytical_intelligence = value_mapping.get("analytical_intelligence")
    if not isinstance(analytical_intelligence, Mapping):
        analytical_intelligence = payload.get("analytical_intelligence")
    if not isinstance(analytical_intelligence, Mapping):
        analytical_intelligence = {}
    projection["analytical_intelligence"] = dict(analytical_intelligence)

    return TISubdomainReadModel(

        key=str(definition["key"]),

        name=str(definition["name"]),

        contract_version=PUBLIC_CONTRACT_VERSION,

        owner=str(definition["owner"]),

        availability=availability,

        provenance=provenance,

        data=projection,

        analytical_intelligence=dict(analytical_intelligence),

        limitations=limitations,

    )

def build_public_subdomain_payload(
    *,
    payload: Mapping[str, Any],
    subdomain_slug: str,
) -> dict[str, Any]:
    """Build one bounded public Trust Intelligence subdomain response.

    This adapter preserves the existing public route contract while using only
    the bounded subdomain projection supplied by the caller. It does not
    rehydrate the full Trust Intelligence snapshot and does not calculate
    specialist analytics.
    """
    definition = resolve_public_subdomain(subdomain_slug)
    if definition is None:
        raise ValueError(
            f"Trust Intelligence subdomain '{subdomain_slug}' is not available."
        )

    value = payload.get("subdomain")
    value_mapping = dict(value) if isinstance(value, Mapping) else None
    if str(definition.get("internal_key")) == "TI-08":
        enriched = dict(value_mapping or {})
        canonical = payload.get("canonical_state")
        canonical = dict(canonical) if isinstance(canonical, Mapping) else {}
        support = payload.get("decision_context_support")
        support = dict(support) if isinstance(support, Mapping) else {}
        temporal = canonical.get("temporal_context")
        temporal = dict(temporal) if isinstance(temporal, Mapping) else {}
        readiness = support.get("readiness_context") or canonical.get("readiness")
        readiness = dict(readiness) if isinstance(readiness, Mapping) else {}
        context = enriched.get("decision_context")
        context = dict(context) if isinstance(context, Mapping) else {}
        determination = support.get("state_determination")
        determination = dict(determination) if isinstance(determination, Mapping) else {}
        expected_pillars = (
            "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK",
            "GOVERNANCE", "DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY",
            "COMPLIANCE", "REPUTATION",
        )
        pillar_rows = canonical.get("pillar_states")
        pillar_rows = tuple(item for item in pillar_rows if isinstance(item, Mapping)) if isinstance(pillar_rows, (list, tuple)) else ()
        driver_register = tuple(
            {
                "pillar": item.get("pillar"),
                "pillar_posture": item.get("pillar_posture") or item.get("posture"),
                "lifecycle": item.get("lifecycle"),
                "snapshot_state": item.get("snapshot_state"),
                "snapshot_id": item.get("snapshot_id"),
                "snapshot_generated_at": item.get("snapshot_generated_at"),
                "verification_state": item.get("verification_state"),
                "verification_band": item.get("verification_band"),
                "certificate_id": item.get("certificate_id"),
                "verified_at": item.get("verified_at"),
                "analytics_materialized": item.get("analytics_materialized"),
                "analytics_state": item.get("analytics_state"),
                "freshness_state": item.get("freshness_state"),
                "dependency_state": item.get("dependency_state"),
                "coverage_state": item.get("coverage_state"),
                "authority_state": item.get("authority_state"),
                "revalidation_state": item.get("revalidation_state"),
                "dependency_health": item.get("dependency_health"),
                "limitations": item.get("limitations") or (),
                "source": item.get("source"),
                "provenance": item.get("provenance") or {},
                "owner": "TRUST_INTELLIGENCE",
                "basis": "CANONICAL_TI_LOWER_PILLAR_POSTURE_CLASSIFICATION",
            }
            for item in pillar_rows
            if item.get("pillar") in expected_pillars
        )
        confidence_dimensions = (
            canonical.get("confidence_dimensions")
            or support.get("confidence_dimensions")
        )
        confidence_dimensions = dict(confidence_dimensions) if isinstance(confidence_dimensions, Mapping) else {}
        contextual_signals = support.get("contextual_reconsideration_signals")
        contextual_signals_available = isinstance(contextual_signals, (list, tuple))
        formal_plan = support.get("revalidation_plan")
        formal_plan = dict(formal_plan) if isinstance(formal_plan, Mapping) else {}
        formal_state = (
            temporal.get("revalidation_trigger_state")
            or temporal.get("revalidation_status")
            or formal_plan.get("state")
            or "NOT_ESTABLISHED"
        )
        formal_trigger_refs = support.get("formal_temporal_trigger_references")
        if not isinstance(formal_trigger_refs, (list, tuple)):
            formal_trigger_refs = ()
        if not formal_trigger_refs and temporal.get("last_event_id"):
            formal_trigger_refs = (temporal.get("last_event_id"),)
        formal_trigger_reasons = support.get("formal_temporal_trigger_reasons")
        if not isinstance(formal_trigger_reasons, (list, tuple)):
            formal_trigger_reasons = ()
        if not formal_trigger_reasons and temporal.get("revalidation_required") is True:
            temporal_reasons = temporal.get("reasons")
            formal_trigger_reasons = temporal_reasons if isinstance(temporal_reasons, (list, tuple)) else ()
        legacy_combined_reasons = support.get("legacy_combined_revalidation_reasons")
        if not isinstance(legacy_combined_reasons, (list, tuple)):
            legacy_combined_reasons = context.get("revalidation_reasons") or ()
        contextual_affected = context.get("affected_pillars") or enriched.get("affected_pillars") or ()
        formal_affected = temporal.get("affected_pillars") or formal_plan.get("affected_pillars") or ()
        formal_scopes = temporal.get("minimum_revalidation_scopes") or formal_plan.get("minimum_scopes") or ()
        confidence_context = {
            "state": canonical.get("confidence"),
            "dimensions": confidence_dimensions,
            "determination_trace": confidence_dimensions.get("_determination_trace") or {},
            "owner": "TRUST_INTELLIGENCE",
            "basis": "EXPLICIT_COMPONENT_CONFIDENCE_DIMENSIONS",
        }
        readiness_context = {
            "state": readiness.get("state") or canonical.get("readiness_state") or canonical.get("readiness"),
            "basis": readiness.get("basis") or (),
            "blockers": readiness.get("blockers") or (),
            "limitations": readiness.get("limitations") or (),
            "owner": "TRUST_INTELLIGENCE",
            "basis_code": "CANONICAL_TI_READINESS_FROM_LOWER_PILLAR_STATE",
        }
        driver_inventory = {
            "expected_lower_pillar_count": len(expected_pillars),
            "evaluated_lower_pillar_count": len(driver_register),
            "lower_pillar_inventory": expected_pillars,
            "returned_pillars": tuple(item.get("pillar") for item in driver_register),
            "missing_pillars": tuple(pillar for pillar in expected_pillars if pillar not in {item.get("pillar") for item in driver_register}),
            "synthesis_node": "TRUST_INTELLIGENCE",
            "synthesis_node_included_in_driver_denominator": False,
            "basis": "ELEVEN_LOWER_PILLAR_CANONICAL_DEPENDENCY_INVENTORY",
        }
        context.update({
            "state_determination": determination or context.get("state_determination"),
            "confidence_context": confidence_context if confidence_dimensions else (context.get("confidence_context") or confidence_context),
            "readiness_context": readiness_context if readiness else (context.get("readiness_context") or readiness_context),
            "primary_driver_register": driver_register or context.get("primary_driver_register"),
            "primary_driver_inventory": driver_inventory if pillar_rows else (context.get("primary_driver_inventory") or driver_inventory),
            "primary_driver_basis": context.get("primary_driver_basis") or "TI_CANONICAL_LOWER_PILLAR_POSTURE_CLASSIFICATION",
            "primary_driver_owner": context.get("primary_driver_owner") or "TRUST_INTELLIGENCE",
            "contextual_affected_pillars": contextual_affected,
            "contextual_reconsideration_signals": (
                contextual_signals if contextual_signals_available
                else context.get("contextual_reconsideration_signals")
            ),
            "contextual_reconsideration_classification": (
                "CANONICAL_TI_DIAGNOSTIC_SIGNALS" if contextual_signals_available
                else "LEGACY_COMBINED_REASON_CLASSIFICATION_NOT_ESTABLISHED"
            ),
            "legacy_combined_reconsideration_reasons": legacy_combined_reasons,
            "formal_temporal_revalidation": {
                "state": formal_state,
                "required": temporal.get("revalidation_required") if temporal.get("revalidation_required_supplied") is True else None,
                "required_supplied": temporal.get("revalidation_required_supplied") is True,
                "evaluation_status": temporal.get("evaluation_status"),
                "owner": "TEMPORAL_TRUST",
                "formal_trigger_references": formal_trigger_refs,
                "formal_trigger_reasons": formal_trigger_reasons,
                "open_request_count": temporal.get("open_request_count"),
                "affected_pillars": formal_affected,
                "minimum_revalidation_scopes": formal_scopes,
                "basis": "TEMPORAL_TRUST_AUTHORITATIVE_TEMPORAL_DETERMINATION",
            },
            "temporal_comparison": context.get("temporal_comparison") or {
                "prior_generated_at": temporal.get("prior_generated_at"),
                "prior_timestamp_basis": temporal.get("prior_timestamp_basis"),
                "prior_methodology_version": temporal.get("prior_methodology_version"),
                "current_generated_at": (
                    canonical.get("generated_at")
                    or (payload.get("metadata", {}).get("generated_at") if isinstance(payload.get("metadata"), Mapping) else None)
                ),
                "current_timestamp_basis": "CANONICAL_TI_STATE_GENERATED_AT" if canonical.get("generated_at") else "NOT_SUPPLIED",
                "current_methodology_version": canonical.get("methodology_version"),
                "comparison_status": temporal.get("comparison_status"),
                "basis": "CANONICAL_TI_SNAPSHOT_GENERATION_AND_TEMPORAL_COMPARISON",
            },
            "market_context_boundary": context.get("market_context_boundary") or {
                "integration_owner": "PUBLIC_TRUST_LAYER",
                "market_environment_owner": "MARKET_ENVIRONMENT",
                "ti08_direct_market_acquisition": False,
                "publication_path": "PUBLIC_TRUST_LAYER_AUTHORIZED_MARKET_CONTEXT",
                "status": "NOT_DIRECTLY_INTEGRATED_IN_TI08",
            },
        })
        enriched["decision_context"] = context
        for key, item in context.items():
            enriched.setdefault(key, item)
        enriched.setdefault("state_determination", context.get("state_determination"))
        enriched.setdefault("confidence_context", context.get("confidence_context"))
        enriched.setdefault("readiness_context", context.get("readiness_context"))
        enriched.setdefault("primary_driver_register", context.get("primary_driver_register"))
        enriched.setdefault("primary_driver_inventory", context.get("primary_driver_inventory"))
        enriched.setdefault("contextual_reconsideration_signals", context.get("contextual_reconsideration_signals"))
        enriched.setdefault("formal_temporal_revalidation", context.get("formal_temporal_revalidation"))
        enriched.setdefault("legacy_combined_reconsideration_reasons", context.get("legacy_combined_reconsideration_reasons"))
        enriched.setdefault("temporal_comparison", context.get("temporal_comparison"))
        value_mapping = enriched

    if str(definition.get("internal_key")) == "TI-02":
        enriched = dict(value_mapping or {})
        canonical = payload.get("canonical_state")
        canonical = dict(canonical) if isinstance(canonical, Mapping) else {}
        readiness = canonical.get("readiness")
        readiness = dict(readiness) if isinstance(readiness, Mapping) else {}
        context = payload.get("institutional_context")
        context = dict(context) if isinstance(context, Mapping) else {}
        defaults = {
            "current_state": canonical.get("current_state"),
            "confidence": canonical.get("confidence"),
            "readiness": readiness.get("state") or canonical.get("readiness"),
            "readiness_context": readiness,
            "stability": canonical.get("stability"),
            "trend": canonical.get("trend"),
            "historical_state": canonical.get("historical_state"),
            "state_id": canonical.get("state_id"),
            "methodology_version": canonical.get("methodology_version"),
            "coverage": canonical.get("coverage"),
            "dependency_health": canonical.get("dependency_health"),
            "confidence_dimensions": canonical.get("confidence_dimensions"),
            "pillar_states": canonical.get("pillar_states"),
            "diligence_delta": canonical.get("diligence_delta"),
            "workspace_id": payload.get("workspace_id"),
            "claim_id": payload.get("claim_id"),
            "version_number": payload.get("version_number"),
            "generated_at": (payload.get("metadata") or {}).get("generated_at") if isinstance(payload.get("metadata"), Mapping) else None,
            "institutional_use": "INSTITUTIONAL_REVIEW_CONTEXT",
            "investment_recommendation": False,
            "universal_numeric_trust_score": False,
            "reliance_state": readiness.get("state") or canonical.get("readiness"),
            "reliance_basis": readiness.get("basis") or (),
            "revalidation_state": (canonical.get("temporal_context") or {}).get("revalidation_trigger_state") if isinstance(canonical.get("temporal_context"), Mapping) else None,
            "affected_pillars": (canonical.get("diligence_delta") or {}).get("affected_pillars") if isinstance(canonical.get("diligence_delta"), Mapping) else (),
        }
        defaults.update({
            "state_basis": context.get("state_basis") or enriched.get("state_basis") or (),
            "primary_drivers": context.get("primary_drivers") or enriched.get("primary_drivers") or (),
        })
        for key, item in defaults.items():
            if item is not None and (key not in enriched or enriched.get(key) in (None, "", (), [])):
                enriched[key] = item
        value_mapping = enriched

    public_model = _public_subdomain_projection(
        definition,
        value_mapping,
        domain_available=value_mapping is not None,
        payload=payload,
    )

    metadata = dict(payload.get("metadata") or {})
    metadata.setdefault("source", "CANONICAL_UCS_TI_SUBDOMAIN_PROJECTION")
    metadata.setdefault("owner", str(definition["owner"]))

    return {
        "domain": DOMAIN_KEY,
        "contract_version": PUBLIC_CONTRACT_VERSION,
        "status": public_model.availability.status,
        "workspace_id": payload.get("workspace_id"),
        "claim_id": payload.get("claim_id"),
        "version_number": payload.get("version_number"),
        "subdomain": public_model.to_dict(),
        "canonical_state": payload.get("canonical_state") if isinstance(payload.get("canonical_state"), Mapping) else {},
        "graphs": payload.get("graphs") if isinstance(payload.get("graphs"), Mapping) else {},
        "metadata": metadata,
    }


def build_institutional_domain_payload(

    *,

    payload: Mapping[str, Any],

) -> dict[str, Any]:

    """Build the canonical product-facing Trust Intelligence read model.

    The builder only validates, normalizes and labels already-canonical outputs.

    It never calculates trust, confidence, readiness, verification, performance

    or analytics.

    """

    metadata = dict(payload.get("metadata") or {})

    trust_intelligence = dict(payload.get("trust_intelligence") or {})

    elite = dict(payload.get("elite_analytics") or {})

    canonical_state_source = (

        payload.get("canonical_state")

        or trust_intelligence.get("canonical_state")

        or elite.get("canonical_state")

        or {}

    )

    canonical_state = dict(canonical_state_source) if isinstance(canonical_state_source, Mapping) else {}

    internal_subdomains_source = (

        payload.get("subdomains")

        or elite.get("subdomains")

        or trust_intelligence.get("subdomains")

        or {}

    )

    internal_subdomains = dict(internal_subdomains_source) if isinstance(internal_subdomains_source, Mapping) else {}

    workspace_id, claim_id, version_number = _claim_context(payload)

    domain_available = bool(

        trust_intelligence

        and elite

        and canonical_state

        and canonical_state.get("state_id")

    )

    state = {

        "current": canonical_state.get("current_state"),

        "historical": canonical_state.get("historical_state"),

        "confidence": canonical_state.get("confidence"),

        "readiness": (

            canonical_state.get("readiness", {}).get("state")

            if isinstance(canonical_state.get("readiness"), Mapping)

            else canonical_state.get("readiness")

        ),

        "stability": canonical_state.get("stability"),

        "trend": canonical_state.get("trend"),

        "state_id": canonical_state.get("state_id"),

    }

    if not domain_available:

        state = {

            "current": "NOT_ESTABLISHED",

            "historical": "NO_PRIOR_GOVERNED_TRUST_STATE",

            "confidence": "NOT_ESTABLISHED",

            "readiness": "NOT_ESTABLISHED",

            "stability": "NOT_ESTABLISHED",

            "trend": "INSUFFICIENT_HISTORY",

            "state_id": None,

        }

    subdomains: dict[str, TISubdomainReadModel] = {}

    for definition in PUBLIC_SUBDOMAINS:

        subdomains[str(definition["key"])] = _public_subdomain_projection(

            definition,

            internal_subdomains.get(str(definition["internal_key"])),

            domain_available=domain_available,

            payload=payload,

        )

    graphs: dict[str, Any] = {}

    pillar_intelligence_source = (
        payload.get("pillar_intelligence")
        or trust_intelligence.get("pillar_intelligence")
        or elite.get("pillar_intelligence")
        or canonical_state.get("pillar_intelligence")
        or {}
    )
    pillar_intelligence = dict(pillar_intelligence_source) if isinstance(pillar_intelligence_source, Mapping) else {}
    pillar_relationships_source = (
        payload.get("pillar_relationships")
        or trust_intelligence.get("pillar_relationships")
        or elite.get("pillar_relationships")
        or canonical_state.get("pillar_relationships")
        or ()
    )
    pillar_relationships = tuple(
        dict(item) for item in _as_sequence(pillar_relationships_source) if isinstance(item, Mapping)
    )
    workspace_claim_monitoring_source = (
        payload.get("workspace_claim_monitoring")
        or trust_intelligence.get("workspace_claim_monitoring")
        or elite.get("workspace_claim_monitoring")
        or canonical_state.get("workspace_claim_monitoring")
        or {}
    )
    workspace_claim_monitoring = (
        dict(workspace_claim_monitoring_source)
        if isinstance(workspace_claim_monitoring_source, Mapping)
        else {}
    )

    payload_graphs = payload.get("graphs")
    payload_graphs = dict(payload_graphs) if isinstance(payload_graphs, Mapping) else {}

    for public_key in PUBLIC_GRAPH_KEYS:

        internal_key = _GRAPH_COMPATIBILITY_ALIASES.get(public_key, public_key)

        if internal_key in elite:

            graphs[public_key] = elite[internal_key]
        elif public_key in payload_graphs:
            # Live workspace monitoring can add canonical graphs that are not
            # embedded in the materialized elite analytics payload. Preserve
            # that read-model graph rather than dropping it at the public
            # contract boundary.
            graphs[public_key] = payload_graphs[public_key]

    # Preserve the existing internal compatibility graph name without making it

    # the canonical public contract key.

    if "dependency_graph" in elite:

        graphs["dependency_graph"] = elite["dependency_graph"]

    limitation_source = (
        elite.get("limitations")
        or canonical_state.get("limitations")
        or metadata.get("limitations")
    )
    if not limitation_source and not domain_available:
        limitation_source = (
            "No canonical Trust Intelligence synthesis is currently materialized.",
        )
    limitations = tuple(
        str(item).strip()
        for item in _as_sequence(limitation_source)
        if str(item).strip()
    )

    availability = TIAvailability(

        status="AVAILABLE" if domain_available else "NOT_ESTABLISHED",

        materialized=domain_available,

        reason=(

            "CANONICAL_TI_READ_MODEL"

            if domain_available

            else "CANONICAL_TI_STATE_NOT_MATERIALIZED"

        ),

        message=(

            "Trust Intelligence canonical state is materialized and available."

            if domain_available

            else "Trust Intelligence is defined for this workspace but no canonical synthesis has been materialized for the requested context."

        ),

    )

    provenance = _provenance(

        payload=payload,

        basis=str(

            elite.get("basis")

            or canonical_state.get("basis")

            or "CANONICAL_UCS_CROSS_PILLAR_PROJECTION"

        ),

    )

    analytical_intelligence_source = (
        payload.get("analytical_intelligence")
        or trust_intelligence.get("analytical_intelligence")
        or elite.get("analytical_intelligence")
        or {}
    )
    analytical_intelligence = (
        dict(analytical_intelligence_source)
        if isinstance(analytical_intelligence_source, Mapping)
        else {}
    )

    dependency_model = {

        "required_pillars": tuple(

            str(name)

            for name in (

                "IDENTITY",

                "INFRASTRUCTURE",

                "FINANCIAL",

                "TRADING",

                "RISK",

                "GOVERNANCE",

                "DUE_DILIGENCE",

                "TRANSPARENCY",

                "INTEGRITY",

                "COMPLIANCE",

                "REPUTATION",

            )

        ),

        "required_count": 11,

        "self_dependency_allowed": False,

        "source": "TRUST_INTELLIGENCE_DOMAIN_CONTRACT",

    }

    reliance_boundary = {

        "institutional_use": True,

        "investment_recommendation": False,

        "universal_numeric_trust_score": False,

        "browser_side_synthesis": False,

        "interpretation": (

            "Supports bounded institutional diligence and trust-state interpretation. "

            "It does not replace specialist judgment, verification, investigation, "

            "performance analytics or evidence review."

        ),

    }

    domain = TIDomainReadModel(

        domain=DOMAIN_KEY,

        contract_version=PUBLIC_CONTRACT_VERSION,

        workspace_id=workspace_id,

        claim_id=claim_id,

        version_number=version_number,

        availability=availability,

        state=state,

        canonical_state=canonical_state,

        pillar_intelligence=pillar_intelligence,

        pillar_relationships=pillar_relationships,

        subdomains=subdomains,

        graphs=graphs,

        temporal_context=dict(

            trust_intelligence.get("temporal_context")

            or elite.get("temporal_context")

            or canonical_state.get("temporal_context")

            or {}

        ),

        limitations=limitations,

        provenance=provenance,

        metadata={

            "source": "CANONICAL_UCS_V2_CLAIM_READ_MODEL",

            "owner": "TRUST_INTELLIGENCE",

            "verification_owner": str(metadata.get("verification_owner") or "TVS"),

            "analytics_owner": str(metadata.get("analytics_owner") or "DAS"),

            "performance_owner": str(metadata.get("performance_owner") or "TPS"),

            "temporal_owner": str(metadata.get("temporal_owner") or "TEMPORAL_TRUST"),

            "contract_family": READ_MODEL_FAMILY,

            "public_contract_version": PUBLIC_CONTRACT_VERSION,

            "methodology_version": elite.get("methodology_version"),

            "snapshot_contract_version": canonical_state.get("snapshot_contract_version"),

            "projection_version": (
                payload.get("projection_version")
                or metadata.get("projection_version")
                or trust_intelligence.get("projection_version")
                or elite.get("projection_version")
            ),

            "snapshot_id": (
                payload.get("snapshot_id")
                or metadata.get("snapshot_id")
                or payload.get("composite_snapshot_id")
                or metadata.get("composite_snapshot_id")
                or canonical_state.get("snapshot_id")
            ),

            "generated_at": (
                payload.get("generated_at")
                or metadata.get("generated_at")
                or canonical_state.get("generated_at")
            ),

            "materialization_status": (
                metadata.get("domain_status")
                or metadata.get("materialization_status")
                or trust_intelligence.get("materialization_status")
                or "MATERIALIZED"
            ),

            "formula_discipline": {

                "numeric_averaging": False,

                "universal_trust_score": False,

                "frontend_calculation": False,

            },

            "dependency_model": dependency_model,

            "reliance_boundary": reliance_boundary,

        },

        analytical_intelligence=analytical_intelligence,

        workspace_claim_monitoring=workspace_claim_monitoring,

    )

    result = domain.to_dict()
    result["overview_contract"] = _overview_contract(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        provenance=provenance,
        metadata=result.get("metadata") or {},
        workspace_claim_monitoring=workspace_claim_monitoring,
        temporal_context=domain.temporal_context,
        materialized=domain_available,
    )
    return result

def build_not_established_domain_payload(

    *,

    workspace_id: int,

    dependency_count: int,

    available_dependency_count: int,

) -> dict[str, Any]:

    """Build a read-only Trust Intelligence domain boundary before synthesis exists.

    This is deliberately not a synthetic trust state.  It represents the domain

    as defined but not yet canonically established, while preserving the

    institutional contract required by both emerging and mature institutions.

    No trust, confidence, readiness, verification, performance or analytics

    values are invented here.  The response only reports the bounded absence of

    an established canonical TI synthesis and the dependency availability known

    to the resolver.

    """

    safe_dependency_count = max(0, int(dependency_count))

    safe_available_count = max(0, min(safe_dependency_count, int(available_dependency_count)))

    metadata: dict[str, Any] = {

        "source": "TRUST_INTELLIGENCE_DOMAIN_RESOLVER",

        "source_system": "TRUST_INTELLIGENCE_DOMAIN_RESOLVER",

        "owner": "TRUST_INTELLIGENCE",

        "verification_owner": "TVS",

        "analytics_owner": "DAS",

        "performance_owner": "TPS",

        "temporal_owner": "TEMPORAL_TRUST",

        "contract_family": READ_MODEL_FAMILY,

        "public_contract_version": PUBLIC_CONTRACT_VERSION,

        "domain_status": "NOT_ESTABLISHED",

        "state_origin": "NO_CANONICAL_TI_SYNTHESIS",

        "dependency_summary": {

            "required_count": safe_dependency_count,

            "available_count": safe_available_count,

            "unavailable_count": max(0, safe_dependency_count - safe_available_count),

        },

        "formula_discipline": {

            "numeric_averaging": False,

            "universal_trust_score": False,

            "frontend_calculation": False,

        },

        "reliance_boundary": {

            "institutional_use": True,

            "investment_recommendation": False,

            "universal_numeric_trust_score": False,

            "browser_side_synthesis": False,

            "interpretation": (

                "The Trust Intelligence domain is defined for this workspace, but "

                "no canonical institutional synthesis is currently established. "

                "No institutional trust conclusion is established by this response."

            ),

        },

    }

    empty_payload: dict[str, Any] = {

        "workspace_id": workspace_id,

        "claim_id": None,

        "version_number": None,

        "trust_intelligence": {},

        "elite_analytics": {},

        "metadata": metadata,

    }

    state = {

        "current": "NOT_ESTABLISHED",

        "historical": "NO_PRIOR_GOVERNED_TRUST_STATE",

        "confidence": "NOT_ESTABLISHED",

        "readiness": "NOT_ESTABLISHED",

        "stability": "NOT_ESTABLISHED",

        "trend": "INSUFFICIENT_HISTORY",

        "state_id": None,

    }

    limitations = (

        "No canonical Trust Intelligence synthesis has been materialized for this workspace.",

        "No institutional trust conclusion is established by the current state.",

    )

    availability = TIAvailability(

        status="NOT_ESTABLISHED",

        materialized=False,

        reason="CANONICAL_TI_STATE_NOT_MATERIALIZED",

        message=(

            "Trust Intelligence is defined for this workspace, but no canonical "

            "institutional synthesis is currently materialized."

        ),

    )

    provenance = _provenance(

        payload=empty_payload,

        basis="NO_CANONICAL_TI_SYNTHESIS",

        owner="TRUST_INTELLIGENCE",

    )

    subdomains: dict[str, TISubdomainReadModel] = {}

    for definition in PUBLIC_SUBDOMAINS:

        subdomains[str(definition["key"])] = _public_subdomain_projection(

            definition,

            None,

            domain_available=False,

            payload=empty_payload,

        )

    dependency_model = {

        "required_pillars": tuple(

            str(name)

            for name in (

                "IDENTITY",

                "INFRASTRUCTURE",

                "FINANCIAL",

                "TRADING",

                "RISK",

                "GOVERNANCE",

                "DUE_DILIGENCE",

                "TRANSPARENCY",

                "INTEGRITY",

                "COMPLIANCE",

                "REPUTATION",

            )

        ),

        "required_count": safe_dependency_count,

        "available_count": safe_available_count,

        "self_dependency_allowed": False,

        "source": "TRUST_INTELLIGENCE_DOMAIN_CONTRACT",

    }

    domain = TIDomainReadModel(

        domain=DOMAIN_KEY,

        contract_version=PUBLIC_CONTRACT_VERSION,

        workspace_id=workspace_id,

        claim_id=None,

        version_number=None,

        availability=availability,

        state=state,

        canonical_state={},

        pillar_intelligence={},

        pillar_relationships=(),

        subdomains=subdomains,

        graphs={},

        temporal_context={},

        limitations=limitations,

        provenance=provenance,

        metadata={

            **metadata,

            "dependency_model": dependency_model,

        },

        workspace_claim_monitoring={},

    )

    result = domain.to_dict()
    result["overview_contract"] = _overview_contract(
        workspace_id=workspace_id,
        claim_id=None,
        version_number=None,
        provenance=provenance,
        metadata=result.get("metadata") or {},
        workspace_claim_monitoring={},
        temporal_context={},
        materialized=False,
    )
    return result

def resolve_public_subdomain(slug: str) -> dict[str, Any] | None:

    normalized = str(slug or "").strip().lower()

    return PUBLIC_SUBDOMAIN_BY_KEY.get(normalized)
