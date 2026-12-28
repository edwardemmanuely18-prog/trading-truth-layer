from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import cast, func
from sqlalchemy.dialects.postgresql import JSONPATH
from sqlalchemy.orm import Session

from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotCurrent

PROFILE_BLOCKED_KEYS = frozenset({
    "password", "passcode", "secret", "token", "authorization", "credential",
    "api_key", "access_key", "private_key", "session", "email", "phone",
    "mobile", "contact", "address", "ssn", "passport", "national_id",
    "tax_id", "bank_account", "account_number", "routing_number", "iban",
    "bic", "swift_code", "date_of_birth", "birth_date", "first_name",
    "last_name", "full_name", "person_name", "owner_name", "actor_id",
    "actor_user_id", "principal_id", "initiated_by_user_id", "assigned_by_user_id",
    "account_id", "account_name", "broker_account_id", "broker_account_name",
    "provider_account_id", "customer_id", "client_id", "user_id", "member_id",
    "canonical_payload", "provenance_payload", "raw_payload", "payload_transport",
})


def profile_safe_value(value: Any, *, depth: int = 0, max_list_items: int = 40) -> Any:
    """Bound JSON-safe owner-domain output; remove identifiers and sensitive values."""
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else None
    if isinstance(value, str):
        rendered = value.strip()
        return rendered[:700] if rendered else None
    if depth >= 4:
        return None
    if isinstance(value, Mapping):
        output: dict[str, Any] = {}
        for raw_key, raw_value in list(value.items())[:80]:
            key = str(raw_key).strip()
            normalized = key.lower().replace("-", "_")
            if not key or normalized in PROFILE_BLOCKED_KEYS:
                continue
            safe = profile_safe_value(raw_value, depth=depth + 1, max_list_items=max_list_items)
            if safe is not None:
                output[key] = safe
        return output
    if isinstance(value, (list, tuple)):
        return [
            safe for raw in list(value)[:max(0, min(int(max_list_items), 200))]
            if (safe := profile_safe_value(raw, depth=depth + 1, max_list_items=max_list_items)) is not None
        ]
    if hasattr(value, "value"):
        return profile_safe_value(value.value, depth=depth + 1, max_list_items=max_list_items)
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            return None
    return None


def profile_current_snapshot_row(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
):
    """Select bounded projections from the latest hash-current immutable claim snapshot."""
    bundle = UCSClaimSnapshotCurrent.bundle_json
    analytics = bundle["analytics"]
    performance = bundle["performance"]
    observed_scope = bundle["observed_scope"]
    evidence = bundle["evidence"]
    relationships = bundle["relationships"]

    analytics_fields = (
        "domain_outputs", "domain_output_states", "domain_output_metadata",
        "metric_contexts", "population_context", "metrics", "equity_curve",
        "timeline", "trade_distribution", "pnl", "exposure",
        "domain_output_count", "domain_computed_count", "domain_unavailable_count",
        "domain_insufficient_count", "domain_not_applicable_count", "domain_unknown_count",
        "analytical_coverage_ratio", "claim_profile_version", "analytics_version",
        "analytics_families", "domains_executed", "interpretation",
        "applicable_output_count", "applicable_output_coverage_ratio",
        "warnings", "limitations", "generated_at",
    )
    performance_fields = (
        "available", "version", "trade_count", "net_profit", "gross_profit",
        "gross_loss", "profit_factor", "expectancy", "average_win", "average_loss",
        "payoff_ratio", "winning_trades", "losing_trades", "win_rate", "loss_rate",
        "max_drawdown", "recovery_factor", "volatility", "sharpe", "sortino",
        "performance_band", "workspace_scope", "generated_at", "derived_outputs",
        "derived_output_states", "derived_output_metadata",
    )
    observed_fields = (
        "registry_evidence_ids", "registry_snapshot_id", "evidence_count",
        "source_count", "evidence_types", "resolution_status", "generated_at",
    )
    evidence_fields = (
        "source_count", "evidence_count", "evidence_type_count", "evidence_type_counts",
        "eligible_evidence_type_counts", "coverage_ratio", "object_coverage_ratio",
        "eligible_object_coverage_ratio", "evidence_class_coverage_ratio",
        "observed_required_evidence_class_count", "required_evidence_class_count",
        "eligible_required_evidence_class_count", "eligible_evidence_class_coverage_ratio",
        "required_evidence_coverage_ratio", "source_count_state", "independent_source_count",
        "coverage_basis", "mapped_count", "eligible_count", "excluded_count",
        "mapped_excluded_count", "unmapped_count", "non_eligible_or_unmapped_count",
        "required_requirement_count", "mapped_required_requirement_count",
        "requirement_mapping_coverage_ratio", "matched_required_requirement_count",
        "missing_required_requirement_count", "requirement_status", "evidence_quality",
        "primary_tier", "freshness_status", "reconciliation_status", "missing_required",
        "conflicts", "capabilities", "registry_snapshot_id", "registry_generated_at",
        "generated_at",
    )
    relationship_fields = (
        "supports", "consumed_by", "depends_on", "related_claims", "relationship_edges",
        "relationship_summary", "materialization_status", "intelligence_version",
        "generated_at",
    )
    columns = [
        UCSClaimSnapshotCurrent.snapshot_revision_id,
        UCSClaimSnapshotCurrent.composite_snapshot_id,
        UCSClaimSnapshotCurrent.source_claim_hash,
        UCSClaimSnapshotCurrent.provenance_status,
        UCSClaimSnapshotCurrent.generated_at,
    ]
    columns.extend(
        (
            func.jsonb_path_query_array(analytics[key], cast("$[0 to 14]", JSONPATH)).label(f"analytics__{key}")
            if key == "metrics"
            else func.jsonb_path_query_array(analytics[key], cast("$[0 to 39]", JSONPATH)).label(f"analytics__{key}")
            if key in {"equity_curve", "timeline"}
            else analytics[key].label(f"analytics__{key}")
        )
        for key in analytics_fields
    )
    columns.extend(performance[key].label(f"performance__{key}") for key in performance_fields)
    columns.extend(observed_scope[key].label(f"observed__{key}") for key in observed_fields)
    columns.extend(evidence[key].label(f"evidence__{key}") for key in evidence_fields)
    columns.extend(relationships[key].label(f"relationships__{key}") for key in relationship_fields)

    row = (
        db.query(*columns)
        .filter(
            UCSClaimSnapshotCurrent.workspace_id == int(workspace_id),
            UCSClaimSnapshotCurrent.claim_id == int(claim_id),
            UCSClaimSnapshotCurrent.version_number == int(version_number),
        )
        .limit(1)
        .first()
    )
    if row is None:
        return None

    values = row._mapping if hasattr(row, "_mapping") else {}
    offset = 5

    def collect(fields: tuple[str, ...], prefix: str) -> dict[str, Any]:
        nonlocal offset
        result: dict[str, Any] = {}
        for field in fields:
            result[field] = values.get(f"{prefix}__{field}") if values else row[offset]
            offset += 1
        return {key: value for key, value in result.items() if value is not None}

    return (
        row[0],
        row[1],
        row[2],
        row[3],
        row[4],
        collect(analytics_fields, "analytics"),
        collect(performance_fields, "performance"),
        collect(observed_fields, "observed"),
        collect(evidence_fields, "evidence"),
        collect(relationship_fields, "relationships"),
    )


def profile_iso(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return value.isoformat()
    except Exception:
        return str(value)[:120]
