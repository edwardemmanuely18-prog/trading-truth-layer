from __future__ import annotations

from typing import Any, Mapping
import json
import zlib

TI_HISTORY_PROJECTION_SCHEMA_VERSION = 2

TI_WORKSPACE_ANALYTICS_FIELDS = (
    "domain_outputs", "domain_output_states", "domain_output_metadata",
    "analytical_coverage_ratio", "analytics_version", "registry_snapshot_id",
    "domain_output_count", "domain_computed_count", "domain_unavailable_count",
    "domain_insufficient_count", "domain_not_applicable_count", "domain_unknown_count",
    "domains_executed", "warnings", "limitations", "metrics", "metric_contexts",
    "analytics_families", "elite_relationships", "interpretation", "generated_at",
)

TI_WORKSPACE_PERFORMANCE_FIELDS = (
    "available", "version", "trade_count", "net_profit", "gross_profit", "gross_loss",
    "profit_factor", "expectancy", "average_win", "average_loss", "payoff_ratio",
    "winning_trades", "losing_trades", "win_rate", "loss_rate", "max_drawdown",
    "recovery_factor", "volatility", "sharpe", "sortino", "performance_band",
    "generated_at", "derived_outputs", "derived_output_states", "derived_output_metadata",
)

_ANALYTICS_SEQUENCE_FIELDS = {
    "domains_executed", "warnings", "limitations", "analytics_families", "elite_relationships",
}
_PERFORMANCE_MAPPING_FIELDS = {"derived_outputs", "derived_output_states", "derived_output_metadata"}


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _jsonb_path_coalesce(primary: Mapping[str, Any], fallback: Mapping[str, Any], key: str) -> Any:
    """Mirror PostgreSQL JSONB path COALESCE, preserving an explicit JSON null."""
    return primary[key] if key in primary else fallback.get(key)


def compact_source_metric_inventory(value: Any) -> dict[str, Any]:
    """Mirror the existing IEC disclosure filter and retain truncation provenance."""
    if not isinstance(value, Mapping):
        return {
            "status": "NOT_YET_MATERIALIZED", "contract_version": None, "summary": {},
            "items": [], "items_returned": 0, "items_total": 0, "items_truncated": False,
            "owner": "IEC_CLAIM_OPERATIONS", "source_reported_not_independently_verified": True,
        }
    raw_summary = value.get("summary") if isinstance(value.get("summary"), Mapping) else {}
    summary_keys = (
        "source_metric_records", "eligible_supporting", "eligible_source_reported_unmapped",
        "mapped_but_excluded", "unmapped_candidates", "mapping_metadata_incomplete",
        "mapping_applicability_conflicts", "mapping_applicability_missing", "dimension_conflicts",
        "non_numeric_values", "not_applicable_to_claim", "mapping_contract_approved",
        "scope_eligible_values_disclosed", "eligible_values_disclosed",
        "diagnostic_graphable_source_reported_observations", "diagnostic_graph_withheld_or_not_graphable",
    )
    summary = {key: raw_summary.get(key) for key in summary_keys if raw_summary.get(key) is not None}
    raw_items = value.get("items") if isinstance(value.get("items"), (list, tuple)) else ()
    item_fields = (
        "evidence_id", "native_key", "source_metric_key", "canonical_metric_key_basis", "label",
        "source_system_id", "source_adapter_family", "source_schema_version", "producer", "producer_version",
        "source_environment", "source_reported_value", "value_disclosed", "scope_eligible",
        "scope_eligibility_explicit", "scope_status", "mapping_current", "freshness_status",
        "source_authority_status", "reconciliation_status", "conflict_status", "source_reported_unit",
        "source_reported_currency", "quantity_dimension", "metric_definition_id", "period_semantics",
        "period_start", "period_end", "reported_at", "granularity", "scope", "methodology_name",
        "methodology_version", "input_basis", "limitations", "mapping_status", "mapping_reason",
        "mapping_version", "mapping_fingerprint", "target_semantic_type", "approved_requirement_targets",
        "evidence_role", "approved_claim_types", "supporting_claim_candidates", "claim_applicability_basis",
        "claim_disposition", "eligible_for_claim", "matched_requirements", "exclusion_reasons",
        "source_reported_not_independently_verified", "diagnostic_visualization_state",
        "diagnostic_visualization_mode", "diagnostic_visualization_graphable",
        "diagnostic_visualization_time_basis", "diagnostic_visualization_reasons", "generated_at",
    )
    items = []
    for raw in raw_items[:200]:
        if not isinstance(raw, Mapping):
            continue
        item = {key: raw.get(key) for key in item_fields if key in raw}
        if item.get("value_disclosed") is not True:
            item.pop("source_reported_value", None)
        items.append(item)
    try:
        total = max(len(items), int(value.get("items_total", len(raw_items))))
    except (TypeError, ValueError, OverflowError):
        total = len(raw_items)
    already_compacted = (
        value.get("owner") == "IEC_CLAIM_OPERATIONS"
        and value.get("source_reported_not_independently_verified") is True
    )
    status = value.get("status") if already_compacted else None
    if status not in {"AVAILABLE", "PARTIAL", "NOT_YET_MATERIALIZED"}:
        status = "AVAILABLE" if value.get("contract_version") else "PARTIAL"
    return {
        "status": status,
        "contract_version": value.get("contract_version"),
        "claim_type": value.get("claim_type"),
        "policy": value.get("policy"),
        "summary": summary,
        "items": items,
        "items_returned": len(items),
        "items_total": total,
        "items_truncated": bool(value.get("items_truncated")) or total > len(items),
        "owner": "IEC_CLAIM_OPERATIONS",
        "source_reported_not_independently_verified": True,
    }


