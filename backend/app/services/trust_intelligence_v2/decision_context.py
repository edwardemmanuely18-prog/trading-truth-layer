from __future__ import annotations

from typing import Any, Mapping

from .models import CanonicalTrustIntelligenceState

SUBDOMAIN_ID = "TI-08"
SUBDOMAIN_NAME = "Institutional Decision & Reliance Context"
OWNER = "TRUST_INTELLIGENCE"
LOWER_PILLAR_INVENTORY = (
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


def _state_determination(state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
    item = state.state_determination
    return {
        "owner": OWNER,
        "rule_version": item.rule_version,
        "rule_name": item.rule_name,
        "rule_code": item.rule_code,
        "selected_state": item.selected_state,
        "priority_order": item.priority_order,
        "blocking_pillars": item.blocking_pillars,
        "limiting_pillars": item.limiting_pillars,
        "stale_pillars": item.stale_pillars,
        "developing_pillars": item.developing_pillars,
        "established_pillars": item.established_pillars,
        "supported_pillars": item.supported_pillars,
        "evaluated_pillar_count": item.evaluated_pillar_count,
        "current_dependency_count": item.current_dependency_count,
        "selection_basis": item.selection_basis,
        "interpretation": item.interpretation,
        "basis": "CANONICAL_TI_STATE_SELECTION_RULE",
    }


def _driver_register(state: CanonicalTrustIntelligenceState) -> tuple[dict[str, Any], ...]:
    rows = []
    for item in state.pillar_states:
        if item.pillar not in LOWER_PILLAR_INVENTORY:
            continue
        rows.append({
            "pillar": item.pillar,
            "pillar_posture": item.pillar_posture,
            "lifecycle": item.lifecycle,
            "snapshot_state": item.snapshot_state,
            "snapshot_id": item.snapshot_id,
            "snapshot_generated_at": item.snapshot_generated_at,
            "verification_state": item.verification_state,
            "verification_band": item.verification_band,
            "certificate_id": item.certificate_id,
            "verified_at": item.verified_at,
            "analytics_materialized": item.analytics_materialized,
            "analytics_state": item.analytics_state,
            "freshness_state": item.freshness_state,
            "dependency_state": item.dependency_state,
            "coverage_state": item.coverage_state,
            "dependency_health": item.dependency_health,
            "authority_state": item.authority_state,
            "revalidation_state": item.revalidation_state,
            "source": item.source,
            "provenance": dict(item.provenance),
            "limitations": item.limitations,
            "basis": "CANONICAL_TI_LOWER_PILLAR_POSTURE_CLASSIFICATION",
            "owner": OWNER,
        })
    return tuple(rows)


def project(
    state: CanonicalTrustIntelligenceState,
    *,
    temporal_context: Mapping[str, Any] | None = None,
    generated_at: Any | None = None,
) -> dict[str, Any]:
    """Project decision context without introducing browser-side or parallel decisions.

    Contextual pillar signals remain TI-owned. Formal temporal requirements, events
    and minimum scope remain explicitly owned by Temporal Trust.
    """
    delta = state.diligence_delta
    temporal = dict(temporal_context or {})
    formal_state = (
        temporal.get("revalidation_trigger_state")
        or temporal.get("revalidation_status")
        or temporal.get("revalidation_state")
        or temporal.get("trigger_state")
        or state.revalidation_trigger_state
        or "NOT_ESTABLISHED"
    )
    formal_scope = temporal.get("affected_pillars") or ()
    formal_scopes = temporal.get("minimum_revalidation_scopes") or temporal.get("minimum_scopes") or ()
    formal_event_refs = (
        temporal.get("formal_trigger_references")
        or temporal.get("trigger_event_references")
        or temporal.get("event_references")
        or ((temporal.get("last_event_id"),) if temporal.get("last_event_id") else ())
    )
    driver_register = _driver_register(state)
    determination = _state_determination(state)
    confidence_dimensions = dict(state.confidence_dimensions)
    confidence_trace = confidence_dimensions.get("_determination_trace")
    readiness = {
        "state": state.readiness.state,
        "basis": state.readiness.basis,
        "blockers": state.readiness.blockers,
        "limitations": state.readiness.limitations,
        "owner": OWNER,
        "basis_code": "CANONICAL_TI_READINESS_FROM_LOWER_PILLAR_STATE",
    }
    driver_inventory = {
        "expected_lower_pillar_count": len(LOWER_PILLAR_INVENTORY),
        "evaluated_lower_pillar_count": len(driver_register),
        "lower_pillar_inventory": LOWER_PILLAR_INVENTORY,
        "returned_pillars": tuple(item["pillar"] for item in driver_register),
        "missing_pillars": tuple(
            pillar for pillar in LOWER_PILLAR_INVENTORY
            if pillar not in {item["pillar"] for item in driver_register}
        ),
        "synthesis_node": "TRUST_INTELLIGENCE",
        "synthesis_node_included_in_driver_denominator": False,
        "basis": "ELEVEN_LOWER_PILLAR_CANONICAL_DEPENDENCY_INVENTORY",
    }
    contextual_signals = tuple(state.contextual_reconsideration_reasons)
    formal_triggers = tuple(state.formal_temporal_triggers)
    context_payload = {
        "state_basis": state.decision_context.state_basis,
        "primary_drivers": state.decision_context.primary_drivers,
        "primary_driver_basis": "TI_CANONICAL_LOWER_PILLAR_POSTURE_CLASSIFICATION",
        "primary_driver_owner": OWNER,
        "primary_driver_register": driver_register,
        "primary_driver_inventory": driver_inventory,
        "material_limitations": state.decision_context.material_limitations,
        # Contextual pressure is not formal reassessment scope.
        "affected_pillars": state.decision_context.affected_pillars,
        "contextual_affected_pillars": state.decision_context.affected_pillars,
        "contextual_reconsideration_signals": contextual_signals,
        "contextual_reconsideration_owner": OWNER,
        "contextual_reconsideration_basis": "TI_DIAGNOSTIC_EVENT_AND_PILLAR_OBSERVATIONS",
        # Preserve the legacy combined field for existing clients, while marking it as legacy.
        "revalidation_reasons": state.decision_context.revalidation_reasons,
        "legacy_revalidation_reasons_classification": "MIXED_CONTEXTUAL_AND_TEMPORAL_LEGACY_FIELD",
        "formal_temporal_revalidation": {
            "state": formal_state,
            "required": temporal.get("revalidation_required") if temporal.get("revalidation_required_supplied") is True else None,
            "required_supplied": temporal.get("revalidation_required_supplied") is True,
            "evaluation_status": temporal.get("evaluation_status"),
            "owner": "TEMPORAL_TRUST",
            "formal_trigger_references": formal_event_refs,
            "formal_trigger_reasons": formal_triggers,
            "affected_pillars": formal_scope,
            "minimum_revalidation_scopes": formal_scopes,
            "open_request_count": temporal.get("open_request_count"),
            "basis": "TEMPORAL_TRUST_AUTHORITATIVE_TEMPORAL_DETERMINATION",
        },
        "state_determination": determination,
        "confidence_context": {
            "state": state.confidence,
            "dimensions": confidence_dimensions,
            "determination_trace": confidence_trace if isinstance(confidence_trace, Mapping) else {},
            "owner": OWNER,
            "basis": "EXPLICIT_COMPONENT_CONFIDENCE_DIMENSIONS",
            "limitations": state.limitations,
        },
        "readiness_context": readiness,
        "diligence_delta_status": state.decision_context.diligence_delta_status,
        "diligence_delta": {
            "status": delta.status,
            "prior_state": delta.prior_state,
            "current_state": delta.current_state,
            "prior_confidence": delta.prior_confidence,
            "current_confidence": delta.current_confidence,
            "prior_readiness": delta.prior_readiness,
            "current_readiness": delta.current_readiness,
            "changed_dimensions": delta.changed_dimensions,
            "affected_pillars": delta.affected_pillars,
            "revalidation_state": delta.revalidation_state,
            "limitations": delta.limitations,
            "basis": delta.basis,
        },
        "temporal_comparison": {
            "prior_generated_at": temporal.get("prior_generated_at"),
            "prior_timestamp_basis": temporal.get("prior_timestamp_basis"),
            "prior_methodology_version": temporal.get("prior_methodology_version"),
            "current_generated_at": generated_at,
            "current_timestamp_basis": "CANONICAL_TI_STATE_GENERATED_AT" if generated_at is not None else "NOT_SUPPLIED",
            "current_methodology_version": state.methodology_version,
            "comparison_status": temporal.get("comparison_status"),
            "basis": "CANONICAL_TI_SNAPSHOT_GENERATION_AND_TEMPORAL_COMPARISON",
        },
        "market_context_boundary": {
            "integration_owner": "PUBLIC_TRUST_LAYER",
            "market_environment_owner": "MARKET_ENVIRONMENT",
            "ti08_direct_market_acquisition": False,
            "publication_path": "PUBLIC_TRUST_LAYER_AUTHORIZED_MARKET_CONTEXT",
            "status": "NOT_DIRECTLY_INTEGRATED_IN_TI08",
        },
    }
    return {
        "subdomain_id": SUBDOMAIN_ID,
        "subdomain": SUBDOMAIN_NAME,
        "owner": OWNER,
        "decision_context": context_payload,
        "diligence_delta": context_payload["diligence_delta"],
        "state_determination": determination,
        "confidence_context": context_payload["confidence_context"],
        "readiness_context": readiness,
        "primary_driver_register": driver_register,
        "primary_driver_inventory": driver_inventory,
        "contextual_reconsideration_signals": contextual_signals,
        "formal_temporal_revalidation": context_payload["formal_temporal_revalidation"],
        "formal_temporal_trigger_reasons": formal_triggers,
        "formal_temporal_trigger_references": formal_event_refs,
        "temporal_comparison": context_payload["temporal_comparison"],
        "institutional_use": "INSTITUTIONAL_DILIGENCE_CONTEXT",
        "investment_recommendation": False,
        "basis": "CANONICAL_TI_STATE_AND_DILIGENCE_DELTA",
        "limitations": state.limitations,
    }
