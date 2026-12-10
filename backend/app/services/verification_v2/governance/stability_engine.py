from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..verification_context import VerificationContext
from ..verification_models import ComponentResult


DEFAULT_MAXIMUM_POINTS = 8.0
REVISION_HISTORY_MAXIMUM_POINTS = 2.0
UNLOCK_HISTORY_MAXIMUM_POINTS = 2.0
LIFECYCLE_MAXIMUM_POINTS = 4.0


class StabilityAssessmentEngine:
    """
    Canonical V2 Stability component.

    Stability evaluates claim revision history, unlock events, and lifecycle
    maturity. The governance system owns the actual lifecycle/revision state.

    The engine distinguishes canonical current lifecycle state from historical
    governance evidence. A current lifecycle is sufficient to make Stability
    assessable, but missing revision/unlock history is never inferred from the
    current claim version, timestamps, or lifecycle state. When historical
    inputs are absent, the corresponding scoring denominator is excluded and
    the result is explicitly marked for review rather than treated as a clean
    historical result.
    """

    NAME = "Stability"

    def assess(
        self,
        context: VerificationContext,
    ) -> ComponentResult:
        governance = dict(context.governance_context or {})
        claim = context.claim

        versions, revision_history_available = self._count_with_presence(
            governance,
            "claim_versions",
            "versions",
        )

        unlocks, unlock_history_available = self._unlock_count_with_presence(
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

        lifecycle_available = self._lifecycle_context_available(
            governance,
            claim,
        )

        if revision_history_available:
            normalized_versions = max(versions, 1)
            version_score = max(
                0.0,
                REVISION_HISTORY_MAXIMUM_POINTS
                - max(normalized_versions - 1, 0) * 0.50,
            )
        else:
            normalized_versions = None
            version_score = None

        if unlock_history_available:
            unlock_score = max(
                0.0,
                UNLOCK_HISTORY_MAXIMUM_POINTS
                - unlocks * 0.50,
            )
        else:
            unlock_score = None

        lifecycle_score = 0.0
        if verified:
            lifecycle_score += 1.0
        if published:
            lifecycle_score += 1.5
        if locked:
            lifecycle_score += 1.5

        maximum_points = 0.0
        score = 0.0

        if revision_history_available:
            maximum_points += REVISION_HISTORY_MAXIMUM_POINTS
            score += version_score or 0.0

        if unlock_history_available:
            maximum_points += UNLOCK_HISTORY_MAXIMUM_POINTS
            score += unlock_score or 0.0

        if lifecycle_available:
            maximum_points += LIFECYCLE_MAXIMUM_POINTS
            score += lifecycle_score

        score = round(
            min(maximum_points, score),
            2,
        )

        if not lifecycle_available and not revision_history_available and not unlock_history_available:
            return ComponentResult(
                name=self.NAME,
                status="UNAVAILABLE",
                earned_points=0.0,
                maximum_points=0.0,
                reason=(
                    "No canonical claim lifecycle or governance history "
                    "is available for Stability assessment."
                ),
                details={
                    "versions": None,
                    "unlocks": None,
                    "verified": verified,
                    "published": published,
                    "locked": locked,
                    "revision_history_available": False,
                    "unlock_history_available": False,
                    "lifecycle_available": False,
                },
                warnings=(
                    "Stability requires canonical lifecycle context and, "
                    "for historical stability scoring, explicit claim "
                    "revision and unlock history.",
                ),
                recommendations=(
                    "Supply canonical lifecycle state and explicit claim "
                    "version/unlock history through governance_context.",
                ),
            )

        status = self._status(
            score=score,
            maximum=maximum_points,
            versions=normalized_versions,
            unlocks=unlocks,
            verified=verified,
            published=published,
            locked=locked,
            revision_history_available=revision_history_available,
            unlock_history_available=unlock_history_available,
            lifecycle_available=lifecycle_available,
        )

        warnings: list[str] = []
        recommendations: list[str] = []

        if not revision_history_available:
            warnings.append(
                "Revision-history scoring is not assessed because the "
                "canonical governance context does not supply explicit "
                "claim revision history."
            )
            recommendations.append(
                "Provide explicit claim_versions or versions history; "
                "do not infer it from the current version number."
            )

        if not unlock_history_available:
            warnings.append(
                "Unlock-history scoring is not assessed because the "
                "canonical governance context does not supply explicit "
                "unlock events/count."
            )
            recommendations.append(
                "Provide explicit audit/lifecycle unlock events or an "
                "unlock_count from the canonical governance history."
            )

        if not lifecycle_available:
            warnings.append(
                "Lifecycle maturity is not assessed because no canonical "
                "lifecycle state or lifecycle timestamps were supplied."
            )

        if maximum_points <= 0:
            status = "UNAVAILABLE"

        return ComponentResult(
            name=self.NAME,
            status=status,
            earned_points=score,
            maximum_points=maximum_points,
            reason=(
                "Derived from canonical claim lifecycle state and, when "
                "explicitly supplied, claim revision and unlock history."
            ),
            details={
                "versions": normalized_versions,
                "unlocks": unlocks if unlock_history_available else None,
                "verified": verified,
                "published": published,
                "locked": locked,
                "revision_history_available": revision_history_available,
                "unlock_history_available": unlock_history_available,
                "lifecycle_available": lifecycle_available,
                "version_score": version_score,
                "unlock_score": unlock_score,
                "lifecycle_score": lifecycle_score,
            },
            warnings=tuple(warnings),
            recommendations=tuple(recommendations),
        )

    @staticmethod
    def _count_with_presence(
        governance: Mapping[str, Any],
        *keys: str,
    ) -> tuple[int, bool]:
        for key in keys:
            if key not in governance:
                continue

            value = governance.get(key)

            if value is None:
                return 0, False

            if isinstance(value, bool):
                return int(value), True

            if isinstance(value, int):
                return max(value, 0), True

            try:
                return max(len(value), 0), True
            except TypeError:
                return 1, True

        return 0, False

    @staticmethod
    def _unlock_count_with_presence(
        governance: Mapping[str, Any],
    ) -> tuple[int, bool]:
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
            if "unlock_count" not in governance:
                return 0, False

            value = governance.get("unlock_count")
            if value is None:
                return 0, False

            try:
                return max(int(value), 0), True
            except (TypeError, ValueError):
                return 0, False

        if isinstance(events, bool):
            return int(events), True

        if isinstance(events, int):
            return max(events, 0), True

        try:
            iterator = iter(events)
        except TypeError:
            return (
                1 if "unlock" in str(events).lower() else 0,
                True,
            )

        count = 0
        for event in iterator:
            if "unlock" in str(event).lower():
                count += 1

        return count, True

    @staticmethod
    def _count(
        governance: Mapping[str, Any],
        *keys: str,
    ) -> int:
        value, _ = StabilityAssessmentEngine._count_with_presence(
            governance,
            *keys,
        )
        return value

    @staticmethod
    def _unlock_count(
        governance: Mapping[str, Any],
    ) -> int:
        value, _ = StabilityAssessmentEngine._unlock_count_with_presence(
            governance,
        )
        return value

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

        lifecycle_state = StabilityAssessmentEngine._canonical_lifecycle_state(
            governance,
            claim,
        )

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

                nested_lifecycle = getattr(
                    getattr(claim, "lifecycle", None),
                    "lifecycle",
                    None,
                )
                if nested_lifecycle is not None:
                    nested_state = str(
                        getattr(nested_lifecycle, "value", nested_lifecycle)
                    ).strip().lower()
                    if (
                        nested_state in lifecycle_order
                        and lifecycle_order[nested_state] >= required_level
                    ):
                        return True

        return False

    @staticmethod
    def _canonical_lifecycle_state(
        governance: Mapping[str, Any],
        claim: Any,
    ) -> str:
        candidates: list[Any] = [
            governance.get("lifecycle"),
            governance.get("claim_status"),
            governance.get("status"),
        ]

        publication = governance.get("publication")
        if isinstance(publication, Mapping):
            visibility = publication.get("visibility")
            if visibility is not None:
                candidates.append(visibility)

        for candidate in candidates:
            if candidate is None:
                continue

            value = getattr(candidate, "value", candidate)
            if isinstance(value, str):
                normalized = value.strip().lower()
                if normalized in {"draft", "verified", "published", "locked"}:
                    return normalized

        if claim is not None:
            if isinstance(claim, Mapping):
                nested = claim.get("lifecycle")
                if isinstance(nested, Mapping):
                    nested = nested.get("lifecycle", nested.get("state"))

                value = getattr(nested, "value", nested)
                if isinstance(value, str):
                    normalized = value.strip().lower()
                    if normalized in {
                        "draft",
                        "verified",
                        "published",
                        "locked",
                    }:
                        return normalized
            else:
                nested = getattr(claim, "lifecycle", None)
                value = getattr(nested, "lifecycle", nested)
                value = getattr(value, "value", value)
                if isinstance(value, str):
                    normalized = value.strip().lower()
                    if normalized in {
                        "draft",
                        "verified",
                        "published",
                        "locked",
                    }:
                        return normalized

        return ""

    @staticmethod
    def _lifecycle_context_available(
        governance: Mapping[str, Any],
        claim: Any,
    ) -> bool:
        return bool(
            StabilityAssessmentEngine._canonical_lifecycle_state(
                governance,
                claim,
            )
            or governance.get("verified_at") is not None
            or governance.get("published_at") is not None
            or governance.get("locked_at") is not None
            or StabilityAssessmentEngine._claim_has_lifecycle_fields(claim)
        )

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
            if any(
                name in claim
                for name in names
            ):
                return True

            nested = claim.get("lifecycle")
            if isinstance(nested, Mapping):
                return any(
                    key in nested
                    for key in (
                        "lifecycle",
                        "state",
                        *names,
                    )
                )

            return isinstance(
                nested,
                str,
            )

        if any(
            getattr(claim, name, None) is not None
            for name in names
        ):
            return True

        lifecycle = getattr(claim, "lifecycle", None)
        return bool(
            lifecycle is not None
            and (
                getattr(lifecycle, "lifecycle", None) is not None
                or getattr(lifecycle, "state", None) is not None
            )
        )

    @staticmethod
    def _status(
        *,
        score: float,
        maximum: float,
        versions: int | None,
        unlocks: int | None,
        verified: bool,
        published: bool,
        locked: bool,
        revision_history_available: bool,
        unlock_history_available: bool,
        lifecycle_available: bool,
    ) -> str:
        if maximum <= 0:
            return "UNAVAILABLE"

        ratio = score / maximum

        complete_history = (
            revision_history_available
            and unlock_history_available
            and lifecycle_available
        )

        if (
            complete_history
            and ratio >= 0.875
            and locked
            and unlocks == 0
        ):
            return "STABLE"

        if ratio >= 0.625:
            return "ACCEPTABLE" if complete_history else "REVIEW"

        if (
            versions is not None
            and versions > 2
        ) or (
            unlocks is not None
            and unlocks > 2
        ):
            return "UNSTABLE"

        if lifecycle_available and not verified and not published and not locked:
            return "IMMATURE"

        return "REVIEW"


__all__ = [
    "DEFAULT_MAXIMUM_POINTS",
    "StabilityAssessmentEngine",
]
