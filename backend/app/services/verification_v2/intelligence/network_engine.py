from __future__ import annotations

from collections.abc import Mapping
from typing import Any


from ..verification_context import VerificationContext
from ..verification_models import ComponentResult


NETWORK_MAXIMUM = 8.0


class NetworkAssessmentEngine:
    """
    V2 Network component with exact production V1 subscore decomposition.

    Registry Coverage        2
    Broker Provenance        2
    Integrity Participation  2
    Public Verification     2
    ---------------------------
    Maximum                  8

    Batch 14 also exposes each subscore in details so parity failures can be
    classified without guessing.
    """

    NAME = "Network"

    def assess(
        self,
        context: VerificationContext,
    ) -> ComponentResult:
        evidence_count = self._registry_evidence_count(
            context
        )

        registry_score = (
            2.0
            if evidence_count >= 3
            else 1.0
            if evidence_count >= 1
            else 0.0
        )

        provenance = self._resolve_provenance(
            context
        )

        tier = provenance["primary_tier"]

        broker_score = {
            "tier_1": 2.0,
            "tier_2": 1.5,
            "tier_3": 1.0,
        }.get(
            tier,
            0.0,
        )

        integrity = (
            context.integrity_context
            or {}
        )

        scan = (
            integrity.get("scan")
            if isinstance(
                integrity,
                Mapping,
            )
            else None
        )

        if scan is None and not isinstance(
            integrity,
            Mapping,
        ):
            scan = None

        # Preserve V1 semantics: scan presence gives 1 point, a scan with
        # zero alerts gives the second point.
        integrity_score = 0.0

        if scan is not None:
            integrity_score += 1.0

            alerts = (
                integrity.get(
                    "alerts",
                    (),
                )
                if isinstance(
                    integrity,
                    Mapping,
                )
                else ()
            )

            if len(
                alerts or ()
            ) == 0:
                integrity_score += 1.0

        public_score = self._public_score(
            context
        )

        earned = round(
            min(
                registry_score
                + broker_score
                + integrity_score
                + public_score,
                NETWORK_MAXIMUM,
            ),
            2,
        )

        if earned >= 7.0:
            status = "Strong"
        elif earned >= 5.0:
            status = "Moderate"
        elif earned >= 3.0:
            status = "Limited"
        else:
            status = "Unsupported"

        return ComponentResult(
            name=self.NAME,
            earned_points=earned,
            maximum_points=NETWORK_MAXIMUM,
            status=status,
            reason=(
                "Derived from the four canonical Network subscores used by "
                "the production V1 component."
            ),
            details={
                "registry_score": registry_score,
                "broker_score": broker_score,
                "integrity_score": integrity_score,
                "public_score": public_score,
                "evidence_records": evidence_count,
                "primary_tier": tier,
                "primary_source": provenance[
                    "primary_source"
                ],
                "tier1_count": provenance[
                    "tier1_count"
                ],
                "tier2_count": provenance[
                    "tier2_count"
                ],
                "tier3_count": provenance[
                    "tier3_count"
                ],
            },
        )

    @staticmethod
    def _registry_evidence_count(
        context: VerificationContext,
    ) -> int:
        explicit = context.metadata.get(
            "registry_evidence_count"
        )

        if explicit is not None:
            try:
                return int(
                    explicit
                )
            except (
                TypeError,
                ValueError,
            ):
                pass

        try:
            return len(
                context.all_evidence()
            )
        except Exception:
            return 0

    @staticmethod
    def _resolve_provenance(
        context: VerificationContext,
    ) -> dict[str, Any]:
        """
        Historical parity must derive the tier from the trading evidence,
        because V1 Network calls build_claim_provenance(context.trades).

        Non-parity V2 contexts can still provide a canonical provenance
        projection through metadata.
        """

        # For historical parity, first use the exact legacy trading
        # evidence retained by the parity adapter. V1 derives Network
        # provenance from context.trades, not from a generic Registry label.
        legacy_trades = context.metadata.get("legacy_trades")

        if isinstance(
            legacy_trades,
            (list, tuple),
        ) and legacy_trades:
            try:
                from app.services.verification.evidence.broker_provenance_engine import (
                    build_claim_provenance,
                )

                provenance = build_claim_provenance(
                    list(legacy_trades)
                )

                return {
                    "primary_tier": provenance.primary_tier,
                    "primary_source": provenance.primary_source,
                    "tier1_count": provenance.tier1_count,
                    "tier2_count": provenance.tier2_count,
                    "tier3_count": provenance.tier3_count,
                }
            except Exception:
                pass

        metadata_provenance = (
            context.metadata.get(
                "network_provenance"
            )
            or context.metadata.get(
                "provenance"
            )
            or {}
        )

        if isinstance(
            metadata_provenance,
            Mapping,
        ):
            tier = metadata_provenance.get(
                "primary_tier"
            )

            if tier:
                return {
                    "primary_tier": str(
                        tier
                    ).lower(),
                    "primary_source": str(
                        metadata_provenance.get(
                            "primary_source",
                            "",
                        )
                    ),
                    "tier1_count": int(
                        metadata_provenance.get(
                            "tier1_count",
                            0,
                        )
                        or 0
                    ),
                    "tier2_count": int(
                        metadata_provenance.get(
                            "tier2_count",
                            0,
                        )
                        or 0
                    ),
                    "tier3_count": int(
                        metadata_provenance.get(
                            "tier3_count",
                            0,
                        )
                        or 0
                    ),
                }

        try:
            from app.services.verification.evidence.broker_provenance_engine import (
                build_claim_provenance,
            )

            trades = NetworkAssessmentEngine._trades(
                context
            )

            if trades:
                provenance = build_claim_provenance(
                    list(trades)
                )

                return {
                    "primary_tier": provenance.primary_tier,
                    "primary_source": provenance.primary_source,
                    "tier1_count": provenance.tier1_count,
                    "tier2_count": provenance.tier2_count,
                    "tier3_count": provenance.tier3_count,
                }
        except Exception:
            pass

        return {
            "primary_tier": "unknown",
            "primary_source": "",
            "tier1_count": 0,
            "tier2_count": 0,
            "tier3_count": 0,
        }

    @staticmethod
    def _trades(
        context: VerificationContext,
    ) -> tuple[Any, ...]:
        for key in (
            "legacy_trades",
            "parity_trades",
        ):
            value = context.metadata.get(
                key
            )

            if isinstance(
                value,
                (list, tuple),
            ):
                return tuple(value)

        for attr in (
            "trades",
            "claim_trades",
            "trading_evidence",
        ):
            value = getattr(
                context,
                attr,
                None,
            )

            if isinstance(
                value,
                (list, tuple),
            ):
                return tuple(value)

        try:
            return tuple(
                obj
                for obj in context.all_evidence()
                if (
                    getattr(
                        obj,
                        "opened_at",
                        None,
                    )
                    is not None
                )
            )
        except Exception:
            return ()

    @staticmethod
    def _public_score(
        context: VerificationContext,
    ) -> float:
        """Read public/lifecycle signals from the canonical claim boundary.

        The retired metadata boolean bundle was a V1 parity shortcut. V2 reads
        the typed transparency artifacts and nested CanonicalClaim fields.
        """
        claim = context.claim
        transparency = getattr(context, "transparency_context", None)
        artifacts = (
            transparency.get("artifacts", {})
            if isinstance(transparency, Mapping)
            else {}
        )

        def artifact_present(name: str) -> bool:
            value = artifacts.get(name) if isinstance(artifacts, Mapping) else None
            return isinstance(value, Mapping) and str(value.get("status", "")).upper() == "PRESENT"

        def read(obj: Any, name: str) -> Any:
            if obj is None:
                return None
            if isinstance(obj, Mapping):
                return obj.get(name)
            return getattr(obj, name, None)

        specification = read(claim, "specification")
        lineage = read(claim, "lineage") or read(specification, "lineage")

        score = 0.0
        if artifact_present("claim_lineage") or read(lineage, "claim_hash") or read(claim, "claim_hash"):
            score += 0.5
        if artifact_present("verification_attestation") or (
            read(claim, "verified_at") is not None and read(claim, "verified_by") is not None
        ):
            score += 0.5
        if read(claim, "published_at") is not None:
            score += 0.5
        if read(claim, "locked_at") is not None:
            score += 0.5
        return score


__all__ = [
    "NetworkAssessmentEngine",
]
