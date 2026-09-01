from __future__ import annotations

from datetime import timedelta
from dataclasses import asdict

from fastapi import APIRouter

from app.schemas.evidence_context_v2 import EvidenceContextBuildIn, EvidenceContextOut
from app.services.evidence_context_v2.models import (
    AuthorityContext,
    CanonicalEvidenceItem,
    EvidenceDependency,
    EvidenceRequirementProfile,
    EvidenceScope,
    ReconciliationRecord,
)
from app.services.evidence_context_v2.service import DEFAULT_EVIDENCE_CONTEXT_SERVICE

router = APIRouter(
    prefix="/api/v2/evidence-context",
    tags=["V2 Evidence Context"],
)


@router.post("/evaluate", response_model=EvidenceContextOut)
def evaluate_context(payload: EvidenceContextBuildIn) -> EvidenceContextOut:
    requirement = EvidenceRequirementProfile(
        requirement_profile_id=payload.requirement_profile.requirement_profile_id,
        claim_id=payload.requirement_profile.claim_id,
        required_evidence_classes=tuple(payload.requirement_profile.required_evidence_classes),
        required_source_classes=tuple(payload.requirement_profile.required_source_classes),
        authority_requirements=tuple(payload.requirement_profile.authority_requirements),
        independence_requirements=tuple(payload.requirement_profile.independence_requirements),
        coverage_requirements=tuple(payload.requirement_profile.coverage_requirements),
        freshness_requirements=tuple(payload.requirement_profile.freshness_requirements),
        verification_depth=payload.requirement_profile.verification_depth,
        materiality_dimensions=tuple(payload.requirement_profile.materiality_dimensions),
        decision_context=payload.requirement_profile.decision_context,
        consumer_scope=tuple(payload.requirement_profile.consumer_scope),
    )
    scope = EvidenceScope(
        scope_id=payload.scope.scope_id,
        time_start=payload.scope.time_start,
        time_end=payload.scope.time_end,
        account_ids=tuple(payload.scope.account_ids),
        asset_ids=tuple(payload.scope.asset_ids),
        member_ids=tuple(payload.scope.member_ids),
        strategy_ids=tuple(payload.scope.strategy_ids),
        jurisdictions=tuple(payload.scope.jurisdictions),
        currencies=tuple(payload.scope.currencies),
        included_evidence_ids=tuple(payload.scope.included_evidence_ids),
        excluded_evidence_ids=tuple(payload.scope.excluded_evidence_ids),
        aggregation_level=payload.scope.aggregation_level,
        limitations=tuple(payload.scope.limitations),
    )
    evidence = tuple(
        CanonicalEvidenceItem(
            evidence_id=item.evidence_id,
            evidence_class=item.evidence_class,
            source_id=item.source_id,
            source_class=item.source_class,
            status=item.status,
            observed_at=item.observed_at,
            received_at=item.received_at,
            authority_context_id=item.authority_context_id,
            scope_id=item.scope_id,
            dependency_ids=tuple(item.dependency_ids),
            reconciliation_ids=tuple(item.reconciliation_ids),
            immutable_hash=item.immutable_hash,
            metadata=item.metadata,
        )
        for item in payload.evidence
    )
    authorities = tuple(AuthorityContext(**item.model_dump()) for item in payload.authorities)
    dependencies = tuple(EvidenceDependency(**item.model_dump()) for item in payload.dependencies)
    reconciliations = tuple(
        ReconciliationRecord(
            **{
                **item.model_dump(),
                "created_at": item.created_at,
            }
        )
        for item in payload.reconciliations
    )

    context = DEFAULT_EVIDENCE_CONTEXT_SERVICE.build_context(
        claim_id=payload.claim_id,
        pillar=payload.pillar,
        requirement_profile=requirement,
        scope=scope,
        evidence=evidence,
        authorities=authorities,
        dependencies=dependencies,
        reconciliations=reconciliations,
        change_sensitivity=payload.change_sensitivity,
        expected_freshness=(
            timedelta(seconds=payload.expected_freshness_seconds)
            if payload.expected_freshness_seconds is not None
            else None
        ),
        evaluated_at=payload.evaluated_at,
        material_event_after_observation=payload.material_event_evidence_ids,
        conditional_allowed=payload.conditional_allowed,
    )
    return EvidenceContextOut(
        context_id=context.context_id,
        claim_id=context.claim_id,
        pillar=context.pillar,
        primary_layer=context.primary_layer.value,
        requirement_profile_id=context.requirement_profile_id,
        evidence_count=len(context.evidence),
        authority_count=len(context.authorities),
        dependency_count=len(context.dependencies),
        reconciliation_count=len(context.reconciliations),
        coverage_state=context.coverage.state.value if context.coverage else None,
        coverage_ratio=context.coverage.ratio if context.coverage else None,
        sufficiency_status=context.sufficiency.status.value if context.sufficiency else None,
        freshness_satisfied=(
            context.sufficiency.freshness_satisfied if context.sufficiency else None
        ),
        independent_source_count=int(context.metadata.get("independent_source_count", 0)),
        limitations=list(context.limitations),
    )
