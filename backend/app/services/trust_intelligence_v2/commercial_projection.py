from __future__ import annotations

from copy import deepcopy
from collections.abc import Mapping
from typing import Any


_TEMPORAL_TOP_LEVEL_FIELDS = frozenset({
    "workspace_id", "source", "owner", "status", "read_mode",
    "determination_state", "determination_established", "determination",
    "required", "temporal_state_distribution", "trigger_event_count",
    "material_event_count", "event_page_count", "affected_claim_count",
    "affected_scope_count", "affected_pillars", "affected_pillar_count",
    "unresolved_trigger_count", "resolution_count", "request_count",
    "open_request_count", "request_status_counts", "assessment_determination_status",
    "analytical_observations_excluded", "state_observations_excluded",
    "observation_records_excluded", "events_may_be_truncated",
    "requests_may_be_truncated", "limitations",
})

_TEMPORAL_DETERMINATION_FIELDS = frozenset({
    "state", "required", "determination_established", "basis",
})

_TEMPORAL_DISTRIBUTION_FIELDS = frozenset({
    "source", "owner", "status", "population_count", "state_distribution",
    "latest_state_updated_at", "state_records", "state_records_returned",
    "state_records_truncated", "basis",
})

_TEMPORAL_STATE_FIELDS = frozenset({
    "claim_id", "version_number", "current_state", "revalidation_required",
    "updated_at", "owner",
})

_TEMPORAL_EVENT_FIELDS = frozenset({
    "event_id", "event_type", "materiality", "effective_at", "observed_at",
})

_TEMPORAL_REVALIDATION_STATE_FIELDS = frozenset({
    "state", "required", "required_supplied", "determination_state",
    "last_event_id",
})

_TEMPORAL_CONTEXT_FIELDS = frozenset({
    "evaluation_status", "prior_state", "prior_generated_at",
    "prior_timestamp_basis", "prior_methodology_version", "prior_snapshot_id",
    "revalidation_required", "revalidation_required_supplied",
    "revalidation_status", "revalidation_state", "trigger_state",
    "last_event_id", "current_state", "last_observed_at",
    "latest_observed_at", "observed_at", "generated_at", "updated_at",
    "owner", "source", "basis", "methodology_version",
})


def _pick_fields(value: Any, allowed: frozenset[str]) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    return {key: deepcopy(item) for key, item in value.items() if key in allowed}


def _project_temporal_overview(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    result = _pick_fields(value, _TEMPORAL_TOP_LEVEL_FIELDS)

    if isinstance(value.get("determination"), Mapping):
        result["determination"] = _pick_fields(
            value["determination"], _TEMPORAL_DETERMINATION_FIELDS
        )
    if isinstance(value.get("revalidation_state"), Mapping):
        result["revalidation_state"] = _pick_fields(
            value["revalidation_state"], _TEMPORAL_REVALIDATION_STATE_FIELDS
        )

    distribution = value.get("temporal_state_distribution")
    if isinstance(distribution, Mapping):
        projected_distribution = _pick_fields(
            distribution, _TEMPORAL_DISTRIBUTION_FIELDS - {"state_records"}
        )
        raw_states = distribution.get("state_records")
        if isinstance(raw_states, (list, tuple)):
            projected_distribution["state_records"] = [
                _pick_fields(row, _TEMPORAL_STATE_FIELDS)
                for row in raw_states
                if isinstance(row, Mapping)
            ]
        result["temporal_state_distribution"] = projected_distribution

    raw_events = value.get("trigger_events")
    if isinstance(raw_events, (list, tuple)):
        # Overview needs a latest-event label only. Event resolutions, request
        # relationships, before/after payloads and full event registers remain
        # on the advanced Material Change / Revalidation surfaces.
        summaries = [
            _pick_fields(event, _TEMPORAL_EVENT_FIELDS)
            for event in raw_events
            if isinstance(event, Mapping)
        ]
        summaries.sort(
            key=lambda event: str(event.get("effective_at") or event.get("observed_at") or ""),
            reverse=True,
        )
        result["trigger_events"] = summaries[:1]

    return result


def build_core_ti_overview_projection(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return the Professional-tier TI Overview projection without advanced registers.

    Canonical overview state, source provenance, pillar summaries, overview graphs,
    and the separate paginated Claim Operations history endpoint are preserved.
    All standalone TI-01..TI-08 subdomain read models, the advanced revalidation
    graph, and detailed Temporal Trust request/event registers are omitted. Inputs
    are never mutated.
    """
    result = deepcopy(dict(payload))
    result["subdomains"] = {}

    # Older materializer generations expose internal subdomain copies under
    # these compatibility envelopes. Clear every subdomain copy so no detailed
    # TI-01..TI-08 read model can be recovered through a fallback response path.
    for envelope_key in ("trust_intelligence", "elite_analytics"):
        envelope = result.get(envelope_key)
        if isinstance(envelope, Mapping):
            projected_envelope = deepcopy(dict(envelope))
            projected_envelope["subdomains"] = {}
            for key in ("temporal_context", "canonical_state"):
                nested = projected_envelope.get(key)
                if isinstance(nested, Mapping):
                    nested_projection = deepcopy(dict(nested))
                    if key == "temporal_context":
                        projected_envelope[key] = _pick_fields(
                            nested_projection, _TEMPORAL_CONTEXT_FIELDS
                        )
                    else:
                        if isinstance(nested_projection.get("temporal_context"), Mapping):
                            nested_projection["temporal_context"] = _pick_fields(
                                nested_projection["temporal_context"], _TEMPORAL_CONTEXT_FIELDS
                            )
                        projected_envelope[key] = nested_projection
            for key in ("decision_context", "decision_context_support", "temporal_revalidation_context", "revalidation_plan"):
                projected_envelope.pop(key, None)
            result[envelope_key] = projected_envelope

    if isinstance(result.get("canonical_state"), Mapping):
        canonical = deepcopy(dict(result["canonical_state"]))
        if isinstance(canonical.get("temporal_context"), Mapping):
            canonical["temporal_context"] = _pick_fields(
                canonical["temporal_context"], _TEMPORAL_CONTEXT_FIELDS
            )
        result["canonical_state"] = canonical
    if isinstance(result.get("temporal_context"), Mapping):
        result["temporal_context"] = _pick_fields(
            result["temporal_context"], _TEMPORAL_CONTEXT_FIELDS
        )
    result.pop("decision_context_support", None)
    if isinstance(result.get("graphs"), Mapping):
        overview_graphs = deepcopy(dict(result["graphs"]))
        overview_graphs.pop("revalidation_graph", None)
        result["graphs"] = overview_graphs

    if "workspace_temporal_monitoring" in result:
        result["workspace_temporal_monitoring"] = _project_temporal_overview(
            result.get("workspace_temporal_monitoring")
        )

    return result
