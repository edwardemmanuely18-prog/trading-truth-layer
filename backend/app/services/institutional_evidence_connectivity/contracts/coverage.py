"""Coverage snapshot contract. It reports acquisition facts, not claim sufficiency."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .common import assert_no_secret_material, require_non_empty, require_utc_aware, utc_now, validate_availability_state
from .request import EvidenceScope, TimeScope


@dataclass(frozen=True, slots=True)
class CoverageItem:
    requirement_id: str
    evidence_family: str
    availability_state: str
    requested: bool
    capability_supported: bool | None
    access_authorized: bool | None
    returned: bool
    registered: bool
    expected_fields: tuple[str, ...] = ()
    observed_fields: tuple[str, ...] = ()
    expected_record_types: tuple[str, ...] = ()
    observed_record_types: tuple[str, ...] = ()
    requested_period: TimeScope = field(default_factory=TimeScope)
    returned_period: TimeScope = field(default_factory=TimeScope)
    request_scope: EvidenceScope = field(default_factory=EvidenceScope)
    requirement_scope: EvidenceScope = field(default_factory=EvidenceScope)
    returned_scope: dict[str, Any] = field(default_factory=dict)
    expected_count: int | None = None
    returned_count: int | None = None
    registered_evidence_refs: tuple[str, ...] = ()
    source_metric_keys: tuple[str, ...] = ()
    reason_codes: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    source_node_id: str | None = None
    route_id: str | None = None
    registered_source_metric_refs: tuple[str, ...] = ()
    proof_alternative_group_id: str | None = None
    proof_alternative_id: str | None = None
    minimum_independent_sources: int = 1
    source_metric_policy: str = "RAW_EVIDENCE_REQUIRED"
    required_source_metric_keys: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_non_empty(self.requirement_id, "requirement_id")
        require_non_empty(self.evidence_family, "evidence_family")
        validate_availability_state(self.availability_state)
        if self.expected_count is not None and self.expected_count < 0:
            raise ValueError("expected_count cannot be negative")
        if self.returned_count is not None and self.returned_count < 0:
            raise ValueError("returned_count cannot be negative")
        if bool(self.proof_alternative_group_id) != bool(self.proof_alternative_id):
            raise ValueError("proof alternative group and alternative IDs must be supplied together")
        if self.minimum_independent_sources < 1:
            raise ValueError("minimum_independent_sources must be >= 1")
        policy = str(self.source_metric_policy or "").strip().upper()
        if policy not in {"RAW_EVIDENCE_REQUIRED", "SOURCE_METRIC_ACCEPTABLE", "RAW_AND_SOURCE_METRIC"}:
            raise ValueError("unsupported source_metric_policy in coverage")
        object.__setattr__(self, "source_metric_policy", policy)
        metric_keys = tuple(sorted({str(value).strip().lower() for value in (self.required_source_metric_keys or ()) if str(value).strip()}))
        object.__setattr__(self, "required_source_metric_keys", metric_keys)
        if policy in {"SOURCE_METRIC_ACCEPTABLE", "RAW_AND_SOURCE_METRIC"} and not metric_keys:
            raise ValueError("source metric coverage requires explicit required_source_metric_keys")
        if self.registered and not (self.registered_evidence_refs or self.registered_source_metric_refs):
            raise ValueError("registered coverage requires a durable evidence or source-metric reference")
        assert_no_secret_material(self.returned_scope, field_name="coverage_item.returned_scope")


@dataclass(frozen=True, slots=True)
class CoverageSnapshot:
    snapshot_id: str
    workspace_id: int
    institutional_profile_id: str
    request_id: str
    run_id: str | None
    scope: EvidenceScope
    time_scope: TimeScope
    items: tuple[CoverageItem, ...]
    computed_at: datetime = field(default_factory=utc_now)
    version: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("snapshot_id", "institutional_profile_id", "request_id"):
            require_non_empty(getattr(self, name), name)
        if self.workspace_id <= 0:
            raise ValueError("workspace_id must be positive")
        if self.version < 1:
            raise ValueError("version must be >= 1")
        require_utc_aware(self.computed_at, "computed_at")
        assert_no_secret_material(self.metadata, field_name="coverage_snapshot.metadata")

    def summary(self) -> dict[str, int | float]:
        """Aggregate operational coverage by semantic requirement, OR-ing proof alternatives.

        Coverage remains descriptive: a registered acquisition is not a claim
        sufficiency or verification verdict. Within one alternative, independent
        source thresholds are retained; alternatives are combined with OR.
        """
        grouped: dict[str, dict[str, list[CoverageItem]]] = {}
        for item in self.items:
            semantic_key = item.proof_alternative_group_id or item.requirement_id
            alternative_key = item.proof_alternative_id or item.requirement_id
            grouped.setdefault(semantic_key, {}).setdefault(alternative_key, []).append(item)

        def alternative_matches(values: list[CoverageItem], predicate) -> bool:
            return any(predicate(item) for item in values)

        def alternative_registered(values: list[CoverageItem]) -> bool:
            # Acquisition coverage, not claim sufficiency. Combine raw/metric
            # components only within the same source node (or the same route
            # when legacy projections do not carry a source node).
            by_source: dict[str, list[CoverageItem]] = {}
            for index, item in enumerate(values):
                if not item.registered:
                    continue
                source_key = (
                    f"source:{item.source_node_id}"
                    if item.source_node_id
                    else f"route:{item.route_id}"
                    if item.route_id
                    else f"unattributed:{index}"
                )
                by_source.setdefault(source_key, []).append(item)

            def source_has_components(source_items: list[CoverageItem]) -> bool:
                registered_items = [item for item in source_items if item.registered]
                if not registered_items:
                    return False
                raw_complete = any(
                    bool(item.registered_evidence_refs)
                    and set(item.expected_record_types).issubset(set(item.observed_record_types))
                    and set(item.expected_fields).issubset(set(item.observed_fields))
                    for item in registered_items
                )
                metric_complete = any(
                    bool(item.registered_source_metric_refs)
                    and set(item.required_source_metric_keys).issubset(
                        {str(key).strip().lower() for key in item.source_metric_keys}
                    )
                    for item in registered_items
                )
                policies = {item.source_metric_policy for item in registered_items}
                if "RAW_AND_SOURCE_METRIC" in policies:
                    return raw_complete and metric_complete
                if "SOURCE_METRIC_ACCEPTABLE" in policies:
                    return metric_complete
                return raw_complete

            complete_sources = {
                source_key
                for source_key, source_items in by_source.items()
                if source_has_components(source_items)
            }
            minimum = max(item.minimum_independent_sources for item in values)
            # This count is a route/source-count threshold only. It does not
            # assert independence; downstream claim eligibility evaluates source
            # lineage and dependency relationships separately.
            known_source_nodes = {
                item.source_node_id
                for item in values
                if item.source_node_id and f"source:{item.source_node_id}" in complete_sources
            }
            if minimum <= 1:
                return bool(complete_sources)
            return len(known_source_nodes) >= minimum

        def count_if(predicate) -> int:
            return sum(
                1
                for alternatives in grouped.values()
                if any(predicate(values) for values in alternatives.values())
            )

        requested = count_if(lambda values: alternative_matches(values, lambda item: item.requested))
        registered = count_if(alternative_registered)
        alternative_count = sum(len(alternatives) for alternatives in grouped.values())
        alternative_group_count = sum(1 for alternatives in grouped.values() if len(alternatives) > 1)
        proof_alternatives_registered = sum(
            1 for alternatives in grouped.values()
            for values in alternatives.values()
            if alternative_registered(values)
        )
        proof_alternatives_with_known_gaps = sum(
            1 for alternatives in grouped.values()
            for values in alternatives.values()
            if alternative_matches(values, lambda item: bool(item.reason_codes or item.limitations))
        )
        # Requirement-level gaps are reported only when no approved OR branch
        # has any registered acquisition. Individual branch limitations remain
        # visible in proof_alternatives_with_known_gaps.
        requirements_with_known_gaps = sum(
            1 for alternatives in grouped.values()
            if not any(alternative_registered(values) for values in alternatives.values())
            and any(
                alternative_matches(values, lambda item: bool(item.reason_codes or item.limitations))
                for values in alternatives.values()
            )
        )
        return {
            "requirements_requested": requested,
            "requirements_supported": count_if(lambda values: alternative_matches(values, lambda item: item.capability_supported is True)),
            "requirements_accessible": count_if(lambda values: alternative_matches(values, lambda item: item.access_authorized is True)),
            "requirements_returned": count_if(lambda values: alternative_matches(values, lambda item: item.returned)),
            "requirements_registered": registered,
            "requirements_with_known_gaps": requirements_with_known_gaps,
            "requirement_count": len(grouped),
            "coverage_item_count": len(self.items),
            "proof_alternative_group_count": alternative_group_count,
            "proof_alternative_count": alternative_count,
            "proof_alternatives_registered": proof_alternatives_registered,
            "proof_alternatives_with_known_gaps": proof_alternatives_with_known_gaps,
            "registration_ratio": (registered / requested) if requested else 0.0,
        }
