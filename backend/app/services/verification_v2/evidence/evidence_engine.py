from __future__ import annotations

"""
Trading Truth Layer — TVS V2
Evidence Authenticity + Evidence Readiness.

Historical V1 scoring is preserved numerically.

V2 readiness is separate from the historical provenance tier:

    READY_FOR_VERIFICATION
    CONTEXT_INCOMPLETE
    UNAVAILABLE
    ERROR

Readiness is blocked by:
    - missing canonical evidence universe
    - missing required assessment dimensions
    - unresolved reconciliation conflicts
    - explicitly insufficient evidence
    - unresolved source dependency when independence is required

This keeps "evidence exists" separate from "evidence establishes the claim."
"""

from collections.abc import Mapping, Sequence
from typing import Any

from ..verification_context import VerificationContext
from ..verification_models import ComponentResult, EvidenceAssessment


EVIDENCE_AUTHENTICITY_WEIGHT = 30.0


class EvidenceAssessmentEngine:
    NAME = "Evidence Authenticity"

    def assess(
        self,
        context: VerificationContext,
    ) -> tuple[EvidenceAssessment, ComponentResult]:
        assessment = self._build_assessment(context)
        trades = self._legacy_trade_evidence(context)

        if not trades:
            if assessment.evidence_count > 0:
                status = self._v2_readiness_status(
                    assessment,
                    context,
                )
                reason = (
                    "Canonical evidence exists, but the historical V1 "
                    "authenticity formula has no trade-provenance input."
                )
            else:
                status = "UNAVAILABLE"
                reason = (
                    "No canonical evidence objects or historical trade "
                    "provenance are available."
                )

            component = ComponentResult(
                name=self.NAME,
                earned_points=0.0,
                maximum_points=EVIDENCE_AUTHENTICITY_WEIGHT,
                status=status,
                reason=reason,
                details={
                    "raw_subscore": 0.0,
                    "trade_count": 0,
                    "primary_tier": None,
                    "v2_evidence_count": assessment.evidence_count,
                    "v2_source_count": assessment.source_count,
                    "v2_evidence_type_count": (
                        assessment.evidence_type_count
                    ),
                    "v2_readiness": status,
                    "reconciliation_state": (
                        context.reconciliation_context.get(
                            "state"
                        )
                        if isinstance(
                            context.reconciliation_context,
                            Mapping,
                        )
                        else None
                    ),
                    "sufficiency_state": (
                        context.sufficiency_context.get(
                            "state"
                        )
                        if isinstance(
                            context.sufficiency_context,
                            Mapping,
                        )
                        else None
                    ),
                    "dependency_state": (
                        context.dependency_context.get(
                            "state"
                        )
                        if isinstance(
                            context.dependency_context,
                            Mapping,
                        )
                        else None
                    ),
                },
                warnings=tuple(
                    assessment.limitations
                ),
            )
            return assessment, component

        try:
            score_details = self._calculate_legacy_authenticity(
                trades
            )
        except Exception as exc:
            component = ComponentResult(
                name=self.NAME,
                earned_points=0.0,
                maximum_points=EVIDENCE_AUTHENTICITY_WEIGHT,
                status="ERROR",
                reason=(
                    "Historical Evidence Authenticity parity calculation "
                    "could not resolve the supplied trading evidence."
                ),
                details={
                    "error": repr(exc),
                    "trade_count": len(trades),
                    "v2_evidence_count": assessment.evidence_count,
                },
                warnings=(
                    "The parity adapter could not resolve the legacy trade "
                    "provenance contract.",
                ),
            )
            return assessment, component

        v2_status = self._v2_readiness_status(
            assessment,
            context,
        )

        component = ComponentResult(
            name=self.NAME,
            earned_points=score_details["earned_points"],
            maximum_points=EVIDENCE_AUTHENTICITY_WEIGHT,
            status=v2_status,
            reason=(
                "V2 preserves the V1 Evidence Authenticity score while "
                "separating evidence readiness from provenance tier."
            ),
            details={
                **score_details,
                "v2_evidence_count": assessment.evidence_count,
                "v2_source_count": assessment.source_count,
                "v2_evidence_type_count": assessment.evidence_type_count,
                "v2_readiness": v2_status,
                "reconciliation_state": (
                    context.reconciliation_context.get(
                        "state"
                    )
                    if isinstance(
                        context.reconciliation_context,
                        Mapping,
                    )
                    else None
                ),
                "sufficiency_state": (
                    context.sufficiency_context.get(
                        "state"
                    )
                    if isinstance(
                        context.sufficiency_context,
                        Mapping,
                    )
                    else None
                ),
                "dependency_state": (
                    context.dependency_context.get(
                        "state"
                    )
                    if isinstance(
                        context.dependency_context,
                        Mapping,
                    )
                    else None
                ),
            },
            warnings=tuple(
                assessment.limitations
            ),
        )

        return assessment, component

    @staticmethod
    def _v2_readiness_status(
        assessment: EvidenceAssessment,
        context: VerificationContext,
    ) -> str:
        if assessment.evidence_count == 0:
            return "UNAVAILABLE"

        reconciliation = context.reconciliation_context
        sufficiency = context.sufficiency_context
        dependency = context.dependency_context

        reconciliation_state = (
            str(
                reconciliation.get(
                    "state",
                    "",
                )
            ).strip().lower()
            if isinstance(
                reconciliation,
                Mapping,
            )
            else ""
        )

        sufficiency_state = (
            str(
                sufficiency.get(
                    "state",
                    "",
                )
            ).strip().lower()
            if isinstance(
                sufficiency,
                Mapping,
            )
            else ""
        )

        dependency_state = (
            str(
                dependency.get(
                    "state",
                    "",
                )
            ).strip().lower()
            if isinstance(
                dependency,
                Mapping,
            )
            else ""
        )

        if reconciliation_state in {
            "conflict",
            "conflicted",
            "unresolved_conflict",
            "unresolved",
        }:
            return "CONTEXT_INCOMPLETE"

        if sufficiency_state in {
            "insufficient",
            "incomplete",
            "unavailable",
        }:
            return "CONTEXT_INCOMPLETE"

        if dependency_state in {
            "dependent",
            "unresolved",
            "unknown",
        }:
            return "CONTEXT_INCOMPLETE"

        required = (
            assessment.provenance_observed,
            assessment.authority_context_available,
            assessment.independence_context_available,
            assessment.coverage_observed,
            assessment.freshness_observed,
            assessment.reconciliation_observed,
            assessment.sufficiency_context_available,
            assessment.dependency_context_available,
        )

        if all(required):
            return "READY_FOR_VERIFICATION"

        return "CONTEXT_INCOMPLETE"

    @staticmethod
    def _calculate_legacy_authenticity(
        trades: Sequence[Any],
    ) -> dict[str, Any]:
        from app.services.verification.evidence.broker_provenance_engine import (
            build_claim_provenance,
        )
        from app.services.verification.intelligence.verification_tiers import (
            authenticity_points,
        )

        provenance = build_claim_provenance(
            list(trades)
        )

        total = provenance.total_trades

        if total <= 0:
            raise ValueError(
                "Trade provenance contains no trades."
            )

        tier1_ratio = provenance.tier1_count / total
        tier2_ratio = provenance.tier2_count / total
        tier3_ratio = provenance.tier3_count / total

        manual_count = sum(
            1
            for trade in provenance.trades
            if trade.manually_modified
        )

        manual_ratio = (
            manual_count / total
        )

        average_authenticity = (
            sum(
                authenticity_points(
                    trade.verification_tier
                )
                for trade in provenance.trades
            )
            / total
        )

        tier_quality = (
            average_authenticity / 30.0
        ) * 8.0

        consistency = (
            max(
                tier1_ratio,
                tier2_ratio,
                tier3_ratio,
            )
            * 3.0
        )

        integrity = max(
            0.0,
            2.0 - (
                manual_ratio * 2.0
            ),
        )

        if total >= 100:
            sample = 2.0
        elif total >= 50:
            sample = 1.5
        elif total >= 20:
            sample = 1.0
        elif total >= 10:
            sample = 0.75
        else:
            sample = 0.50

        raw_subscore = round(
            max(
                0.0,
                min(
                    tier_quality
                    + consistency
                    + integrity
                    + sample,
                    15.0,
                ),
            ),
            2,
        )

        return {
            "earned_points": raw_subscore,
            "raw_subscore": raw_subscore,
            "tier_quality_score": round(
                tier_quality,
                2,
            ),
            "consistency_score": round(
                consistency,
                2,
            ),
            "integrity_score": round(
                integrity,
                2,
            ),
            "sample_confidence_score": round(
                sample,
                2,
            ),
            "primary_tier": provenance.primary_tier,
            "primary_source": provenance.primary_source,
            "trade_count": total,
            "tier1_count": provenance.tier1_count,
            "tier2_count": provenance.tier2_count,
            "tier3_count": provenance.tier3_count,
            "manual_trade_count": manual_count,
            "manual_trade_ratio": round(
                manual_ratio,
                4,
            ),
        }

    @staticmethod
    def _legacy_trade_evidence(
        context: VerificationContext,
    ) -> tuple[Any, ...]:
        metadata = context.metadata or {}

        for key in (
            "legacy_trades",
            "parity_trades",
        ):
            candidate = metadata.get(
                key
            )

            if isinstance(
                candidate,
                Sequence,
            ) and not isinstance(
                candidate,
                (str, bytes),
            ):
                return tuple(candidate)

        for attr in (
            "trades",
            "claim_trades",
            "trading_evidence",
        ):
            value = getattr(
                context,
                attr,
                None
            )

            if isinstance(
                value,
                Sequence,
            ) and not isinstance(
                value,
                (str, bytes),
            ):
                return tuple(value)

        try:
            return tuple(
                obj
                for obj in context.all_evidence()
                if EvidenceAssessmentEngine._looks_like_trade(
                    obj
                )
            )
        except Exception:
            return ()

    @staticmethod
    def _looks_like_trade(
        obj: Any,
    ) -> bool:
        if isinstance(
            obj,
            Mapping,
        ):
            return any(
                key in obj
                for key in (
                    "evidence_source",
                    "verification_tier",
                    "opened_at",
                    "symbol",
                )
            )

        return any(
            getattr(
                obj,
                key,
                None,
            ) is not None
            for key in (
                "evidence_source",
                "verification_tier",
                "opened_at",
                "symbol",
            )
        )

    @staticmethod
    def _build_assessment(
        context: VerificationContext,
    ) -> EvidenceAssessment:
        profile = context.evidence_profile

        return EvidenceAssessment(
            provenance_observed=bool(
                profile.metadata.get(
                    "provenance"
                )
                or profile.registry_snapshot_id
                or profile.providers
            ),
            authority_context_available=bool(
                context.authority_context
            ),
            independence_context_available=bool(
                context.independence_context
            ),
            coverage_observed=bool(
                context.coverage_context
            ),
            freshness_observed=bool(
                context.freshness_context
            ),
            reconciliation_observed=bool(
                context.reconciliation_context
            ),
            sufficiency_context_available=bool(
                context.sufficiency_context
            ),
            dependency_context_available=bool(
                context.dependency_context
            ),
            source_count=len(
                profile.providers
            ),
            evidence_count=profile.total_objects,
            evidence_type_count=len(
                profile.evidence_types
            ),
            limitations=tuple(
                profile.limitations
            ),
            metadata={
                "coverage_state": profile.coverage_state,
                "freshness_state": profile.freshness_state,
                "reconciliation_state": (
                    profile.reconciliation_state
                ),
            },
        )


__all__ = ["EvidenceAssessmentEngine"]