def compact_verification(value: Any) -> dict[str, Any]:
    """Mirror the established TVS-to-TI verification transport contract."""
    if not isinstance(value, Mapping):
        return {}
    sources = tuple(source for source in (
        value,
        value.get("result") if isinstance(value.get("result"), Mapping) else None,
        value.get("metadata") if isinstance(value.get("metadata"), Mapping) else None,
        value.get("certificate") if isinstance(value.get("certificate"), Mapping) else None,
    ) if isinstance(source, Mapping))

    def first(*keys: str) -> Any:
        for source in sources:
            for key in keys:
                candidate = source.get(key)
                if candidate is not None:
                    return candidate
        return None

    def first_mapping(*keys: str) -> dict[str, Any]:
        for source in sources:
            for key in keys:
                candidate = source.get(key)
                if isinstance(candidate, Mapping):
                    return dict(candidate)
        return {}

    fields = {
        "available": first("available"), "version": first("version", "tvs_version"),
        "verification_score": first("verification_score", "score"),
        "verification_maximum": first("verification_maximum", "maximum_points", "maximum"),
        "assessed_verification_score": first("assessed_verification_score", "assessed_earned_score"),
        "assessed_verification_maximum": first("assessed_verification_maximum", "assessed_maximum_score"),
        "score_basis": first("score_basis"), "verification_band": first("verification_band", "band"),
        "verification_state": first("verification_state", "state"), "evidence_score": first("evidence_score"),
        "integrity_score": first("integrity_score"), "governance_score": first("governance_score"),
        "transparency_score": first("transparency_score"), "stability_score": first("stability_score"),
        "network_score": first("network_score"), "review_score": first("review_score"),
        "dispute_score": first("dispute_score"), "evidence_maximum": first("evidence_maximum"),
        "integrity_maximum": first("integrity_maximum"), "governance_maximum": first("governance_maximum"),
        "transparency_maximum": first("transparency_maximum"), "stability_maximum": first("stability_maximum"),
        "network_maximum": first("network_maximum"), "review_maximum": first("review_maximum"),
        "dispute_maximum": first("dispute_maximum"),
        "certificate_id": first("certificate_id", "verification_certificate_id"),
        "notes": first("notes"), "limitations": first("limitations"),
        "generated_at": first("generated_at", "issued_at"),
        "verified_at": first("verified_at", "generated_at", "issued_at"),
        "assessment_coverage_ratio": first("assessment_coverage_ratio"),
        "assessment_state": first("assessment_state"),
    }
    compact = {key: candidate for key, candidate in fields.items() if candidate is not None}
    compact["component_states"] = first_mapping("component_states")
    compact["component_details"] = first_mapping("component_details")
    compact["component_scores"] = first_mapping("component_scores")
    if not compact["component_states"] or not compact["component_details"]:
        for source in sources:
            components = source.get("components")
            if not isinstance(components, (list, tuple)):
                continue
            states, details = dict(compact["component_states"]), dict(compact["component_details"])
            for component in components:
                if not isinstance(component, Mapping):
                    continue
                name = str(component.get("component") or component.get("name") or "").strip()
                if not name:
                    continue
                state = component.get("assessment_state") or component.get("state")
                if state is not None:
                    states.setdefault(name, str(state))
                detail = {key: val for key, val in component.items() if key not in {"component", "name"}}
                if detail:
                    details.setdefault(name, detail)
            compact["component_states"], compact["component_details"] = states, details
    return compact


