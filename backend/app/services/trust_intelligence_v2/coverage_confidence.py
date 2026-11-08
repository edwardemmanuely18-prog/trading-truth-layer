from __future__ import annotations

import re
from collections import Counter
from typing import Any, Mapping, Sequence

from .models import CanonicalTrustIntelligenceState, TICanonicalSnapshot
from .profiles import TRUST_INTELLIGENCE_PILLARS

SUBDOMAIN_ID = "TI-04"
SUBDOMAIN_NAME = "Coverage, Confidence & Institutional Readiness"
OWNER = "TRUST_INTELLIGENCE"
METHODOLOGY = "INSTITUTIONAL_COVERAGE_CONFIDENCE_READINESS"
PROJECTION_VERSION = "TI04-PROJECTION-1.3"

_CONFIDENCE_DIMENSIONS: tuple[tuple[str, str, str], ...] = (
    ("evidence_availability", "Evidence availability", "CLAIM_OPERATIONS"),
    ("verification_availability", "Verification availability", "TVS"),
    ("freshness", "Freshness", "CLAIM_OPERATIONS_UCS"),
    ("cross_pillar_completeness", "Cross-pillar completeness", "TRUST_INTELLIGENCE"),
    ("dependency_health", "Dependency health", "TRUST_INTELLIGENCE"),
)
_COVERAGE_STATES = ("CURRENT", "STALE", "MISSING", "UNAVAILABLE", "UNRESOLVED", "PROJECTION_ERROR", "NOT_ESTABLISHED")


