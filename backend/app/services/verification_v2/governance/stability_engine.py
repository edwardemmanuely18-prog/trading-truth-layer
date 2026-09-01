from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..verification_context import VerificationContext
from ..verification_models import ComponentResult


DEFAULT_MAXIMUM_POINTS = 8.0


class StabilityAssessmentEngine:
    """
    Canonical V2 Stability component.

    Stability evaluates claim revision history, unlock events, and lifecycle
    maturity. The governance system owns the actual lifecycle/revision state.
    """

    NAME = "Stability"

    def assess(
        self,
        context: VerificationContext,
    ) -> ComponentResult:
        governance = dict(context.governance_context or {})
        claim = context.claim

        versions = self._count(
            governance,
            "claim_versions",
            "versions",
        )

        unlocks = self._unlock_count(
            governance,
        )

        verified = self._lifecycle_bool(
            governance,
            claim,
            "verified",
            "verified_at",
        )

        published = self._lifecycle_bool(
            governance,
            claim,
            "published",
            "published_at",
        )

        locked = self._lifecycle_bool(
            governance,
            claim,
            "locked",
            "locked_at",
        )

        normalized_versions = max(
            versions,
            1,
        )

        version_score = max(
            0.0,
            2.0 - max(normalized_versions - 1, 0) * 0.50,
        )

        unlock_score = max(
            0.0,
            2.0 - unlocks * 0.50,
        )

        lifecycle_score = 0.0

        if verified:
            lifecycle_score += 1.0

        if published:
            lifecycle_score += 1.5

        if locked:
            lifecycle_score += 1.5

        score = round(
            min(
                DEFAULT_MAXIMUM_POINTS,
                version_score + unlock_score + lifecycle_score,
            ),
            2,
        )

        governance_available = bool(
            governance
            or self._claim_has_lifecycle_fields(claim)
        )

        if not governance_available:
            return ComponentResult(
                name=self.NAME,
                status="UNAVAILABLE",
                earned_points=0.0,
                maximum_points=0.0,
                reason=(
                    "No canonical claim revision/lifecycle context is "
                    "available for Stability assessment."
                ),
                details={
                    "versions": normalized_versions,
                    "unlocks": unlocks,
                    "verified": verified,
                    "published": published,
                    "locked": locked,
                },
                warnings=(
                    "Stability requires the canonical governance/revision "
                    "history for the claim.",
                ),
                recommendations=(
                    "Supply claim versions and lifecycle events through the "
                    "canonical governance context.",
                ),
            )

        status = self._status(
            score=score,
            maximum=DEFAULT_MAXIMUM_POINTS,
            versions=normalized_versions,
            unlocks=unlocks,
            verified=verified,
            published=published,
            locked=locked,
        )

        return ComponentResult(
            name=self.NAME,
            status=status,
            earned_points=score,
            maximum_points=DEFAULT_MAXIMUM_POINTS,
            reason=(
                "Derived from canonical claim revision history, unlock "
                "events, and lifecycle maturity."
            ),
            details={
                "versions": normalized_versions,
                "unlocks": unlocks,
                "verified": verified,
                "published": published,
                "locked": locked,
                "version_score": version_score,
                "unlock_score": unlock_score,
                "lifecycle_score": lifecycle_score,
            },
        )

    @staticmethod
    def _count(
        governance: Mapping[str, Any],
        *keys: str,
    ) -> int:
        for key in keys:
            value = governance.get(key)

            if value is None:
                continue

            if isinstance(value, int):
                return value

            try:
                return len(value)
            except TypeError:
                return 1

        return 0

    @staticmethod
    def _unlock_count(
        governance: Mapping[str, Any],
    ) -> int:
        events = None

        for key in (
            "audit_events",
            "events",
            "lifecycle_events",
        ):
            if key in governance:
                events = governance[key]
                break

        if events is None:
            return int(
                governance.get(
                    "unlock_count",
                    0,
                )
            )

        if isinstance(events, int):
            return events

        count = 0

        try:
            iterator = iter(events)
        except TypeError:
            return (
                1
                if "unlock" in str(events).lower()
                else 0
            )

        for event in iterator:
            if "unlock" in str(event).lower():
                count += 1

        return count

    @staticmethod
    def _lifecycle_bool(
        governance: Mapping[str, Any],
        claim: Any,
        lifecycle_name: str,
        timestamp_name: str,
    ) -> bool:
        direct = governance.get(lifecycle_name)

        if direct is not None:
            return bool(direct)

        if governance.get(timestamp_name) is not None:
            return True

        lifecycle_state = str(
            governance.get(
                "claim_status",
                governance.get(
                    "status",
                    "",
                ),
            )
        ).strip().lower()

        lifecycle_order = {
            "verified": 1,
            "published": 2,
            "locked": 3,
        }

        required_level = {
            "verified": 1,
            "published": 2,
            "locked": 3,
        }.get(
            lifecycle_name,
            99,
        )

        if (
            lifecycle_state in lifecycle_order
            and lifecycle_order[lifecycle_state] >= required_level
        ):
            return True

        if claim is not None:
            if isinstance(claim, Mapping):
                if claim.get(lifecycle_name) is not None:
                    return bool(claim.get(lifecycle_name))

                if claim.get(timestamp_name) is not None:
                    return True

            else:
                value = getattr(
                    claim,
                    lifecycle_name,
                    None,
                )

                if value is not None:
                    return bool(value)

                if getattr(
                    claim,
                    timestamp_name,
                    None,
                ) is not None:
                    return True

        return False

    @staticmethod
    def _claim_has_lifecycle_fields(
        claim: Any,
    ) -> bool:
        if claim is None:
            return False

        names = (
            "verified",
            "published",
            "locked",
            "verified_at",
            "published_at",
            "locked_at",
        )

        if isinstance(claim, Mapping):
            return any(
                name in claim
                for name in names
            )

        return any(
            getattr(claim, name, None) is not None
            for name in names
        )

    @staticmethod
    def _status(
        *,
        score: float,
        maximum: float,
        versions: int,
        unlocks: int,
        verified: bool,
        published: bool,
        locked: bool,
    ) -> str:
        ratio = (
            score / maximum
            if maximum
            else 0.0
        )

        if ratio >= 0.875 and locked and unlocks == 0:
            return "STABLE"

        if ratio >= 0.625:
            return "ACCEPTABLE"

        if versions > 2 or unlocks > 2:
            return "UNSTABLE"

        if not verified and not published and not locked:
            return "IMMATURE"

        return "REVIEW"