def compact_claim_intelligence(value: Any) -> dict[str, Any]:
    """Retain canonical Claim Intelligence fields consumed by TI."""
    if not isinstance(value, Mapping):
        return {}
    allowed = (
        "analytical_interpretations", "relationships", "claim_intelligence_relationships",
        "intelligence_summary", "confidence", "institutional_verdict", "context", "scope_summary",
        "evidence_posture", "analytical_posture", "temporal_posture", "limitations", "generated_at",
    )
    return {key: value.get(key) for key in allowed if key in value}


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def build_ti_history_projection_values(
    *, workspace_id: int, claim_id: int, version_number: int, composite_snapshot_id: str,
    snapshot_revision_id: str | None, source_kind: str, source_claim_hash: str | None,
    bundle_json: Mapping[str, Any], trust_projection_json: Mapping[str, Any] | None, generated_at: Any,
) -> dict[str, Any]:
    """Build the compact workspace-history contract without mutating canonical sources."""
    bundle, manifest = _mapping(bundle_json), _mapping(trust_projection_json)
    projected_analytics = _mapping(manifest.get("analytics"))
    canonical_analytics = _mapping(bundle.get("analytics"))
    projected_performance = _mapping(projected_analytics.get("performance"))
    canonical_performance = _mapping(bundle.get("performance"))

    if "available" in projected_analytics:
        analytics_available_value = projected_analytics["available"]
    elif "analytics_available" in manifest:
        analytics_available_value = manifest["analytics_available"]
    else:
        analytics_available_value = canonical_analytics.get("available")

    analytics: dict[str, Any] = {"available": bool(analytics_available_value)}
    for field in TI_WORKSPACE_ANALYTICS_FIELDS:
        analytics[field] = _jsonb_path_coalesce(projected_analytics, canonical_analytics, field)

    # The analytical-profile builder reads output metadata only for keys present
    # in analytics.domain_outputs. Large unmatched Elite metadata remains intact
    # in the canonical source for dedicated TI detail readers.
    domain_outputs = _mapping(analytics.get("domain_outputs"))
    raw_metadata = _mapping(analytics.get("domain_output_metadata"))
    matched_metadata = {key: raw_metadata[key] for key in domain_outputs if key in raw_metadata}
    missing_metadata_keys = sorted(key for key in domain_outputs if key not in matched_metadata)
    excluded_metadata_keys = sorted(key for key in raw_metadata if key not in domain_outputs)
    analytics["domain_outputs"] = domain_outputs
    analytics["domain_output_metadata"] = matched_metadata
    analytics["domain_output_states"] = _mapping(analytics.get("domain_output_states"))
    analytics["metric_contexts"] = _mapping(analytics.get("metric_contexts"))
    analytics["metrics"] = [
        dict(item) for item in (analytics.get("metrics") or []) if isinstance(item, Mapping)
    ] if isinstance(analytics.get("metrics"), (list, tuple)) else []
    for field in _ANALYTICS_SEQUENCE_FIELDS:
        value = analytics.get(field)
        analytics[field] = list(value) if isinstance(value, (list, tuple)) else []

    raw_inventory = _jsonb_path_coalesce(projected_analytics, manifest, "source_metric_inventory")
    analytics["source_metric_inventory"] = compact_source_metric_inventory(raw_inventory)

    performance: dict[str, Any] = {}
    for field in TI_WORKSPACE_PERFORMANCE_FIELDS:
        performance[field] = _jsonb_path_coalesce(projected_performance, canonical_performance, field)
    performance["available"] = bool(performance.get("available"))
    for field in _PERFORMANCE_MAPPING_FIELDS:
        performance[field] = _mapping(performance.get(field))

    verification_source = manifest["verification"] if "verification" in manifest else bundle.get("verification")
    intelligence_source = manifest["claim_intelligence"] if "claim_intelligence" in manifest else bundle.get("claim_intelligence")
    verification = compact_verification(verification_source)
    claim_intelligence = compact_claim_intelligence(intelligence_source)

    roots = (
        ("analytics", isinstance(manifest.get("analytics"), Mapping) or isinstance(bundle.get("analytics"), Mapping)),
        ("performance", isinstance(projected_analytics.get("performance"), Mapping) or isinstance(bundle.get("performance"), Mapping)),
        ("verification", isinstance(manifest.get("verification"), Mapping) or isinstance(bundle.get("verification"), Mapping)),
        ("claim_intelligence", isinstance(manifest.get("claim_intelligence"), Mapping) or isinstance(bundle.get("claim_intelligence"), Mapping)),
    )
    missing_fields = [name for name, present in roots if not present]
    coverage = {
        "analytics_source_present": roots[0][1],
        "performance_source_present": roots[1][1],
        "verification_source_present": roots[2][1],
        "claim_intelligence_source_present": roots[3][1],
        "domain_output_count": len(domain_outputs),
        "domain_output_metadata_count": len(matched_metadata),
        "domain_output_metadata_missing_keys": missing_metadata_keys,
        "domain_output_metadata_excluded_unmatched_count": len(excluded_metadata_keys),
        "domain_output_metadata_excluded_unmatched_keys": excluded_metadata_keys[:100],
        "source_metric_inventory_status": analytics["source_metric_inventory"].get("status"),
        "source_metric_inventory_items_returned": analytics["source_metric_inventory"].get("items_returned", 0),
        "source_metric_inventory_items_total": analytics["source_metric_inventory"].get("items_total", 0),
        "source_metric_inventory_items_truncated": bool(analytics["source_metric_inventory"].get("items_truncated")),
    }

    kind = str(source_kind or "").strip().upper()
    if kind not in {"IMMUTABLE_REVISION", "LEGACY_SNAPSHOT"}:
        raise ValueError("source_kind must be IMMUTABLE_REVISION or LEGACY_SNAPSHOT.")
    source_hash = str(source_claim_hash or "").strip().lower() or None
    hash_verified = bool(
        kind == "IMMUTABLE_REVISION" and source_hash is not None and len(source_hash) == 64
        and all(char in "0123456789abcdef" for char in source_hash)
    )
    if kind == "IMMUTABLE_REVISION" and (not snapshot_revision_id or not hash_verified):
        raise ValueError("Immutable revision projections require revision identity and verified source claim hash.")
    if kind == "LEGACY_SNAPSHOT" and (snapshot_revision_id is not None or source_hash is not None):
        raise ValueError("Legacy projections must not claim immutable revision/hash provenance.")

    analytics_available = bool(analytics["available"])
    source_projection_version = _int_or_none(manifest.get("projection_version"))
    # Keep the canonical JSONB documents for auditability/parity, but transport a
    # deterministic compressed envelope so large repeated JSON structures do not
    # expand to multi-megabyte UTF-8 payloads on every workspace read.
    envelope = {
        "analytics": analytics,
        "analytics_available": analytics_available,
        "performance": performance,
        "verification": verification,
        "claim_intelligence": claim_intelligence,
        "projection_version": source_projection_version,
    }
    envelope_bytes = json.dumps(
        envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    payload_zlib = zlib.compress(envelope_bytes, level=6)

    return {
        "workspace_id": int(workspace_id), "claim_id": int(claim_id), "version_number": int(version_number),
        "composite_snapshot_id": str(composite_snapshot_id),
        "snapshot_revision_id": str(snapshot_revision_id) if snapshot_revision_id else None,
        "source_kind": kind, "source_claim_hash": source_hash, "source_hash_verified": hash_verified,
        "projection_schema_version": TI_HISTORY_PROJECTION_SCHEMA_VERSION,
        "source_projection_version": source_projection_version,
        "analytics_available": analytics_available, "analytics_json": analytics,
        "performance_json": performance, "verification_json": verification,
        "claim_intelligence_json": claim_intelligence, "coverage_json": coverage,
        "projection_status": "PARTIAL" if missing_fields else "COMPLETE", "missing_fields": missing_fields,
        "payload_zlib": payload_zlib,
        "source_generated_at": generated_at,
    }
