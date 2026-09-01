from __future__ import annotations

from typing import Any

from .models import ScoringWeightSnapshot
from .parity import load_v1_scoring_snapshot


def determine_verification_band(
    score: float,
    scoring_snapshot: ScoringWeightSnapshot | None = None,
) -> dict[str, Any]:
    """
    Canonical V2 verification-band resolver.

    The production V1 band definitions are loaded from the installed V1
    scoring configuration. V2 does not duplicate the thresholds.
    """

    snapshot = (
        scoring_snapshot
        or load_v1_scoring_snapshot()
    )

    bands = snapshot.band_definitions

    if not bands:
        raise ValueError(
            "V1 scoring profile does not expose VERIFICATION_BANDS."
        )

    for band in bands:
        minimum = band.get("minimum")
        maximum = band.get("maximum")

        if minimum is None or maximum is None:
            continue

        if (
            float(minimum)
            <= float(score)
            <= float(maximum)
        ):
            return dict(band)

    # Preserve the existing V1 fallback semantics:
    # return the last configured band when no range matches.
    return dict(bands[-1])


__all__ = ["determine_verification_band"]
