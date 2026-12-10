from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping


DAS_SCHEMA_VERSION = "1.0"


class AnalyticsOutputState(str, Enum):
    COMPUTED = "COMPUTED"
    UNAVAILABLE = "UNAVAILABLE"
    INSUFFICIENT = "INSUFFICIENT"
    NOT_APPLICABLE = "NOT_APPLICABLE"


@dataclass(frozen=True, slots=True)
class AnalyticsScope:
    workspace_id: int
    claim_id: int | None = None
    period_start: datetime | None = None
    period_end: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def is_claim_scope(self) -> bool:
        return self.claim_id is not None


@dataclass(frozen=True, slots=True)
class AnalyticsOutput:
    key: str
    value: Any = None
    state: AnalyticsOutputState = AnalyticsOutputState.UNAVAILABLE
    domain: str = ""
    methodology: str = ""
    required_inputs: tuple[str, ...] = ()
    source_evidence: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AnalyticsWarning:
    code: str
    message: str
    details: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AnalyticsLimitation:
    code: str
    message: str
    details: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DomainAnalyticsMetadata:
    calculation_version: str = DAS_SCHEMA_VERSION
    generated_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    evidence_object_count: int = 0
    analytical_coverage_ratio: float | None = None
    domains_executed: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DomainAnalyticsResult:
    scope: AnalyticsScope
    outputs: Mapping[str, AnalyticsOutput]
    warnings: tuple[AnalyticsWarning, ...] = ()
    limitations: tuple[AnalyticsLimitation, ...] = ()
    metadata: DomainAnalyticsMetadata = field(
        default_factory=DomainAnalyticsMetadata
    )

    @property
    def computed_outputs(self) -> Mapping[str, AnalyticsOutput]:
        return {
            key: value
            for key, value in self.outputs.items()
            if value.state == AnalyticsOutputState.COMPUTED
        }

    @property
    def unavailable_outputs(self) -> Mapping[str, AnalyticsOutput]:
        return {
            key: value
            for key, value in self.outputs.items()
            if value.state == AnalyticsOutputState.UNAVAILABLE
        }

    @property
    def insufficient_outputs(self) -> Mapping[str, AnalyticsOutput]:
        return {
            key: value
            for key, value in self.outputs.items()
            if value.state == AnalyticsOutputState.INSUFFICIENT
        }

    @property
    def computed_output_count(self) -> int:
        return len(self.computed_outputs)

    @property
    def output_values(self) -> Mapping[str, Any]:
        """Return only the computed atomic output values."""
        return {
            key: output.value
            for key, output in self.computed_outputs.items()
        }
