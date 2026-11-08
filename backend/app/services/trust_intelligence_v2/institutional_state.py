from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping

from .models import TICanonicalSnapshot, CanonicalTrustIntelligenceState
from .graph_projection import TIEliteGraphProjector
from .profiles import STATE_SELECTION_RULE_VERSION, TRUST_INTELLIGENCE_PILLARS

SUBDOMAIN_ID = "TI-02"
SUBDOMAIN_NAME = "Institutional Trust State"
OWNER = "TRUST_INTELLIGENCE"


def _delta_payload(delta: Any) -> dict[str, Any]:
    return {
        "status": getattr(delta, "status", None),
        "prior_state": getattr(delta, "prior_state", None),
        "current_state": getattr(delta, "current_state", None),
        "prior_confidence": getattr(delta, "prior_confidence", None),
        "current_confidence": getattr(delta, "current_confidence", None),
        "prior_readiness": getattr(delta, "prior_readiness", None),
        "current_readiness": getattr(delta, "current_readiness", None),
        "changed_dimensions": tuple(getattr(delta, "changed_dimensions", ()) or ()),
        "affected_pillars": tuple(getattr(delta, "affected_pillars", ()) or ()),
        "revalidation_state": getattr(delta, "revalidation_state", None),
        "limitations": tuple(getattr(delta, "limitations", ()) or ()),
        "basis": getattr(delta, "basis", None),
    }


def _pillar_payload(state: CanonicalTrustIntelligenceState) -> tuple[dict[str, Any], ...]:
    return tuple(
        {
            "pillar": pillar.pillar,
            "claim_id": pillar.claim_id,
            "version_number": pillar.version_number,
            "posture": pillar.pillar_posture,
            "pillar_posture": pillar.pillar_posture,
            "lifecycle": pillar.lifecycle,
            "verification_state": pillar.verification_state,
            "verification_band": pillar.verification_band,
            "freshness_state": pillar.freshness_state,
            "snapshot_state": pillar.snapshot_state,
            "dependency_state": pillar.dependency_state,
            "dependency_health": pillar.dependency_health,
            "coverage_state": pillar.coverage_state,
            "analytics_state": pillar.analytics_state,
            "authority_state": pillar.authority_state,
            "revalidation_state": pillar.revalidation_state,
            "snapshot_id": pillar.snapshot_id,
            "certificate_id": pillar.certificate_id,
            "verified_at": pillar.verified_at,
            "snapshot_generated_at": pillar.snapshot_generated_at,
            "limitations": pillar.limitations,
            "provenance": dict(pillar.provenance),
        }
        for pillar in state.pillar_states
    )


