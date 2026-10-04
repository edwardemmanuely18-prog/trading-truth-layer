from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..verification_context import VerificationContext
from ..verification_models import ComponentResult


DEFAULT_MAXIMUM_POINTS = 8.0

_OPEN_STATUSES = {
    "open",
    "opened",
    "active",
    "pending",
    "under_review",
}
_RESOLVED_STATUSES = {
    "resolved",
    "closed",
    "accepted",
}
_DISMISSED_STATUSES = {
    "dismissed",
    "rejected",
    "withdrawn",
}

# Current-state penalties. A resolved/dismissed/withdrawn dispute is historical
# governance history and carries no current active penalty.
UNRESOLVED_DISPUTE_PENALTY = 2.0


class DisputeAssessmentEngine:
    """
    Canonical V2 Dispute Resolution component.

    Current score reflects active unresolved dispute exposure:

        active/open/under-review dispute -> -2.0 points each

    Resolved, rejected, dismissed and withdrawn disputes no longer carry an
    active score penalty. Their historical existence remains in governance
    history for auditability.

    Unknown statuses are preserved and excluded from scoring.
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
                maximum_points=DEFAULT_MAXIMUM_POINTS,
                reason=(
                    "No canonical dispute-history context is available "
                    "for the verification scope."
                ),
                details={
                    "total_disputes": 0,
                    "open_disputes": 0,
                    "resolved_disputes": 0,
                    "dismissed_disputes": 0,
                    "unknown_status_disputes": 0,
                    "active_penalty": 0.0,
                    "context_available": False,
                },
                warnings=(
                    "Dispute resolution was not assessed because no "
                    "canonical dispute-history context was supplied.",
                ),
                recommendations=(
                    "Supply the canonical claim dispute history when "
                    "dispute assessment is required.",
                ),
            )

        open_count = 0
        resolved_count = 0
        dismissed_count = 0
        unknown_count = 0

        for dispute in disputes:
            status = str(
                self._field(
                    dispute,
                    "status",
                    "",
                )
            ).strip().lower()

            if status in _OPEN_STATUSES:
                open_count += 1
            elif status in _RESOLVED_STATUSES:
                resolved_count += 1
            elif status in _DISMISSED_STATUSES:
                dismissed_count += 1
            else:
                unknown_count += 1

        active_penalty = (
            open_count
            * UNRESOLVED_DISPUTE_PENALTY
        )

        earned = max(
            0.0,
            round(
                DEFAULT_MAXIMUM_POINTS
                - active_penalty,
                2,
            ),
        )

        if open_count:
            status = (
                "High Risk"
                if earned < 3
                else "Moderate Risk"
                if earned < 5
                else "Minor Concerns"
            )
        else:
            status = "Clear"

        warnings: list[str] = []

        if unknown_count:
            warnings.append(
                f"{unknown_count} dispute record(s) have an unrecognized "
                "status and were excluded from scoring."
            )

        if resolved_count:
            warnings.append(
                f"{resolved_count} resolved dispute(s) remain visible as "
                "history but carry no current active penalty."
            )

        return ComponentResult(
            name=self.NAME,
            status=status,
            earned_points=earned,
            maximum_points=DEFAULT_MAXIMUM_POINTS,
            reason=(
                "Computed from canonical current dispute state. "
                "Resolved disputes remove their active penalty."
            ),
            details={
                "total_disputes": len(disputes),
                "open_disputes": open_count,
                "resolved_disputes": resolved_count,
                "dismissed_disputes": dismissed_count,
                "unknown_status_disputes": unknown_count,
                "active_penalty": round(
                    active_penalty,
                    2,
                ),
                "penalty_per_active_dispute": (
                    UNRESOLVED_DISPUTE_PENALTY
                ),
                "base_score": DEFAULT_MAXIMUM_POINTS,
                "directional_contribution": round(
                    -active_penalty,
                    2,
                ),
                "current_score": earned,
                "scoring_formula": "8.00 - 2.00 * active_unresolved_disputes",
                "context_available": context_available,
            },
            warnings=tuple(warnings),
            recommendations=(
                (
                    "Resolve all active disputes through the canonical "
                    "governance workflow to restore the component."
                )
                if open_count
                else (
                    "Maintain current dispute history and resolution "
                    "records for audit continuity."
                )
            ,),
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

        if isinstance(
            dispute_context,
            Sequence,
        ) and not isinstance(
            dispute_context,
            (str, bytes),
        ):
            return tuple(dispute_context), True

        return (
            dispute_context,
        ), True

    @staticmethod
    def _collection(value: Any) -> tuple[Any, ...]:
        if value is None:
            return ()

        if isinstance(value, tuple):
            return value

        if isinstance(value, list):
            return tuple(value)

        if isinstance(
            value,
            Sequence,
        ) and not isinstance(
            value,
            (str, bytes),
        ):
            return tuple(value)

        return (value,)

    @staticmethod
    def _field(
        obj: Any,
        name: str,
        default: Any = None,
    ) -> Any:
        if isinstance(obj, Mapping):
            return obj.get(
                name,
                default,
            )

        return getattr(
            obj,
            name,
            default,
        )


__all__ = ["DisputeAssessmentEngine"]
