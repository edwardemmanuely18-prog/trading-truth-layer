from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..verification_context import VerificationContext
from ..verification_models import ComponentResult


TRANSPARENCY_MAXIMUM = 8.0


class TransparencyAssessmentEngine:
    """
    V2 Transparency component.

    Historical V1 compatibility is strict:

        public
        verification_hash
        claim_hash
        locked_pdf_path
        evidence_snapshot_hash
        scope_hash
        lifecycle_hash
        integrity_snapshot_json

    Each present artifact contributes exactly one point.

    V2 does not infer the existence of an artifact merely because a related
    subsystem object exists.
    """

    NAME = "Transparency"

    ARTIFACT_KEYS = (
        "public",
        "verification",
        "claim_hash",
        "pdf",
        "evidence_snapshot",
        "scope_hash",
        "lifecycle_hash",
        "integrity_snapshot",
    )

    def assess(
        self,
        context: VerificationContext,
    ) -> ComponentResult:
        claim = context.claim

        public = self._value(
            context,
            claim,
            ("public", "is_public"),
        )

        # V1 counts verification only when verification_hash exists.
        # `verified_at` is a lifecycle field, not a transparency artifact.
        verification = self._value(
            context,
            claim,
            ("verification_hash",),
        )

        claim_hash = self._value(
            context,
            claim,
            ("claim_hash",),
        )

        pdf = self._value(
            context,
            claim,
            (
                "pdf",
                "locked_pdf_path",
            ),
        )

        evidence_snapshot = self._value(
            context,
            claim,
            (
                "evidence_snapshot",
                "evidence_snapshot_hash",
            ),
        )

        scope_hash = self._value(
            context,
            claim,
            ("scope_hash",),
        )

        lifecycle_hash = self._value(
            context,
            claim,
            ("lifecycle_hash",),
        )

        integrity_snapshot = self._value(
            context,
            claim,
            (
                "integrity_snapshot",
                "integrity_snapshot_json",
            ),
        )

        artifacts = {
            "public": public,
            "verification": verification,
            "claim_hash": claim_hash,
            "pdf": pdf,
            "evidence_snapshot": evidence_snapshot,
            "scope_hash": scope_hash,
            "lifecycle_hash": lifecycle_hash,
            "integrity_snapshot": integrity_snapshot,
        }

        score = sum(
            1.0
            for value in artifacts.values()
            if value
        )

        return ComponentResult(
            name=self.NAME,
            earned_points=min(
                score,
                TRANSPARENCY_MAXIMUM,
            ),
            maximum_points=TRANSPARENCY_MAXIMUM,
            status=(
                "Transparent"
                if score == TRANSPARENCY_MAXIMUM
                else "Partial"
            ),
            reason=(
                "Derived from the canonical public verification artifact "
                "fields used by the production V1 component."
            ),
            details={
                "public": public,
                "verification": verification,
                "claim_hash": claim_hash,
                "pdf": pdf,
                "evidence_snapshot": evidence_snapshot,
                "scope_hash": scope_hash,
                "lifecycle_hash": lifecycle_hash,
                "integrity_snapshot": integrity_snapshot,
                "observed_artifact_count": int(
                    score
                ),
            },
        )

    @staticmethod
    def _value(
        context: VerificationContext,
        claim: Any,
        keys: tuple[str, ...],
    ) -> bool:
        transparency = (
            context.metadata.get(
                "transparency_context"
            )
        )

        if isinstance(
            transparency,
            Mapping,
        ):
            for key in keys:
                if key in transparency:
                    return bool(
                        transparency[key]
                    )

        if claim is not None:
            for key in keys:
                if isinstance(
                    claim,
                    Mapping,
                ):
                    value = claim.get(
                        key
                    )
                else:
                    value = getattr(
                        claim,
                        key,
                        None,
                    )

                if value is not None:
                    return bool(value)

        return False


__all__ = [
    "TransparencyAssessmentEngine",
]
