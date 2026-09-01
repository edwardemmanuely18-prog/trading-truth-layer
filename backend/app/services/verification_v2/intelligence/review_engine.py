from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


from ..verification_context import VerificationContext
from ..verification_models import ComponentResult


# The existing V1 review engine multiplies normalized confidence by its
# INDEPENDENT_REVIEW weight. The surrounding V1 thresholds reach 7, 5, 3 and
# 0, so the established weight is carried as an 8-point component here.
DEFAULT_MAXIMUM_POINTS = 8.0


class ReviewAssessmentEngine:
    """
    V2 Independent Review component.

    The existing V1 review component is intentionally future-facing:
        today: manually entered institutional reviews
        future: Prop Firms, Brokers, Auditors, Regulators

    V2 keeps that source-neutral design while reading review statements from
    VerificationContext.review_context.
    """

    NAME = "Independent Review"

    def assess(
        self,
        context: VerificationContext,
    ) -> ComponentResult:
        reviews = self._reviews(context)

        review_count = len(reviews)

        if review_count == 0:
            return ComponentResult(
                name=self.NAME,
                status="Unavailable",
                earned_points=0.0,
                maximum_points=DEFAULT_MAXIMUM_POINTS,
                reason=(
                    "No canonical independent review statements are "
                    "available for the claim."
                ),
                details={
                    "review_count": 0,
                    "average_confidence": 0.0,
                    "positive": 0,
                    "neutral": 0,
                    "negative": 0,
                },
                warnings=(
                    "Independent review evidence is unavailable.",
                ),
                recommendations=(
                    "Attach canonical external/institutional review statements "
                    "through the review context.",
                ),
            )

        confidence_values: list[float] = []
        positive = 0
        neutral = 0
        negative = 0
        explicit_confidence = 0

        for review in reviews:
            value = self._field(
                review,
                "confidence",
            )

            if value is not None:
                try:
                    confidence = float(value)
                except (TypeError, ValueError):
                    confidence = None

                if confidence is not None:
                    confidence_values.append(
                        self._normalize_confidence(confidence)
                    )
                    explicit_confidence += 1
                    continue

            sentiment = str(
                self._field(
                    review,
                    "status",
                    "",
                )
            ).lower()

            if sentiment in {
                "approved",
                "verified",
                "accepted",
                "positive",
            }:
                confidence_values.append(100.0)
                positive += 1

            elif sentiment in {
                "neutral",
                "pending",
            }:
                confidence_values.append(60.0)
                neutral += 1

            else:
                confidence_values.append(20.0)
                negative += 1

        confidence = (
            sum(confidence_values)
            / len(confidence_values)
            if confidence_values
            else 0.0
        )

        earned = round(
            confidence / 100.0 * DEFAULT_MAXIMUM_POINTS,
            2,
        )

        if earned >= 7.0:
            status = "Institutional"
        elif earned >= 5.0:
            status = "Strong"
        elif earned >= 3.0:
            status = "Moderate"
        else:
            status = "Limited"

        return ComponentResult(
            name=self.NAME,
            earned_points=earned,
            maximum_points=DEFAULT_MAXIMUM_POINTS,
            status=status,
            reason=(
                "Computed from canonical independent review statements."
            ),
            details={
                "review_count": review_count,
                "average_confidence": round(confidence, 2),
                "explicit_confidence_count": explicit_confidence,
                "positive": positive,
                "neutral": neutral,
                "negative": negative,
                "review_sources": self._sources(reviews),
            },
        )

    @staticmethod
    def _reviews(
        context: VerificationContext,
    ) -> tuple[Any, ...]:
        review_context = context.review_context or {}

        if isinstance(review_context, Mapping):
            for key in (
                "review_statements",
                "reviews",
                "external_reviews",
                "independent_reviews",
            ):
                value = review_context.get(key)

                if value is not None:
                    return ReviewAssessmentEngine._collection(
                        value
                    )

        elif isinstance(review_context, Sequence) and not isinstance(
            review_context,
            (str, bytes),
        ):
            return tuple(review_context)

        return ()

    @staticmethod
    def _collection(
        value: Any,
    ) -> tuple[Any, ...]:
        if value is None:
            return ()

        if isinstance(value, tuple):
            return value

        if isinstance(value, list):
            return tuple(value)

        if isinstance(value, Sequence) and not isinstance(
            value,
            (str, bytes),
        ):
            return tuple(value)

        return (value,)

    @staticmethod
    def _normalize_confidence(
        value: float,
    ) -> float:
        # V1 expects confidence in 0–100 terms. Permit a 0–1 canonical
        # confidence value as a convenience at the V2 boundary.
        if 0.0 <= value <= 1.0:
            return value * 100.0

        return max(0.0, min(value, 100.0))

    @staticmethod
    def _field(
        obj: Any,
        name: str,
        default: Any = None,
    ) -> Any:
        if isinstance(obj, Mapping):
            return obj.get(name, default)

        return getattr(obj, name, default)

    @staticmethod
    def _sources(
        reviews: Sequence[Any],
    ) -> tuple[str, ...]:
        values: list[str] = []
        seen: set[str] = set()

        for review in reviews:
            source = ReviewAssessmentEngine._field(
                review,
                "source",
            )

            if source is None:
                source = ReviewAssessmentEngine._field(
                    review,
                    "reviewer_type",
                )

            if source is None:
                source = ReviewAssessmentEngine._field(
                    review,
                    "provider",
                )

            if source is None:
                continue

            text = str(source).strip()

            if text and text not in seen:
                seen.add(text)
                values.append(text)

        return tuple(values)


__all__ = ["ReviewAssessmentEngine"]
