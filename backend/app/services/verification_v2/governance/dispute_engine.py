from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..verification_context import VerificationContext
from ..verification_models import ComponentResult


DEFAULT_MAXIMUM_POINTS = 8.0

_OPEN_STATUSES = {"open", "opened", "active", "pending", "under_review"}
_RESOLVED_STATUSES = {"resolved", "closed", "accepted"}
_DISMISSED_STATUSES = {"dismissed", "rejected", "withdrawn"}


class DisputeAssessmentEngine:
    """
    Canonical dispute-resolution assessment.

    Unknown dispute statuses are preserved as unknown and do not receive the
    dismissed-dispute penalty. A completely absent dispute-history context is
    represented as NOT_ASSESSED rather than a scored zero.
    """

    NAME = "Dispute Resolution"

    def assess(
        self,
        context: VerificationContext,
    ) -> ComponentResult:
        disputes, context_available = self._disputes(context)

        if not context_available and not disputes:
            return ComponentResult(
                name=self.NAME,
                status="NOT ASSESSED",
                earned_points=0.0,
                maximum_points=0.0,
                reason=(
                    "No canonical dispute-history context is available for "
                    "the verification scope."
                ),
                details={
                    "total_disputes": 0,
                    "open_disputes": 0,
                    "resolved_disputes": 0,
                    "dismissed_disputes": 0,
                    "unknown_status_disputes": 0,
                    "deduction": 0.0,
                },
                warnings=(
                    "Dispute resolution was not assessed because no canonical "
                    "dispute-history context was supplied.",
                ),
                recommendations=(
                    "Supply the canonical claim dispute history when dispute "
                    "assessment is required.",
                ),
            )

        open_count = 0
        resolved_count = 0
        dismissed_count = 0
        unknown_count = 0

        for dispute in disputes:
            status = str(
                self._field(dispute, "status", "")
            ).strip().lower()

            if status in _OPEN_STATUSES:
                open_count += 1
            elif status in _RESOLVED_STATUSES:
                resolved_count += 1
            elif status in _DISMISSED_STATUSES:
                dismissed_count += 1
            else:
                unknown_count += 1

        deduction = (
            open_count * 2.0
            + dismissed_count * 0.50
            - resolved_count * 0.25
        )
        deduction = max(deduction, 0.0)

        earned = max(
            0.0,
            round(DEFAULT_MAXIMUM_POINTS - deduction, 2),
        )

        if earned >= 7:
            status = "Clear"
        elif earned >= 5:
            status = "Minor Concerns"
        elif earned >= 3:
            status = "Moderate Risk"
        else:
            status = "High Risk"

        warnings: list[str] = []
        if unknown_count:
            warnings.append(
                f"{unknown_count} dispute record(s) have an unrecognized "
                "status and were excluded from dismissal deductions."
            )

        return ComponentResult(
            name=self.NAME,
            status=status,
            earned_points=earned,
            maximum_points=DEFAULT_MAXIMUM_POINTS,
            reason="Computed from canonical claim dispute history.",
            details={
                "total_disputes": len(disputes),
                "open_disputes": open_count,
                "resolved_disputes": resolved_count,
                "dismissed_disputes": dismissed_count,
                "unknown_status_disputes": unknown_count,
                "deduction": deduction,
                "context_available": context_available,
            },
            warnings=tuple(warnings),
        )

    @staticmethod
    def _disputes(
        context: VerificationContext,
    ) -> tuple[tuple[Any, ...], bool]:
        dispute_context = context.dispute_context

        if dispute_context is None:
            return (), False

        if isinstance(dispute_context, Mapping):
            for key in (
                "disputes",
                "claim_disputes",
                "dispute_history",
            ):
                if key in dispute_context:
                    return (
                        DisputeAssessmentEngine._collection(
                            dispute_context.get(key)
                        ),
                        True,
                    )
            return (), True

        if isinstance(dispute_context, Sequence) and not isinstance(
            dispute_context,
            (str, bytes),
        ):
            return tuple(dispute_context), True

        return (dispute_context,), True

    @staticmethod
    def _collection(value: Any) -> tuple[Any, ...]:
        if value is None:
            return ()
        if isinstance(value, tuple):
            return value
        if isinstance(value, list):
            return tuple(value)
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
            return tuple(value)
        return (value,)

    @staticmethod
    def _field(
        obj: Any,
        name: str,
        default: Any = None,
    ) -> Any:
        if isinstance(obj, Mapping):
            return obj.get(name, default)
        return getattr(obj, name, default)


__all__ = ["DisputeAssessmentEngine"]
