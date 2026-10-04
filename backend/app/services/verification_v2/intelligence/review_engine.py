from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..verification_context import VerificationContext
from ..verification_models import ComponentResult


DEFAULT_MAXIMUM_POINTS = 8.0

# Five-level review assessment is explicit and auditable. The written narrative
# explains the determination but never determines the score by NLP/sentiment.
ASSESSMENT_FACTORS = {
    "SUPPORTS_CLAIM": 1.00,
    "PARTIALLY_SUPPORTS_CLAIM": 0.75,
    "INCONCLUSIVE": 0.50,
    "PARTIALLY_CONTRADICTS_CLAIM": 0.25,
    "CONTRADICTS_CLAIM": 0.00,
}

_STATUS_TO_ASSESSMENT = {
    "approved": "SUPPORTS_CLAIM",
    "verified": "SUPPORTS_CLAIM",
    "accepted": "SUPPORTS_CLAIM",
    "positive": "SUPPORTS_CLAIM",
    "neutral": "INCONCLUSIVE",
    "pending": "INCONCLUSIVE",
    "negative": "CONTRADICTS_CLAIM",
    "rejected": "CONTRADICTS_CLAIM",
    "revoked": "CONTRADICTS_CLAIM",
}


class ReviewAssessmentEngine:
    """
    Canonical V2 Independent Review component.

    A review never receives its score from free-text sentiment analysis. The
    reviewer explicitly provides an assessment class and confidence. The engine
    then deterministically converts those structured facts into the existing
    8-point Independent Review component.

    Assessment factor:
        SUPPORTS_CLAIM              = 1.00
        PARTIALLY_SUPPORTS_CLAIM   = 0.75
        INCONCLUSIVE                = 0.50
        PARTIALLY_CONTRADICTS_CLAIM= 0.25
        CONTRADICTS_CLAIM           = 0.00

    Confidence is 0-100 and scales the *directional distance from the
    neutral midpoint*. This preserves a neutral 4/8 baseline while allowing
    explicit reviewer direction to move the component up or down.

    Directional formula per review:
        baseline + maximum * (assessment_factor - 0.50) * confidence

    Therefore at 70% confidence:
        SUPPORTS_CLAIM -> 6.80 / 8
        PARTIALLY_SUPPORTS_CLAIM -> 5.40 / 8
        INCONCLUSIVE -> 4.00 / 8
        PARTIALLY_CONTRADICTS_CLAIM -> 2.60 / 8
        CONTRADICTS_CLAIM -> 1.20 / 8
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
                status="NOT ASSESSED",
                earned_points=0.0,
                maximum_points=DEFAULT_MAXIMUM_POINTS,
                reason=(
                    "No canonical independent review statements are "
                    "available for the claim."
                ),
                details={
                    "review_count": 0,
                    "average_confidence": 0.0,
                    "average_assessment_strength": 0.0,
                    "average_review_strength": 0.0,
                    "positive": 0,
                    "neutral": 0,
                    "negative": 0,
                    "explicit_confidence_count": 0,
                    "inferred_confidence_count": 0,
                    "assessment_distribution": {},
                    "reviewer_count": 0,
                },
                warnings=(
                    "Independent review was not assessed because no "
                    "canonical review statements were supplied.",
                ),
                recommendations=(
                    "Obtain at least one structured institutional review "
                    "with an explicit assessment and confidence.",
                ),
            )

        review_strengths: list[float] = []
        directional_contributions: list[float] = []
        confidence_values: list[float] = []
        assessment_values: list[float] = []

        positive = 0
        neutral = 0
        negative = 0
        explicit_confidence = 0
        inferred_confidence = 0
        assessment_distribution: dict[str, int] = {}
        reviewer_identities: set[str] = set()

        warnings: list[str] = []

        for review in reviews:
            assessment = self._assessment(review)
            assessment_factor = ASSESSMENT_FACTORS.get(
                assessment,
                None,
            )

            if assessment_factor is None:
                warnings.append(
                    "A review record contained an unsupported assessment and "
                    "was excluded from scoring."
                )
                continue

            confidence, confidence_was_explicit = self._confidence(
                review,
                assessment_factor=assessment_factor,
            )

            if confidence_was_explicit:
                explicit_confidence += 1
            else:
                inferred_confidence += 1

            confidence_fraction = confidence / 100.0
            directional_contribution = (
                DEFAULT_MAXIMUM_POINTS
                * (assessment_factor - 0.50)
                * confidence_fraction
            )
            review_strength = (
                DEFAULT_MAXIMUM_POINTS / 2.0
            ) + directional_contribution

            assessment_values.append(assessment_factor)
            confidence_values.append(confidence)
            directional_contributions.append(directional_contribution)
            review_strengths.append(review_strength)

            assessment_distribution[assessment] = (
                assessment_distribution.get(assessment, 0) + 1
            )

            if assessment in {
                "SUPPORTS_CLAIM",
                "PARTIALLY_SUPPORTS_CLAIM",
            }:
                positive += 1
            elif assessment == "INCONCLUSIVE":
                neutral += 1
            else:
                negative += 1

            identity = self._reviewer_identity(review)
            if identity:
                reviewer_identities.add(identity)

        if not review_strengths:
            return ComponentResult(
                name=self.NAME,
                status="NOT ASSESSED",
                earned_points=0.0,
                maximum_points=DEFAULT_MAXIMUM_POINTS,
                reason=(
                    "No review record contained a supported structured "
                    "assessment."
                ),
                details={
                    "review_count": review_count,
                    "scored_review_count": 0,
                    "average_confidence": 0.0,
                    "average_assessment_strength": 0.0,
                    "average_review_strength": 0.0,
                    "positive": positive,
                    "neutral": neutral,
                    "negative": negative,
                    "explicit_confidence_count": explicit_confidence,
                    "inferred_confidence_count": inferred_confidence,
                    "assessment_distribution": assessment_distribution,
                    "reviewer_count": len(reviewer_identities),
                },
                warnings=tuple(
                    warnings
                    or (
                        "No structured review assessment could be scored.",
                    )
                ),
                recommendations=(
                    "Supply a supported review assessment and confidence.",
                ),
            )

        average_confidence = (
            sum(confidence_values)
            / len(confidence_values)
        )
        average_assessment_strength = (
            sum(assessment_values)
            / len(assessment_values)
        )
        average_review_strength = (
            sum(review_strengths)
            / len(review_strengths)
        )
        average_directional_contribution = (
            sum(directional_contributions)
            / len(directional_contributions)
        )
        neutral_baseline_points = DEFAULT_MAXIMUM_POINTS / 2.0

        earned = round(
            max(
                0.0,
                min(
                    DEFAULT_MAXIMUM_POINTS,
                    neutral_baseline_points
                    + average_directional_contribution,
                ),
            ),
            2,
        )

        status = self._status(earned)

        if inferred_confidence:
            warnings.append(
                f"{inferred_confidence} review record(s) used an inferred "
                "confidence because none was explicitly supplied."
            )

        return ComponentResult(
            name=self.NAME,
            earned_points=earned,
            maximum_points=DEFAULT_MAXIMUM_POINTS,
            status=status,
            reason=(
                "Computed from explicit review assessment and confidence; "
                "free-text narrative is explanatory only."
            ),
            details={
                "review_count": review_count,
                "scored_review_count": len(review_strengths),
                "average_confidence": round(
                    average_confidence,
                    2,
                ),
                "average_assessment_strength": round(
                    average_assessment_strength,
                    4,
                ),
                "average_review_strength": round(
                    average_review_strength,
                    4,
                ),
                "neutral_baseline_points": neutral_baseline_points,
                "average_directional_contribution": round(
                    average_directional_contribution,
                    4,
                ),
                "directional_contribution": round(
                    average_directional_contribution,
                    4,
                ),
                "scoring_formula": (
                    "4.00 + 8.00 * (assessment_factor - 0.50) "
                    "* confidence_fraction"
                ),
                "assessment_factor_map": dict(ASSESSMENT_FACTORS),
                "positive": positive,
                "neutral": neutral,
                "negative": negative,
                "explicit_confidence_count": explicit_confidence,
                "inferred_confidence_count": inferred_confidence,
                "assessment_distribution": assessment_distribution,
                "reviewer_count": len(reviewer_identities),
                "reviewer_identities": sorted(
                    reviewer_identities,
                ),
                "primary_assessment": self._primary_assessment(
                    reviews
                ),
                "primary_confidence": self._primary_confidence(
                    reviews
                ),
            },
            warnings=tuple(warnings),
            recommendations=(
                (
                    "Obtain an additional independent review when the "
                    "current assessment is inconclusive or contradictory."
                )
                if negative or neutral
                else (
                    "Maintain explicit reviewer identity, assessment and "
                    "confidence for auditability."
                )
            ,),
        )

    @classmethod
    def _primary_assessment(cls, reviews: Sequence[Any]) -> str | None:
        for review in reviews:
            assessment = cls._assessment(review)
            if assessment in ASSESSMENT_FACTORS:
                return assessment
        return None

    @classmethod
    def _primary_confidence(cls, reviews: Sequence[Any]) -> float | None:
        for review in reviews:
            assessment = cls._assessment(review)
            factor = ASSESSMENT_FACTORS.get(assessment or "")
            if factor is None:
                continue
            confidence, _ = cls._confidence(
                review,
                assessment_factor=factor,
            )
            return round(confidence, 2)
        return None

    @staticmethod
    def _status(earned: float) -> str:
        if earned >= 7.0:
            return "Institutional"
        if earned >= 5.0:
            return "Strong"
        if earned >= 3.0:
            return "Moderate"
        return "Limited"

    @classmethod
    def _assessment(
        cls,
        review: Any,
    ) -> str | None:
        value = cls._field(
            review,
            "assessment",
        )
        if value is not None:
            token = str(value).strip().upper()
            token = token.replace("-", "_").replace(" ", "_")

            aliases = {
                "SUPPORTS": "SUPPORTS_CLAIM",
                "PARTIALLY_SUPPORTS": "PARTIALLY_SUPPORTS_CLAIM",
                "INCONCLUSIVE": "INCONCLUSIVE",
                "PARTIALLY_CONTRADICTS": "PARTIALLY_CONTRADICTS_CLAIM",
                "CONTRADICTS": "CONTRADICTS_CLAIM",
                "SUPPORTS_CLAIM": "SUPPORTS_CLAIM",
                "PARTIALLY_SUPPORTS_CLAIM": "PARTIALLY_SUPPORTS_CLAIM",
                "PARTIALLY_CONTRADICTS_CLAIM": "PARTIALLY_CONTRADICTS_CLAIM",
                "CONTRADICTS_CLAIM": "CONTRADICTS_CLAIM",
            }
            return aliases.get(token)

        status = str(
            cls._field(
                review,
                "status",
                "",
            )
        ).strip().lower()

        return _STATUS_TO_ASSESSMENT.get(status)

    @classmethod
    def _confidence(
        cls,
        review: Any,
        *,
        assessment_factor: float,
    ) -> tuple[float, bool]:
        value = cls._field(
            review,
            "confidence",
        )

        if value is not None:
            try:
                confidence = float(value)
            except (TypeError, ValueError):
                confidence = None

            if confidence is not None:
                return (
                    cls._normalize_confidence(confidence),
                    True,
                )

        # Backward-compatible deterministic fallback:
        # when older records have assessment/status but no confidence, retain
        # the assessment itself rather than inventing an unrelated sentiment.
        return (
            max(
                0.0,
                min(
                    assessment_factor * 100.0,
                    100.0,
                ),
            ),
            False,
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

        elif isinstance(
            review_context,
            Sequence,
        ) and not isinstance(
            review_context,
            (str, bytes),
        ):
            return tuple(review_context)

        return ()

    @staticmethod
    def _collection(value: Any) -> tuple[Any, ...]:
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
    def _normalize_confidence(value: float) -> float:
        # V1 expects confidence in 0-100 terms. Permit 0-1 convenience.
        if 0.0 <= value <= 1.0:
            value *= 100.0

        return max(
            0.0,
            min(
                value,
                100.0,
            ),
        )

    @staticmethod
    def _field(
        obj: Any,
        name: str,
        default: Any = None,
    ) -> Any:
        """Read a canonical review field without losing persisted structure.

        Governance records are serialized with workflow metadata at the record
        root and structured review facts under ``payload.review``.  The scoring
        engine must prefer an explicit structured field over a derived workflow
        status, otherwise a PARTIALLY_SUPPORTS_CLAIM review can be reduced to
        its POSITIVE status and incorrectly score as SUPPORTS_CLAIM with the
        confidence fallback.

        The lookup is intentionally bounded to the canonical shapes emitted by
        ClaimGovernanceService:
            record.<field>
            record.payload.<field>
            record.payload.review.<field>
        It does not recursively search arbitrary payload data.
        """
        if isinstance(obj, Mapping):
            direct = obj.get(name, default)
            if direct is not default and direct is not None:
                return direct

            payload = obj.get("payload")
            if isinstance(payload, Mapping):
                payload_value = payload.get(name, default)
                if payload_value is not default and payload_value is not None:
                    return payload_value

                review = payload.get("review")
                if isinstance(review, Mapping):
                    review_value = review.get(name, default)
                    if review_value is not default and review_value is not None:
                        return review_value

            return default

        direct = getattr(obj, name, default)
        if direct is not default and direct is not None:
            return direct

        payload = getattr(obj, "payload", None)
        if isinstance(payload, Mapping):
            payload_value = payload.get(name, default)
            if payload_value is not default and payload_value is not None:
                return payload_value

            review = payload.get("review")
            if isinstance(review, Mapping):
                review_value = review.get(name, default)
                if review_value is not default and review_value is not None:
                    return review_value

        return default

    @classmethod
    def _reviewer_identity(cls, review: Any) -> str | None:
        reviewer = cls._field(
            review,
            "reviewer",
        )

        if isinstance(reviewer, Mapping):
            name = reviewer.get("name")
            title = reviewer.get("title")
            organization = reviewer.get("organization")
            reviewer_type = reviewer.get("type")

            values = [
                str(value).strip()
                for value in (
                    name,
                    title,
                    organization,
                    reviewer_type,
                )
                if value
            ]
            return " | ".join(values) if values else None

        values = [
            cls._field(review, "reviewer_name"),
            cls._field(review, "reviewer_title"),
            cls._field(review, "reviewer_organization"),
        ]
        cleaned = [
            str(value).strip()
            for value in values
            if value
        ]
        return " | ".join(cleaned) if cleaned else None


__all__ = ["ReviewAssessmentEngine"]
