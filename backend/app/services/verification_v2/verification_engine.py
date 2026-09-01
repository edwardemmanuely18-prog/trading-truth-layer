from __future__ import annotations

from uuid import uuid4

from .evidence.evidence_engine import EvidenceAssessmentEngine
from .governance.dispute_engine import DisputeAssessmentEngine
from .governance.governance_engine import GovernanceAssessmentEngine
from .governance.stability_engine import StabilityAssessmentEngine
from .governance.transparency_engine import TransparencyAssessmentEngine
from .integrity.integrity_engine import IntegrityAssessmentEngine
from .intelligence.network_engine import NetworkAssessmentEngine
from .intelligence.review_engine import ReviewAssessmentEngine
from .scoring.aggregate_score_engine import VerificationAggregateEngine
from .verification_context import (
    VerificationContext,
    validate_verification_context,
)
from .verification_models import (
    ComponentResult,
    VerificationCertificate,
    VerificationComponentSet,
    VerificationResult,
)


class TradingVerificationEngine:
    """
    Canonical TVS V2 verification engine.

    All eight component domains are active:

        - Evidence
        - Integrity
        - Governance
        - Transparency
        - Stability
        - Network
        - Independent Review
        - Dispute Resolution

    The aggregate scoring engine converts the component results into the
    production V1 100-point score/band contract.

    Certificate construction remains the final boundary of this engine.
    """

    VERSION = "2.0"

    def __init__(
        self,
        *,
        evidence_engine: EvidenceAssessmentEngine | None = None,
        integrity_engine: IntegrityAssessmentEngine | None = None,
        governance_engine: GovernanceAssessmentEngine | None = None,
        transparency_engine: TransparencyAssessmentEngine | None = None,
        stability_engine: StabilityAssessmentEngine | None = None,
        network_engine: NetworkAssessmentEngine | None = None,
        review_engine: ReviewAssessmentEngine | None = None,
        dispute_engine: DisputeAssessmentEngine | None = None,
        aggregate_engine: VerificationAggregateEngine | None = None,
    ) -> None:
        self.evidence_engine = (
            evidence_engine or EvidenceAssessmentEngine()
        )
        self.integrity_engine = (
            integrity_engine or IntegrityAssessmentEngine()
        )
        self.governance_engine = (
            governance_engine or GovernanceAssessmentEngine()
        )
        self.transparency_engine = (
            transparency_engine or TransparencyAssessmentEngine()
        )
        self.stability_engine = (
            stability_engine or StabilityAssessmentEngine()
        )
        self.network_engine = (
            network_engine or NetworkAssessmentEngine()
        )
        self.review_engine = (
            review_engine or ReviewAssessmentEngine()
        )
        self.dispute_engine = (
            dispute_engine or DisputeAssessmentEngine()
        )
        self.aggregate_engine = (
            aggregate_engine or VerificationAggregateEngine()
        )

    def compute_verification_certificate(
        self,
        context: VerificationContext,
    ) -> VerificationCertificate:
        validate_verification_context(context)

        evidence_assessment, evidence_component = (
            self.evidence_engine.assess(context)
        )

        integrity_component = (
            self.integrity_engine.assess(context)
        )

        governance_component = (
            self.governance_engine.assess(context)
        )

        transparency_component = (
            self.transparency_engine.assess(context)
        )

        stability_component = (
            self.stability_engine.assess(context)
        )

        network_component = (
            self.network_engine.assess(context)
        )

        review_component = (
            self.review_engine.assess(context)
        )

        dispute_component = (
            self.dispute_engine.assess(context)
        )

        components = self._build_component_set(
            evidence_component=evidence_component,
            integrity_component=integrity_component,
            governance_component=governance_component,
            transparency_component=transparency_component,
            stability_component=stability_component,
            network_component=network_component,
            review_component=review_component,
            dispute_component=dispute_component,
        )

        aggregate = self.aggregate_engine.compute(
            components
        )

        # ComponentResult's canonical contract carries warnings and
        # recommendations, not a separate `limitations` field. Aggregate
        # scoring owns aggregate limitations such as missing component results.
        warnings = (
            *evidence_component.warnings,
            *integrity_component.warnings,
            *governance_component.warnings,
            *transparency_component.warnings,
            *stability_component.warnings,
            *network_component.warnings,
            *review_component.warnings,
            *dispute_component.warnings,
            *aggregate.warnings,
        )

        limitations = (
            *aggregate.limitations,
            "Certificate issuance remains downstream of aggregate "
            "verification scoring and must preserve historical scope, "
            "confidence, lineage, and limitations.",
        )

        verification_state = (
            "V2_SCORE_READY"
            if not aggregate.limitations
            else "V2_SCORE_LIMITED"
        )

        result = VerificationResult(
            claim_schema_id=context.claim_schema_id,
            workspace_id=context.workspace_id,
            tvs_version=self.VERSION,
            verification_state=verification_state,
            verification_score=aggregate.verification_score,
            verification_band=aggregate.verification_band,
            evidence_profile=context.evidence_profile,
            evidence_assessment=evidence_assessment,
            components=components,
            tps_performance=context.tps_performance,
            warnings=tuple(
                dict.fromkeys(warnings)
            ),
            limitations=tuple(
                dict.fromkeys(limitations)
            ),
            lineage_summary={
                "evidence_count": (
                    evidence_assessment.evidence_count
                ),
                "source_count": (
                    evidence_assessment.source_count
                ),
                "evidence_type_count": (
                    evidence_assessment.evidence_type_count
                ),
                "registry_snapshot_id": (
                    context.evidence_profile.registry_snapshot_id
                ),
                "verification_score": (
                    aggregate.verification_score
                ),
                "verification_band": (
                    aggregate.verification_band
                ),
                "verification_maximum": (
                    aggregate.maximum_score
                ),
                "integrity_status": (
                    integrity_component.status
                ),
                "governance_status": (
                    governance_component.status
                ),
                "transparency_status": (
                    transparency_component.status
                ),
                "stability_status": (
                    stability_component.status
                ),
                "network_status": (
                    network_component.status
                ),
                "review_status": (
                    review_component.status
                ),
                "dispute_status": (
                    dispute_component.status
                ),
                "scoring_normalizations": [
                    {
                        "component": item.component,
                        "source_maximum": (
                            item.source_maximum_points
                        ),
                        "target_maximum": (
                            item.maximum_points
                        ),
                    }
                    for item in aggregate.components
                    if item.normalized
                ],
            },
            metadata={
                **dict(context.metadata),
                "scoring_engine_version": (
                    self.aggregate_engine.VERSION
                ),
                "v2_score_source": (
                    "verification_v2.scoring.aggregate_score_engine"
                ),
            },
        )

        return VerificationCertificate(
            certificate_id=(
                f"TVS2-{uuid4().hex}"
            ),
            claim_schema_id=(
                context.claim_schema_id
            ),
            workspace_id=(
                context.workspace_id
            ),
            tvs_version=self.VERSION,
            verification_state=verification_state,
            verification_score=aggregate.verification_score,
            verification_band=aggregate.verification_band,
            result=result,
            metadata={
                "tvs_version": self.VERSION,
                "scoring_ready": True,
                "score_maximum": aggregate.maximum_score,
            },
        )

    @staticmethod
    def _build_component_set(
        *,
        evidence_component: ComponentResult,
        integrity_component: ComponentResult,
        governance_component: ComponentResult,
        transparency_component: ComponentResult,
        stability_component: ComponentResult,
        network_component: ComponentResult,
        review_component: ComponentResult,
        dispute_component: ComponentResult,
    ) -> VerificationComponentSet:
        return VerificationComponentSet(
            evidence=evidence_component,
            integrity=integrity_component,
            governance=governance_component,
            transparency=transparency_component,
            stability=stability_component,
            network=network_component,
            reviews=review_component,
            disputes=dispute_component,
        )


def compute_verification_certificate(
    context: VerificationContext,
) -> VerificationCertificate:
    """
    Canonical V2 verification entry point.

    Every verification surface inside TTL must use this function.
    """

    return TradingVerificationEngine().compute_verification_certificate(
        context
    )