def _unique(values: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in values:
        value = str(raw).strip()
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return tuple(result)


def _count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    if isinstance(value, float) and value >= 0 and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _ratio(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if 0 <= number <= 1 else None


def _percent(value: Any) -> int | None:
    ratio = _ratio(value)
    return round(ratio * 100) if ratio is not None else None


def _availability_status(value: Any) -> str:
    ratio = _ratio(value)
    if ratio is None:
        return "NOT_ESTABLISHED"
    if ratio >= 0.999:
        return "COMPLETE"
    if ratio >= 0.75:
        return "STRONG"
    if ratio >= 0.5:
        return "WATCH"
    return "LIMITED"


def _text(value: Any) -> str:
    return str(value or "").strip().upper().replace("-", "_").replace(" ", "_")


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _as_tuple(value: Any) -> tuple[Any, ...]:
    return tuple(value) if isinstance(value, (list, tuple)) else ()


def _verification_condition(pillar: Any) -> str:
    verification_state = _text(getattr(pillar, "verification_state", None))
    verification_band = _text(getattr(pillar, "verification_band", None))
    limitations = " ".join(str(item) for item in getattr(pillar, "limitations", ()) or ()).upper()
    combined = f"{verification_state} {verification_band} {limitations}"
    if any(token in combined for token in ("LIMITED", "CONDITIONAL")):
        return "LIMITED"
    if any(token in combined for token in ("MISSING", "UNAVAILABLE", "UNRESOLVED", "INSUFFICIENT", "BLOCKED")):
        return "INSUFFICIENT"
    if verification_state in {"", "NOT_REPORTED", "UNKNOWN"} and verification_band in {"", "NOT_REPORTED", "UNKNOWN"}:
        return "NOT_ESTABLISHED"
    return "COMPLETE"


def _verification_condition_detail(condition: str) -> str:
    if condition == "LIMITED":
        return "The authoritative verification context is present, but its canonical condition is limited or conditional."
    if condition == "INSUFFICIENT":
        return "The canonical verification context is insufficient for unrestricted reliance."
    if condition == "NOT_ESTABLISHED":
        return "A canonical verification state or band is not established in this projection."
    return "Canonical verification context is present without a recorded limitation."


def _coverage_state(pillar: Any) -> str:
    snapshot_state = _text(getattr(pillar, "snapshot_state", "UNRESOLVED"))
    if snapshot_state == "CURRENT":
        return "COMPLETE"
    if snapshot_state in set(_COVERAGE_STATES):
        return snapshot_state
    return "NOT_ESTABLISHED"


def _coverage_constraint(pillar: Any) -> str | None:
    snapshot_state = _text(getattr(pillar, "snapshot_state", "UNRESOLVED"))
    if snapshot_state != "CURRENT":
        return f"Required pillar projection is {snapshot_state.lower().replace('_', ' ')}."
    return None


def _humanize_limitation(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    raw = re.sub(
        r"\s*\(\s*LIMITED(?:[_\s]+)OR(?:[_\s]+)CONDITIONAL\s*\)",
        "",
        raw,
        flags=re.IGNORECASE,
    ).strip()
    if raw.upper().replace(" ", "_").rstrip(".") == "LIMITED_OR_CONDITIONAL":
        return "Verification posture is limited or conditional."
    return raw.replace("_", " ")


def _pillar_coverage_rows(state: CanonicalTrustIntelligenceState) -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    for pillar in state.pillar_states:
        provenance = dict(getattr(pillar, "provenance", {}) or {})
        intelligence = _mapping(getattr(pillar, "intelligence", {}) or {})
        freshness = _mapping(intelligence.get("freshness"))
        freshness_policy = _mapping(freshness.get("policy"))
        if not freshness_policy:
            # Legacy/alternate canonical producers may carry the policy directly
            # in provenance. Preserve it only when it is a structured mapping.
            freshness_policy = _mapping(provenance.get("freshness_policy"))
        freshness_mode = str(
            freshness_policy.get("freshness_mode") or freshness_policy.get("policy_mode") or ""
        ).strip().upper()
        freshness_basis = str(
            freshness_policy.get("freshness_basis") or freshness_policy.get("policy_basis") or ""
        ).strip().upper()
        meaningful_freshness_mode = freshness_mode not in {
            "", "UNSPECIFIED", "NOT_ESTABLISHED", "NOT_SUPPLIED", "UNKNOWN", "NONE",
        }
        meaningful_freshness_basis = freshness_basis not in {
            "", "UNSPECIFIED", "NOT_ESTABLISHED", "NOT_SUPPLIED", "UNKNOWN", "NONE",
        }
        # Ignore model defaults (for example adaptive_monitoring=True). A policy
        # is established only when Claim Operations supplies a meaningful mode
        # and a basis or operative freshness/revalidation term.
        policy_supplied = bool(
            meaningful_freshness_mode
            and (
                meaningful_freshness_basis
                or freshness_policy.get("expected_freshness_seconds") is not None
                or freshness_policy.get("evidence_age_limit_seconds") is not None
                or bool(freshness_policy.get("stale_policy"))
                or bool(freshness_policy.get("event_triggers"))
                or bool(freshness_policy.get("review_conditions"))
                or bool(freshness_policy.get("revalidation_scope"))
            )
        )
        policy_status = "ESTABLISHED" if policy_supplied else "NOT_ESTABLISHED"
        snapshot_state = _text(getattr(pillar, "snapshot_state", "UNRESOLVED"))
        constraint = _coverage_constraint(pillar)
        selected = pillar.claim_id is not None
        coverage_issue_list = [constraint] if constraint else []
        if not selected:
            coverage_issue_list.append("Required lower-pillar dependency is not selected in the current canonical population.")
        coverage_issues = tuple(coverage_issue_list)
        verification_condition = _verification_condition(pillar)
        rows.append(
            {
                "pillar": pillar.pillar,
                "requirement_id": provenance.get("requirement_id") or provenance.get("dependency_key"),
                "requirement_label": provenance.get("requirement_label") or f"{pillar.pillar} dependency projection",
                "claim_id": pillar.claim_id,
                "version_number": pillar.version_number,
                "evidence_posture": dict(_mapping(_mapping(getattr(pillar, "intelligence", {}) or {}).get("evidence"))),
                "selected": selected,
                "selection_state": "SELECTED" if selected else "NOT_SELECTED",
                "snapshot_id": pillar.snapshot_id,
                "certificate_id": pillar.certificate_id,
                "snapshot_state": snapshot_state,
                "coverage_state": _coverage_state(pillar),
                # Snapshot currency and source freshness-policy evaluation are
                # separate dimensions. TIPillarState.freshness_state is currently
                # derived from snapshot_state by the resolver, so it is not a
                # source-owned freshness determination and is not exported here.
                "snapshot_currency_state": snapshot_state,
                "freshness_state": "NOT_ESTABLISHED",
                "freshness_policy_status": policy_status,
                "freshness_policy_owner": freshness.get("policy_owner") or "CLAIM_OPERATIONS / UCS",
                "freshness_policy_source": freshness.get("policy_source") or ("VERSIONED_CLAIM_INTELLIGENCE_PROFILE" if policy_supplied else "NOT_SUPPLIED"),
                "freshness_policy_evaluation_status": "NOT_PERFORMED",
                "freshness_policy_evaluation_authority": freshness.get("evaluation_authority") or "CLAIM_OPERATIONS / UCS",
                "coverage_exception": bool(coverage_issues),
                "constraint": constraint,
                "coverage_issues": coverage_issues,
                "verification_state": pillar.verification_state,
                "verification_band": pillar.verification_band,
                "verification_condition": verification_condition,
                "verification_condition_detail": _verification_condition_detail(verification_condition),
                "dependency_state": pillar.dependency_state,
                "dependency_health": pillar.dependency_health,
                "analytics_state": pillar.analytics_state,
                "analytics_materialized": pillar.analytics_materialized,
                "posture": pillar.pillar_posture,
                "snapshot_generated_at": pillar.snapshot_generated_at,
                "snapshot_timestamp_basis": "CANONICAL_UCS_SNAPSHOT_GENERATED_AT" if pillar.snapshot_generated_at is not None else "NOT_SUPPLIED",
                # Do not relabel TVS verified_at as a generic source-observed time.
                "source_observed_at": provenance.get("source_observed_at") or provenance.get("source_observation_at"),
                "source_observation_timestamp_basis": provenance.get("source_observation_timestamp_basis") or ("NOT_SUPPLIED" if not (provenance.get("source_observed_at") or provenance.get("source_observation_at")) else "SOURCE_REPORTED_AT"),
                "verification_verified_at": pillar.verified_at,
                "verification_timestamp_basis": "TVS_VERIFIED_AT" if pillar.verified_at is not None else "NOT_SUPPLIED",
                "last_successful_refresh": provenance.get("last_successful_refresh"),
                "freshness_policy": dict(freshness_policy) if freshness_policy else None,
                "source_system": provenance.get("source_system") or pillar.source,
                "source_reference": provenance.get("source_reference") or pillar.snapshot_id,
                "first_observed_at": provenance.get("first_observed_at"),
                "last_observed_at": provenance.get("last_observed_at") or pillar.snapshot_generated_at,
                "resolution_state": provenance.get("resolution_state"),
                "next_transition": provenance.get("next_transition"),
                "affected_scope": provenance.get("affected_scope"),
                "limitations": tuple(
                    item for item in (_humanize_limitation(value) for value in (pillar.limitations or ())) if item
                ),
                "provenance": provenance,
            }
        )
    return tuple(rows)


def _coverage_exceptions(
    rows: Sequence[Mapping[str, Any]],
    required: int | None,
) -> tuple[dict[str, Any], ...]:
    exceptions: list[dict[str, Any]] = []
    for row in rows:
        issues = tuple(row.get("coverage_issues") or ())
        if not issues:
            continue
        snapshot_state = _text(row.get("snapshot_state")) or "UNRESOLVED"
        provenance = _mapping(row.get("provenance"))
        exceptions.append(
            {
                "requirement_id": row.get("requirement_id"),
                "requirement": row.get("requirement_label"),
                "pillar": row.get("pillar"),
                "state": snapshot_state,
                "issues": issues,
                "severity": "MATERIAL"
                if snapshot_state in {"MISSING", "UNAVAILABLE", "PROJECTION_ERROR", "UNRESOLVED"}
                else "WATCH",
                "affected_count": 1,
                "source_system": row.get("source_system"),
                "source_reference": row.get("source_reference"),
                "snapshot_id": row.get("snapshot_id"),
                "claim_id": row.get("claim_id"),
                "version_number": row.get("version_number"),
                "first_observed_at": row.get("first_observed_at") or provenance.get("first_observed_at"),
                "last_observed_at": row.get("last_observed_at"),
                "resolution_state": row.get("resolution_state"),
                "next_transition": row.get("next_transition"),
                "affected_scope": row.get("affected_scope"),
                "authority": provenance.get("owner") or "CLAIM_OPERATIONS / UCS",
            }
        )
    represented = len(rows)
    if required is not None and represented < required:
        missing_count = required - represented
        exceptions.append(
            {
                "requirement_id": None,
                "requirement": "Required dependency records not represented in the current TI projection",
                "pillar": None,
                "state": "NOT_REPRESENTED",
                "issues": (f"{missing_count} of {required} required dependency records are not represented in the materialized pillar population.",),
                "severity": "MATERIAL",
                "affected_count": missing_count,
                "source_system": "TRUST_INTELLIGENCE / CLAIM_OPERATIONS",
                "source_reference": None,
                "snapshot_id": None,
                "claim_id": None,
                "version_number": None,
                "first_observed_at": None,
                "last_observed_at": None,
                "resolution_state": None,
                "next_transition": None,
                "affected_scope": f"{missing_count} unrepresented required lower-pillar dependencies",
                "authority": "TRUST_INTELLIGENCE",
            }
        )
    return tuple(exceptions)


def _confidence_source_label(owner: str) -> str:
    return {
        "CLAIM_OPERATIONS": "Claim Operations",
        "TVS": "TVS",
        "CLAIM_OPERATIONS_UCS": "Claim Operations / UCS",
        "TRUST_INTELLIGENCE": "Trust Intelligence",
    }.get(owner, owner.replace("_", " ").title())


def _confidence_dimension_implication(key: str, condition: str) -> str:
    if key == "verification_availability" and condition == "LIMITED":
        return "Verification output is available, but its authoritative condition constrains basis dependability."
    if key == "dependency_health" and condition == "LIMITED":
        return "A canonical dependency condition limits reliance despite the represented dependency set."
    if condition in {"LIMITED", "WATCH", "INSUFFICIENT", "NOT_ESTABLISHED"}:
        return "This dimension constrains confidence until its canonical condition changes or is established."
    return "No material constraint is recorded for this dimension in the current projection."


def _confidence_determination(
    *,
    state: CanonicalTrustIntelligenceState,
    dimensions: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    trace = _mapping(state.confidence_dimensions.get("_determination_trace"))
    strengths = tuple(trace.get("positive_conditions") or ())
    constraints = tuple(trace.get("constraining_conditions") or ())
    constrained_pillars = tuple(
        str(pillar.pillar)
        for pillar in state.pillar_states
        if _verification_condition(pillar) in {"LIMITED", "INSUFFICIENT", "NOT_ESTABLISHED"}
        or pillar.dependency_health == "CURRENT_LIMITED"
    )
    trace_status = "ESTABLISHED" if trace.get("rule_id") and trace.get("selected_branch") else "NOT_ESTABLISHED"
    return {
        "classification": state.confidence,
        "basis": "Canonical five-dimension assessment; availability and condition are distinct, and no numerical composite score is calculated.",
        "trace_status": trace_status,
        "rule_id": trace.get("rule_id"),
        "rule_version": trace.get("rule_version"),
        "selected_branch": trace.get("selected_branch"),
        "inputs": dict(_mapping(trace.get("inputs"))),
        "branch_criteria": tuple(_as_tuple(trace.get("branch_criteria"))),
        "strengths": strengths,
        "constraints": constraints,
        "binding_conditions": tuple(trace.get("binding_conditions") or ()),
        "qualifying_change": trace.get("qualifying_change"),
        "qualifying_change_status": trace.get("qualifying_change_status") or "NOT_ESTABLISHED",
        "constrained_pillars": _unique(constrained_pillars),
        "interpretation": trace.get("interpretation") or (
            "The canonical confidence classification is present, but its rule-level determination trace is not included in this materialized projection."
        ),
        "source_owner": trace.get("owner") or OWNER,
    }


def _revalidation_result(state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
    raw_state = _text(state.revalidation_trigger_state)
    supplied_triggers = tuple(str(item).strip() for item in state.revalidation_triggers if str(item).strip())
    if raw_state in {"NOT_REQUIRED", "NO_MATERIAL_TRIGGER_OBSERVED"}:
        status = "NOT_REQUIRED"
        required: bool | None = False
        triggers = ()
    elif raw_state == "REVIEW_RECOMMENDED":
        status = "REVIEW_RECOMMENDED"
        required = None
        triggers = supplied_triggers
    elif raw_state in {"REVALIDATION_REQUIRED", "REVALIDATION_TRIGGERED", "REQUIRED", "TRIGGERED"}:
        status = "REQUIRED"
        required = True
        triggers = supplied_triggers
    else:
        # Candidate events or pillar limitations are not, on their own, a
        # Temporal Trust decision. Preserve the unknown state instead of deriving
        # Required / Not required from the presence or absence of local triggers.
        status = "NOT_ESTABLISHED"
        required = None
        triggers = ()
    return {
        "status": status,
        "state": status,
        "required": required,
        "owner": "TEMPORAL_TRUST",
        "trigger_state": state.revalidation_trigger_state,
        "trigger_count": len(triggers),
        "triggers": triggers,
        "candidate_trigger_observation_count": len(supplied_triggers) if status == "NOT_ESTABLISHED" else 0,
        "basis": "CANONICAL_TEMPORAL_TRUST_TRIGGER_STATE",
    }


def _temporal_references_for_pillar(
    *,
    pillar: Any,
    observations: Sequence[Mapping[str, Any]],
    temporal_context: Mapping[str, Any],
) -> dict[str, Any]:
    """Return only Temporal Trust events/requests whose supplied scope matches a pillar.

    Event identity, effective time and affected scope are copied only from
    retained Temporal Trust records. Contextual reconsideration strings are not
    promoted to event references or formal trigger determinations.
    """
    pillar_key = _text(getattr(pillar, "pillar", None))
    claim_id = getattr(pillar, "claim_id", None)
    matching_events: list[dict[str, Any]] = []
    for event in observations:
        affected_pillars = {_text(value) for value in _as_tuple(event.get("affected_pillars"))}
        affected_claim_ids = {_count(value) for value in _as_tuple(event.get("affected_claim_ids"))}
        scope_match = bool(
            pillar_key in affected_pillars
            or (claim_id is not None and claim_id in affected_claim_ids)
        )
        if not scope_match:
            continue
        event_id = event.get("event_id") or event.get("observation_id")
        matching_events.append({
            "event_id": event_id,
            "source_reference": event.get("source_reference"),
            "event_type": event.get("event_type"),
            "materiality": event.get("materiality"),
            "effective_at": event.get("effective_at"),
            "observed_at": event.get("observed_at"),
            "affected_pillars": tuple(event.get("affected_pillars") or ()),
            "affected_claim_ids": tuple(event.get("affected_claim_ids") or ()),
            "scope_match": "EXACT_PILLAR_OR_CLAIM_ID",
            "owner": "TEMPORAL_TRUST",
        })

    matching_requests: list[dict[str, Any]] = []
    for request in _as_tuple(temporal_context.get("open_requests")):
        if not isinstance(request, Mapping):
            continue
        request_metadata = _mapping(request.get("metadata"))
        request_pillars = {_text(value) for value in _as_tuple(request_metadata.get("affected_pillars") or request.get("affected_pillars"))}
        request_claim_ids = {_count(value) for value in _as_tuple(request_metadata.get("affected_claim_ids") or request.get("affected_claim_ids"))}
        if pillar_key not in request_pillars and not (claim_id is not None and claim_id in request_claim_ids):
            continue
        request_id = request.get("request_id") or request.get("id")
        matching_requests.append({
            "request_id": request_id,
            "source_reference": request.get("source_reference") or request_metadata.get("source_reference"),
            "status": request.get("status"),
            "scope": request.get("scope") or request_metadata.get("minimum_scope"),
            "affected_pillars": tuple(request_pillars),
            "affected_claim_ids": tuple(request_claim_ids),
            "scope_match": "EXACT_PILLAR_OR_CLAIM_ID",
            "owner": "TEMPORAL_TRUST",
        })

    event_ids = _unique(tuple(str(item.get("event_id")) for item in matching_events if item.get("event_id")))
    request_ids = _unique(tuple(str(item.get("request_id")) for item in matching_requests if item.get("request_id")))
    missing_fields: list[str] = []
    if not event_ids and not request_ids:
        missing_fields.append("scope_matched_temporal_event_or_request_reference")
    if not matching_events and not matching_requests:
        missing_fields.append("scope_matched_temporal_affected_scope")
    return {
        "owner": "TEMPORAL_TRUST",
        "scope_match_status": "ESTABLISHED" if matching_events or matching_requests else "NOT_ESTABLISHED",
        "event_references": tuple(matching_events),
        "request_references": tuple(matching_requests),
        "event_ids": event_ids,
        "request_ids": request_ids,
        "missing_fields": tuple(missing_fields),
        "formal_revalidation_status": temporal_context.get("revalidation_status") or temporal_context.get("revalidation_state") or temporal_context.get("trigger_state") or "NOT_ESTABLISHED",
    }


def _reliance_purpose_entry(
    key: str,
    label: str,
    supplied: Mapping[str, Any],
) -> dict[str, Any]:
    raw = supplied.get(key)
    status = "NOT_ESTABLISHED"
    basis = None
    limitation = None
    transition = None
    authority = None
    if isinstance(raw, Mapping):
        normalized = _text(raw.get("status"))
        if normalized in {"SUPPORTED", "CONDITIONAL", "NOT_SUPPORTED", "NOT_ESTABLISHED"}:
            status = normalized
        basis = raw.get("basis")
        limitation = raw.get("limitation")
        transition = raw.get("required_transition")
        authority = raw.get("authority")
    elif isinstance(raw, bool):
        status = "SUPPORTED" if raw else "NOT_SUPPORTED"
    elif isinstance(raw, str) and _text(raw) in {"SUPPORTED", "CONDITIONAL", "NOT_SUPPORTED", "NOT_ESTABLISHED"}:
        status = _text(raw)
    if key in {"investment_recommendation", "allocation_instruction"} and raw is None:
        limitation = "This TI surface does not establish investment recommendations or allocation instructions."
        authority = "PLATFORM_SCOPE_BOUNDARY"
    return {
        "purpose": key,
        "label": label,
        "status": status,
        "basis": basis,
        "limitation": limitation,
        "required_transition": transition,
        "authority": authority or ("CANONICAL_RELIANCE_CONTEXT" if raw is not None else None),
    }


def _constraint_chain(
    *,
    state: CanonicalTrustIntelligenceState,
    revalidation: Mapping[str, Any],
    metadata: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], ...]:
    chain: list[dict[str, Any]] = []
    metadata = _mapping(metadata)
    temporal_context = _mapping(metadata.get("temporal_context"))
    temporal_triggers = tuple(revalidation.get("triggers") or ())
    for pillar in state.pillar_states:
        verification_condition = _verification_condition(pillar)
        verification_limited = verification_condition in {"LIMITED", "INSUFFICIENT"}
        dependency_limited = _text(pillar.dependency_health) in {"CURRENT_LIMITED", "LIMITED"}
        if not verification_limited and not dependency_limited:
            continue
        constraints: list[str] = []
        confidence_dimensions: list[str] = []
        source_systems: list[str] = []
        if verification_limited:
            constraints.append(_verification_condition_detail(verification_condition))
            confidence_dimensions.append("Verification availability")
            source_systems.append("TVS")
        if dependency_limited:
            constraints.append("The canonical dependency health state is limited.")
            confidence_dimensions.append("Dependency health")
            source_systems.append("TRUST_INTELLIGENCE")
        provenance = dict(getattr(pillar, "provenance", {}) or {})
        source_refs = tuple(
            value for value in (pillar.snapshot_id, pillar.certificate_id) if value
        )
        temporal_references = _temporal_references_for_pillar(
            pillar=pillar,
            observations=state.observations,
            temporal_context=temporal_context,
        )
        if temporal_triggers:
            transition = "; ".join(temporal_triggers)
            transition_status = "ESTABLISHED_FROM_TEMPORAL_TRUST"
        else:
            transition = "The exact qualifying observation and affected scope are not established in this TI projection."
            transition_status = "NOT_ESTABLISHED"
        chain.append(
            {
                "pillar": pillar.pillar,
                "origin": {
                    "claim_id": pillar.claim_id,
                    "version_number": pillar.version_number,
                    "snapshot_id": pillar.snapshot_id,
                    "certificate_id": pillar.certificate_id,
                    "source_systems": _unique(source_systems),
                    "source_references": source_refs,
                    "observed_at": pillar.verified_at if verification_limited else pillar.snapshot_generated_at,
                    "snapshot_generated_at": pillar.snapshot_generated_at,
                    "affected_scope": provenance.get("affected_scope"),
                    "basis": "CANONICAL_TI_PILLAR_STATE",
                },
                "observation_classification": "DIRECT_CANONICAL_PILLAR_STATE",
                "observed_condition": {
                    "verification_condition": verification_condition,
                    "verification_state": pillar.verification_state,
                    "verification_band": pillar.verification_band,
                    "dependency_health": pillar.dependency_health,
                },
                "constraint": " ".join(constraints),
                "confidence_dimensions": tuple(confidence_dimensions),
                "confidence_effect": (
                    f"Constrains the canonical confidence dimensions: {', '.join(confidence_dimensions)}."
                ),
                "readiness_effect": (
                    "The current readiness state remains subject to this limitation."
                    if state.readiness.state != "READY"
                    else "The canonical readiness projection does not establish an additional restriction from this condition."
                ),
                "readiness_state": state.readiness.state,
                "required_transition": transition,
                "required_transition_status": transition_status,
                "revalidation_status": revalidation.get("status", "NOT_ESTABLISHED"),
                "revalidation_owner": "TEMPORAL_TRUST",
                "temporal_context": temporal_references,
                "contextual_reconsideration": {
                    "status": "CONTEXT_SUPPLIED" if state.contextual_reconsideration_reasons else "NOT_ESTABLISHED",
                    "reasons": tuple(state.contextual_reconsideration_reasons),
                    "formal_trigger_status": revalidation.get("status", "NOT_ESTABLISHED"),
                    "interpretation": "Contextual reconsideration is not a formal Temporal Trust trigger.",
                },
                "interpretation_type": "GOVERNED_INTERPRETATION_NOT_CAUSAL_INFERENCE",
            }
        )

    # Preserve readiness limitations that have no direct pillar-level row in the
    # current projection. Their downstream confidence effect is left unknown
    # unless the canonical confidence trace associates one.
    def normalize_constraint(value: Any) -> str:
        return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()

    known_normalized = {
        normalize_constraint(" ".join((
            str(item.get("pillar") or ""),
            str(item.get("constraint") or ""),
            " ".join(str(v) for v in (item.get("observed_condition") or {}).values()),
        )))
        for item in chain
    }
    known_pillars = {
        _text(item.get("pillar"))
        for item in chain
        if item.get("pillar")
    }
    for limitation in state.readiness.limitations:
        cleaned = _humanize_limitation(limitation)
        if not cleaned:
            continue
        normalized = normalize_constraint(cleaned)
        limitation_pillar = _text(cleaned.split(":", 1)[0]) if ":" in cleaned else ""
        if normalized and any(normalized == existing or normalized in existing for existing in known_normalized if existing):
            continue
        # Typical readiness strings repeat the same explicit pillar constraint in
        # a shorter form (for example, "Financial: limited verification posture").
        # Do not emit a second row when that same pillar and constraint family are
        # already represented by the direct canonical observation row.
        lower = cleaned.lower()
        if limitation_pillar in known_pillars and any(
            item.get("pillar") and _text(item.get("pillar")) == limitation_pillar
            and (("verification" in lower and "verification" in str(item.get("constraint") or "").lower())
                 or ("dependenc" in lower and "dependenc" in str(item.get("constraint") or "").lower()))
            for item in chain
        ):
            continue
        chain.append(
            {
                "pillar": None,
                "observation_classification": "CANONICAL_READINESS_LIMITATION",
                "origin": {
                    "claim_id": None,
                    "version_number": None,
                    "snapshot_id": None,
                    "certificate_id": None,
                    "source_systems": ("TRUST_INTELLIGENCE",),
                    "source_references": (),
                    "observed_at": None,
                    "snapshot_generated_at": None,
                    "affected_scope": None,
                    "basis": "CANONICAL_READINESS_LIMITATION",
                },
                "observed_condition": {"readiness_limitation": cleaned},
                "constraint": cleaned,
                "confidence_dimensions": (),
                "confidence_effect": "A dimension-specific confidence effect is not established by the current canonical projection.",
                "confidence_effect_status": "NOT_ESTABLISHED",
                "readiness_effect": "This limitation is explicitly present in the canonical readiness output.",
                "readiness_state": state.readiness.state,
                "required_transition": "The exact qualifying observation and affected scope are not established in this TI projection.",
                "required_transition_status": "NOT_ESTABLISHED",
                "revalidation_status": revalidation.get("status", "NOT_ESTABLISHED"),
                "revalidation_owner": "TEMPORAL_TRUST",
                "temporal_context": {
                    "owner": "TEMPORAL_TRUST",
                    "scope_match_status": "NOT_ESTABLISHED",
                    "event_references": (),
                    "request_references": (),
                    "missing_fields": ("exact_pillar_or_claim_scope", "scope_matched_temporal_event_or_request_reference"),
                    "formal_revalidation_status": revalidation.get("status", "NOT_ESTABLISHED"),
                },
                "contextual_reconsideration": {
                    "status": "CONTEXT_SUPPLIED" if state.contextual_reconsideration_reasons else "NOT_ESTABLISHED",
                    "reasons": tuple(state.contextual_reconsideration_reasons),
                    "formal_trigger_status": revalidation.get("status", "NOT_ESTABLISHED"),
                    "interpretation": "Contextual reconsideration is not a formal Temporal Trust trigger.",
                },
                "interpretation_type": "GOVERNED_INTERPRETATION_NOT_CAUSAL_INFERENCE",
            }
        )
        known_normalized.add(normalize_constraint(" ".join((limitation_pillar, cleaned))))
        if limitation_pillar:
            known_pillars.add(limitation_pillar)
    return tuple(chain)


def project(
    state: CanonicalTrustIntelligenceState,
    *,
    snapshot: TICanonicalSnapshot | None = None,
    graphs: Mapping[str, Any] | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build TI-04's canonical, bounded read model without browser-side inference."""
    metadata = dict(metadata or {})
    graphs = graphs or {}
    confidence_quality_graph = graphs.get("confidence_evidence_quality_graph") or {}
    pillar_rows = _pillar_coverage_rows(state)
    required = _count(state.coverage.get("required"))
    selected = _count(state.coverage.get("selected"))
    current = _count(state.coverage.get("current"))
    population_evaluated = bool(pillar_rows)

    expected_pillars = set(TRUST_INTELLIGENCE_PILLARS)
    observed_names = [str(row.get("pillar") or "").strip().upper() for row in pillar_rows]
    represented_pillars = set(name for name in observed_names if name in expected_pillars)
    represented = len(represented_pillars) if population_evaluated else None
    duplicate_pillars = tuple(sorted(name for name in represented_pillars if observed_names.count(name) > 1))
    unknown_pillars = tuple(sorted(set(observed_names) - expected_pillars))
    unrepresented_pillars = tuple(sorted(expected_pillars - represented_pillars)) if population_evaluated else ()
    unrepresented = len(unrepresented_pillars) if population_evaluated else None

    observed_current = (
        len({str(row.get("pillar") or "").strip().upper() for row in pillar_rows
             if str(row.get("snapshot_state") or "").upper() == "CURRENT" and str(row.get("pillar") or "").strip().upper() in expected_pillars})
        if population_evaluated else None
    )
    observed_selected = (
        len({str(row.get("pillar") or "").strip().upper() for row in pillar_rows
             if row.get("selected") is True and str(row.get("pillar") or "").strip().upper() in expected_pillars})
        if population_evaluated else None
    )
    current_count_consistency = (
        "CONSISTENT" if current == observed_current else "MISMATCH"
    ) if current is not None and observed_current is not None else "NOT_ESTABLISHED"
    selected_count_consistency = (
        "CONSISTENT" if selected == observed_selected else "MISMATCH"
    ) if selected is not None and observed_selected is not None else "NOT_ESTABLISHED"

    distribution: dict[str, int | None] = {
        status: sum(1 for row in pillar_rows if row.get("snapshot_state") == status)
        if population_evaluated else None
        for status in _COVERAGE_STATES
    }
    distribution["UNREPRESENTED"] = unrepresented

    exceptions = list(_coverage_exceptions(pillar_rows, required))
    if selected_count_consistency == "MISMATCH":
        exceptions.append({
            "requirement_id": None,
            "requirement": "Selected dependency count does not reconcile",
            "pillar": None,
            "state": "SELECTION_COUNT_MISMATCH",
            "issues": (f"Canonical selected count ({selected}) differs from the unique selected required-pillar identities observed in TI rows ({observed_selected}).",),
            "severity": "MATERIAL",
            "affected_count": abs((selected or 0) - (observed_selected or 0)),
            "source_system": "TRUST_INTELLIGENCE / CLAIM_OPERATIONS",
            "source_reference": None,
            "authority": "TRUST_INTELLIGENCE",
        })
    if current_count_consistency == "MISMATCH":
        exceptions.append({
            "requirement_id": None,
            "requirement": "Current snapshot count does not reconcile",
            "pillar": None,
            "state": "CURRENT_COUNT_MISMATCH",
            "issues": (f"Canonical current count ({current}) differs from the unique row-level current snapshot population ({observed_current}).",),
            "severity": "MATERIAL",
            "affected_count": abs((current or 0) - (observed_current or 0)),
            "source_system": "TRUST_INTELLIGENCE / CLAIM_OPERATIONS",
            "source_reference": None,
            "authority": "TRUST_INTELLIGENCE",
        })
    if unrepresented_pillars:
        exceptions.append({
            "requirement_id": None,
            "requirement": "Required pillar identities are not represented",
            "pillar": None,
            "state": "UNREPRESENTED_REQUIRED_PILLARS",
            "issues": (f"The following governed lower-pillar identities have no represented TI row: {', '.join(unrepresented_pillars)}.",),
            "severity": "MATERIAL",
            "affected_count": len(unrepresented_pillars),
            "source_system": "TRUST_INTELLIGENCE",
            "source_reference": None,
            "authority": "TRUST_INTELLIGENCE",
        })
    if duplicate_pillars:
        exceptions.append({
            "requirement_id": None,
            "requirement": "Duplicate required-pillar identities",
            "pillar": None,
            "state": "DUPLICATE_REQUIREMENT_IDENTITIES",
            "issues": (f"The following required-pillar identities occur more than once: {', '.join(duplicate_pillars)}.",),
            "severity": "MATERIAL",
            "affected_count": len(duplicate_pillars),
            "source_system": "TRUST_INTELLIGENCE",
            "source_reference": None,
            "authority": "TRUST_INTELLIGENCE",
        })
    if unknown_pillars:
        exceptions.append({
            "requirement_id": None,
            "requirement": "Unknown pillar identities in the selected dependency population",
            "pillar": None,
            "state": "UNKNOWN_REQUIREMENT_IDENTITIES",
            "issues": (f"The current TI projection contains identities outside the required lower-pillar set: {', '.join(unknown_pillars)}.",),
            "severity": "MATERIAL",
            "affected_count": len(unknown_pillars),
            "source_system": "TRUST_INTELLIGENCE",
            "source_reference": None,
            "authority": "TRUST_INTELLIGENCE",
        })
    if required is not None and required != len(TRUST_INTELLIGENCE_PILLARS):
        exceptions.append({
            "requirement_id": None,
            "requirement": "Required dependency count differs from the canonical TI pillar set",
            "pillar": None,
            "state": "REQUIRED_SCOPE_MISMATCH",
            "issues": (f"Canonical required count is {required}, while the governed lower-pillar set contains {len(TRUST_INTELLIGENCE_PILLARS)} identities.",),
            "severity": "MATERIAL",
            "affected_count": abs(required - len(TRUST_INTELLIGENCE_PILLARS)),
            "source_system": "TRUST_INTELLIGENCE",
            "source_reference": None,
            "authority": "TRUST_INTELLIGENCE",
        })

    count_inputs_established = required is not None and selected is not None and current is not None and population_evaluated
    exception_count = len(exceptions) if count_inputs_established else None
    affected_requirement_count = (
        sum(max(1, _count(item.get("affected_count")) or 1) for item in exceptions)
        if count_inputs_established else None
    )
    exceptions_evaluation_status = "ESTABLISHED" if count_inputs_established else "NOT_ESTABLISHED"
    current_ratio = current / required if current is not None and required else None
    selected_ratio = selected / required if selected is not None and required else None

    coverage_state = "NOT_ESTABLISHED"
    if count_inputs_established:
        coverage_complete = (
            required == len(TRUST_INTELLIGENCE_PILLARS)
            and selected == required
            and represented == required
            and current == required
            and unrepresented == 0
            and not duplicate_pillars
            and not unknown_pillars
            and exception_count == 0
            and current_count_consistency == "CONSISTENT"
            and selected_count_consistency == "CONSISTENT"
        )
        coverage_state = "COMPLETE" if coverage_complete else "ATTENTION_REQUIRED"
    coverage_interpretation = (
        f"The scope is the canonical set of {required} required lower-pillar dependency projections. "
        "This establishes projection representation and currency only; it does not establish substantive evidence sufficiency, verification quality or the truth of the underlying institutional claim."
        if required is not None
        else "The requirement profile/count is not established in the current canonical projection. The observed pillar population must not be treated as proof of complete scope."
    )
    requirement_profile_version = state.coverage.get("requirement_profile_version")
    scope = {
        "name": "Required lower-pillar dependency set",
        "scope_type": "LOWER_PILLAR_DEPENDENCY_SET",
        "status": "ESTABLISHED" if required is not None else "NOT_ESTABLISHED",
        "owner": OWNER,
        "required_count": required,
        "represented_count": represented,
        "unrepresented_count": unrepresented,
        "requirement_profile_version": requirement_profile_version,
        "requirement_profile_status": "ESTABLISHED" if requirement_profile_version else "NOT_ESTABLISHED",
        "requirement_profile_owner": metadata.get("requirement_profile_owner") or OWNER,
        "requirement_profile_source": metadata.get("requirement_profile_source"),
        "basis": "CANONICAL_TI_PILLAR_DEPENDENCY_PROJECTION",
        "measurement_basis": "REQUIRED_IDENTITY_SET_AND_SELECTED_REPRESENTED_CURRENT_EXCEPTION_RECONCILIATION",
        "selected_count_consistency": selected_count_consistency,
        "observed_selected_count": observed_selected,
        "unrepresented_pillars": unrepresented_pillars,
        "duplicate_pillars": duplicate_pillars,
        "unknown_pillars": unknown_pillars,
        "complete_definition": "COMPLETE requires the exact governed required-pillar identity set, reconciled required/selected/represented/current counts, no unselected/missing/stale/unavailable/unresolved/projection-error/duplicate/unknown identities, and zero established coverage exceptions.",
        "explanation": "Scope covers required lower-pillar dependency projections, not the full universe of substantive institutional evidence. A complete projection count does not establish substantive evidence sufficiency or verification quality.",
    }

    dimension_rows: list[dict[str, Any]] = []
    selected_rows = tuple(row for row in pillar_rows if row.get("selected") is True)
    selected_required_rows_by_pillar: dict[str, Mapping[str, Any]] = {}
    for row in selected_rows:
        pillar_name = str(row.get("pillar") or "").strip().upper()
        if pillar_name in expected_pillars and pillar_name not in selected_required_rows_by_pillar:
            selected_required_rows_by_pillar[pillar_name] = row
    selected_required_rows = tuple(selected_required_rows_by_pillar.values())
    evidence_population_rows = tuple(
        row for row in selected_required_rows
        if _mapping(row.get("evidence_posture")).get("evidence_population_supplied") is True
    )
    evidence_population_numerator = len(evidence_population_rows)
    evidence_population_denominator = selected
    evidence_population_ratio = (
        evidence_population_numerator / evidence_population_denominator
        if evidence_population_denominator is not None and evidence_population_denominator > 0 else None
    )
    evidence_requirement_rows = tuple(
        row for row in evidence_population_rows
        if _mapping(row.get("evidence_posture")).get("required_requirement_count_supplied") is True
        and _mapping(row.get("evidence_posture")).get("matched_required_requirement_count_supplied") is True
        and _count(_mapping(row.get("evidence_posture")).get("required_requirement_count")) is not None
        and _count(_mapping(row.get("evidence_posture")).get("matched_required_requirement_count")) is not None
    )
    evidence_required_total = sum(
        _count(_mapping(row.get("evidence_posture")).get("required_requirement_count")) or 0
        for row in evidence_requirement_rows
    )
    evidence_matched_total = sum(
        _count(_mapping(row.get("evidence_posture")).get("matched_required_requirement_count")) or 0
        for row in evidence_requirement_rows
    )
    evidence_requirement_coverage = (
        evidence_matched_total / evidence_required_total
        if evidence_required_total > 0 else None
    )
    evidence_population_status = (
        "ESTABLISHED" if evidence_population_denominator is not None and evidence_population_denominator > 0 and evidence_population_numerator == evidence_population_denominator
        else "PARTIAL" if evidence_population_numerator > 0
        else "NOT_ESTABLISHED"
    )
    evidence_requirement_status = (
        "ESTABLISHED" if selected is not None and selected > 0 and len(evidence_requirement_rows) == selected
        else "PARTIAL" if evidence_requirement_rows
        else "NOT_ESTABLISHED"
    )

    # Each dimension is measured from its actual owner-specific population. The
    # canonical confidence selector remains unchanged; diagnostic measures do
    # not introduce a second score or alter the selected confidence branch.
    required_denominator = required
    verification_available_pillars = {
        str(row.get("pillar") or "").strip().upper()
        for row in pillar_rows
        if str(row.get("pillar") or "").strip().upper() in expected_pillars
        and (
            row.get("verification_state") not in {None, "", "NOT_REPORTED", "UNKNOWN"}
            or row.get("verification_band") not in {None, "", "NOT_REPORTED", "UNKNOWN"}
        )
    }
    verification_available_numerator = len(verification_available_pillars)
    current_numerator = current
    healthy_numerator = _count(state.dependency_health.get("healthy_count"))
    represented_numerator = represented

    source_rows_by_dimension: dict[str, tuple[dict[str, Any], ...]] = {
        "evidence_availability": tuple(
            {
                "pillar": row["pillar"],
                "claim_id": row["claim_id"],
                "version_number": row["version_number"],
                "snapshot_id": row["snapshot_id"],
                "source_reference": row.get("source_reference") or row.get("snapshot_id"),
                "source_system": "CLAIM_OPERATIONS",
                "source_owner": "CLAIM_OPERATIONS",
                "evidence_population_supplied": _mapping(row.get("evidence_posture")).get("evidence_population_supplied"),
                "registered_objects": _mapping(row.get("evidence_posture")).get("registered_objects"),
                "eligible_objects": _mapping(row.get("evidence_posture")).get("eligible_objects"),
                "required_coverage": _mapping(row.get("evidence_posture")).get("required_coverage"),
                "required_requirement_count": _mapping(row.get("evidence_posture")).get("required_requirement_count"),
                "matched_required_requirement_count": _mapping(row.get("evidence_posture")).get("matched_required_requirement_count"),
                "timestamp": row.get("snapshot_generated_at"),
                "timestamp_basis": row.get("snapshot_timestamp_basis"),
            }
            for row in selected_rows
        ),
        "verification_availability": tuple(
            {
                "pillar": row["pillar"],
                "claim_id": row["claim_id"],
                "version_number": row["version_number"],
                "certificate_id": row.get("certificate_id"),
                "source_reference": row.get("certificate_id"),
                "source_system": "TVS",
                "source_owner": "TVS",
                "verification_state": row.get("verification_state"),
                "verification_band": row.get("verification_band"),
                "timestamp": row.get("verification_verified_at"),
                "timestamp_basis": row.get("verification_timestamp_basis") or "NOT_SUPPLIED",
            }
            for row in pillar_rows
            if row.get("verification_state") not in {None, "", "NOT_REPORTED", "UNKNOWN"}
            or row.get("verification_band") not in {None, "", "NOT_REPORTED", "UNKNOWN"}
        ),
        "freshness": tuple(
            {
                "pillar": row["pillar"],
                "claim_id": row["claim_id"],
                "version_number": row["version_number"],
                "snapshot_id": row.get("snapshot_id"),
                "source_reference": row.get("snapshot_id") or row.get("source_reference"),
                "source_system": "CLAIM_OPERATIONS / UCS",
                "source_owner": "CLAIM_OPERATIONS / UCS",
                "snapshot_currency_state": row.get("snapshot_currency_state"),
                "freshness_policy_status": row.get("freshness_policy_status"),
                "freshness_policy_evaluation_status": row.get("freshness_policy_evaluation_status"),
                "freshness_policy": row.get("freshness_policy"),
                "source_observed_at": row.get("source_observed_at"),
                "source_observation_timestamp_basis": row.get("source_observation_timestamp_basis"),
                "snapshot_generated_at": row.get("snapshot_generated_at"),
                "snapshot_timestamp_basis": row.get("snapshot_timestamp_basis"),
                "verification_verified_at": row.get("verification_verified_at"),
                "verification_timestamp_basis": row.get("verification_timestamp_basis"),
            }
            for row in pillar_rows if row.get("snapshot_id") is not None
        ),
        "cross_pillar_completeness": tuple(
            {
                "pillar": row["pillar"],
                "claim_id": row.get("claim_id"),
                "version_number": row.get("version_number"),
                "snapshot_id": row.get("snapshot_id"),
                "source_reference": row.get("source_reference") or row.get("snapshot_id"),
                "source_system": "TRUST_INTELLIGENCE",
                "source_owner": "TRUST_INTELLIGENCE",
                "identity_status": "REQUIRED_IDENTITY_REPRESENTED" if str(row.get("pillar") or "").upper() in expected_pillars else "UNKNOWN_IDENTITY",
                "timestamp": row.get("snapshot_generated_at"),
                "timestamp_basis": row.get("snapshot_timestamp_basis") or "NOT_SUPPLIED",
            }
            for row in pillar_rows
        ),
        "dependency_health": tuple(
            {
                "pillar": row["pillar"],
                "claim_id": row.get("claim_id"),
                "version_number": row.get("version_number"),
                "snapshot_id": row.get("snapshot_id"),
                "source_reference": row.get("source_reference") or row.get("snapshot_id"),
                "source_system": "TRUST_INTELLIGENCE",
                "source_owner": "TRUST_INTELLIGENCE",
                "dependency_health": row.get("dependency_health"),
                "timestamp": row.get("snapshot_generated_at"),
                "timestamp_basis": row.get("snapshot_timestamp_basis") or "NOT_SUPPLIED",
            }
            for row in pillar_rows
        ),
    }
    measurement_by_dimension = {
        "evidence_availability": {
            "numerator": evidence_population_numerator,
            "denominator": evidence_population_denominator if selected_rows else None,
            "percent": _percent(evidence_population_ratio),
            "status": evidence_population_status,
            "definition": "Selected lower-pillar claims with an explicit Claim Operations evidence population divided by selected lower-pillar claims. This establishes evidence-population availability, not evidence sufficiency, eligibility quality or claim truth.",
            "limitation": "Claim Operations does not supply an explicit evidence population for every selected claim." if evidence_population_status != "ESTABLISHED" else None,
            "requirement_numerator": evidence_matched_total if evidence_requirement_status == "ESTABLISHED" else None,
            "requirement_denominator": evidence_required_total if evidence_requirement_status == "ESTABLISHED" else None,
            "requirement_coverage_percent": _percent(evidence_requirement_coverage),
            "requirement_coverage_status": evidence_requirement_status,
        },
        "verification_availability": {
            "numerator": verification_available_numerator,
            "denominator": required_denominator,
            "percent": _percent(verification_available_numerator / required_denominator if required_denominator else None),
            "status": (
                "ESTABLISHED" if required_denominator is not None and verification_available_numerator == required_denominator
                else "PARTIAL" if required_denominator is not None and verification_available_numerator > 0
                else "NOT_ESTABLISHED"
            ),
            "definition": "Required lower-pillar dependencies with an explicit TVS verification state or band divided by the required dependency population. Availability is distinct from the TVS verification outcome or band.",
            "limitation": None,
        },
        "freshness": {
            "numerator": current_numerator,
            "denominator": required_denominator,
            "percent": _percent(current_numerator / required_denominator if current_numerator is not None and required_denominator else None),
            "status": "ESTABLISHED" if current_numerator is not None and required_denominator is not None else "NOT_ESTABLISHED",
            "definition": "Canonical UCS snapshots in CURRENT state divided by the required dependency population. This is snapshot currency used by the current canonical confidence selector; it is not source freshness-policy evaluation.",
            "limitation": None,
        },
        "cross_pillar_completeness": {
            "numerator": represented_numerator,
            "denominator": required_denominator,
            "percent": _percent(represented_numerator / required_denominator if represented_numerator is not None and required_denominator else None),
            "status": (
                "ESTABLISHED" if represented_numerator is not None and required_denominator is not None and represented_numerator == required_denominator
                else "PARTIAL" if represented_numerator is not None and represented_numerator > 0 and required_denominator is not None
                else "NOT_ESTABLISHED"
            ),
            "definition": "Unique identities from the governed eleven-pillar dependency set represented in the TI projection divided by the required dependency identity set. This is a TI set-reconciliation measure, not a claim-selection or evidence-quality measure.",
            "limitation": "Duplicate or unknown pillar identities are retained as explicit exceptions." if duplicate_pillars or unknown_pillars else None,
        },
        "dependency_health": {
            "numerator": healthy_numerator,
            "denominator": required_denominator,
            "percent": _percent(healthy_numerator / required_denominator if healthy_numerator is not None and required_denominator else None),
            "status": (
                "ESTABLISHED" if healthy_numerator is not None and required_denominator is not None and healthy_numerator == required_denominator
                else "PARTIAL" if healthy_numerator is not None and healthy_numerator > 0 and required_denominator is not None
                else "NOT_ESTABLISHED"
            ),
            "definition": "Required dependencies counted in the existing canonical TI healthy_count population divided by the required dependency population. The canonical population includes CURRENT_LIMITED and CURRENT_DEVELOPING states; it must not be read as substantive health or absence of limitations.",
            "limitation": "The canonical healthy_count population includes CURRENT_LIMITED and CURRENT_DEVELOPING dependency states." if any(_text(row.get("dependency_health")) in {"CURRENT_LIMITED", "CURRENT_DEVELOPING"} for row in pillar_rows) else None,
        },
    }
    selector_dimension_inputs = {
        "evidence_availability": "Canonical confidence selection continues to use selected claim count / required count; this owner-specific evidence-population measure is diagnostic and does not replace the selector input.",
        "verification_availability": "Canonical confidence selection uses explicit TVS state/band availability.",
        "freshness": "Canonical confidence selection uses CURRENT canonical UCS snapshot count; source policy/evaluation remains separate.",
        "cross_pillar_completeness": "Canonical confidence selection remains unchanged; this measure reports unique required identity representation.",
        "dependency_health": "Canonical confidence selection uses the existing TI healthy_count field and its current status grouping.",
    }

    for key, label, owner in _CONFIDENCE_DIMENSIONS:
        raw = state.confidence_dimensions.get(key)
        measurement = measurement_by_dimension[key]
        source_rows = source_rows_by_dimension.get(key, ())
        measurement_status = str(measurement["status"])
        condition = measurement_status
        if key == "verification_availability":
            conditions = tuple(_verification_condition(pillar) for pillar in state.pillar_states)
            if "INSUFFICIENT" in conditions:
                condition = "INSUFFICIENT"
            elif "LIMITED" in conditions:
                condition = "LIMITED"
            elif "NOT_ESTABLISHED" in conditions:
                condition = "PARTIAL" if any(item != "NOT_ESTABLISHED" for item in conditions) else "NOT_ESTABLISHED"
        elif key == "dependency_health" and any(
            _text(pillar.dependency_health) in {"CURRENT_LIMITED", "LIMITED"}
            for pillar in state.pillar_states
        ):
            condition = "LIMITED"
        elif key == "dependency_health" and any(
            _text(pillar.dependency_health) in {"CURRENT_DEVELOPING", "DEVELOPING"}
            for pillar in state.pillar_states
        ):
            condition = "DEVELOPING"
        elif key == "freshness":
            percent_value = measurement.get("percent")
            condition = "CURRENT" if percent_value == 100 else "PARTIAL" if percent_value is not None else "NOT_ESTABLISHED"

        source_references = _unique(tuple(
            str(value)
            for row in source_rows
            for value in (row.get("source_reference"), row.get("snapshot_id"), row.get("certificate_id"), row.get("claim_id"))
            if value is not None
        ))
        observation_times = tuple(
            {
                "pillar": row.get("pillar"),
                "observed_at": row.get("timestamp"),
                "timestamp_basis": row.get("timestamp_basis"),
                "snapshot_id": row.get("snapshot_id"),
                "certificate_id": row.get("certificate_id"),
                "source_reference": row.get("source_reference"),
            }
            for row in source_rows
        )
        policy_missing = tuple(row["pillar"] for row in pillar_rows if row.get("freshness_policy_status") != "ESTABLISHED") if key == "freshness" else ()
        constrained = condition in {"LIMITED", "WATCH", "INSUFFICIENT", "NOT_ESTABLISHED", "BLOCKED", "STALE", "PARTIAL"}
        dimension_metadata = _mapping(_mapping(metadata.get("confidence_dimension_metadata")).get(key))
        dimension_rows.append({
            "key": key,
            "label": "Snapshot currency" if key == "freshness" else "Evidence population availability" if key == "evidence_availability" else "Dependency classification coverage" if key == "dependency_health" else label,
            "value": measurement.get("percent"),
            "percent": measurement.get("percent"),
            "availability_percent": measurement.get("percent"),
            "availability_status": measurement_status,
            "condition": condition,
            "status": condition,
            "measurement_status": measurement_status,
            "role": "CONSTRAINT" if constrained else "POSITIVE_CONDITION",
            "authoritative": True,
            "source_owner": owner,
            "source": _confidence_source_label(owner),
            "source_reference": dimension_metadata.get("source_reference") or (source_references[0] if len(source_references) == 1 else None),
            "source_reference_count": len(source_references) if source_references else None,
            "source_references": source_rows,
            "source_reference_ids": source_references,
            "source_observation_count": len(source_rows) if source_rows else None,
            "source_observation_times": observation_times,
            "observed_at": dimension_metadata.get("observed_at") or (observation_times[0].get("observed_at") if len(observation_times) == 1 else None),
            "timestamp_basis": dimension_metadata.get("timestamp_basis") or (observation_times[0].get("timestamp_basis") if len(observation_times) == 1 else "SOURCE_TIMESTAMPS_RETAINED_PER_REFERENCE" if observation_times else "NOT_SUPPLIED"),
            "as_of": dimension_metadata.get("as_of"),
            "numerator": measurement.get("numerator"),
            "denominator": measurement.get("denominator"),
            "formula": "numerator / denominator" if measurement.get("numerator") is not None and measurement.get("denominator") not in (None, 0) else "NOT_ESTABLISHED",
            "measurement_definition": measurement.get("definition"),
            "measurement_population_count": len(source_rows),
            "requirement_numerator": measurement.get("requirement_numerator"),
            "requirement_denominator": measurement.get("requirement_denominator"),
            "requirement_coverage_percent": measurement.get("requirement_coverage_percent"),
            "requirement_coverage_status": measurement.get("requirement_coverage_status"),
            "independent_measure": key != "freshness",
            "selector_input_value": raw,
            "selector_input_used": True,
            "selector_input_explanation": selector_dimension_inputs[key],
            "measurement_is_selector_input": key in {"verification_availability", "freshness", "dependency_health"},
            "basis_relationship": "SOURCE_OWNED_DIAGNOSTIC_SEPARATE_FROM_CANONICAL_SELECTOR" if key in {"evidence_availability", "cross_pillar_completeness"} else "CANONICAL_SELECTOR_INPUT_WITH_EXPLICIT_SOURCE_BASIS",
            "freshness_policy_status": ("NOT_ESTABLISHED" if not any(row.get("freshness_policy_status") == "ESTABLISHED" for row in pillar_rows) else "PARTIAL" if policy_missing else "ESTABLISHED") if key == "freshness" else None,
            "freshness_policy_missing_pillars": policy_missing if key == "freshness" else (),
            "freshness_policy_evaluation_status": "NOT_PERFORMED" if key == "freshness" else None,
            "limitation": measurement.get("limitation") or dimension_metadata.get("limitation") or (
                f"{len(policy_missing)} pillar(s) have no established source freshness policy. Snapshot currency is not a source freshness evaluation."
                if key == "freshness" and policy_missing
                else None
            ),
            "implication": _confidence_dimension_implication(key, condition),
            "interpretation_status": measurement_status,
        })

    determination = _confidence_determination(state=state, dimensions=dimension_rows)
    freshness_policy_missing = tuple(
        row["pillar"] for row in pillar_rows
        if row.get("freshness_policy_status") != "ESTABLISHED"
    )
    distribution_raw = _mapping(state.dependency_health.get("distribution"))
    dependency_rows = tuple(
        {
            "state": key,
            "count": _count(value),
            "label": str(key).replace("CURRENT_", "").replace("_", " ").title(),
        }
        for key, value in sorted(distribution_raw.items())
    )
    limitations = tuple(
        item for item in (_humanize_limitation(value) for value in state.limitations) if item
    )
    readiness_limitations = tuple(
        item for item in (_humanize_limitation(value) for value in state.readiness.limitations) if item
    )
    readiness_blockers = tuple(state.readiness.blockers)
    revalidation = _revalidation_result(state)
    transition_metadata = _mapping(metadata.get("readiness_transition"))
    supplied_transition = transition_metadata.get("required_condition") or transition_metadata.get("description")
    if supplied_transition:
        required_transition = str(supplied_transition)
        required_transition_status = "ESTABLISHED_FROM_CANONICAL_READINESS_CONTEXT"
    elif revalidation["status"] == "REQUIRED" and revalidation["triggers"]:
        required_transition = "Resolve the Temporal Trust trigger(s): " + "; ".join(revalidation["triggers"])
        required_transition_status = "ESTABLISHED_FROM_TEMPORAL_TRUST"
    elif revalidation["status"] == "NOT_REQUIRED":
        required_transition = "No formal revalidation requirement is established by the current Temporal Trust trigger state. Readiness may still be limited by its canonical basis."
        required_transition_status = "NOT_REQUIRED"
    elif revalidation["status"] == "REVIEW_RECOMMENDED":
        required_transition = "Review is recommended by Temporal Trust, but a formal revalidation requirement is not established by this state."
        required_transition_status = "REVIEW_RECOMMENDED"
    else:
        limitation_text = "; ".join(readiness_limitations) if readiness_limitations else "the current readiness basis"
        required_transition = (
            f"Address {limitation_text}. The exact qualifying observation and affected scope are not established in this TI projection; "
            "Temporal Trust remains authoritative for trigger classification and minimum revalidation scope."
        )
        required_transition_status = "NOT_ESTABLISHED"

    supplied_boundary = _mapping(metadata.get("reliance_boundary"))
    purpose_rows = tuple(
        _reliance_purpose_entry(key, label, supplied_boundary)
        for key, label in (
            ("institutional_review", "Institutional review"),
            ("diligence_context", "Diligence context"),
            ("external_attestation", "External attestation"),
            ("investment_recommendation", "Investment recommendation"),
            ("allocation_instruction", "Allocation instruction"),
        )
    )
    purpose_by_key = {item["purpose"]: item for item in purpose_rows}
    reliance_scope = (
        metadata.get("reliance_scope")
        or metadata.get("intended_reliance_context")
        or supplied_boundary.get("purpose_scope")
        or supplied_boundary.get("scope")
    )
    readiness = {
        "state": state.readiness.state,
        "scope": reliance_scope,
        "scope_status": "ESTABLISHED" if reliance_scope else "NOT_ESTABLISHED",
        "basis": tuple(state.readiness.basis),
        "blockers": readiness_blockers,
        "blocker_count": len(readiness_blockers) if state.pillar_states else (0 if readiness_blockers else None),
        "blocker_evaluation_status": "ESTABLISHED" if state.pillar_states or readiness_blockers else "NOT_ESTABLISHED",
        "limitations": readiness_limitations,
        "limitation_count": len(readiness_limitations) if state.pillar_states or readiness_limitations else None,
        "limitation_evaluation_status": "ESTABLISHED" if state.pillar_states or readiness_limitations else "NOT_ESTABLISHED",
        "purpose_qualification": {
            "status": "ESTABLISHED" if reliance_scope and supplied_boundary else "NOT_ESTABLISHED",
            "purpose_scope_status": "ESTABLISHED" if reliance_scope else "NOT_ESTABLISHED",
            "boundary_status": "ESTABLISHED" if supplied_boundary else "NOT_ESTABLISHED",
            "interpretation": (
                "The canonical readiness classification is present, but purpose-specific reliance qualification remains NOT_ESTABLISHED because no canonical reliance purpose and scope are supplied."
                if not reliance_scope or not supplied_boundary
                else "Purpose-specific reliance qualification is evaluated only within the supplied canonical purpose and boundary."
            ),
            "owner": "TRUST_INTELLIGENCE",
        },
        "interpretation": (
            "The canonical readiness classification is READY. However, no purpose-specific reliance is established until a canonical purpose and scope are supplied."
            if state.readiness.state == "READY" and (not reliance_scope or not supplied_boundary)
            else "Institutional reliance is supportable only within the canonical readiness state, specified purpose and stated limitations."
            if state.readiness.state == "READY"
            else "Institutional reliance remains conditional on the canonical readiness basis and its material limitations; the permitted purpose must be established separately."
        ),
        "required_transition": required_transition,
        "required_transition_status": required_transition_status,
        "revalidation": revalidation,
        "revalidation_required": revalidation["required"],
        "reliance_boundary": {
            "evaluation_status": "ESTABLISHED" if supplied_boundary else "NOT_ESTABLISHED",
            "purpose_scope": reliance_scope,
            "purposes": purpose_rows,
            "institutional_review": purpose_by_key["institutional_review"]["status"],
            "diligence_context": purpose_by_key["diligence_context"]["status"],
            "external_attestation": purpose_by_key["external_attestation"]["status"],
            "investment_recommendation": purpose_by_key["investment_recommendation"]["status"],
            "allocation_instruction": purpose_by_key["allocation_instruction"]["status"],
            "authority": "CANONICAL_RELIANCE_CONTEXT_OR_NOT_ESTABLISHED",
        },
    }
    constraint_chain = _constraint_chain(state=state, revalidation=revalidation, metadata=metadata)
    methodology_version = state.methodology_version
    projection_version = metadata.get("projection_version") or PROJECTION_VERSION
    generated_at = snapshot.generated_at if snapshot is not None else metadata.get("generated_at")
    snapshot_id = snapshot.state_id if snapshot is not None else metadata.get("snapshot_id")
    claim_id = snapshot.claim_id if snapshot is not None else metadata.get("claim_id")
    version_number = snapshot.version_number if snapshot is not None else metadata.get("version_number")
    workspace_id = snapshot.workspace_id if snapshot is not None else metadata.get("workspace_id")

    confidence_trace_status = determination["trace_status"]
    temporal_context = _mapping(metadata.get("temporal_context"))
    temporal_event_references = tuple(
        event.get("event_id") or event.get("observation_id")
        for event in state.observations
        if isinstance(event, Mapping) and (event.get("event_id") or event.get("observation_id"))
    )
    temporal_request_references = tuple(
        request.get("request_id") or request.get("id")
        for request in _as_tuple(temporal_context.get("open_requests"))
        if isinstance(request, Mapping) and (request.get("request_id") or request.get("id"))
    )
    temporal_missing_fields: list[str] = []
    if not temporal_context.get("evaluation_status") or temporal_context.get("evaluation_status") == "NOT_ESTABLISHED":
        temporal_missing_fields.append("temporal_trust_evaluation_status")
    if not temporal_context.get("last_event_id") and not temporal_event_references and not temporal_request_references:
        temporal_missing_fields.append("formal_temporal_event_or_request_reference")
    if revalidation["status"] == "REQUIRED" and not temporal_context.get("affected_pillars"):
        temporal_missing_fields.append("formal_affected_scope")

    readiness_rule_id = "CANONICAL_TI_READINESS_SELECTION"
    readiness_rule_version = None  # No separately versioned readiness rule exists in the supplied canonical contract.
    readiness_inputs = {
        "institutional_state": state.current_state,
        "confidence": state.confidence,
        "coverage_required": required,
        "coverage_selected": selected,
        "coverage_current": current,
        "blocker_count": readiness["blocker_count"],
        "limitation_count": readiness["limitation_count"],
        "blockers": tuple(readiness["blockers"]),
        "limitations": tuple(readiness["limitations"]),
    }
    readiness_criteria = (
        {
            "criterion": "NOT_READY when one or more canonical blockers exist or institutional state is INSUFFICIENT",
            "satisfied": bool(readiness_inputs["blocker_count"] > 0 or state.current_state == "INSUFFICIENT"),
            "outcome_if_satisfied": "NOT_READY",
        },
        {
            "criterion": "CONDITIONAL when material limitations exist or institutional state is LIMITED or DEVELOPING",
            "satisfied": bool(readiness_inputs["limitation_count"] > 0 or state.current_state in {"LIMITED", "DEVELOPING"}),
            "outcome_if_satisfied": "CONDITIONAL",
        },
        {
            "criterion": "READY when neither blocking nor material limiting conditions are present",
            "satisfied": bool(readiness_inputs["blocker_count"] == 0 and readiness_inputs["limitation_count"] == 0 and state.current_state not in {"INSUFFICIENT", "LIMITED", "DEVELOPING"}),
            "outcome_if_satisfied": "READY",
        },
    )
    readiness_determination = {
        "rule_id": readiness_rule_id,
        "rule_version": readiness_rule_version,
        "rule_version_status": "NOT_ESTABLISHED",
        "selected_outcome": state.readiness.state,
        "selection_basis": tuple(state.readiness.basis),
        "inputs": readiness_inputs,
        "criteria": readiness_criteria,
        "purpose_qualification": readiness["purpose_qualification"],
        "purpose_specific_reliance_is_separate": True,
        "owner": OWNER,
        "missing_fields": ("readiness_rule_version",),
    }
    readiness["determination"] = readiness_determination

    methodology_version = state.methodology_version
    projection_version = PROJECTION_VERSION
    snapshot_id = snapshot.state_id if snapshot else None
    claim_id = snapshot.claim_id if snapshot else None
    version_number = snapshot.version_number if snapshot else None
    generated_at = snapshot.generated_at if snapshot else None
    workspace_id = snapshot.workspace_id if snapshot else None
    assessment_steps = (
        {
            "step": "Canonical assessment basis",
            "status": "ESTABLISHED" if snapshot_id else "NOT_ESTABLISHED",
            "source": "CLAIM_OPERATIONS / UCS",
            "reference": snapshot_id,
            "references": _unique(tuple(value for value in (snapshot_id, claim_id) if value is not None)),
            "claim_id": claim_id,
            "version_number": version_number,
            "workspace_id": workspace_id,
            "generated_at": generated_at,
            "timestamp_basis": "TI_CANONICAL_SNAPSHOT_GENERATED_AT" if generated_at is not None else "NOT_SUPPLIED",
            "methodology_version": methodology_version,
            "projection_version": projection_version,
            "missing_fields": tuple(field for field, value in (("snapshot_id", snapshot_id), ("generated_at", generated_at), ("workspace_id", workspace_id)) if value is None),
            "owner": "CLAIM_OPERATIONS / UCS",
        },
        {
            "step": "Coverage determination",
            "status": coverage_state,
            "source": OWNER,
            "reference": snapshot_id,
            "references": _unique(tuple(value for value in (snapshot_id,) if value)),
            "basis": scope["basis"],
            "required": required,
            "selected": selected,
            "represented": represented,
            "current": current,
            "observed_current": observed_current,
            "current_count_consistency": current_count_consistency,
            "observed_selected": observed_selected,
            "selected_count_consistency": selected_count_consistency,
            "exceptions": exception_count,
            "rule_id": "CANONICAL_TI_COVERAGE_RECONCILIATION",
            "rule_version": projection_version,
            "evaluated_at": generated_at,
            "timestamp_basis": "TI_CANONICAL_SNAPSHOT_GENERATED_AT" if generated_at is not None else "NOT_SUPPLIED",
            "methodology_version": methodology_version,
            "missing_fields": tuple(field for field, value in (("required_count", required), ("selected_count", selected), ("represented_count", represented), ("current_count", current), ("exception_register", exception_count)) if value is None),
            "owner": OWNER,
        },
        {
            "step": "Confidence determination",
            "status": state.confidence,
            "source": OWNER,
            "reference": snapshot_id,
            "references": _unique(tuple(value for value in (snapshot_id,) if value)),
            "trace_status": confidence_trace_status,
            "rule_id": determination.get("rule_id"),
            "rule_version": determination.get("rule_version"),
            "selected_branch": determination.get("selected_branch"),
            "inputs": determination.get("inputs"),
            "dimensions": tuple(dimension_rows),
            "constraints": determination["constraints"],
            "evaluated_at": generated_at,
            "timestamp_basis": "TI_CANONICAL_SNAPSHOT_GENERATED_AT" if generated_at is not None else "NOT_SUPPLIED",
            "methodology_version": methodology_version,
            "missing_fields": tuple(field for field, value in (("rule_id", determination.get("rule_id")), ("rule_version", determination.get("rule_version")), ("selected_branch", determination.get("selected_branch"))) if value is None),
            "owner": OWNER,
        },
        {
            "step": "Readiness determination",
            "status": state.readiness.state,
            "source": OWNER,
            "reference": snapshot_id,
            "references": _unique(tuple(value for value in (snapshot_id,) if value)),
            "scope": reliance_scope,
            "scope_status": readiness["scope_status"],
            "purpose_qualification_status": readiness["purpose_qualification"]["status"],
            "blocker_count": readiness["blocker_count"],
            "limitation_count": readiness["limitation_count"],
            "blocker_evaluation_status": readiness["blocker_evaluation_status"],
            "limitation_evaluation_status": readiness["limitation_evaluation_status"],
            "rule_id": readiness_rule_id,
            "rule_version": readiness_rule_version,
            "inputs": readiness_inputs,
            "criteria": readiness_criteria,
            "evaluated_at": generated_at,
            "timestamp_basis": "TI_CANONICAL_SNAPSHOT_GENERATED_AT" if generated_at is not None else "NOT_SUPPLIED",
            "methodology_version": methodology_version,
            "missing_fields": tuple(
                field for field, missing in (
                    ("readiness_rule_version", readiness_rule_version is None),
                    ("canonical_reliance_purpose_scope", readiness["scope_status"] != "ESTABLISHED"),
                    ("canonical_reliance_boundary", readiness["reliance_boundary"]["evaluation_status"] != "ESTABLISHED"),
                    ("blocker_evaluation", readiness["blocker_evaluation_status"] != "ESTABLISHED"),
                    ("limitation_evaluation", readiness["limitation_evaluation_status"] != "ESTABLISHED"),
                ) if missing
            ),
            "owner": OWNER,
        },
        {
            "step": "Temporal transition",
            "status": revalidation["status"],
            "source": "TEMPORAL_TRUST",
            "reference": temporal_context.get("last_event_id"),
            "references": _unique(tuple(value for value in (temporal_context.get("last_event_id"), *temporal_event_references, *temporal_request_references) if value)),
            "temporal_evaluation_status": temporal_context.get("evaluation_status", "NOT_ESTABLISHED"),
            "triggers": revalidation["triggers"],
            "required_transition": required_transition,
            "evaluated_at": temporal_context.get("evaluated_at") or temporal_context.get("updated_at"),
            "timestamp_basis": "TEMPORAL_TRUST_SUPPLIED_TIMESTAMP" if temporal_context.get("evaluated_at") or temporal_context.get("updated_at") else "NOT_SUPPLIED",
            "methodology_version": temporal_context.get("methodology_version"),
            "missing_fields": tuple(temporal_missing_fields),
            "owner": "TEMPORAL_TRUST",
        },
    )
    trace_missing_fields = tuple(
        {"step": step["step"], "owner": step["owner"], "fields": step["missing_fields"]}
        for step in assessment_steps if step.get("missing_fields")
    )
    trace_complete = not trace_missing_fields
    assessment_trace = {
        "status": "ESTABLISHED" if trace_complete else "PARTIAL",
        "owner": OWNER,
        "evaluated_at": generated_at,
        "methodology_version": methodology_version,
        "projection_version": projection_version,
        "missing_fields": trace_missing_fields,
        "steps": assessment_steps,
    }

    return {
        "subdomain_id": SUBDOMAIN_ID,
        "subdomain": SUBDOMAIN_NAME,
        "owner": OWNER,
        "projection_version": projection_version,
        "confidence_classification": state.confidence,
        "assessment_trace": assessment_trace,
        "coverage": {
            **dict(state.coverage),
            "scope": scope,
            "evaluation_status": "ESTABLISHED" if required is not None else "NOT_ESTABLISHED",
            "required": required,
            "selected": selected,
            "represented": represented,
            "current": current,
            "current_ratio": current_ratio,
            "current_percent": _percent(current_ratio),
            "coverage_state": coverage_state,
            "selected_percent": round(selected_ratio * 100) if selected_ratio is not None else None,
            "observed_current": observed_current,
            "current_count_consistency": current_count_consistency,
            "observed_selected": observed_selected,
            "selected_count_consistency": selected_count_consistency,
            "unrepresented_pillars": unrepresented_pillars,
            "duplicate_pillars": duplicate_pillars,
            "unknown_pillars": unknown_pillars,
            "duplicate_pillars": duplicate_pillars,
            "unknown_pillars": unknown_pillars,
            "complete_definition": scope["complete_definition"],
            "distribution": distribution,
            "unrepresented_count": unrepresented,
            "exceptions": exceptions,
            "exceptions_evaluation_status": exceptions_evaluation_status,
            "exception_summary": {
                "count": exception_count,
                "record_count": exception_count,
                "pillars": tuple(item["pillar"] for item in exceptions if item.get("pillar")),
                "material_count": sum(1 for item in exceptions if item["severity"] == "MATERIAL"),
                "watch_count": sum(1 for item in exceptions if item["severity"] == "WATCH"),
                "affected_requirement_count": affected_requirement_count,
            },
            "coverage_exception_affected_requirement_count": affected_requirement_count,
            "population_evaluation_status": "ESTABLISHED" if population_evaluated else "NOT_ESTABLISHED",
            "requirement_reconciliation": {
                "evaluation_status": "ESTABLISHED" if required is not None else "NOT_ESTABLISHED",
                "required": required,
                "selected": selected,
                "observed_selected": observed_selected,
                "selected_count_consistency": selected_count_consistency,
                "represented": represented,
                "current": current,
                "observed_current": observed_current,
                "current_count_consistency": current_count_consistency,
                "unrepresented": unrepresented,
                "stale": distribution["STALE"],
                "missing": distribution["MISSING"],
                "unavailable": distribution["UNAVAILABLE"],
                "unresolved": distribution["UNRESOLVED"],
                "projection_errors": distribution["PROJECTION_ERROR"],
                "exception_records": exception_count,
                "affected_requirements": affected_requirement_count,
            },
            "interpretation": coverage_interpretation,
            "pillar_rows": pillar_rows,
            "coverage_exception_count": exception_count,
            "freshness_basis": {
                "status": "NOT_ESTABLISHED" if not pillar_rows or not any(row.get("freshness_policy_status") == "ESTABLISHED" for row in pillar_rows) else ("PARTIAL" if freshness_policy_missing else "ESTABLISHED"),
                "policy_status": "NOT_ESTABLISHED" if not pillar_rows or not any(row.get("freshness_policy_status") == "ESTABLISHED" for row in pillar_rows) else ("PARTIAL" if freshness_policy_missing else "ESTABLISHED"),
                "rule": "Snapshot currency is measured from the canonical UCS snapshot_state. This is not a source freshness evaluation and does not establish a source-specific freshness threshold.",
                "evaluation_status": "NOT_PERFORMED",
                "evaluation_authority": "CLAIM_OPERATIONS / UCS",
                "interpretation": "A source-authored policy may be carried into TI for inspection. TI does not evaluate source freshness or infer source observation time from snapshot generation or TVS verification timestamps.",
                "policy": tuple(
                    {"pillar": row["pillar"], "owner": row.get("freshness_policy_owner"), "source": row.get("freshness_policy_source"), "status": row.get("freshness_policy_status"), "policy": row.get("freshness_policy")}
                    for row in pillar_rows if row.get("freshness_policy_status") == "ESTABLISHED"
                ),
                "pillars_with_policy": tuple(row["pillar"] for row in pillar_rows if row.get("freshness_policy_status") == "ESTABLISHED"),
                "pillars_without_policy": freshness_policy_missing,
                "observation_times": tuple(
                    {
                        "pillar": row["pillar"],
                        "snapshot_generated_at": row["snapshot_generated_at"],
                        "snapshot_timestamp_basis": row.get("snapshot_timestamp_basis"),
                        "source_observed_at": row["source_observed_at"],
                        "source_observation_timestamp_basis": row.get("source_observation_timestamp_basis"),
                        "verification_verified_at": row.get("verification_verified_at"),
                        "verification_timestamp_basis": row.get("verification_timestamp_basis"),
                        "last_successful_refresh": row["last_successful_refresh"],
                    }
                    for row in pillar_rows
                ),
            },
        },
        "confidence": {
            "classification": state.confidence,
            "dimensions": tuple(dimension_rows),
            "basis": determination["basis"],
            "determination": determination,
            "determination_trace": determination,
            "dimension_count": len(dimension_rows),
            "limitations": limitations,
            "constrained_pillar_count": len(determination["constrained_pillars"]),
        },
        "readiness": readiness,
        "constraint_chain": constraint_chain,
        "contextual_reconsideration": {
            "status": "CONTEXT_SUPPLIED" if state.contextual_reconsideration_reasons else "NOT_ESTABLISHED",
            "owner": OWNER,
            "reasons": tuple(state.contextual_reconsideration_reasons),
            "interpretation": "Contextual reconsideration reasons explain why review may be considered; they do not establish a formal Temporal Trust event, trigger, affected scope or revalidation requirement.",
            "formal_revalidation_status": revalidation["status"],
            "formal_revalidation_owner": "TEMPORAL_TRUST",
        },
        "constraint_register_status": "EVALUATED" if state.pillar_states else "NOT_ESTABLISHED",
        "dependency_health": {
            **dict(state.dependency_health),
            "rows": dependency_rows,
            "required": required,
            "current": current,
            "limited_count": sum(1 for pillar in state.pillar_states if _text(pillar.dependency_health) in {"CURRENT_LIMITED", "LIMITED"}) if state.pillar_states else None,
            "evaluation_status": "ESTABLISHED" if state.pillar_states else "NOT_ESTABLISHED",
        },
        "executive": {
            "coverage": {
                "state": coverage_state,
                "current": current,
                "required": required,
                "current_percent": _percent(current_ratio),
                "exception_count": exception_count,
                "evaluation_status": "ESTABLISHED" if required is not None else "NOT_ESTABLISHED",
            },
            "confidence": {
                "classification": state.confidence,
                "dimension_count": len(dimension_rows),
                "constrained_dimension_count": len(determination["constraints"]),
                "determination_trace_status": confidence_trace_status,
            },
            "readiness": {
                "state": state.readiness.state,
                "blocker_count": len(readiness_blockers) if state.pillar_states else (0 if readiness_blockers else None),
                "limitation_count": len(readiness_limitations) if state.pillar_states or readiness_limitations else None,
                "blocker_evaluation_status": "ESTABLISHED" if state.pillar_states or readiness_blockers else "NOT_ESTABLISHED",
                "limitation_evaluation_status": "ESTABLISHED" if state.pillar_states or readiness_limitations else "NOT_ESTABLISHED",
                "revalidation_status": revalidation["status"],
            },
        },
        "monitoring": {
            "verification_coverage": graphs.get("verification_coverage_graph") or {},
            "pillar_coverage_heatmap": graphs.get("pillar_coverage_heatmap_graph") or {},
            "readiness_state": graphs.get("capital_allocation_readiness_state_graph") or {},
            "confidence_quality": confidence_quality_graph,
        },
        "graphs": {
            "verification_coverage_graph": graphs.get("verification_coverage_graph") or {},
            "pillar_coverage_heatmap_graph": graphs.get("pillar_coverage_heatmap_graph") or {},
            "capital_allocation_readiness_state_graph": graphs.get("capital_allocation_readiness_state_graph") or {},
            "confidence_evidence_quality_graph": confidence_quality_graph,
        },
        "methodology": {
            "model": METHODOLOGY,
            "coverage_model": "REQUIRED_SELECTED_REPRESENTED_CURRENT_EXCEPTION_RECONCILIATION",
            "confidence_model": "CANONICAL_FIVE_DIMENSION_RULE_TRACE_WITHOUT_COMPOSITE_SCORE",
            "readiness_model": "PURPOSE_SCOPED_CANONICAL_READINESS_WITH_EXPLICIT_BLOCKERS_LIMITATIONS_AND_TEMPORAL_AUTHORITY",
            "browser_calculation": False,
            "numeric_composite": False,
            "state_score": False,
            "historical_inference": False,
            "owners": {
                "coverage": "TRUST_INTELLIGENCE",
                "evidence": "CLAIM_OPERATIONS",
                "verification": "TVS",
                "freshness": "CLAIM_OPERATIONS_UCS",
                "analytics": "DAS",
                "performance": "TPS",
                "temporal": "TEMPORAL_TRUST",
            },
        },
        "provenance": {
            "snapshot_id": snapshot_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "workspace_id": workspace_id,
            "generated_at": generated_at,
            "projection_version": projection_version,
            "methodology_version": methodology_version,
            "source": "CANONICAL_TI_STATE_SYNTHESIS",
            "owner": OWNER,
            "verification_owner": "TVS",
            "analytics_owner": "DAS",
            "performance_owner": "TPS",
            "temporal_owner": "TEMPORAL_TRUST",
            "requirement_profile_version": state.coverage.get("requirement_profile_version"),
            "requirement_scope_status": scope["status"],
        },
        "interpretation_boundaries": (
            "Coverage describes representation and currency of the declared lower-pillar dependency scope; it does not establish substantive evidence sufficiency, verification quality or claim truth.",
            "Availability does not imply verification quality. Confidence is component-based and is not a universal trust score.",
            "Readiness is scoped to an explicitly established reliance purpose; absent purpose approval remains NOT_ESTABLISHED.",
            "Missing or unavailable information is not silently converted into a negative truth claim or a known zero.",
            "Historical readiness is shown only where canonical persistence establishes retained observations.",
        ),
        "limitations": limitations,
        "basis": "CANONICAL_TI_COVERAGE_CONFIDENCE_READINESS",
    }
