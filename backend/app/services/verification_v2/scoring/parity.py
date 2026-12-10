from __future__ import annotations

import importlib
import math
from collections.abc import Mapping, Sequence
from typing import Any

from .models import (
    ComponentScoreComparison,
    ScoringWeightSnapshot,
    VerificationScoreComparison,
)


DEFAULT_V1_SCORING_MODULE = (
    "app.services.verification.scoring_weights"
)


def load_v1_scoring_snapshot(
    *,
    scoring_module_name: str = DEFAULT_V1_SCORING_MODULE,
) -> ScoringWeightSnapshot:
    """
    Inspect the actual installed V1 scoring_weights module at runtime.

    This keeps V1 scoring configuration as the source of truth while V2 is
    being migrated.
    """

    module = importlib.import_module(
        scoring_module_name
    )

    component_names = (
        "EVIDENCE_AUTHENTICITY",
        "INTEGRITY",
        "GOVERNANCE",
        "TRANSPARENCY",
        "STABILITY",
        "VERIFICATION_NETWORK",
        "INDEPENDENT_REVIEW",
        "DISPUTE_RESOLUTION",
    )

    weights: dict[str, float] = {}

    for name in component_names:
        value = getattr(
            module,
            name,
            None,
        )

        if value is None:
            continue

        if isinstance(
            value,
            bool,
        ):
            continue

        if isinstance(
            value,
            (int, float),
        ):
            weights[name] = float(
                value
            )

    bands = _extract_bands(
        getattr(
            module,
            "VERIFICATION_BANDS",
            (),
        )
    )

    return ScoringWeightSnapshot(
        component_weights=weights,
        band_definitions=tuple(
            bands
        ),
        module_name=scoring_module_name,
        metadata={
            "missing_weight_constants": tuple(
                name
                for name in component_names
                if name not in weights
            ),
        },
    )


def compare_component_scores(
    *,
    v1_components: Mapping[str, Any],
    v2_components: Mapping[str, Any],
    tolerance: float = 1e-4,
) -> tuple[ComponentScoreComparison, ...]:
    ordered = (
        "evidence",
        "integrity",
        "governance",
        "transparency",
        "stability",
        "network",
        "reviews",
        "disputes",
    )

    comparisons: list[
        ComponentScoreComparison
    ] = []

    for name in ordered:
        v1 = v1_components.get(name)
        v2 = v2_components.get(name)

        v1_score = _number_field(
            v1,
            "earned_points",
        )
        v1_max = _number_field(
            v1,
            "maximum_points",
        )
        v2_score = _number_field(
            v2,
            "earned_points",
        )
        v2_max = _number_field(
            v2,
            "maximum_points",
        )

        notes: list[str] = []

        if v1 is None:
            notes.append(
                "V1 component output not supplied."
            )

        if v2 is None:
            notes.append(
                "V2 component output not supplied."
            )

        comparisons.append(
            ComponentScoreComparison(
                component=name,
                v1_score=v1_score,
                v1_maximum=v1_max,
                v2_score=v2_score,
                v2_maximum=v2_max,
                score_match=_close(
                    v1_score,
                    v2_score,
                    tolerance,
                ),
                maximum_match=_close(
                    v1_max,
                    v2_max,
                    tolerance,
                ),
                notes=" ".join(notes),
            )
        )

    return tuple(
        comparisons
    )


def compare_verification_scores(
    *,
    v1_total_score: float | None,
    v2_total_score: float | None,
    v1_band: str | None,
    v2_band: str | None,
    v1_components: Mapping[str, Any],
    v2_components: Mapping[str, Any],
    tolerance: float = 1e-4,
) -> VerificationScoreComparison:
    component_comparisons = (
        compare_component_scores(
            v1_components=v1_components,
            v2_components=v2_components,
            tolerance=tolerance,
        )
    )

    unexpected: list[str] = []

    for item in component_comparisons:
        if not item.score_match:
            unexpected.append(
                f"{item.component}.earned_points"
            )

        if not item.maximum_match:
            unexpected.append(
                f"{item.component}.maximum_points"
            )

    score_match = _close(
        v1_total_score,
        v2_total_score,
        tolerance,
    )

    band_match = (
        v1_band == v2_band
    )

    if not score_match:
        unexpected.append(
            "verification_score"
        )

    if not band_match:
        unexpected.append(
            "verification_band"
        )

    return VerificationScoreComparison(
        v1_total_score=v1_total_score,
        v2_total_score=v2_total_score,
        score_match=score_match,
        v1_band=v1_band,
        v2_band=v2_band,
        band_match=band_match,
        component_comparisons=component_comparisons,
        unexpected_differences=tuple(
            unexpected
        ),
    )


def summarize_snapshot(
    snapshot: ScoringWeightSnapshot,
) -> str:
    lines = [
        "",
        "=" * 80,
        "TVS V1 SCORING PROFILE",
        "=" * 80,
        f"Module: {snapshot.module_name}",
        "",
        "COMPONENT WEIGHTS:",
    ]

    for key, value in snapshot.component_weights.items():
        lines.append(
            f"  {key:24} {value:g}"
        )

    lines.extend(
        (
            "",
            "VERIFICATION BANDS:",
        )
    )

    for band in snapshot.band_definitions:
        lines.append(
            f"  {band}"
        )

    missing = snapshot.metadata.get(
        "missing_weight_constants",
        (),
    )

    if missing:
        lines.extend(
            (
                "",
                "MISSING CONSTANTS:",
            )
        )

        for name in missing:
            lines.append(
                f"  {name}"
            )

    lines.append(
        "=" * 80
    )

    return "\n".join(
        lines
    )


def _extract_bands(
    value: Any,
) -> list[dict[str, Any]]:
    if isinstance(
        value,
        Mapping,
    ):
        return []

    if not isinstance(
        value,
        Sequence,
    ) or isinstance(
        value,
        (str, bytes),
    ):
        return []

    result: list[
        dict[str, Any]
    ] = []

    for band in value:
        if isinstance(
            band,
            Mapping,
        ):
            result.append(
                dict(band)
            )
            continue

        result.append(
            {
                "label": getattr(
                    band,
                    "label",
                    None,
                ),
                "minimum": getattr(
                    band,
                    "minimum",
                    None,
                ),
                "maximum": getattr(
                    band,
                    "maximum",
                    None,
                ),
                "code": getattr(
                    band,
                    "code",
                    None,
                ),
            }
        )

    return result


def _number_field(
    value: Any,
    field_name: str,
) -> float | None:
    if value is None:
        return None

    if isinstance(
        value,
        Mapping,
    ):
        raw = value.get(
            field_name
        )
    else:
        raw = getattr(
            value,
            field_name,
            None,
        )

    if raw is None:
        return None

    try:
        return float(
            raw
        )
    except (
        TypeError,
        ValueError,
    ):
        return None


def _close(
    left: float | None,
    right: float | None,
    tolerance: float,
) -> bool:
    if left is None or right is None:
        return left is right

    return math.isclose(
        left,
        right,
        rel_tol=tolerance,
        abs_tol=tolerance,
    )


__all__ = [
    "DEFAULT_V1_SCORING_MODULE",
    "compare_component_scores",
    "compare_verification_scores",
    "load_v1_scoring_snapshot",
    "summarize_snapshot",
]
