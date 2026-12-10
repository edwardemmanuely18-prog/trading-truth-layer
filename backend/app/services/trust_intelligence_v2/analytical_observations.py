from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence


@dataclass(frozen=True, slots=True)
class TIAnalyticalObservation:
    """One canonical TPS/DAS analytical observation transported into TI."""

    key: str
    label: str
    owner: str
    state: str
    value: Any = None
    unit: str | None = None
    display_unit: str | None = None
    period_start: Any | None = None
    period_end: Any | None = None
    methodology: str | None = None
    source_evidence: tuple[str, ...] = ()
    claim_id: int | None = None
    version_number: int | None = None
    root_claim_id: int | None = None
    series_id: str | int | None = None
    claim_type: str | None = None
    limitations: tuple[str, ...] = ()
    generated_at: Any | None = None
    source_system: str = "CLAIM_OPERATIONS"

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "owner": self.owner,
            "state": self.state,
            "value": self.value,
            "unit": self.unit,
            "display_unit": self.display_unit,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "methodology": self.methodology,
            "source_evidence": self.source_evidence,
            "claim_id": self.claim_id,
            "version_number": self.version_number,
            "root_claim_id": self.root_claim_id,
            "series_id": self.series_id,
            "claim_type": self.claim_type,
            "limitations": self.limitations,
            "generated_at": self.generated_at,
            "source_system": self.source_system,
        }


@dataclass(frozen=True, slots=True)
class TIAnalyticalSeries:
    """Explicit series identity; never merges independent roots."""

    series_id: str
    lineage_class: str
    connected: bool
    points: tuple[Mapping[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "series_id": self.series_id,
            "lineage_class": self.lineage_class,
            "connected": self.connected,
            "points": tuple(dict(point) for point in self.points),
        }


@dataclass(frozen=True, slots=True)
class TIAnalyticalCoverage:
    """Coverage summary; descriptive only, never an invented score."""

    observation_count: int = 0
    computed_observation_count: int = 0
    owners: Mapping[str, int] = field(default_factory=dict)
    states: Mapping[str, int] = field(default_factory=dict)
    analytical_coverage_ratio: float | None = None
    applicable_output_count: int | None = None
    applicable_output_coverage_ratio: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "observation_count": self.observation_count,
            "computed_observation_count": self.computed_observation_count,
            "owners": dict(self.owners),
            "states": dict(self.states),
            "analytical_coverage_ratio": self.analytical_coverage_ratio,
            "applicable_output_count": self.applicable_output_count,
            "applicable_output_coverage_ratio": self.applicable_output_coverage_ratio,
        }


def normalize_owner(value: Any, *, claim_type: str | None = None) -> str:
    """Map canonical engine aliases into the fixed TI ownership vocabulary."""
    owner = str(value or "").strip().upper()
    if owner in {"TPS", "PERFORMANCE", "TRADING_PERFORMANCE"}:
        return "TPS"
    if owner in {"DAS", "DOMAIN_ANALYTICS", "ANALYTICS"}:
        return "DAS"
    if owner == "TVS":
        return "TVS"
    return "TPS" if str(claim_type or "").strip().upper() == "TRADING" else "DAS"


def unique_metric_keys(observations: Sequence[Mapping[str, Any]]) -> tuple[str, ...]:
    keys = {str(item.get("key") or "").strip() for item in observations if isinstance(item, Mapping)}
    return tuple(sorted(key for key in keys if key))
