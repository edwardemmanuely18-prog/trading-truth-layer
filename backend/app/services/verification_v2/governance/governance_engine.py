from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..verification_context import VerificationContext
from ..verification_models import ComponentResult


GOVERNANCE_MAXIMUM = 12.0

CLAIM_STATUS_FACTORS = {
    "locked": 1.00,
    "published": 0.85,
    "verified": 0.65,
}

DEFAULT_FACTOR = 0.20

# Governance-event scoring policy.
# Approval and challenge effects are bounded inside the fixed 12-point
# Governance component. They do not create a new TVS component.
APPROVED_APPROVAL_BONUS = 1.0
ACTIVE_CHALLENGE_PENALTY = 1.5

_ACTIVE_CHALLENGE_STATUSES = {
    "open",
    "opened",
    "active",
    "pending",
    "under_review",
}
_RESOLVED_CHALLENGE_STATUSES = {
    "resolved",
    "closed",
    "accepted",
    "rejected",
    "withdrawn",
}
_APPROVED_APPROVAL_STATUSES = {
    "approved",
}
_NON_POSITIVE_APPROVAL_STATUSES = {
    "pending",
    "rejected",
    "revoked",
}


class GovernanceAssessmentEngine:
    """
    Canonical V2 Governance component.

    The component starts from the canonical claim lifecycle and then applies
    bounded effects from persisted V2 governance history:

        base lifecycle
            + approved governance decisions
            - active challenges

    Approval and challenge effects are current-state governance effects. They are
    capped by the fixed 12-point component maximum. Historical governance
    records remain visible in governance history but do not create uncapped
    aggregate score inflation.

    Audit events remain explanatory governance context and never create points.
    """

    NAME = "Governance"

    def assess(
        self,
        context: VerificationContext,
    ) -> ComponentResult:
        governance = dict(context.governance_context or {})

        claim_status = self._claim_status(
            context,
            governance,
        )

        lifecycle_factor = CLAIM_STATUS_FACTORS.get(
            claim_status,
            DEFAULT_FACTOR,
        )
        lifecycle_points = GOVERNANCE_MAXIMUM * lifecycle_factor

        approvals, challenges = self._governance_history_records(
            governance,
        )

        approved_approvals = sum(
            1
            for record in approvals
            if self._status(record) in _APPROVED_APPROVAL_STATUSES
        )
        active_challenges = sum(
            1
            for record in challenges
            if self._status(record) in _ACTIVE_CHALLENGE_STATUSES
        )
        resolved_challenges = sum(
            1
            for record in challenges
            if self._status(record) in _RESOLVED_CHALLENGE_STATUSES
        )

        approval_contribution = approved_approvals * APPROVED_APPROVAL_BONUS
        challenge_penalty = active_challenges * ACTIVE_CHALLENGE_PENALTY

        earned = lifecycle_points + approval_contribution - challenge_penalty
        earned = max(
            0.0,
            min(
                GOVERNANCE_MAXIMUM,
                earned,
            ),
        )
        earned = round(earned, 2)

        status = self._status_label(
            earned=earned,
            claim_status=claim_status,
            active_challenges=active_challenges,
        )

        warnings: list[str] = []
        if active_challenges:
            warnings.append(
                f"{active_challenges} active challenge(s) are reducing the "
                "current Governance component."
            )

        if approved_approvals:
            warnings.append(
                f"{approved_approvals} approved governance decision(s) are "
                "contributing positively, subject to the 12-point component cap."
            )

        return ComponentResult(
            name=self.NAME,
            earned_points=earned,
            maximum_points=GOVERNANCE_MAXIMUM,
            status=status,
            reason=(
                "Derived from canonical claim lifecycle plus bounded V2 governance "
                "history effects."
            ),
            details={
                "claim_status": claim_status,
                "lifecycle_factor": lifecycle_factor,
                "lifecycle_points": round(lifecycle_points, 2),
                "approved_approvals": approved_approvals,
                "approval_contribution": round(approval_contribution, 2),
                "approval_points_per_approved_decision": APPROVED_APPROVAL_BONUS,
                "active_challenges": active_challenges,
                "resolved_challenges": resolved_challenges,
                "challenge_penalty": round(challenge_penalty, 2),
                "challenge_penalty_per_active_challenge": ACTIVE_CHALLENGE_PENALTY,
                "base_score": round(lifecycle_points, 2),
                "approval_directional_contribution": round(approval_contribution, 2),
                "challenge_directional_contribution": round(-challenge_penalty, 2),
                "directional_contribution": round(
                    approval_contribution - challenge_penalty,
                    2,
                ),
                "current_score": earned,
                "scoring_formula": (
                    "bounded(base_lifecycle_points + approved_approval_bonus "
                    "- active_challenge_penalty, 0, 12)"
                ),
                "component_cap": GOVERNANCE_MAXIMUM,
                "governance_history_available": bool(
                    governance.get("governance_history")
                ),
            },
            warnings=tuple(warnings),
            recommendations=(
                (
                    "Resolve active challenges through the canonical governance "
                    "workflow before relying on the claim."
                )
                if active_challenges
                else (
                    "Maintain authoritative approvals and lifecycle controls "
                    "for continued governance strength."
                )
            ,),
        )

    @classmethod
    def _governance_history_records(
        cls,
        governance: Mapping[str, Any],
    ) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
        history = governance.get("governance_history")
        if not isinstance(history, Mapping):
            return (), ()

        approvals = cls._collection(
            history.get("approvals", ()),
        )
        challenges = cls._collection(
            history.get("challenges", ()),
        )
        return approvals, challenges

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
    def _status(record: Any) -> str:
        if isinstance(record, Mapping):
            value = record.get("status")
        else:
            value = getattr(record, "status", None)

        return str(value or "").strip().lower()

    @staticmethod
    def _normalize_lifecycle(value: Any) -> str | None:
        """
        Normalize a canonical lifecycle value or a nested lifecycle mapping.

        The Governance engine accepts both enum-backed lifecycle values and
        materialized mapping projections without changing their semantics.
        """
        if value is None:
            return None

        if isinstance(value, Mapping):
            value = (
                value.get("state")
                or value.get("status")
                or value.get("lifecycle")
                or value.get("value")
            )

        value = getattr(value, "value", value)
        if value is None:
            return None

        normalized = str(value).strip().lower()
        return normalized or None

    @classmethod
    def _canonical_claim_lifecycle(
        cls,
        context: VerificationContext,
    ) -> str | None:
        """
        Read lifecycle from the canonical claim object before considering any
        copied/materialized governance aliases.

        This prevents a stale `claim_status`/`status` field in a downstream
        governance projection from overriding the actual claim lifecycle.
        """
        claim = context.claim
        if claim is None:
            return None

        if isinstance(claim, Mapping):
            lifecycle_value = claim.get("lifecycle")

            if isinstance(lifecycle_value, Mapping):
                lifecycle_value = (
                    lifecycle_value.get("lifecycle")
                    or lifecycle_value.get("state")
                    or lifecycle_value.get("status")
                    or lifecycle_value.get("value")
                )

            normalized = cls._normalize_lifecycle(
                lifecycle_value,
            )
            if normalized is not None:
                return normalized

            return cls._normalize_lifecycle(
                claim.get("status"),
            )

        lifecycle_obj = getattr(
            claim,
            "lifecycle",
            None,
        )
        if lifecycle_obj is not None:
            lifecycle_value = getattr(
                lifecycle_obj,
                "lifecycle",
                lifecycle_obj,
            )
            normalized = cls._normalize_lifecycle(
                lifecycle_value,
            )
            if normalized is not None:
                return normalized

        return cls._normalize_lifecycle(
            getattr(claim, "status", None),
        )

    @classmethod
    def _governance_lifecycle(
        cls,
        governance: Mapping[str, Any],
    ) -> str | None:
        """
        Read the lifecycle fields produced by canonical materialization.

        `lifecycle` is the preferred governance projection field. Legacy aliases
        remain supported for compatibility, but no alias is allowed to override
        the canonical claim lifecycle.
        """
        for key in (
            "lifecycle",
            "lifecycle_state",
            "status",
            "claim_status",
        ):
            value = governance.get(key)
            normalized = cls._normalize_lifecycle(value)
            if normalized is not None:
                return normalized

        return None

    @classmethod
    def _claim_status(
        cls,
        context: VerificationContext,
        governance: Mapping[str, Any],
    ) -> str:
        # 1. Canonical claim lifecycle is authoritative.
        canonical_claim_status = cls._canonical_claim_lifecycle(
            context,
        )
        if canonical_claim_status is not None:
            return canonical_claim_status

        # 2. Fall back to the materialized governance projection.
        governance_status = cls._governance_lifecycle(
            governance,
        )
        if governance_status is not None:
            return governance_status

        # 3. Preserve the established fail-closed behavior.
        return "draft"

    @staticmethod
    def _status_label(
        *,
        earned: float,
        claim_status: str,
        active_challenges: int,
    ) -> str:
        if active_challenges:
            return "Under Challenge"

        if earned >= 11.0:
            return "Strong"

        if earned >= 9.0:
            return "Established"

        if earned >= 6.0:
            return "Developing"

        if claim_status == "draft":
            return "Immature"

        return "Needs Review"


__all__ = [
    "GovernanceAssessmentEngine",
]