def _confidence_dimension_details(state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
    dimensions = dict(state.confidence_dimensions or {})
    trace = dimensions.get("_determination_trace")
    trace = dict(trace) if isinstance(trace, Mapping) else {}
    inputs = trace.get("inputs")
    inputs = dict(inputs) if isinstance(inputs, Mapping) else {}
    required = inputs.get("required")

    definitions = (
        ("evidence_availability", "Evidence availability", "Availability of selected canonical lower-pillar claim inputs divided by required pillars.", inputs.get("selected")),
        ("verification_availability", "Verification availability", "Verification availability: pillars with a supplied TVS verification state or band divided by required pillars.", inputs.get("verification_available")),
        ("freshness", "Current snapshot availability", "Pillars whose canonical snapshot state is CURRENT divided by required pillars. This is not a freshness-policy assessment.", inputs.get("current")),
        ("cross_pillar_completeness", "Cross-pillar completeness", "Selected canonical lower-pillar inputs divided by required pillars; this is representation/completeness, not evidence sufficiency.", inputs.get("selected")),
        ("dependency_health", "Dependency health", "Availability of a healthy, current dependency state across required pillars; this is not a confidence-quality score.", inputs.get("healthy_dependency_count")),
    )
    result: dict[str, Any] = {}
    for key, label, meaning, numerator in definitions:
        raw_ratio = dimensions.get(key)
        result[key] = {
            "key": key,
            "label": label,
            "value": raw_ratio,
            "numerator": numerator if isinstance(numerator, (int, float)) else None,
            "denominator": required if isinstance(required, (int, float)) else None,
            "meaning": meaning,
            "owner": OWNER,
            "rule_id": trace.get("rule_id"),
            "rule_version": trace.get("rule_version"),
            "status": "ESTABLISHED" if isinstance(numerator, (int, float)) and isinstance(required, (int, float)) and required > 0 else "NOT_ESTABLISHED",
        }
    return result


def _classification_dictionary(state: CanonicalTrustIntelligenceState, confidence_trace: Mapping[str, Any]) -> dict[str, Any]:
    methodology = state.methodology_version
    confidence_rule = dict(confidence_trace) if isinstance(confidence_trace, Mapping) else {}
    groups = (
        {
            "key": "institutional_state", "label": "Institutional states", "owner": OWNER,
            "rule_id": "CONSTRAINT_PRIORITY_INSTITUTIONAL_STATE_SYNTHESIS", "rule_version": STATE_SELECTION_RULE_VERSION,
            "methodology_version": methodology,
            "entries": (
                {"value": "INSUFFICIENT", "label": "Insufficient", "definition": "A required dependency is blocked or a required verification posture is insufficient.", "assignment_basis": "BLOCKING_DEPENDENCY_OR_INSUFFICIENT_PILLAR_POSTURE"},
                {"value": "LIMITED", "label": "Limited", "definition": "A stale or limited/conditional lower-pillar condition constrains institutional reliance.", "assignment_basis": "LIMITING_CONSTRAINT_OR_STALE_DEPENDENCY"},
                {"value": "DEVELOPING", "label": "Developing", "definition": "No blocking or limiting condition is present, but one or more lower-pillar states remain developing or not yet established.", "assignment_basis": "DEVELOPING_PILLAR_POSTURE"},
                {"value": "ESTABLISHED", "label": "Established", "definition": "All required lower-pillar states satisfy the canonical current and established verification condition.", "assignment_basis": "ALL_PILLARS_ESTABLISHED"},
                {"value": "SUPPORTED", "label": "Supported", "definition": "Required dependencies are current and no higher-priority limiting condition applies, but the full established condition is not met.", "assignment_basis": "SUPPORTED_CURRENT_SYNTHESIS"},
                {"value": "NOT_ESTABLISHED", "label": "Not established", "definition": "A state value or determination is not available for the evaluated scope; this is a missing-determination status, not a posture selected by the five-branch current-state rule.", "assignment_basis": "ABSENT_OR_UNAVAILABLE_CANONICAL_DETERMINATION"},
            ),
        },
        {
            "key": "confidence", "label": "Confidence classifications", "owner": OWNER,
            "rule_id": confidence_rule.get("rule_id") or "CANONICAL_TI_CONFIDENCE_SELECTION",
            "rule_version": confidence_rule.get("rule_version"), "methodology_version": methodology,
            "version_status": "CANONICAL_RULE_VERSION" if confidence_rule.get("rule_version") else "NOT_SUPPLIED",
            "entries": (
                {"value": "HIGH", "label": "High", "definition": "All required pillar postures are established, verification is available for every required pillar and all required snapshots are current.", "assignment_basis": "HIGH_CONFIDENCE_BRANCH"},
                {"value": "MODERATE", "label": "Moderate", "definition": "No insufficient pillar exists; all required dependencies are selected; at least required-minus-one snapshots are current and verification is available for at least required-minus-one pillars.", "assignment_basis": "MODERATE_CONFIDENCE_BRANCH"},
                {"value": "LIMITED", "label": "Limited", "definition": "The canonical Moderate branch conditions are not all satisfied; the failed criteria and limiting conditions are exposed in the determination trace.", "assignment_basis": "LIMITED_CONFIDENCE_FALLBACK_BRANCH"},
            ),
        },
        {
            "key": "readiness", "label": "Readiness classifications", "owner": OWNER,
            "rule_id": "CANONICAL_TI_READINESS_SELECTION", "rule_version": None,
            "version_status": "NOT_SEPARATELY_VERSIONED", "methodology_version": methodology,
            "entries": (
                {"value": "NOT_READY", "label": "Not ready", "definition": "One or more blocking dependencies or insufficient posture conditions prevent current institutional readiness.", "assignment_basis": "HARD_BLOCKER_OR_INSUFFICIENT_CURRENT_POSTURE"},
                {"value": "CONDITIONAL", "label": "Conditional", "definition": "No hard blocker is established, but material limitations or a limited/developing institutional posture constrain reliance.", "assignment_basis": "MATERIAL_LIMITATION_OR_LIMITED_OR_DEVELOPING_POSTURE"},
                {"value": "READY", "label": "Ready", "definition": "No hard blocker or material limitation is present under the current canonical readiness rule.", "assignment_basis": "NO_BLOCKING_OR_MATERIAL_LIMITATION"},
            ),
        },
        {
            "key": "stability", "label": "Stability classifications", "owner": OWNER,
            "rule_id": "CANONICAL_TI_STATE_HISTORY_COMPARISON", "rule_version": None,
            "version_status": "METHODOLOGY_GOVERNED_NO_SEPARATE_VERSION", "methodology_version": methodology,
            "entries": (
                {"value": "STABLE", "label": "Stable", "definition": "A valid chronological, methodology-comparable prior/current canonical state pair has the same categorical state.", "assignment_basis": "ESTABLISHED_COMPARABLE_PRIOR_CURRENT_PAIR_WITH_EQUAL_STATE"},
                {"value": "STATE_CHANGED", "label": "State changed", "definition": "A valid chronological, methodology-comparable prior/current canonical state pair has different categorical states; direction is not inferred.", "assignment_basis": "ESTABLISHED_COMPARABLE_PRIOR_CURRENT_PAIR_WITH_DIFFERENT_STATE"},
                {"value": "NOT_ESTABLISHED", "label": "Not established", "definition": "A required timestamp, ordering or methodology-comparability condition is not established.", "assignment_basis": "INVALID_OR_INCOMPLETE_COMPARISON_BASIS"},
                {"value": "NO_PRIOR_GOVERNED_TRUST_STATE", "label": "No prior governed state", "definition": "No prior retained canonical institutional-state observation is available.", "assignment_basis": "NO_PRIOR_RETAINED_CANONICAL_OBSERVATION"},
            ),
        },
        {
            "key": "trend", "label": "Trend classifications", "owner": OWNER,
            "rule_id": "CANONICAL_TI_CATEGORICAL_STATE_TREND", "rule_version": None,
            "version_status": "METHODOLOGY_GOVERNED_NO_SEPARATE_VERSION", "methodology_version": methodology,
            "entries": (
                {"value": "STABLE", "label": "Stable", "definition": "The comparable prior/current canonical categorical states match; no improving or deteriorating direction is implied.", "assignment_basis": "ESTABLISHED_COMPARABLE_PAIR_WITH_EQUAL_STATE"},
                {"value": "NOT_ESTABLISHED", "label": "Not established", "definition": "A comparable prior/current pair is unavailable or categorical states differ without a separately governed direction rule.", "assignment_basis": "COMPARISON_NOT_ESTABLISHED_OR_STATE_CHANGED"},
                {"value": "INSUFFICIENT_HISTORY", "label": "Insufficient history", "definition": "No prior governed state observation is available for comparison.", "assignment_basis": "NO_PRIOR_CANONICAL_STATE_OBSERVATION"},
            ),
        },
    )
    return {
        "catalog_id": "TI_INSTITUTIONAL_STATE_CLASSIFICATION_DICTIONARY",
        "catalog_version": methodology,
        "source": "CANONICAL_TI_RULES_AND_METHOD_IMPLEMENTATION",
        "owner": OWNER,
        "dimensions": groups,
        "limitations": (
            "Classification definitions describe the current canonical implementation; they do not introduce additional scoring or state assignment.",
            "Not Supplied and Not Established describe missing determination/provenance conditions and are not favourable or adverse classifications.",
        ),
    }


def _parse_timezone_aware_timestamp(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None


def _comparison_payload(state: CanonicalTrustIntelligenceState, snapshot: TICanonicalSnapshot, delta: Mapping[str, Any], temporal: Mapping[str, Any]) -> dict[str, Any]:
    # Previous state is populated only from retained canonical Temporal Trust history.
    # A diligence-delta label without an inspectable retained observation is not chronology.
    prior_state = temporal.get("prior_state")
    current_state = state.current_state
    prior_at = temporal.get("prior_generated_at")
    current_at = snapshot.generated_at
    prior_method = temporal.get("prior_methodology_version")
    current_method = state.methodology_version
    prior_timestamp_basis = str(temporal.get("prior_timestamp_basis") or "NOT_SUPPLIED").upper()
    stability = str(state.stability or "NOT_ESTABLISHED").upper()
    if stability == "NO_PRIOR_GOVERNED_TRUST_STATE" or not prior_state:
        status = "NO_PRIOR_GOVERNED_TRUST_STATE"
        delta_state = "NO_PRIOR_GOVERNED_TRUST_STATE"
        changed = None
        limitations = ("No prior retained canonical TI state observation is available.",)
    else:
        prior_time = _parse_timezone_aware_timestamp(prior_at)
        current_time = _parse_timezone_aware_timestamp(current_at)
        canonical_timestamp_basis = prior_timestamp_basis in {
            "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
            "CANONICAL_TI_SNAPSHOT_GENERATED_AT",
            "CANONICAL_TI_SNAPSHOT_TIME",
        }
        if (
            stability in {"STABLE", "STATE_CHANGED"}
            and prior_time is not None
            and current_time is not None
            and current_time > prior_time
            and canonical_timestamp_basis
            and prior_method
            and str(prior_method) == str(current_method)
        ):
            status = "ESTABLISHED"
            changed = stability == "STATE_CHANGED"
            delta_state = "STATE_CHANGED" if changed else "NO_STATE_CHANGE_OBSERVED"
            limitations = ()
        else:
            status = "NOT_ESTABLISHED"
            delta_state = "NOT_ESTABLISHED"
            changed = None
            limitations = ("The prior/current state pair lacks a timezone-aware, strictly ordered canonical snapshot timestamp or matching methodology basis.",)
    return {
        "comparison_status": status,
        "state": delta_state,
        "changed": changed,
        "previous_state": prior_state,
        "current_state": current_state,
        "previous_observed_at": prior_at,
        "current_observed_at": current_at,
        "previous_timestamp_basis": prior_timestamp_basis if prior_at is not None else "NOT_SUPPLIED",
        "current_timestamp_basis": "CANONICAL_TI_SNAPSHOT_GENERATED_AT" if current_at is not None else "NOT_SUPPLIED",
        "previous_methodology_version": prior_method,
        "current_methodology_version": current_method,
        "basis": "CHRONOLOGICALLY_ORDERED_CANONICAL_TI_STATE_OBSERVATIONS",
        "limitations": limitations,
        "history_observation_count": temporal.get("history_observation_count"),
        "history_source": temporal.get("history_source") or "TEMPORAL_TRUST_TI_STATE_OBSERVED",
        "previous_state_reference": temporal.get("prior_state_id"),
        "previous_ledger_recorded_at": temporal.get("prior_ledger_recorded_at"),
    }


def _readiness_context(state: CanonicalTrustIntelligenceState, snapshot: TICanonicalSnapshot, pillars: tuple[dict[str, Any], ...]) -> dict[str, Any]:
    readiness = state.readiness
    blockers = tuple(readiness.blockers)
    limitations = tuple(readiness.limitations)
    blocking_pillars = tuple(
        item["pillar"] for item in pillars
        if str(item.get("snapshot_state") or "").upper() in {"MISSING", "PROJECTION_ERROR", "UNRESOLVED"}
        or str(item.get("posture") or "").upper() == "INSUFFICIENT"
    )
    limiting_pillars = tuple(
        item["pillar"] for item in pillars
        if str(item.get("snapshot_state") or "").upper() == "STALE"
        or str(item.get("posture") or "").upper() == "LIMITED"
    )
    return {
        "state": readiness.state,
        "basis": tuple(readiness.basis),
        "blockers": blockers,
        "limitations": limitations,
        "purpose_status": None,
        "purpose_status_basis": "NOT_SUPPLIED_BY_CANONICAL_TI_READINESS_CONTRACT",
        "rule": {
            "rule_id": "CANONICAL_TI_READINESS_SELECTION",
            "rule_version": None,
            "version_status": "NOT_SEPARATELY_VERSIONED",
            "methodology_version": state.methodology_version,
            "owner": OWNER,
        },
        "inputs": {
            "current_institutional_state": state.current_state,
            "required_pillar_count": len(TRUST_INTELLIGENCE_PILLARS),
            "hard_blocker_count": len(blockers),
            "material_limitation_count": len(limitations),
            "blocking_pillars": blocking_pillars,
            "limiting_pillars": limiting_pillars,
            "snapshot_contract_version": snapshot.snapshot_contract_version,
        },
        "interpretation": (
            "NOT_READY is selected when a canonical blocker or insufficient posture is present; CONDITIONAL is selected when no blocker is present but a material limitation or limited/developing posture remains; READY requires no blocker or material limitation."
        ),
    }


def project(
    state: CanonicalTrustIntelligenceState,
    snapshot: TICanonicalSnapshot,
    *,
    monitoring_graph: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    delta = _delta_payload(state.diligence_delta)
    temporal = dict(snapshot.temporal_context or {})
    prior_state = temporal.get("prior_state")
    state_basis = tuple(state.decision_context.state_basis or ())
    drivers = tuple(state.decision_context.primary_drivers or state.drivers or ())
    limitations = tuple(state.limitations or ())
    pillars = _pillar_payload(state)
    determination = state.state_determination
    confidence_dimensions = dict(state.confidence_dimensions)
    confidence_trace = confidence_dimensions.get("_determination_trace")
    confidence_trace = dict(confidence_trace) if isinstance(confidence_trace, Mapping) else {}
    confidence_dimensions.pop("_determination_trace", None)
    comparison = _comparison_payload(state, snapshot, delta, temporal)
    readiness = _readiness_context(state, snapshot, pillars)
    contextual_reasons = tuple(state.contextual_reconsideration_reasons or ())
    formal_temporal = {
        "owner": "TEMPORAL_TRUST",
        "evaluation_status": temporal.get("evaluation_status") or "NOT_ESTABLISHED",
        "revalidation_status": temporal.get("revalidation_status") or temporal.get("revalidation_state") or temporal.get("trigger_state") or state.revalidation_trigger_state,
        "revalidation_required": temporal.get("revalidation_required"),
        "revalidation_required_supplied": bool(temporal.get("revalidation_required_supplied")),
        "last_event_id": temporal.get("last_event_id"),
        "affected_pillars": tuple(temporal.get("affected_pillars") or ()),
        "open_request_count": temporal.get("open_request_count"),
        "reasons": tuple(temporal.get("reasons") or ()),
        "basis": temporal.get("monitoring_basis") or "NO_TEMPORAL_TRUST_EVALUATION_SUPPLIED",
    }
    source_refs = tuple(
        {
            "pillar": item.get("pillar"),
            "claim_id": item.get("claim_id"),
            "version_number": item.get("version_number"),
            "snapshot_id": item.get("snapshot_id"),
            "certificate_id": item.get("certificate_id"),
            "verification_owner": "TVS",
            "state_constraint_type": (
                "STALE_DEPENDENCY" if str(item.get("snapshot_state") or "").upper() == "STALE"
                else "INSUFFICIENT_VERIFICATION" if str(item.get("posture") or "").upper() == "INSUFFICIENT"
                else "LIMITED_VERIFICATION"
            ),
            "verification_state": item.get("verification_state"),
            "verification_band": item.get("verification_band"),
        }
        for item in pillars
        if str(item.get("posture") or "").upper() in {"LIMITED", "INSUFFICIENT"}
        or str(item.get("snapshot_state") or "").upper() == "STALE"
    )
    provenance_manifest = {
        "workspace_id": snapshot.workspace_id,
        "claim_id": snapshot.claim_id,
        "version_number": snapshot.version_number,
        "state_id": snapshot.state_id,
        "snapshot_contract_version": snapshot.snapshot_contract_version,
        "projection_version": "NOT_SEPARATELY_VERSIONED",
        "generated_at": snapshot.generated_at,
        "timestamp_basis": "CANONICAL_TI_SNAPSHOT_GENERATED_AT" if snapshot.generated_at is not None else "NOT_SUPPLIED",
        "methodology_version": state.methodology_version,
        "basis": snapshot.basis,
        "owners": {
            "institutional_state": OWNER,
            "claim_identity_and_lifecycle": "CLAIM_OPERATIONS_UCS",
            "verification": "TVS",
            "analytics": "DAS",
            "performance": "TPS",
            "temporal_events_and_revalidation": "TEMPORAL_TRUST",
        },
        "limiting_source_references": source_refs,
    }
    input_pillar_states = tuple(
        {
            "pillar": item.get("pillar"),
            "claim_id": item.get("claim_id"),
            "version_number": item.get("version_number"),
            "snapshot_id": item.get("snapshot_id"),
            "snapshot_state": item.get("snapshot_state"),
            "posture": item.get("posture"),
            "verification_state": item.get("verification_state"),
            "verification_band": item.get("verification_band"),
            "dependency_health": item.get("dependency_health"),
            "certificate_id": item.get("certificate_id"),
            "verification_owner": "TVS",
            "analytics_owner": "DAS",
            "performance_owner": "TPS",
            "temporal_owner": "TEMPORAL_TRUST",
        }
        for item in pillars
    )
    return {
        "subdomain_id": SUBDOMAIN_ID,
        "subdomain": SUBDOMAIN_NAME,
        "owner": OWNER,
        "workspace_id": snapshot.workspace_id,
        "claim_id": snapshot.claim_id,
        "version_number": snapshot.version_number,
        "generated_at": snapshot.generated_at,
        "state_id": snapshot.state_id,
        "current_state": state.current_state,
        "confidence": state.confidence,
        "readiness": state.readiness.state,
        "readiness_context": readiness,
        "stability": state.stability,
        "trend": state.trend,
        "historical_state": state.historical_state,
        "previous_state": prior_state,
        "state_basis": state_basis,
        "state_determination": {
            "rule_version": determination.rule_version,
            "rule_name": determination.rule_name,
            "rule_code": determination.rule_code,
            "selected_state": determination.selected_state,
            "priority_order": determination.priority_order,
            "blocking_pillars": determination.blocking_pillars,
            "limiting_pillars": determination.limiting_pillars,
            "stale_pillars": determination.stale_pillars,
            "developing_pillars": determination.developing_pillars,
            "established_pillars": determination.established_pillars,
            "supported_pillars": determination.supported_pillars,
            "evaluated_pillar_count": determination.evaluated_pillar_count,
            "current_dependency_count": determination.current_dependency_count,
            "selection_basis": determination.selection_basis,
            "interpretation": determination.interpretation,
            "input_pillar_states": input_pillar_states,
        },
        "primary_drivers": drivers,
        "confidence_dimensions": confidence_dimensions,
        "confidence_dimension_details": _confidence_dimension_details(state),
        "confidence_determination": confidence_trace,
        "classification_dictionary": _classification_dictionary(state, confidence_trace),
        "coverage": dict(state.coverage),
        "dependency_health": dict(state.dependency_health),
        "pillar_states": pillars,
        "diligence_delta": delta,
        "state_transition": comparison,
        "institutional_monitoring_graph": dict(monitoring_graph or {}),
        "monitoring_history_manifest": dict((monitoring_graph or {}).get("history_manifest") or {}),
        "state_history_context": {
            "observation_count": temporal.get("history_observation_count"),
            "source": temporal.get("history_source") or "TEMPORAL_TRUST_TI_STATE_OBSERVED",
            "prior_observed_at": temporal.get("prior_generated_at"),
            "prior_timestamp_basis": temporal.get("prior_timestamp_basis") or "NOT_SUPPLIED",
            "prior_state_reference": temporal.get("prior_state_id"),
            "prior_ledger_recorded_at": temporal.get("prior_ledger_recorded_at"),
            "current_observed_at": snapshot.generated_at,
            "current_timestamp_basis": "CANONICAL_TI_SNAPSHOT_GENERATED_AT" if snapshot.generated_at is not None else "NOT_SUPPLIED",
            "comparison_status": comparison["comparison_status"],
            "limitations": comparison["limitations"],
        },
        "revalidation_state": state.revalidation_trigger_state,
        "revalidation_triggers": tuple(state.revalidation_triggers),
        "revalidation_reasons": contextual_reasons,
        "contextual_reconsideration_reasons": contextual_reasons,
        "formal_temporal_revalidation": formal_temporal,
        "affected_pillars": tuple(state.decision_context.affected_pillars),
        "temporal_context": temporal,
        "provenance_manifest": provenance_manifest,
        "institutional_use": "INSTITUTIONAL_REVIEW_CONTEXT",
        "supported_uses": ("INSTITUTIONAL_REVIEW", "DUE_DILIGENCE_CONTEXT"),
        "unsupported_uses": ("INVESTMENT_RECOMMENDATION", "MANAGER_RANKING", "UNIVERSAL_NUMERIC_TRUST_SCORING"),
        "reliance_state": state.readiness.state,
        "reliance_basis": tuple(state.readiness.basis),
        "investment_recommendation": False,
        "universal_numeric_trust_score": False,
        "methodology_version": state.methodology_version,
        "snapshot_contract_version": snapshot.snapshot_contract_version,
        "basis": "CANONICAL_TI_STATE_SYNTHESIS",
        "limitations": limitations,
    }
