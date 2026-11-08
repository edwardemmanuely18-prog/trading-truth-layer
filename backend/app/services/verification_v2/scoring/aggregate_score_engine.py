from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .models import (
    CanonicalComponentScore,
    ScoringWeightSnapshot,
    VerificationAggregateResult,
)
from .parity import load_v1_scoring_snapshot
from .verification_band_engine import determine_verification_band


# Canonical verification component-to-weight mapping. The values themselves
# remain owned by the runtime scoring snapshot; this tuple defines the
# semantic component names expected by the aggregate engine.
CANONICAL_COMPONENT_KEYS = (
    ("evidence", "EVIDENCE_AUTHENTICITY"),
    ("integrity", "INTEGRITY"),
    ("governance", "GOVERNANCE"),
    ("transparency", "TRANSPARENCY"),
    ("stability", "STABILITY"),
    ("network", "VERIFICATION_NETWORK"),
    ("reviews", "INDEPENDENT_REVIEW"),
    ("disputes", "DISPUTE_RESOLUTION"),
)


class VerificationAggregateEngine:
    """
    Canonical verification aggregate scoring boundary.

    Responsibilities:
      1. read already-computed component results;
      2. align them to the canonical scoring weight contract;
      3. calculate the aggregate score;
      4. determine the canonical verification band;
      5. expose assessment coverage metadata so consumers can distinguish
         a partial assessment from a fully assessed score.

    The engine does not acquire evidence, verify evidence, adjudicate disputes,
    or construct/store certificates.
    """

    VERSION = "2.1"

    def __init__(
        self,
        *,
        scoring_snapshot: ScoringWeightSnapshot | None = None,
    ) -> None:
        self.scoring_snapshot = (
            scoring_snapshot
            or load_v1_scoring_snapshot()
        )
        self._validate_weight_contract()

    def compute(
        self,
        components: Any,
    ) -> VerificationAggregateResult:
        canonical_components: list[CanonicalComponentScore] = []
        warnings: list[str] = []
        limitations: list[str] = []
        component_states: dict[str, str] = {}
        component_details: dict[str, dict[str, Any]] = {}

        for component_name, weight_key in CANONICAL_COMPONENT_KEYS:
            component = self._get_component(components, component_name)

            target_maximum = self.scoring_snapshot.component_weights.get(
                weight_key
            )

            if target_maximum is None:
                limitations.append(
                    f"Missing canonical scoring weight for {weight_key}."
                )
                component_states[component_name] = "NOT_CONFIGURED"
                component_details[component_name] = {
                    "assessment_state": "NOT_CONFIGURED",
                    "reason": f"No canonical scoring weight exists for {weight_key}.",
                    "scoring_included": False,
                }
                continue

            if component is None:
                limitations.append(
                    f"Missing component assessment: {component_name}."
                )
                component_states[component_name] = "NOT_ASSESSED"
                component_details[component_name] = {
                    "assessment_state": "NOT_ASSESSED",
                    "reason": "No materialized component assessment was supplied by TVS.",
                    "scoring_included": True,
                    "canonical_maximum": float(target_maximum),
                }
                canonical_components.append(
                    CanonicalComponentScore(
                        component=component_name,
                        earned_points=0.0,
                        maximum_points=float(target_maximum),
                    )
                )
                continue

            status = self._text_field(component, "status")
            earned = self._number_field(component, "earned_points")
            source_maximum = self._number_field(component, "maximum_points")

            if self._is_unavailable_status(status) or (
                source_maximum == 0 and earned in (None, 0.0)
            ):
                component_states[component_name] = "NOT_ASSESSED"
                component_reason = (
                    f"Component status is {status or 'UNAVAILABLE'}; no assessed score is available."
                )
            else:
                component_states[component_name] = "ASSESSED"
                component_reason = "Canonical component assessment materialized."

            if earned is None:
                limitations.append(
                    f"Missing earned_points for {component_name}."
                )
                earned = 0.0
                if component_states[component_name] == "ASSESSED":
                    component_states[component_name] = "INCOMPLETE"

            normalized = False

            if source_maximum is None:
                limitations.append(
                    f"Missing maximum_points for {component_name}."
                )
                earned = 0.0
                component_states[component_name] = "INCOMPLETE"

            elif source_maximum <= 0:
                limitations.append(
                    f"Non-positive maximum_points for {component_name}."
                )
                earned = 0.0
                component_states[component_name] = "NOT_ASSESSED"

            elif abs(source_maximum - target_maximum) > 1e-9:
                normalized = True
                earned = (
                    earned
                    / source_maximum
                    * target_maximum
                )
                warnings.append(
                    f"{component_name} was normalized from "
                    f"{source_maximum:g} to canonical maximum "
                    f"{target_maximum:g}."
                )

            earned = max(
                0.0,
                min(
                    float(earned),
                    float(target_maximum),
                ),
            )

            canonical_components.append(
                CanonicalComponentScore(
                    component=component_name,
                    earned_points=round(earned, 4),
                    maximum_points=float(target_maximum),
                    source_earned_points=(
                        self._number_field(component, "earned_points")
                    ),
                    source_maximum_points=source_maximum,
                    normalized=normalized,
                )
            )
            component_details[component_name] = {
                "assessment_state": component_states[component_name],
                "source_status": status,
                "source_earned_points": self._number_field(component, "earned_points"),
                "source_maximum_points": source_maximum,
                "canonical_earned_points": round(float(earned), 4),
                "canonical_maximum": float(target_maximum),
                "scoring_included": True,
                "reason": component_reason,
            }

            # Keep the Evidence component's governed score trace visible through
            # the canonical aggregate projection. This is diagnostic metadata
            # only: the aggregate still uses earned_points and never recalculates
            # the component's source-metric bonus or base score.
            if component_name == "evidence":
                source_details = self._read_field(component, "details")
                if isinstance(source_details, Mapping):
                    for detail_key in (
                        "scoring_profile",
                        "contribution_model_version",
                        "scoring_semantics",
                        "dimensions",
                        "dimension_points",
                        "dimension_weights",
                        "not_applicable_dimensions",
                        "assessment_purposes",
                        "covered_assessment_purposes",
                        "eligible_raw_evidence_count",
                        "eligible_source_metric_count",
                        "eligible_contribution_count",
                        "raw_core_score",
                        "source_diversity_contribution",
                        "observed_evidence_types",
                        "observed_evidence_count",
                        "source_traceable_count",
                        "required_evidence_types",
                        "supporting_evidence_types",
                        "corroborating_evidence_types",
                        "observed_evidence_types",
                        "observed_evidence_count",
                        "source_traceable_count",
                        "base_score_traceability_population_count",
                        "source_metric_records_excluded_from_base_traceability_denominator",
                        "pre_source_metric_bonus_score",
                        "source_metric_contribution",
                        "interpretation",
                    ):
                        if detail_key in source_details:
                            component_details[component_name][detail_key] = source_details[detail_key]

        maximum_score = sum(
            item.maximum_points
            for item in canonical_components
        )

        verification_score = round(
            sum(item.earned_points for item in canonical_components),
            2,
        )

        band = determine_verification_band(
            verification_score,
            self.scoring_snapshot,
        )

        assessed_components = sum(
            state == "ASSESSED"
            for state in component_states.values()
        )
        incomplete_components = sum(
            state == "INCOMPLETE"
            for state in component_states.values()
        )
        total_components = len(CANONICAL_COMPONENT_KEYS)

        assessment_coverage = (
            assessed_components / total_components
            if total_components
            else 0.0
        )

        assessed_maximum_score = sum(
            item.maximum_points
            for item in canonical_components
            if component_states.get(item.component) == "ASSESSED"
        )
        assessed_earned_score = sum(
            item.earned_points
            for item in canonical_components
            if component_states.get(item.component) == "ASSESSED"
        )

        if limitations:
            warnings.append(
                "Aggregate verification state is partial because one or more "
                "canonical assessment inputs are unavailable or incomplete."
            )

        return VerificationAggregateResult(
            verification_score=verification_score,
            maximum_score=maximum_score,
            verification_band=band["label"],
            band_code=band.get("code"),
            components=tuple(canonical_components),
            warnings=tuple(dict.fromkeys(warnings)),
            limitations=tuple(dict.fromkeys(limitations)),
            assessed_verification_score=round(assessed_earned_score, 2),
            assessed_maximum_score=assessed_maximum_score,
            metadata={
                "aggregate_engine_version": self.VERSION,
                "scoring_module": self.scoring_snapshot.module_name,
                "component_weights": dict(
                    self.scoring_snapshot.component_weights
                ),
                "max_score_complete": (
                    maximum_score
                    == sum(self.scoring_snapshot.component_weights.values())
                ),
                "total_components": total_components,
                "assessed_components": assessed_components,
                "incomplete_components": incomplete_components,
                "assessment_coverage_ratio": assessment_coverage,
                "assessment_coverage_percent": round(
                    assessment_coverage * 100.0,
                    2,
                ),
                "component_states": dict(component_states),
                "component_details": component_details,
                "assessed_maximum_score": assessed_maximum_score,
                "assessed_earned_score": round(assessed_earned_score, 2),
                "score_basis": "CANONICAL_COMPONENT_MAXIMUMS_WITH_EXPLICIT_ASSESSMENT_COVERAGE",
                "assessment_state": (
                    "COMPLETE"
                    if assessed_components == total_components
                    and incomplete_components == 0
                    and not limitations
                    else "PARTIAL"
                ),
            },
        )

    def _validate_weight_contract(self) -> None:
        required = {key for _, key in CANONICAL_COMPONENT_KEYS}
        missing = [
            key
            for key in required
            if key not in self.scoring_snapshot.component_weights
        ]

        if missing:
            raise ValueError(
                "Canonical scoring profile is incomplete. Missing weights: "
                + ", ".join(sorted(missing))
            )

    @staticmethod
    def _get_component(
        components: Any,
        name: str,
    ) -> Any:
        if components is None:
            return None

        if isinstance(components, Mapping):
            return components.get(name)

        return getattr(components, name, None)

    @staticmethod
    def _read_field(component: Any, field_name: str) -> Any:
        if component is None:
            return None
        if isinstance(component, Mapping):
            return component.get(field_name)
        return getattr(component, field_name, None)

    @staticmethod
    def _number_field(
        component: Any,
        field_name: str,
    ) -> float | None:
        if component is None:
            return None

        if isinstance(component, Mapping):
            value = component.get(field_name)
        else:
            value = getattr(component, field_name, None)

        if value is None:
            return None

        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _text_field(
        component: Any,
        field_name: str,
    ) -> str | None:
        if component is None:
            return None

        if isinstance(component, Mapping):
            value = component.get(field_name)
        else:
            value = getattr(component, field_name, None)

        if value is None:
            return None

        text = str(value).strip()
        return text or None

    @staticmethod
    def _is_unavailable_status(status: str | None) -> bool:
        return bool(
            status
            and status.strip().upper()
            in {
                "UNAVAILABLE",
                "NOT ASSESSED",
                "PENDING",
                "PENDING ASSESSMENT",
                "NOT ASSESSED",
            }
        )


__all__ = [
    "CANONICAL_COMPONENT_KEYS",
    "VerificationAggregateEngine",
]
