from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(slots=True, frozen=True)
class ScoringWeightSnapshot:
    """
    Canonical V1 scoring configuration captured at runtime.
    """

    component_weights: Mapping[str, float]
    band_definitions: tuple[Mapping[str, Any], ...]
    module_name: str
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class CanonicalComponentScore:
    component: str
    earned_points: float
    maximum_points: float
    source_earned_points: float | None = None
    source_maximum_points: float | None = None
    normalized: bool = False


@dataclass(slots=True, frozen=True)
class VerificationAggregateResult:
    """
    Canonical aggregate TVS score before certificate construction.
    """

    verification_score: float
    maximum_score: float
    verification_band: str
    band_code: str | None
    components: tuple[CanonicalComponentScore, ...]
    warnings: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    assessed_verification_score: float | None = None
    assessed_maximum_score: float | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class ComponentScoreComparison:
    component: str
    v1_score: float | None
    v1_maximum: float | None
    v2_score: float | None
    v2_maximum: float | None
    score_match: bool
    maximum_match: bool
    notes: str = ""


@dataclass(slots=True, frozen=True)
class VerificationScoreComparison:
    v1_total_score: float | None
    v2_total_score: float | None
    score_match: bool
    v1_band: str | None
    v2_band: str | None
    band_match: bool
    component_comparisons: tuple[ComponentScoreComparison, ...]
    expected_differences: tuple[str, ...] = ()
    unexpected_differences: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return (
            self.score_match
            and self.band_match
            and not self.unexpected_differences
        )
