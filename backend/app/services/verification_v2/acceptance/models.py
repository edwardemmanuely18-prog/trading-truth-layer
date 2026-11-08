from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence


@dataclass(slots=True, frozen=True)
class AcceptanceCase:
    name: str
    description: str
    registry_context: Mapping[str, Any]
    expected_verification_state: str | None = None
    expected_band: str | None = None
    expected_score: float | None = None
    expected_statuses: Mapping[str, str] = field(default_factory=dict)
    max_total_seconds: float = 1.0
    claim: Any | None = None


@dataclass(slots=True, frozen=True)
class PerformanceMeasurement:
    name: str
    total_seconds: float
    passed_latency_gate: bool
    stage_seconds: Mapping[str, float] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class AcceptanceResult:
    case_name: str
    passed: bool
    score: float | None
    band: str | None
    verification_state: str | None
    component_statuses: Mapping[str, str]
    measurement: PerformanceMeasurement
    failures: tuple[str, ...] = ()
    observations: tuple[str, ...] = ()


@dataclass(slots=True, frozen=True)
class AcceptanceSuiteResult:
    results: tuple[AcceptanceResult, ...]

    @property
    def passed(self) -> bool:
        return all(result.passed for result in self.results)

    @property
    def failed_cases(self) -> tuple[str, ...]:
        return tuple(
            result.case_name
            for result in self.results
            if not result.passed
        )
        