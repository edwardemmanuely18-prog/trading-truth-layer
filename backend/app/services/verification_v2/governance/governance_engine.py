from __future__ import annotations

from collections.abc import Mapping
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


class GovernanceAssessmentEngine:
    """
    V2 Governance component using the production V1 12-point contract.

    V1 lifecycle mapping:

        locked     -> 100% of 12
        published  -> 85% of 12
        verified   -> 65% of 12
        otherwise  -> 20% of 12

    Audit/version/approval data remain explanatory context and do not create
    additional governance points.
    """

    NAME = "Governance"

    def assess(
        self,
        context: VerificationContext,
    ) -> ComponentResult:
        governance = dict(
            context.governance_context or {}
        )

        status = self._claim_status(
            context,
            governance,
        )

        factor = CLAIM_STATUS_FACTORS.get(
            status,
            DEFAULT_FACTOR,
        )

        earned = round(
            GOVERNANCE_MAXIMUM
            * factor,
            2,
        )

        return ComponentResult(
            name=self.NAME,
            earned_points=earned,
            maximum_points=GOVERNANCE_MAXIMUM,
            status=status.title(),
            reason=(
                "Derived from canonical claim governance lifecycle using "
                "the production V1 scoring contract."
            ),
            details={
                "claim_status": status,
                "lifecycle_factor": factor,
                "audit_events": self._collection_count(
                    governance,
                    "audit_events",
                    "events",
                ),
                "versions": self._collection_count(
                    governance,
                    "claim_versions",
                    "versions",
                ),
                "approvals": self._collection_count(
                    governance,
                    "approvals",
                    "approval_events",
                ),
                "overrides": self._collection_count(
                    governance,
                    "overrides",
                    "override_events",
                ),
            },
        )

    @staticmethod
    def _claim_status(
        context: VerificationContext,
        governance: Mapping[str, Any],
    ) -> str:
        for key in (
            "claim_status",
            "status",
            "lifecycle_state",
        ):
            value = governance.get(
                key
            )

            if value is not None:
                return str(
                    value
                ).strip().lower()

        claim = context.claim

        if claim is not None:
            value = (
                claim.get("status")
                if isinstance(
                    claim,
                    Mapping,
                )
                else getattr(
                    claim,
                    "status",
                    None,
                )
            )

            if value is not None:
                return str(
                    value
                ).strip().lower()

        return "draft"

    @staticmethod
    def _collection_count(
        governance: Mapping[str, Any],
        *keys: str,
    ) -> int:
        for key in keys:
            value = governance.get(
                key
            )

            if value is None:
                continue

            if isinstance(
                value,
                int,
            ):
                return value

            try:
                return len(value)
            except TypeError:
                return 1

        return 0


__all__ = [
    "GovernanceAssessmentEngine",
]
