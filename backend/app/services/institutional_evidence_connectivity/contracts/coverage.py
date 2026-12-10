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

    def __post_init__(self) -> None:
        require_non_empty(self.requirement_id, "requirement_id")
        require_non_empty(self.evidence_family, "evidence_family")
        validate_availability_state(self.availability_state)
        if self.expected_count is not None and self.expected_count < 0:
            raise ValueError("expected_count cannot be negative")
        if self.returned_count is not None and self.returned_count < 0:
            raise ValueError("returned_count cannot be negative")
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
        """Operational coverage counts only; deliberately emits no verification verdict."""
        by_requirement: dict[str, list[CoverageItem]] = {}
        for item in self.items:
            by_requirement.setdefault(item.requirement_id, []).append(item)
        total = len(by_requirement)
        count_if = lambda predicate: sum(1 for values in by_requirement.values() if any(predicate(item) for item in values))
        requested = count_if(lambda item: item.requested)
        registered = count_if(lambda item: item.registered)
        return {
            "requirements_requested": requested,
            "requirements_supported": count_if(lambda item: item.capability_supported is True),
            "requirements_accessible": count_if(lambda item: item.access_authorized is True),
            "requirements_returned": count_if(lambda item: item.returned),
            "requirements_registered": registered,
            "requirements_with_known_gaps": count_if(lambda item: bool(item.reason_codes or item.limitations)),
            "requirement_count": total,
            "coverage_item_count": len(self.items),
            "registration_ratio": (registered / requested) if requested else 0.0,
        }
