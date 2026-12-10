from __future__ import annotations

from typing import Any, Mapping

from .models import CanonicalTrustIntelligenceState

SUBDOMAIN_ID = "TI-07"
SUBDOMAIN_NAME = "Revalidation Trigger & Scope Planning"
OWNER = "TEMPORAL_TRUST"


def project(
    state: CanonicalTrustIntelligenceState,
    plan: Mapping[str, Any],
    temporal_context: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "subdomain_id": SUBDOMAIN_ID,
        "subdomain": SUBDOMAIN_NAME,
        "owner": OWNER,
        "state": state.revalidation_trigger_state,
        "required": (bool(plan.get("required")) if plan.get("required") is not None else None),
        "required_supplied": plan.get("required_supplied") is True,
        "determination_state": plan.get("determination_state") or (
            "REQUIRED" if plan.get("required") is True
            else "NOT_REQUIRED" if plan.get("required_supplied") is True and plan.get("required") is False
            else "NOT_ESTABLISHED"
        ),
        "triggers": tuple(state.revalidation_triggers),
        "affected_pillars": tuple(plan.get("affected_pillars") or ()),
        "minimum_scopes": tuple(plan.get("minimum_scopes") or ()),
        "open_requests": tuple(plan.get("open_requests") or ()),
        "last_event_id": plan.get("last_event_id"),
        "temporal_context": dict(temporal_context),
        "basis": "TEMPORAL_TRUST_REVALIDATION_STATE_AND_MINIMUM_SCOPE",
        "limitations": tuple(plan.get("limitations") or ()),
    }
