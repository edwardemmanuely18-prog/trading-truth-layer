from __future__ import annotations

from typing import Any, Mapping

from .models import CanonicalTrustIntelligenceState

SUBDOMAIN_ID = "TI-05"
SUBDOMAIN_NAME = "Trust Stability & Trend"
OWNER = "TRUST_INTELLIGENCE"


def project(
    state: CanonicalTrustIntelligenceState,
    stability: Mapping[str, Any],
    trend: Mapping[str, Any],
    *,
    snapshot: Any = None,
) -> dict[str, Any]:
    """Project state history and an explicit comparison outcome for TI-05.

    This layer exposes the governed prior/current relationship. It does not infer
    improvement/deterioration from categorical state ordering or claim causation.
    """
    prior_state = stability.get("prior_state") or state.diligence_delta.prior_state
    current_state = stability.get("current_state") or state.current_state
    comparison_status = str(stability.get("comparison_status") or "NOT_ESTABLISHED").upper()
    prior_at = stability.get("prior_observed_at")
    current_at = stability.get("current_observed_at")
    if comparison_status == "ESTABLISHED" and prior_state and current_state:
        if str(prior_state).upper() == str(current_state).upper():
            transition_state = "NO_STATE_CHANGE_OBSERVED"
            changed = False
            reason = "Prior and current canonical states match across the established temporal comparison basis."
        else:
            transition_state = "STATE_CHANGED"
            changed = True
            reason = "The prior and current canonical states differ. This establishes a state transition, not improving or deteriorating direction."
    else:
        transition_state = "NOT_ESTABLISHED"
        changed = None
        reason = "A valid chronological and methodology-comparable prior/current state pair is not established."
    temporal_context = getattr(snapshot, "temporal_context", None)
    if not isinstance(temporal_context, Mapping):
        temporal_context = {}
    supplied_revalidation = temporal_context.get("revalidation_required") if temporal_context.get("revalidation_required_supplied") else None
    if not isinstance(supplied_revalidation, bool):
        supplied_revalidation = None
    temporal_revalidation_state = (
        "REQUIRED" if supplied_revalidation is True
        else "NOT_REQUIRED" if supplied_revalidation is False
        else "NOT_ESTABLISHED"
    )
    state_transition = {
        "state": transition_state,
        "changed": changed,
        "previous_state": prior_state,
        "current_state": current_state,
        "previous_observed_at": prior_at,
        "current_observed_at": current_at,
        "comparison_status": comparison_status,
        "basis": stability.get("basis") or "CANONICAL_TI_STATE_HISTORY_AND_TEMPORAL_CONTEXT",
        "reason": reason,
        "event_reference": temporal_context.get("last_event_id"),
        "revalidation_state": temporal_revalidation_state,
        "affected_pillars": temporal_context.get("affected_pillars") or (),
        "limitations": tuple(stability.get("limitations") or ()),
    }
    return {
        "subdomain_id": SUBDOMAIN_ID,
        "subdomain": SUBDOMAIN_NAME,
        "owner": OWNER,
        "stability": dict(stability),
        "trend": dict(trend),
        "state_transition": state_transition,
        "previous_state": prior_state,
        "current_state": current_state,
        "revalidation_state": temporal_revalidation_state,
        "basis": "CANONICAL_TI_STATE_HISTORY_AND_TEMPORAL_CONTEXT",
        "limitations": tuple(state.limitations),
    }
