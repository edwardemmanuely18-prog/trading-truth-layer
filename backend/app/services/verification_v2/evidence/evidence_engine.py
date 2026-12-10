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
from ..scoring.claim_evidence_scoring import score_claim_evidence

EVIDENCE_AUTHENTICITY_WEIGHT = 30.0

# Legacy compatibility-only decomposition retained for historical parity.
# It is NOT used by the canonical V2 TVS Evidence component.
TIER_QUALITY_WEIGHT = 16.0
CONSISTENCY_WEIGHT = 6.0
INTEGRITY_WEIGHT = 4.0
SAMPLE_CONFIDENCE_WEIGHT = 4.0


class EvidenceAssessmentEngine:
    NAME = "Evidence Authenticity"

    def assess(
        self,
        context: VerificationContext,
    ) -> tuple[EvidenceAssessment, ComponentResult]:
        assessment = self._build_assessment(context)
        records = tuple(context.eligible_evidence_records)
        metric_support_records = tuple(getattr(context, "source_metric_support_records", ()) or ())

        # Source metrics use a separate governed support channel. They must still
        # reach the TVS scorer when no raw eligible record is present; otherwise
        # the score engine's positive-only metric contribution would be silently
        # skipped by this legacy early return.
        if not records and not metric_support_records:
            status = self._v2_readiness_status(assessment, context)
            component = ComponentResult(
                name=self.NAME,
                earned_points=0.0,
                maximum_points=EVIDENCE_AUTHENTICITY_WEIGHT,
                status=status,
                reason=(
                    "No eligible claim-scoped evidence or governed source-metric support "
                    "is available for the Evidence component."
                ),
                details={
                    "raw_subscore": 0.0,
                    "trade_count": 0,
                    "eligible_evidence_count": 0,
                    "primary_tier": None,
                    "scoring_basis": "CLAIM_SCOPED_ELIGIBLE_EVIDENCE",
                    "v2_evidence_count": assessment.evidence_count,
                    "v2_readiness": status,
                    "tier_scoring": False,
                },
                warnings=tuple(assessment.limitations),
            )
            return assessment, component

        scope_metadata = getattr(context.scope, "metadata", {}) if hasattr(context.scope, "metadata") else {}
        claim_type = str(
            scope_metadata.get("claim_type", "") if isinstance(scope_metadata, Mapping) else ""
        ).strip().upper()

        # Canonical V2 evidence assessment is claim-specific for every claim type.
        # Acquisition provenance/tier metadata may remain attached to evidence,
        # but it must never determine the TVS Evidence component score.
        try:
            score_details = score_claim_evidence(context)
        except Exception as exc:
            return assessment, ComponentResult(
                name=self.NAME,
                earned_points=0.0,
                maximum_points=EVIDENCE_AUTHENTICITY_WEIGHT,
                status="ERROR",
                reason="Claim-specific evidence assessment failed.",
                details={
                    "error": repr(exc),
                    "claim_type": claim_type or "UNKNOWN",
                    "scoring_profile": "CLAIM_SPECIFIC_EVIDENCE_V2",
                    "tier_scoring": False,
                },
                warnings=(
                    "TVS Evidence scoring does not use acquisition-tier contributions.",
                ),
            )

        v2_status = self._v2_readiness_status(assessment, context)
        component = ComponentResult(
            name=self.NAME,
            earned_points=score_details["earned_points"],
            maximum_points=EVIDENCE_AUTHENTICITY_WEIGHT,
            status=v2_status,
            reason=(
                "Evidence is assessed through the universal source-neutral contribution model. "
                "Eligible raw evidence contributes through canonical purpose coverage and evidence quality; "
                "approved claim-applicable source metrics contribute separately through analytical support. "
                "Native source field names and acquisition tiers are not scoring identities."
            ),
            details={
                **score_details,
                "v2_evidence_count": assessment.evidence_count,
                "v2_source_count": assessment.source_count,
                "v2_evidence_type_count": assessment.evidence_type_count,
                "v2_readiness": v2_status,
                "tier_scoring": False,
            },
            warnings=tuple(assessment.limitations),
        )
        return assessment, component

    @staticmethod
    def _calculate_legacy_tier_authenticity(provenance: Sequence[Any]) -> dict[str, Any]:
        total = len(provenance)
        if total <= 0:
            raise ValueError("No claim-scoped evidence provenance records.")

        tier_counts = {
            tier: sum(1 for item in provenance if item.verification_tier == tier)
            for tier in ("tier_1", "tier_2", "tier_3")
        }

        average_authenticity = sum(
            item.authenticity_points for item in provenance
        ) / total
        tier_quality = (average_authenticity / 30.0) * 14.0

        dominant_ratio = max(tier_counts.values()) / total
        consistency = dominant_ratio * 6.0

        modified_ratio = sum(
            1 for item in provenance if item.manually_modified
        ) / total
        integrity = max(0.0, 6.0 - (modified_ratio * 6.0))

        if total >= 10:
            sufficiency = 4.0
        elif total >= 5:
            sufficiency = 3.0
        elif total >= 2:
            sufficiency = 2.0
        else:
            sufficiency = 1.0

        raw_subscore = round(
            max(0.0, min(tier_quality + consistency + integrity + sufficiency, 30.0)),
            2,
        )

        primary_tier = max(
            tier_counts,
            key=lambda tier: (tier_counts[tier], {"tier_1": 3, "tier_2": 2, "tier_3": 1}[tier]),
        )
        primary_source = next(
            (item.source for item in provenance if item.verification_tier == primary_tier and item.source),
            None,
        )

        return {
            "earned_points": raw_subscore,
            "raw_subscore": raw_subscore,
            "tier_quality_score": round(tier_quality, 2),
            "consistency_score": round(consistency, 2),
            "integrity_score": round(integrity, 2),
            "sufficiency_score": round(sufficiency, 2),
            "primary_tier": primary_tier,
            "primary_source": primary_source,
            "eligible_evidence_count": total,
            "tier1_count": tier_counts["tier_1"],
            "tier2_count": tier_counts["tier_2"],
            "tier3_count": tier_counts["tier_3"],
            "manually_modified_count": sum(1 for item in provenance if item.manually_modified),
            "component_maximum": EVIDENCE_AUTHENTICITY_WEIGHT,
            "scoring_scale": {
                "tier_quality_maximum": 14.0,
                "consistency_maximum": 6.0,
                "integrity_maximum": 6.0,
                "sufficiency_maximum": 4.0,
            },
        }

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

        claim_type = str(
            getattr(context.scope, "metadata", {}).get("claim_type", "")
            if hasattr(context.scope, "metadata")
            else ""
        ).strip().upper()
        metadata = context.evidence_profile.metadata if isinstance(context.evidence_profile.metadata, Mapping) else {}
        contract = metadata.get("v2_claim_analytical_contract") if isinstance(metadata, Mapping) else None
        requirements = tuple(
            req for req in (contract.get("requirements", ()) if isinstance(contract, Mapping) else ())
            if isinstance(req, Mapping)
        )

        authority_required = any(str(req.get("authority", "")).strip().upper() == "REQUIRED" for req in requirements)
        independence_required = any(int(req.get("min_independent_sources") or 0) > 0 for req in requirements)
        freshness_required = any(bool(req.get("freshness_required")) for req in requirements)
        reconciliation_required = any(bool(req.get("reconciliation_required")) for req in requirements)
        dependency_required = claim_type in {"DUE_DILIGENCE", "TRUST_INTELLIGENCE"}

        required = [
            assessment.provenance_observed,
            assessment.coverage_observed,
            assessment.sufficiency_context_available,
        ]
        if authority_required:
            required.append(assessment.authority_context_available)
        if independence_required:
            required.append(assessment.independence_context_available)
        if freshness_required:
            required.append(assessment.freshness_observed)
        if reconciliation_required:
            required.append(assessment.reconciliation_observed)
        if dependency_required:
            required.append(assessment.dependency_context_available)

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
        ) * TIER_QUALITY_WEIGHT

        consistency = (
            max(
                tier1_ratio,
                tier2_ratio,
                tier3_ratio,
            )
            * CONSISTENCY_WEIGHT
        )

        integrity = max(
            0.0,
            INTEGRITY_WEIGHT - (
                manual_ratio * INTEGRITY_WEIGHT
            ),
        )

        if total >= 100:
            sample = SAMPLE_CONFIDENCE_WEIGHT
        elif total >= 50:
            sample = SAMPLE_CONFIDENCE_WEIGHT * 0.75
        elif total >= 20:
            sample = SAMPLE_CONFIDENCE_WEIGHT * 0.50
        elif total >= 10:
            sample = SAMPLE_CONFIDENCE_WEIGHT * 0.375
        else:
            sample = SAMPLE_CONFIDENCE_WEIGHT * 0.25

        raw_subscore = round(
            max(
                0.0,
                min(
                    tier_quality
                    + consistency
                    + integrity
                    + sample,
                    EVIDENCE_AUTHENTICITY_WEIGHT,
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
            "component_maximum": EVIDENCE_AUTHENTICITY_WEIGHT,
            "scoring_scale": {
                "tier_quality_maximum": TIER_QUALITY_WEIGHT,
                "consistency_maximum": CONSISTENCY_WEIGHT,
                "integrity_maximum": INTEGRITY_WEIGHT,
                "sample_confidence_maximum": SAMPLE_CONFIDENCE_WEIGHT,
            },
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

        # V2 production contexts carry claim-scoped evidence collections.
        # Only the explicit trading collection can feed the trade-provenance
        # authenticity formula. Do not scan every evidence family and infer that
        # an identity/financial/risk object is a trade merely because it happens
        # to expose a symbol, timestamp, or provenance field.
        try:
            trading = context.evidence_collection("trading")
            if trading:
                return tuple(trading)
        except Exception:
            pass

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
            evidence_count=(
                len({
                    str(
                        getattr(record, "evidence_id", None)
                        or getattr(record, "canonical_evidence_id", None)
                        or getattr(record, "id", None)
                        or f"object:{id(record)}"
                    )
                    for record in (
                        tuple(context.eligible_evidence_records)
                        + tuple(getattr(context, "source_metric_support_records", ()) or ())
                    )
                })
                if (context.eligible_evidence_records or getattr(context, "source_metric_support_records", ()))
                else profile.total_objects
            ),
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
