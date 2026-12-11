from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.routes.authorization_v2_deps import (
    require_v2_capability,
    require_v2_investigation_capability,
    require_v2_domain_access,
)
from app.api.authorization_v2_deps import get_v2_workspace_authorization, require_v2_elevated_permission, require_v2_resource_domain_access
from app.core.db import get_db
from app.services.data_governance_v2.case_read_context import (
    resolve_investigation_case_context,
)
from app.services.investigation_center_v2.events.idempotency import IdempotencyConflict
from app.services.entitlements_v2.contracts import EntitlementError
from app.services.investigation_center_v2.commercial_access import (
    FEATURE_IIS_ACCESS,
    FEATURE_IIS_CASE_REVIEW,
    FEATURE_IIS_ADVANCED_ANALYSIS,
    FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
    normalize_iis_entitlement_keys,
    require_iis_entitlements,
)
from app.services.investigation_center_v2.policies.access_policy import CaseAccessDenied, require_case_access
from app.services.investigation_center_v2.policies.lifecycle_policy import InvalidCaseTransition
from app.services.investigation_center_v2.repositories.case_repository import ConcurrentCaseUpdate
from app.services.investigation_center_v2.repositories.intake_repository import (
    ConcurrentIntakeUpdate,
    IntakeRepository,
)
from app.services.investigation_center_v2.service import InvestigationCenterError, InvestigationCenterService
from app.services.investigation_center_v2.services.intake_triage import IntakeTriageService
from app.services.authorization_v2.capabilities import (
    INVESTIGATION_INTAKE_CREATE,
    INVESTIGATION_INTAKE_READ,
    INVESTIGATION_READ,
    INVESTIGATION_TRIAGE,
    INVESTIGATION_AUTHORITY_READ,
    INVESTIGATION_AUTHORITY_DECIDE,
    INVESTIGATION_SCOPE_READ,
    INVESTIGATION_ASSIGNMENT_READ,
    INVESTIGATION_ASSIGNMENT_MANAGE,
    INVESTIGATION_PLAN_READ,
    INVESTIGATION_PLAN_REVIEW,
    INVESTIGATION_PLAN_DECIDE,
    INVESTIGATION_EVIDENCE_READ,
    INVESTIGATION_CONFLICT_DECLARE,
    INVESTIGATION_CONFLICT_REVIEW,
    INVESTIGATION_EVIDENCE_MANAGE,
    INVESTIGATION_EVIDENCE_COORDINATE,
    INVESTIGATION_PRESERVATION_MANAGE,
    INVESTIGATION_PRESERVATION_VERIFY,
    INVESTIGATION_DERIVED_EVIDENCE_APPROVE,
    INVESTIGATION_TEMPORAL_READ,
    INVESTIGATION_TEMPORAL_MANAGE,
    INVESTIGATION_TEMPORAL_RECONSTRUCT,
    INVESTIGATION_ANALYSIS_READ,
    INVESTIGATION_ANALYSIS_MANAGE,
    INVESTIGATION_ANALYSIS_REVIEW,
    INVESTIGATION_ACTION_READ,
    INVESTIGATION_ACTION_MANAGE,
    INVESTIGATION_ACTION_RESPOND,
    INVESTIGATION_ACTION_EVIDENCE_SUBMIT,
    INVESTIGATION_ACTION_COMPLETION_VALIDATE,
    INVESTIGATION_ACTION_RESOLUTION_ASSESS,
    INVESTIGATION_REPORT_READ,
    INVESTIGATION_REPORT_MANAGE,
    INVESTIGATION_REPORT_REVIEW,
    INVESTIGATION_REPORT_APPROVE,
)
from app.services.investigation_center_v2.services.authority_scope_planning import (
    AuthorityConflict,
    AuthorityScopeService,
)
from app.services.investigation_center_v2.services.case_governance_planning import (
    CaseGovernanceConflict,
    CaseGovernancePlanningService,
)
from app.services.investigation_center_v2.domain.planning import PlanningConflict
from app.services.investigation_center_v2.contracts.assignment import AssignmentValidationError
from app.services.investigation_center_v2.contracts.planning import PlanningValidationError
from app.services.investigation_center_v2.services.evidence_coordination import (
    EvidenceCoordinationConflict,
    EvidenceCoordinationService,
)
from app.services.investigation_center_v2.contracts.evidence import EvidenceValidationError
from app.services.investigation_center_v2.integrations.evidence_registry import EvidenceRegistryUnavailable
from app.services.investigation_center_v2.policies.evidence_policy import EvidencePolicyConflict
from app.services.investigation_center_v2.integrations.institutional_evidence_connectivity import IECRequestValidationError
from app.services.investigation_center_v2.services.temporal_reconstruction import (
    TemporalReconstructionService,
)
from app.services.investigation_center_v2.domain.temporal import TemporalReconstructionConflict
from app.services.investigation_center_v2.policies.temporal_policy import TemporalPolicyConflict
from app.services.investigation_center_v2.contracts.temporal import TemporalValidationError
from app.services.investigation_center_v2.integrations.market_environment_temporal import MarketEnvironmentTemporalUnavailable
from app.services.investigation_center_v2.services.investigative_analysis import InvestigativeAnalysisService
from app.services.investigation_center_v2.integrations.ucs_analysis import UCSAnalysisUnavailable
from app.services.investigation_center_v2.contracts.analysis import AnalysisConflict, AnalysisValidationError
from app.services.investigation_center_v2.policies.analysis_policy import AnalysisPolicyConflict
from app.services.investigation_center_v2.services.recommendations_actions import (
    RecommendationActionService,
    RecommendationActionServiceConflict,
    RecommendationActionServiceValidationError,
)
from app.services.investigation_center_v2.services.action_completion_evidence import (
    ActionCompletionEvidenceService,
    ActionCompletionServiceConflict,
    ActionCompletionServiceValidationError,
)
from app.services.investigation_center_v2.services.report_contracts import (
    ReportContractService,
    ReportContractServiceConflict,
    ReportContractServiceValidationError,
)
from app.services.investigation_center_v2.contracts.report_assembly import ReportAssemblyRequest
from app.services.investigation_center_v2.services.report_assembly import ReportAssemblyService
from app.services.artifact_integrity_v2.request_bootstrap import get_iis_artifact_integrity_runtime
from app.services.investigation_center_v2.contracts.report_generation import (
    ReportGenerationRequest,
    ReportGenerationRecoveryRequest,
)
from app.services.investigation_center_v2.services.report_generation import ReportGenerationService
from app.services.investigation_center_v2.contracts.report_disclosure import ReportDisclosureRequest
from app.services.investigation_center_v2.services.report_disclosure import (
    ReportDisclosureService, ReportDisclosureConflict, ReportDisclosureValidationError,
)
from app.services.investigation_center_v2.contracts.report_distribution import (
    ReportDistributionRequest, ReportDistributionApprovalRequest,
    ReportDistributionHandoffRequest, ReportDistributionRevokeRequest,
)
from app.services.investigation_center_v2.services.report_distribution import ReportDistributionService
from app.services.investigation_center_v2.contracts.case_closure import (
    CaseClosureRequest, CaseClosureDecision, CaseReopeningRequest, CaseReopeningDecision,
)
from app.services.investigation_center_v2.services.case_closure import CaseClosureService
from app.services.investigation_center_v2.services.findings_conclusions import (
    FindingsConclusionsService,
    FindingServiceConflict,
    FindingServiceValidationError,
)
from app.services.investigation_center_v2.services.finding_review import (
    FindingReviewService,
    FindingReviewServiceConflict,
    FindingReviewServiceValidationError,
)
from app.services.investigation_center_v2.domain.case_closure import CaseClosureConflict, CaseClosureValidationError
from app.services.investigation_center_v2.domain.report_distribution import (
    ReportDistributionConflict, ReportDistributionValidationError,
)


router = APIRouter(tags=["Institutional Investigation Centre V2"])

# All registered IIS API operations retain their existing Authorization V2
# actor dependency and add the parent commercial access check afterwards.
# A single dependency callable is cached per feature key so routes that declare
# both a domain and operation dependency do not evaluate the same key twice.
def _make_iis_entitlement_dependency(entitlement_key: str):
    def dependency(
        access: Any = Depends(get_v2_workspace_authorization),
        db: Session = Depends(get_db),
    ) -> Any:
        try:
            require_iis_entitlements(
                db,
                workspace_id=int(access.workspace_id),
                entitlement_keys=(entitlement_key,),
            )
        except EntitlementError as exc:
            raise HTTPException(
                status_code=exc.http_status,
                detail={"code": exc.code, "message": exc.message},
            ) from exc
        return access

    dependency.__name__ = f"require_iis_entitlement_{entitlement_key.replace('.', '_')}"
    return dependency


_IIS_ENTITLEMENT_DEPENDENCIES = {
    key: _make_iis_entitlement_dependency(key)
    for key in (
        FEATURE_IIS_ACCESS,
        FEATURE_IIS_CASE_REVIEW,
        FEATURE_IIS_ADVANCED_ANALYSIS,
        FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
    )
}


def _with_iis_entitlement(actor_dependency, entitlement_key: str):
    entitlement_dependency = _IIS_ENTITLEMENT_DEPENDENCIES[entitlement_key]

    def dependency(
        access: Any = Depends(actor_dependency),
        _commercial_access: Any = Depends(entitlement_dependency),
    ) -> Any:
        return access

    dependency.__name__ = (
        f"{getattr(actor_dependency, '__name__', 'iis_actor_access')}"
        f"_and_{entitlement_key.replace('.', '_')}"
    )
    return dependency


def _iis_route_access(actor_dependency, *operation_entitlements: str):
    """Compose actor authorization with unique parent and operation grants."""
    combined = _with_iis_entitlement(actor_dependency, FEATURE_IIS_ACCESS)
    for entitlement_key in normalize_iis_entitlement_keys(operation_entitlements):
        if entitlement_key == FEATURE_IIS_ACCESS:
            continue
        combined = _with_iis_entitlement(combined, entitlement_key)
    return combined


# General IIS actor capabilities. The parent feature is checked on every route.
_IIS_READ = _iis_route_access(require_v2_capability(INVESTIGATION_READ))
_IIS_INTAKE_CREATE = _iis_route_access(require_v2_capability(INVESTIGATION_INTAKE_CREATE))
_IIS_INTAKE_READ = _iis_route_access(require_v2_capability(INVESTIGATION_INTAKE_READ))
_IIS_TRIAGE = _iis_route_access(require_v2_capability(INVESTIGATION_TRIAGE))
_IIS_BASE_ACCESS = _iis_route_access(require_v2_domain_access("iis", "read_only"))

# Workspace-level elevated action grants remain available for operations that
# explicitly require a separate workspace approval action (for example, report
# approval and governed distribution/closure). Case authority, scope-amendment,
# and workplan decisions use their investigation-scoped capabilities plus the
# case assignment/SoD policy; they must not inherit workspace-level approve.
_IIS_APPROVE_ACTION = require_v2_elevated_permission("iis", "approve")
_IIS_ADMINISTER_ACTION = require_v2_elevated_permission("iis", "administer")
_IIS_EXPORT_ACTION = require_v2_elevated_permission("iis", "export")

# Authority, mandate, scope, assignment, conflict and workplan operations are
# additionally commercially classified as institutional governance.
_IIS_AUTHORITY_READ = _iis_route_access(
    require_v2_capability(INVESTIGATION_AUTHORITY_READ), FEATURE_IIS_INSTITUTIONAL_GOVERNANCE
)
_IIS_AUTHORITY_DECIDE = _iis_route_access(
    require_v2_investigation_capability(INVESTIGATION_AUTHORITY_DECIDE),
    FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
    FEATURE_IIS_CASE_REVIEW,
)
_IIS_SCOPE_READ = _iis_route_access(
    require_v2_capability(INVESTIGATION_SCOPE_READ), FEATURE_IIS_INSTITUTIONAL_GOVERNANCE
)
_IIS_ASSIGNMENT_READ = _iis_route_access(
    require_v2_capability(INVESTIGATION_ASSIGNMENT_READ), FEATURE_IIS_INSTITUTIONAL_GOVERNANCE
)
_IIS_ASSIGNMENT_MANAGE = _iis_route_access(
    require_v2_investigation_capability(INVESTIGATION_ASSIGNMENT_MANAGE),
    FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
)
_IIS_CONFLICT_DECLARE = _iis_route_access(
    require_v2_investigation_capability(INVESTIGATION_CONFLICT_DECLARE),
    FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
)
_IIS_CONFLICT_REVIEW = _iis_route_access(
    require_v2_investigation_capability(INVESTIGATION_CONFLICT_REVIEW),
    FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
    FEATURE_IIS_CASE_REVIEW,
)
_IIS_PLAN_READ = _iis_route_access(
    require_v2_capability(INVESTIGATION_PLAN_READ), FEATURE_IIS_INSTITUTIONAL_GOVERNANCE
)
_IIS_PLAN_REVIEW = _iis_route_access(
    require_v2_investigation_capability(INVESTIGATION_PLAN_REVIEW),
    FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
    FEATURE_IIS_CASE_REVIEW,
)
_IIS_PLAN_DECIDE = _iis_route_access(
    require_v2_investigation_capability(INVESTIGATION_PLAN_DECIDE),
    FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
    FEATURE_IIS_CASE_REVIEW,
)

# Evidence coordination and preservation retain their fine-grained Authorization
# V2 controls. The IIS parent commercial feature still applies to all operations;
# independent evidence coordination is not relabelled as a governance product.
_IIS_EVIDENCE_READ = _iis_route_access(require_v2_capability(INVESTIGATION_EVIDENCE_READ))
_IIS_EVIDENCE_MANAGE = _iis_route_access(require_v2_capability(INVESTIGATION_EVIDENCE_MANAGE))
_IIS_EVIDENCE_COORDINATE = _iis_route_access(require_v2_capability(INVESTIGATION_EVIDENCE_COORDINATE))
_IIS_PRESERVATION_MANAGE = _iis_route_access(require_v2_capability(INVESTIGATION_PRESERVATION_MANAGE))
_IIS_PRESERVATION_VERIFY = _iis_route_access(
    require_v2_capability(INVESTIGATION_PRESERVATION_VERIFY), FEATURE_IIS_CASE_REVIEW
)
_IIS_DERIVED_EVIDENCE_APPROVE = _iis_route_access(
    require_v2_elevated_permission(
        "iis", "approve", scope_kind="investigation",
        resource_kind="investigation", resource_id_parameter="investigation_id",
    ),
    FEATURE_IIS_CASE_REVIEW,
)
_IIS_DERIVED_EVIDENCE_REQUEST = _iis_route_access(
    require_v2_domain_access("iis", "read_only"), FEATURE_IIS_CASE_REVIEW
)
_IIS_DERIVED_EVIDENCE_RESOURCE_BASE = _iis_route_access(
    require_v2_resource_domain_access(
        "iis", "read_only", scope_kind="investigation",
        resource_kind="investigation", resource_id_parameter="investigation_id",
    )
)

# Temporal reconstruction and investigative analysis have an explicit advanced
# analysis entitlement, in addition to the original actor/case authorization.
_IIS_TEMPORAL_READ = _iis_route_access(
    require_v2_capability(INVESTIGATION_TEMPORAL_READ), FEATURE_IIS_ADVANCED_ANALYSIS
)
_IIS_TEMPORAL_MANAGE = _iis_route_access(
    require_v2_capability(INVESTIGATION_TEMPORAL_MANAGE), FEATURE_IIS_ADVANCED_ANALYSIS
)
_IIS_TEMPORAL_RECONSTRUCT = _iis_route_access(
    require_v2_capability(INVESTIGATION_TEMPORAL_RECONSTRUCT), FEATURE_IIS_ADVANCED_ANALYSIS
)
_IIS_ANALYSIS_READ = _iis_route_access(
    require_v2_capability(INVESTIGATION_ANALYSIS_READ), FEATURE_IIS_ADVANCED_ANALYSIS
)
_IIS_ANALYSIS_MANAGE = _iis_route_access(
    require_v2_capability(INVESTIGATION_ANALYSIS_MANAGE), FEATURE_IIS_ADVANCED_ANALYSIS
)
_IIS_ANALYSIS_REVIEW = _iis_route_access(
    require_v2_capability(INVESTIGATION_ANALYSIS_REVIEW),
    FEATURE_IIS_ADVANCED_ANALYSIS,
    FEATURE_IIS_CASE_REVIEW,
)

# Finding/conclusion final decisions are authorized by the exact case-scoped
# APPROVER assignment inside FindingReviewService. They must not require the
# independent-review capability or a workspace-wide IIS approve elevation.
_IIS_FINDING_APPROVAL_ACCESS = _iis_route_access(
    require_v2_domain_access("iis", "read_only"),
    FEATURE_IIS_ADVANCED_ANALYSIS,
    FEATURE_IIS_CASE_REVIEW,
)

# Recommendation/action management remains within the parent IIS feature;
# independent completion and resolution decisions additionally require review.
_IIS_ACTION_READ = _iis_route_access(require_v2_capability(INVESTIGATION_ACTION_READ))
_IIS_ACTION_MANAGE = _iis_route_access(require_v2_capability(INVESTIGATION_ACTION_MANAGE))
_IIS_ACTION_RESPOND = _iis_route_access(require_v2_capability(INVESTIGATION_ACTION_RESPOND))
_IIS_ACTION_EVIDENCE_SUBMIT = _iis_route_access(require_v2_capability(INVESTIGATION_ACTION_EVIDENCE_SUBMIT))
_IIS_ACTION_COMPLETION_VALIDATE = _iis_route_access(
    require_v2_capability(INVESTIGATION_ACTION_COMPLETION_VALIDATE), FEATURE_IIS_CASE_REVIEW
)
_IIS_ACTION_RESOLUTION_ASSESS = _iis_route_access(
    require_v2_capability(INVESTIGATION_ACTION_RESOLUTION_ASSESS), FEATURE_IIS_CASE_REVIEW
)

# Report generation, approval, distribution and case closure are governance
# functions. Independent reviewer/approver routes also require case.review.
_IIS_REPORT_READ = _iis_route_access(
    require_v2_capability(INVESTIGATION_REPORT_READ), FEATURE_IIS_INSTITUTIONAL_GOVERNANCE
)
_IIS_REPORT_MANAGE = _iis_route_access(
    require_v2_capability(INVESTIGATION_REPORT_MANAGE), FEATURE_IIS_INSTITUTIONAL_GOVERNANCE
)
_IIS_REPORT_REVIEW = _iis_route_access(
    require_v2_capability(INVESTIGATION_REPORT_REVIEW),
    FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
    FEATURE_IIS_CASE_REVIEW,
)
_IIS_REPORT_APPROVE = _iis_route_access(
    require_v2_capability(INVESTIGATION_REPORT_APPROVE),
    FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
    FEATURE_IIS_CASE_REVIEW,
)
_MAX_BIGINT = 9_223_372_036_854_775_807


class _StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReportContractRequest(_StrictRequest):
    contract: dict[str, Any]


class ReportReviewRequest(_StrictRequest):
    decision: str = Field(min_length=2, max_length=32)
    rationale: str = Field(min_length=16, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=256)


class ReportApprovalRequest(_StrictRequest):
    decision: str = Field(min_length=2, max_length=32)
    rationale: str = Field(min_length=16, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=256)


class ReportPDFRenderRequest(_StrictRequest):
    idempotency_key: str = Field(min_length=8, max_length=256)
    verification_base_url: str | None = Field(default=None, min_length=8, max_length=500)


def _assert_report_verification_same_origin(request: Request, verification_base_url: str | None) -> None:
    """Bind a user-supplied PDF verification origin to the browser request origin."""
    if verification_base_url is None:
        return
    origin = request.headers.get("origin")
    if not origin:
        raise HTTPException(
            status_code=422,
            detail="A browser Origin header is required when supplying the report verification base URL",
        )
    from urllib.parse import urlsplit

    supplied = urlsplit(verification_base_url.rstrip("/"))
    browser = urlsplit(origin.rstrip("/"))
    if (
        supplied.scheme.casefold() != browser.scheme.casefold()
        or (supplied.hostname or "").casefold() != (browser.hostname or "").casefold()
        or supplied.port != browser.port
        or supplied.username is not None
        or supplied.password is not None
        or supplied.path not in {"", "/"}
        or supplied.query
        or supplied.fragment
    ):
        raise HTTPException(
            status_code=422,
            detail="The report verification base URL must match the browser request origin",
        )


class StatusRequest(_StrictRequest):
    # Retains the original status request shape for route compatibility.
    status: str = Field(min_length=1, max_length=32)


class CanonicalReferenceRequest(_StrictRequest):
    domain: str = Field(min_length=1, max_length=64)
    object_type: str = Field(min_length=1, max_length=64)
    canonical_id: str = Field(min_length=1, max_length=256)
    version: str | None = Field(default=None, max_length=128)
    snapshot_id: str | None = Field(default=None, max_length=256)


class ReferralCreateRequest(_StrictRequest):
    producer_domain: str = Field(min_length=2, max_length=64)
    event_type: str = Field(min_length=2, max_length=96)
    reason: str = Field(min_length=12, max_length=10_000)
    idempotency_key: str = Field(min_length=8, max_length=256)
    source_event_id: str | None = Field(default=None, max_length=256)
    claim_id: int | None = Field(default=None, gt=0, le=_MAX_BIGINT, strict=True)
    claim_version: int | None = Field(default=None, gt=0, le=2_147_483_647, strict=True)
    composite_snapshot_id: str | None = Field(default=None, max_length=256)
    canonical_references: list[CanonicalReferenceRequest] = Field(default_factory=list, max_length=250)
    limitations: list[str] = Field(default_factory=list, max_length=100)
    scope: dict[str, Any] = Field(default_factory=dict)
    subject_reference: dict[str, Any]
    source_occurred_at: datetime | None = None
    source_detected_at: datetime | None = None
    source_published_at: datetime | None = None
    producer_context: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str | None = Field(default=None, min_length=1, max_length=256)


class IntakeCreateRequest(_StrictRequest):
    intake_source: str = Field(default="INTERNAL_USER", max_length=32)
    referral_id: str | None = Field(default=None, max_length=256)
    case_type: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=5, max_length=300)
    summary: str = Field(min_length=12, max_length=10_000)
    purpose: str = Field(min_length=8, max_length=2_000)
    classification: str = Field(default="CONFIDENTIAL", max_length=32)
    subject_reference: dict[str, Any] = Field(default_factory=dict)
    iec_source_context: dict[str, Any] = Field(default_factory=dict)
    scope: dict[str, Any] = Field(default_factory=dict)
    claim_id: int | None = Field(default=None, gt=0, le=_MAX_BIGINT, strict=True)
    claim_version: int | None = Field(default=None, gt=0, le=2_147_483_647, strict=True)
    composite_snapshot_id: str | None = Field(default=None, max_length=256)
    initial_questions: list[str] = Field(default_factory=list, max_length=100)
    evidence_limitations: list[str] = Field(default_factory=list, max_length=100)
    idempotency_key: str = Field(min_length=8, max_length=256)
    correlation_id: str | None = Field(default=None, min_length=1, max_length=256)


class TriageRequest(_StrictRequest):
    disposition: str = Field(min_length=4, max_length=64)
    preliminary_materiality: str = Field(min_length=3, max_length=32)
    rationale: str = Field(min_length=12, max_length=10_000)


def _actor_id(access: Any) -> str:
    # V2 workspace authorization dependencies return the canonical context,
    # whose user_id is the authenticated internal principal ID.
    value = getattr(access, "user_id", None)
    if value is None:
        raise HTTPException(status_code=401, detail="Authenticated user identity is required")
    return str(value)


def _raise_http(exc: Exception) -> None:
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, KeyError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, CaseAccessDenied):
        raise HTTPException(status_code=403, detail=exc.to_api_detail()) from exc
    if isinstance(exc, PermissionError):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "iis_permission_denied",
                "message": str(exc) or "The IIS authorization policy denied this operation.",
                "required_actor": "An authorized IIS case or workspace administrator",
                "next_step": "Ask the appropriate administrator to review the operation's role, capability, assignment and governance requirements.",
                "changes_applied": False,
            },
        ) from exc
    if isinstance(exc, EntitlementError):
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    if isinstance(exc, (CaseGovernanceConflict, PlanningConflict, EvidenceCoordinationConflict, EvidencePolicyConflict)):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, (AssignmentValidationError, PlanningValidationError, EvidenceValidationError, IECRequestValidationError)):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, (IdempotencyConflict, IntegrityError, ConcurrentCaseUpdate, ConcurrentIntakeUpdate, InvalidCaseTransition, AuthorityConflict)):
        raise HTTPException(status_code=409, detail=str(exc) if not isinstance(exc, IntegrityError) else "IIS record conflicts with existing state or uniqueness constraints") from exc
    if isinstance(exc, EvidenceRegistryUnavailable):
        raise HTTPException(status_code=503, detail="Canonical Evidence Registry is unavailable or returned incomplete lineage") from exc
    if isinstance(exc, MarketEnvironmentTemporalUnavailable):
        raise HTTPException(status_code=503, detail="Canonical Market Environment temporal data is unavailable or cannot be verified") from exc
    if isinstance(exc, AnalysisPolicyConflict):
        raise HTTPException(status_code=403, detail="IIS analysis access or governance policy denied the operation") from exc
    if isinstance(exc, AnalysisConflict):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, UCSAnalysisUnavailable):
        raise HTTPException(status_code=503, detail="The exact canonical UCS snapshot is unavailable or cannot be verified") from exc
    if isinstance(exc, AnalysisValidationError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, ReportDisclosureConflict):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, ReportDisclosureValidationError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, ReportDistributionConflict):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, ReportDistributionValidationError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, CaseClosureConflict):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, CaseClosureValidationError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, (
        RecommendationActionServiceConflict, ActionCompletionServiceConflict, ReportContractServiceConflict,
        FindingServiceConflict, FindingReviewServiceConflict,
    )):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, (
        RecommendationActionServiceValidationError, ActionCompletionServiceValidationError, ReportContractServiceValidationError,
        FindingServiceValidationError, FindingReviewServiceValidationError,
    )):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, (TemporalPolicyConflict, TemporalReconstructionConflict)):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, TemporalValidationError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, InvestigationCenterError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


# ---------------------------------------------------------------------------
# Referral intake. A referral is an explicit source-domain concern; it never
# opens a case automatically. Only authenticated workspace operators/owners
# can submit and inspect the initial referral/intake register in IIS-01.
# The workspace-level prerequisite is Authorization V2; the case-level policy
# remains an additional mandatory gate for every case read or mutation.
# ---------------------------------------------------------------------------

@router.post("/workspaces/{workspace_id}/investigations/v2/intake/referrals", status_code=201)
def create_referral(
    workspace_id: int,
    payload: ReferralCreateRequest,
    authorization: Any = Depends(_IIS_INTAKE_CREATE),
    db: Session = Depends(get_db),
):
    try:
        result = IntakeTriageService(db).create_referral(
            workspace_id=workspace_id,
            payload=payload.model_dump(mode="python"),
            actor_id=_actor_id(authorization),
        )
        return {"referral": result}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/intake/referrals")
def list_referrals(
    workspace_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    _: Any = Depends(_IIS_INTAKE_READ),
    db: Session = Depends(get_db),
):
    return {
        "workspace_id": workspace_id,
        "referrals": IntakeRepository(db).list_referrals(workspace_id=workspace_id, limit=limit),
    }


@router.get("/workspaces/{workspace_id}/investigations/v2/intake/referrals/{referral_id}")
def get_referral(
    workspace_id: int,
    referral_id: str,
    _: Any = Depends(_IIS_INTAKE_READ),
    db: Session = Depends(get_db),
):
    try:
        return {"referral": IntakeRepository(db).get_referral(workspace_id=workspace_id, referral_id=referral_id)}
    except Exception as exc:
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/intake", status_code=201)
def create_intake(
    workspace_id: int,
    payload: IntakeCreateRequest,
    authorization: Any = Depends(_IIS_INTAKE_CREATE),
    db: Session = Depends(get_db),
):
    try:
        result = IntakeTriageService(db).create_intake(
            workspace_id=workspace_id,
            payload=payload.model_dump(mode="python"),
            actor_id=_actor_id(authorization),
        )
        return {"intake": result}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/intake")
def list_intakes(
    workspace_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    _: Any = Depends(_IIS_INTAKE_READ),
    db: Session = Depends(get_db),
):
    return {
        "workspace_id": workspace_id,
        "intakes": IntakeRepository(db).list_intakes(workspace_id=workspace_id, limit=limit),
    }


@router.get("/workspaces/{workspace_id}/investigations/v2/intake/{intake_id}")
def get_intake(
    workspace_id: int,
    intake_id: str,
    _: Any = Depends(_IIS_INTAKE_READ),
    db: Session = Depends(get_db),
):
    try:
        return {"intake": IntakeRepository(db).get_intake(workspace_id=workspace_id, intake_id=intake_id)}
    except Exception as exc:
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/intake/{intake_id}/triage")
def triage_intake(
    workspace_id: int,
    intake_id: str,
    payload: TriageRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=256),
    authorization: Any = Depends(_IIS_TRIAGE),
    db: Session = Depends(get_db),
):
    try:
        return IntakeTriageService(db).triage_intake(
            workspace_id=workspace_id,
            intake_id=intake_id,
            disposition=payload.disposition,
            materiality=payload.preliminary_materiality,
            rationale=payload.rationale,
            actor_id=_actor_id(authorization),
            idempotency_key=idempotency_key,
        )
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


def _with_case_data_governance(
    case: dict[str, Any], context: dict[str, Any] | None
) -> dict[str, Any]:
    """Attach read-time DG metadata to an API projection, never to persistence."""
    result = dict(case)
    if context is not None:
        result["data_governance"] = context
    return result


# ---------------------------------------------------------------------------
# Governed case reads. Every case operation is checked against an active IIS
# assignment, its explicit action ceiling, classification clearance, exact
# case subject/claim boundary, conflict declarations and access purpose.
# ---------------------------------------------------------------------------

@router.get("/workspaces/{workspace_id}/investigations/v2/cases")
def list_cases(
    workspace_id: int,
    status: str | None = None,
    claim_id: int | None = Query(default=None, gt=0, le=_MAX_BIGINT),
    limit: int = Query(default=50, ge=1, le=200),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2_000),
    authorization: Any = Depends(_IIS_READ),
    db: Session = Depends(get_db),
):
    principal_id = _actor_id(authorization)
    candidate_cases = InvestigationCenterService(db).list_accessible(
        workspace_id=workspace_id,
        principal_id=principal_id,
        status=status,
        claim_id=claim_id,
        limit=limit,
    )
    result = []
    for case in candidate_cases:
        try:
            require_case_access(
                db,
                workspace_id=workspace_id,
                investigation_id=str(case["investigation_id"]),
                principal_id=principal_id,
                action="READ",
                purpose=access_purpose,
            )
            result.append(case)
        except CaseAccessDenied:
            continue
        except EntitlementError as exc:
            # Commercial revocation during the per-case pass is a workspace
            # entitlement denial, not an empty-list result or an unhandled 500.
            _raise_http(exc)
    if result:
        data_governance = resolve_investigation_case_context(
            db, workspace_id=workspace_id
        )
        if data_governance is not None:
            result = [
                _with_case_data_governance(case, data_governance)
                for case in result
            ]
    return {"workspace_id": workspace_id, "investigations": result}


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}")
def get_case(
    workspace_id: int,
    investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2_000),
    authorization: Any = Depends(_IIS_READ),
    db: Session = Depends(get_db),
):
    try:
        require_case_access(
            db,
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            principal_id=_actor_id(authorization),
            action="READ",
            purpose=access_purpose,
        )
        detail = InvestigationCenterService(db).get_case_detail(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
        )
        data_governance = resolve_investigation_case_context(
            db, workspace_id=workspace_id
        )
        if data_governance is not None:
            detail = dict(detail)
            detail["case"] = _with_case_data_governance(
                detail["case"], data_governance
            )
        return detail
    except Exception as exc:
        _raise_http(exc)


# ---------------------------------------------------------------------------
# Compatibility routes: same file, same paths and response/request shapes as
# the previous V2 router. The mandatory access-purpose header is an intentional
# security addition; workspace membership alone no longer authorizes a case.
# ---------------------------------------------------------------------------

@router.get("/workspaces/{workspace_id}/investigations/v2")
def list_investigations(
    workspace_id: int,
    status: str | None = None,
    claim_id: int | None = Query(default=None, gt=0, le=_MAX_BIGINT),
    limit: int = Query(default=50, ge=1, le=200),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2_000),
    authorization: Any = Depends(_IIS_READ),
    db: Session = Depends(get_db),
):
    principal_id = _actor_id(authorization)
    candidates = InvestigationCenterService(db).list_accessible(
        workspace_id=workspace_id,
        principal_id=principal_id,
        status=status,
        claim_id=claim_id,
        limit=limit,
    )
    visible = []
    for case in candidates:
        try:
            require_case_access(
                db,
                workspace_id=workspace_id,
                investigation_id=str(case["investigation_id"]),
                principal_id=principal_id,
                action="READ",
                purpose=access_purpose,
            )
            visible.append(case)
        except CaseAccessDenied:
            continue
        except EntitlementError as exc:
            _raise_http(exc)
    if visible:
        data_governance = resolve_investigation_case_context(
            db, workspace_id=workspace_id
        )
        if data_governance is not None:
            visible = [
                _with_case_data_governance(case, data_governance)
                for case in visible
            ]
    return {"workspace_id": workspace_id, "investigations": visible}


@router.get("/workspaces/{workspace_id}/investigations/v2/{investigation_id}")
def get_investigation(
    workspace_id: int,
    investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2_000),
    authorization: Any = Depends(_IIS_READ),
    db: Session = Depends(get_db),
):
    try:
        require_case_access(
            db,
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            principal_id=_actor_id(authorization),
            action="READ",
            purpose=access_purpose,
        )
        detail = InvestigationCenterService(db).get_case_detail(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
        )
        case = detail["case"]
        case_projection = {
            "investigation_id": case["investigation_id"],
            "workspace_id": case["workspace_id"],
            "claim_id": case.get("claim_id"),
            "version_number": case.get("version_number"),
            "composite_snapshot_id": case.get("composite_snapshot_id"),
            "calculation_run_id": case.get("calculation_run_id"),
            "case_type": case["case_type"],
            "status": case["status"],
            "materiality": case["materiality"],
            "trigger_source": case["trigger_source"],
            "trigger_key": case["trigger_key"],
            "title": case["title"],
            "summary": case["summary"],
            "detected_at": case["detected_at"],
            "actor_id": case.get("actor_id"),
            "metadata": case.get("metadata_json") or {},
        }
        data_governance = resolve_investigation_case_context(
            db, workspace_id=workspace_id
        )
        if data_governance is not None:
            case_projection["data_governance"] = data_governance
        return {
            "case": case_projection,
            "findings": detail["findings"],
            "remediations": detail["remediations"],
            "events": detail["events"],
        }
    except Exception as exc:
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/{investigation_id}/status")
def set_investigation_status(
    workspace_id: int,
    investigation_id: str,
    payload: StatusRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2_000),
    authorization: Any = Depends(_IIS_TRIAGE),
    db: Session = Depends(get_db),
):
    try:
        return InvestigationCenterService(db).set_status(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            status=payload.status,
            actor_id=_actor_id(authorization),
            principal_id=_actor_id(authorization),
            purpose=access_purpose,
        )
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


# ---------------------------------------------------------------------------
# IIS-02 — Authority, mandate, jurisdiction and versioned investigation scope.
# All handlers remain in this single IIS V2 router. Authenticated V2 workspace
# membership is the outer boundary; case-level action, purpose, conflict,
# clearance and investigation-scoped capability checks govern each operation.
# ---------------------------------------------------------------------------

class AuthorityApproverAssignRequest(_StrictRequest):
    approver_user_id: int = Field(gt=0, le=2_147_483_647, strict=True)
    assignment_reason: str = Field(min_length=16, max_length=2000)


class AuthorityApproverRevokeRequest(_StrictRequest):
    revocation_reason: str = Field(min_length=16, max_length=2000)


class AuthorityApproverAuthorizationReconcileRequest(_StrictRequest):
    reason: str = Field(min_length=16, max_length=2000)


class AuthorityPackageCreateRequest(_StrictRequest):
    mandate: dict[str, Any]
    jurisdiction_assessments: list[dict[str, Any]] = Field(min_length=1, max_length=50)
    scope: dict[str, Any]
    idempotency_key: str = Field(min_length=8, max_length=256)


class AuthorityPackageSubmitRequest(_StrictRequest):
    mandate_version: int = Field(gt=0, le=2_147_483_647, strict=True)
    scope_version: int = Field(gt=0, le=2_147_483_647, strict=True)
    designated_approver_assignment_id: str = Field(min_length=8, max_length=256)
    designation_reason: str = Field(min_length=16, max_length=2000)


class AuthorityApproverDesignationRequest(_StrictRequest):
    mandate_version: int = Field(gt=0, le=2_147_483_647, strict=True)
    scope_version: int = Field(gt=0, le=2_147_483_647, strict=True)
    assignment_id: str = Field(min_length=8, max_length=256)
    designation_reason: str = Field(min_length=16, max_length=2000)


class AuthorityDecisionRequest(_StrictRequest):
    mandate_version: int = Field(gt=0, le=2_147_483_647, strict=True)
    scope_version: int = Field(gt=0, le=2_147_483_647, strict=True)
    decision: str = Field(min_length=6, max_length=16)
    rationale: str = Field(min_length=16, max_length=5000)


class ScopeAmendmentCreateRequest(_StrictRequest):
    scope: dict[str, Any]
    change_reason: str = Field(min_length=16, max_length=5000)
    idempotency_key: str = Field(min_length=8, max_length=256)


class ScopeDecisionRequest(_StrictRequest):
    decision: str = Field(min_length=6, max_length=16)
    rationale: str = Field(min_length=16, max_length=5000)


def _case_access_or_raise(
    db: Session,
    *,
    workspace_id: int,
    investigation_id: str,
    authorization: Any,
    action: str,
    purpose: str,
) -> None:
    require_case_access(
        db,
        workspace_id=workspace_id,
        investigation_id=investigation_id,
        principal_id=_actor_id(authorization),
        action=action,
        purpose=purpose,
    )


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/authority")
def get_authority_bundle(
    workspace_id: int,
    investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_AUTHORITY_READ),
    _scope_authorization: Any = Depends(_IIS_SCOPE_READ),
    db: Session = Depends(get_db),
):
    try:
        _case_access_or_raise(db, workspace_id=workspace_id, investigation_id=investigation_id,
                              authorization=authorization, action="READ", purpose=access_purpose)
        return AuthorityScopeService(db).get_bundle(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            actor_id=_actor_id(authorization),
        )
    except Exception as exc:
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/authority/packages", status_code=201)
def create_authority_package(
    workspace_id: int,
    investigation_id: str,
    payload: AuthorityPackageCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        _case_access_or_raise(db, workspace_id=workspace_id, investigation_id=investigation_id,
                              authorization=authorization, action="MANAGE_CASE", purpose=access_purpose)
        result = AuthorityScopeService(db).create_authority_package(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization),
        )
        return {"authority_package": result}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/authority/submit")
def submit_authority_package(
    workspace_id: int,
    investigation_id: str,
    payload: AuthorityPackageSubmitRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        _case_access_or_raise(db, workspace_id=workspace_id, investigation_id=investigation_id,
                              authorization=authorization, action="MANAGE_CASE", purpose=access_purpose)
        result = AuthorityScopeService(db).submit_authority_package(
            workspace_id=workspace_id, investigation_id=investigation_id,
            mandate_version=payload.mandate_version, scope_version=payload.scope_version,
            designated_approver_assignment_id=payload.designated_approver_assignment_id,
            designation_reason=payload.designation_reason,
            actor_id=_actor_id(authorization),
        )
        return {"authority_submission": result}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/authority/decision")
def decide_authority_package(
    workspace_id: int,
    investigation_id: str,
    payload: AuthorityDecisionRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_AUTHORITY_DECIDE),
    _iis_base_access: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        _case_access_or_raise(db, workspace_id=workspace_id, investigation_id=investigation_id,
                              authorization=authorization, action="APPROVE", purpose=access_purpose)
        result = AuthorityScopeService(db).decide_authority_package(
            workspace_id=workspace_id, investigation_id=investigation_id,
            mandate_version=payload.mandate_version, scope_version=payload.scope_version,
            decision=payload.decision, rationale=payload.rationale,
            actor_id=_actor_id(authorization),
        )
        return {"authority_decision": result}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/scope-versions", status_code=201)
def create_scope_amendment(
    workspace_id: int,
    investigation_id: str,
    payload: ScopeAmendmentCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        _case_access_or_raise(db, workspace_id=workspace_id, investigation_id=investigation_id,
                              authorization=authorization, action="MANAGE_CASE", purpose=access_purpose)
        result = AuthorityScopeService(db).create_scope_amendment(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization),
        )
        return {"scope_amendment": result}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/scope-versions/{version_number}/submit")
def submit_scope_amendment(
    workspace_id: int,
    investigation_id: str,
    version_number: int,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        _case_access_or_raise(db, workspace_id=workspace_id, investigation_id=investigation_id,
                              authorization=authorization, action="MANAGE_CASE", purpose=access_purpose)
        result = AuthorityScopeService(db).submit_scope_amendment(
            workspace_id=workspace_id, investigation_id=investigation_id,
            version_number=version_number, actor_id=_actor_id(authorization),
        )
        return {"scope_submission": result}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/scope-versions/{version_number}/decision")
def decide_scope_amendment(
    workspace_id: int,
    investigation_id: str,
    version_number: int,
    payload: ScopeDecisionRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_AUTHORITY_DECIDE),
    _iis_base_access: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        _case_access_or_raise(db, workspace_id=workspace_id, investigation_id=investigation_id,
                              authorization=authorization, action="APPROVE", purpose=access_purpose)
        result = AuthorityScopeService(db).decide_scope_amendment(
            workspace_id=workspace_id, investigation_id=investigation_id,
            version_number=version_number, decision=payload.decision,
            rationale=payload.rationale, actor_id=_actor_id(authorization),
        )
        return {"scope_decision": result}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/authority/approvers", status_code=201)
def assign_authority_approver(
    workspace_id: int,
    investigation_id: str,
    payload: AuthorityApproverAssignRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
    _elevated_action: Any = Depends(_IIS_ADMINISTER_ACTION),
):
    try:
        _case_access_or_raise(db, workspace_id=workspace_id, investigation_id=investigation_id,
                              authorization=authorization, action="MANAGE_CASE", purpose=access_purpose)
        result = AuthorityScopeService(db).assign_authority_approver(
            workspace_id=workspace_id, investigation_id=investigation_id,
            approver_user_id=payload.approver_user_id,
            assignment_reason=payload.assignment_reason,
            assigned_by_user_id=_actor_id(authorization),
        )
        return {"authority_approver_assignment": result}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/authority/approvers/designation")
def designate_authority_approver(
    workspace_id: int,
    investigation_id: str,
    payload: AuthorityApproverDesignationRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
    _elevated_action: Any = Depends(_IIS_ADMINISTER_ACTION),
):
    try:
        _case_access_or_raise(db, workspace_id=workspace_id, investigation_id=investigation_id,
                              authorization=authorization, action="MANAGE_CASE", purpose=access_purpose)
        result = AuthorityScopeService(db).designate_authority_approver(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            mandate_version=payload.mandate_version,
            scope_version=payload.scope_version,
            assignment_id=payload.assignment_id,
            designation_reason=payload.designation_reason,
            designated_by_user_id=_actor_id(authorization),
        )
        return {"authority_approver_designation": result}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/authority/approvers/{assignment_id}/revoke")
def revoke_authority_approver(
    workspace_id: int,
    investigation_id: str,
    assignment_id: str,
    payload: AuthorityApproverRevokeRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
    _elevated_action: Any = Depends(_IIS_ADMINISTER_ACTION),
):
    try:
        _case_access_or_raise(db, workspace_id=workspace_id, investigation_id=investigation_id,
                              authorization=authorization, action="MANAGE_CASE", purpose=access_purpose)
        result = AuthorityScopeService(db).revoke_authority_approver(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            assignment_id=assignment_id,
            revocation_reason=payload.revocation_reason,
            revoked_by_user_id=_actor_id(authorization),
        )
        return {"authority_approver_revocation": result}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/authority/approvers/{assignment_id}/authorization/reconcile")
def reconcile_authority_approver_authorization(
    workspace_id: int,
    investigation_id: str,
    assignment_id: str,
    payload: AuthorityApproverAuthorizationReconcileRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
    _elevated_action: Any = Depends(_IIS_ADMINISTER_ACTION),
):
    """Link minimum decision capabilities to an existing approved case assignment.

    Workspace access establishes the authenticated V2 principal. The service
    independently requires CASE_MANAGER MANAGE_CASE authority, an active
    APPROVER assignment, an eligible member baseline, clearance and no conflict.
    """
    try:
        result = AuthorityScopeService(db).reconcile_approver_case_capabilities(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            assignment_id=assignment_id,
            actor_user_id=_actor_id(authorization),
            reason=payload.reason,
            purpose=access_purpose,
        )
        return {"authority_approver_authorization": result}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


# ---------------------------------------------------------------------------
# IIS-03 — Case governance, assignment, conflicts and investigation planning.
# These endpoints remain in the single canonical IIS V2 router. Mutations
# require an active V2 workspace principal and the service's exact IIS case
# action. Independent review/decision routes additionally require case-scoped
# Authorization V2 grants linked to their respective case assignments.
# ---------------------------------------------------------------------------

class AssignmentCreateRequest(_StrictRequest):
    user_id: int = Field(gt=0, le=2_147_483_647, strict=True)
    role: str = Field(min_length=3, max_length=32)
    assignment_reason: str = Field(min_length=16, max_length=2000)
    clearance_level: str | None = Field(default=None, max_length=24)
    effective_at: datetime | None = None
    expires_at: datetime | None = None


class AssignmentRevokeRequest(_StrictRequest):
    rationale: str = Field(min_length=16, max_length=2000)


class ConflictCreateRequest(_StrictRequest):
    conflict_type: str = Field(min_length=2, max_length=64)
    declaration: str = Field(min_length=16, max_length=5000)


class ConflictReviewRequest(_StrictRequest):
    decision: str = Field(min_length=5, max_length=24)
    rationale: str = Field(min_length=16, max_length=3000)


class QuestionCreateRequest(_StrictRequest):
    # Compatibility endpoint: callers may only select an exact question already
    # declared in the approved scope; TTL materializes it and generates its code/ID.
    question_text: str = Field(min_length=12, max_length=4000)


class HypothesisCreateRequest(_StrictRequest):
    question_id: str = Field(min_length=5, max_length=256)
    title: str = Field(min_length=5, max_length=240)
    hypothesis_text: str = Field(min_length=12, max_length=4000)
    alternative_explanation: str = Field(min_length=12, max_length=4000)
    assumptions: list[Any] = Field(default_factory=list, max_length=100)
    testability: str = Field(default="TESTABLE", max_length=48)
    idempotency_key: str = Field(min_length=8, max_length=256)


class WorkplanCreateRequest(_StrictRequest):
    title: str = Field(min_length=5, max_length=240)
    rationale: str = Field(min_length=16, max_length=5000)
    objectives: list[str] = Field(min_length=1, max_length=100)
    assumptions: list[str] = Field(default_factory=list, max_length=100)
    exclusions: list[str] = Field(default_factory=list, max_length=100)
    question_ids: list[str] = Field(min_length=1, max_length=100)
    hypothesis_ids: list[str] = Field(default_factory=list, max_length=200)
    hypothesis_mode: str | None = Field(default=None, max_length=24)
    hypothesis_rationale: str | None = Field(default=None, max_length=2000)
    procedures: list[dict[str, Any]] = Field(min_length=1, max_length=200)
    milestones: list[dict[str, Any]] = Field(min_length=1, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=256)


class WorkplanReviewRequest(_StrictRequest):
    decision: str = Field(min_length=3, max_length=24)
    rationale: str = Field(min_length=16, max_length=5000)


class WorkplanDecisionRequest(_StrictRequest):
    decision: str = Field(min_length=3, max_length=16)
    rationale: str = Field(min_length=16, max_length=5000)


class WorkplanCommencementRequest(_StrictRequest):
    rationale: str = Field(min_length=16, max_length=5000)


class AssessmentCriterionRequest(_StrictRequest):
    statement: str = Field(min_length=12, max_length=1200)
    evaluation_method: str = Field(min_length=12, max_length=2000)
    acceptance_condition: str = Field(min_length=8, max_length=1500)
    failure_condition: str = Field(min_length=8, max_length=1500)
    evidence_requirements: list[str] = Field(default_factory=list, max_length=25)


class AssessmentCriteriaCreateRequest(_StrictRequest):
    rationale: str = Field(min_length=16, max_length=5000)
    criteria: list[AssessmentCriterionRequest] = Field(min_length=1, max_length=25)
    idempotency_key: str = Field(min_length=8, max_length=256)


class AssessmentCriteriaReviewRequest(_StrictRequest):
    decision: str = Field(min_length=3, max_length=24)
    rationale: str = Field(min_length=16, max_length=5000)


class AssessmentCriteriaDecisionRequest(_StrictRequest):
    decision: str = Field(min_length=3, max_length=16)
    rationale: str = Field(min_length=16, max_length=5000)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/assignments")
def list_case_assignments(
    workspace_id: int,
    investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ASSIGNMENT_READ),
    db: Session = Depends(get_db),
):
    try:
        result = CaseGovernancePlanningService(db).list_assignments(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )
        return result
    except Exception as exc:
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/assignments/preflight")
def preflight_case_member_assignment(
    workspace_id: int,
    investigation_id: str,
    payload: AssignmentCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_ASSIGNMENT_MANAGE),
    db: Session = Depends(get_db),
):
    """Explain assignment blockers before the operator submits a mutation."""
    try:
        return {"preflight": CaseGovernancePlanningService(db).preflight_assignment(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization),
            purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/assignments", status_code=201)
def assign_case_member(
    workspace_id: int,
    investigation_id: str,
    payload: AssignmentCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_ASSIGNMENT_MANAGE),
    db: Session = Depends(get_db),
):
    try:
        return {"assignment": CaseGovernancePlanningService(db).assign_member(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization),
            purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/assignments/{assignment_id}/revoke")
def revoke_case_assignment(
    workspace_id: int,
    investigation_id: str,
    assignment_id: str,
    payload: AssignmentRevokeRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_ASSIGNMENT_MANAGE),
    db: Session = Depends(get_db),
):
    try:
        return {"assignment": CaseGovernancePlanningService(db).revoke_assignment(
            workspace_id=workspace_id, investigation_id=investigation_id, assignment_id=assignment_id,
            rationale=payload.rationale, actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conflicts")
def list_case_conflicts(
    workspace_id: int,
    investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ASSIGNMENT_READ),
    db: Session = Depends(get_db),
):
    try:
        return CaseGovernancePlanningService(db).list_conflicts(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )
    except Exception as exc:
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conflicts", status_code=201)
def declare_case_conflict(
    workspace_id: int,
    investigation_id: str,
    payload: ConflictCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_CONFLICT_DECLARE),
    db: Session = Depends(get_db),
):
    try:
        return {"conflict": CaseGovernancePlanningService(db).create_conflict(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization),
            purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conflicts/{conflict_id}/review")
def review_case_conflict(
    workspace_id: int,
    investigation_id: str,
    conflict_id: str,
    payload: ConflictReviewRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_CONFLICT_REVIEW),
    db: Session = Depends(get_db),
):
    try:
        return {"conflict": CaseGovernancePlanningService(db).review_conflict(
            workspace_id=workspace_id, investigation_id=investigation_id, conflict_id=conflict_id,
            decision=payload.decision, rationale=payload.rationale,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning")
def get_case_planning(
    workspace_id: int,
    investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_PLAN_READ),
    db: Session = Depends(get_db),
):
    try:
        return CaseGovernancePlanningService(db).get_planning_bundle(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )
    except Exception as exc:
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/questions/materialize")
def materialize_case_scope_questions(
    workspace_id: int,
    investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        return {"materialization": CaseGovernancePlanningService(db).materialize_current_scope_questions(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/questions", status_code=201)
def create_case_question(
    workspace_id: int,
    investigation_id: str,
    payload: QuestionCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        return {"question": CaseGovernancePlanningService(db).create_question(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization),
            purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/hypotheses", status_code=201)
def create_case_hypothesis(
    workspace_id: int,
    investigation_id: str,
    payload: HypothesisCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        return {"hypothesis": CaseGovernancePlanningService(db).create_hypothesis(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization),
            purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/questions/{question_id}/criteria-revisions", status_code=201)
def create_case_assessment_criteria_revision(
    workspace_id: int,
    investigation_id: str,
    question_id: str,
    payload: AssessmentCriteriaCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        return {"assessment_criteria_revision": CaseGovernancePlanningService(db).create_assessment_criteria_revision(
            workspace_id=workspace_id, investigation_id=investigation_id, question_id=question_id,
            payload=payload.model_dump(mode="python"), idempotency_key=payload.idempotency_key,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/criteria-revisions/{revision_id}/submit")
def submit_case_assessment_criteria_revision(
    workspace_id: int,
    investigation_id: str,
    revision_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        return {"assessment_criteria_revision": CaseGovernancePlanningService(db).submit_assessment_criteria_revision(
            workspace_id=workspace_id, investigation_id=investigation_id, revision_id=revision_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/criteria-revisions/{revision_id}/review")
def review_case_assessment_criteria_revision(
    workspace_id: int,
    investigation_id: str,
    revision_id: str,
    payload: AssessmentCriteriaReviewRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_PLAN_REVIEW),
    _iis_base_access: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        return {"assessment_criteria_revision": CaseGovernancePlanningService(db).review_assessment_criteria_revision(
            workspace_id=workspace_id, investigation_id=investigation_id, revision_id=revision_id,
            decision=payload.decision, rationale=payload.rationale,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/criteria-revisions/{revision_id}/decision")
def decide_case_assessment_criteria_revision(
    workspace_id: int,
    investigation_id: str,
    revision_id: str,
    payload: AssessmentCriteriaDecisionRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_PLAN_DECIDE),
    _iis_base_access: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        return {"assessment_criteria_revision": CaseGovernancePlanningService(db).decide_assessment_criteria_revision(
            workspace_id=workspace_id, investigation_id=investigation_id, revision_id=revision_id,
            decision=payload.decision, rationale=payload.rationale,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/workplans", status_code=201)
def create_case_workplan(
    workspace_id: int,
    investigation_id: str,
    payload: WorkplanCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        return {"workplan": CaseGovernancePlanningService(db).create_workplan(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization),
            purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/workplans/{version_number}/submit")
def submit_case_workplan(
    workspace_id: int,
    investigation_id: str,
    version_number: int,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        return {"workplan": CaseGovernancePlanningService(db).submit_workplan(
            workspace_id=workspace_id, investigation_id=investigation_id,
            version_number=version_number, actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/workplans/{version_number}/review")
def review_case_workplan(
    workspace_id: int,
    investigation_id: str,
    version_number: int,
    payload: WorkplanReviewRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_PLAN_REVIEW),
    _iis_base_access: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        return {"workplan": CaseGovernancePlanningService(db).review_workplan(
            workspace_id=workspace_id, investigation_id=investigation_id,
            version_number=version_number, decision=payload.decision, rationale=payload.rationale,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/workplans/{version_number}/commence")
def commence_case_investigation(
    workspace_id: int,
    investigation_id: str,
    version_number: int,
    payload: WorkplanCommencementRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ASSIGNMENT_MANAGE),
    _iis_base_access: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    """Start an investigation only after current mandate/scope/workplan approval."""
    try:
        return {"commencement": CaseGovernancePlanningService(db).commence_investigation(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            version_number=version_number,
            rationale=payload.rationale,
            actor_id=_actor_id(authorization),
            purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/workplans/{version_number}/decision")
def decide_case_workplan(
    workspace_id: int,
    investigation_id: str,
    version_number: int,
    payload: WorkplanDecisionRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_PLAN_DECIDE),
    _iis_base_access: Any = Depends(_IIS_BASE_ACCESS),
    db: Session = Depends(get_db),
):
    try:
        return {"workplan": CaseGovernancePlanningService(db).decide_workplan(
            workspace_id=workspace_id, investigation_id=investigation_id,
            version_number=version_number, decision=payload.decision, rationale=payload.rationale,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)



# ---------------------------------------------------------------------------
# IIS-04 — Evidence coordination and preservation.
# Registry owns canonical evidence. IIS stores only case-specific requirements,
# relationships, preservation records and references. IEC owns acquisition.
# ---------------------------------------------------------------------------

class EvidenceRequirementCreateRequest(_StrictRequest):
    # Optional for new UI clients: the service generates the canonical code.
    # Existing callers that still provide a code remain backward compatible.
    requirement_code: str | None = Field(default=None, min_length=2, max_length=48)
    title: str = Field(min_length=5, max_length=240)
    purpose: str = Field(min_length=12, max_length=4000)
    evidence_family: str = Field(min_length=2, max_length=96)
    record_types: list[str] = Field(default_factory=list, max_length=100)
    required_fields: list[str] = Field(default_factory=list, max_length=100)
    scope: dict[str, Any]
    question_id: str | None = Field(default=None, max_length=256)
    hypothesis_id: str | None = Field(default=None, max_length=256)
    claim_requirement_ref: str | None = Field(default=None, max_length=256)
    minimum_coverage_ratio: float = Field(default=1.0, ge=0.0, le=1.0)
    minimum_independent_sources: int = Field(default=1, ge=1, le=100)
    independence_expectation: str = Field(default="NOT_SPECIFIED", min_length=3, max_length=256)
    limitations: list[str] = Field(default_factory=list, max_length=100)
    next_action: str = Field(default="Identify eligible canonical evidence", min_length=5, max_length=1000)
    idempotency_key: str = Field(min_length=8, max_length=256)


class EvidenceAssessmentRequest(_StrictRequest):
    assessment_status: str = Field(min_length=3, max_length=24)
    rationale: str = Field(min_length=16, max_length=4000)
    next_action: str | None = Field(default=None, max_length=1000)


class EvidenceLinkCreateRequest(_StrictRequest):
    canonical_evidence_id: str = Field(min_length=3, max_length=256)
    expected_evidence_version: int | None = Field(default=None, ge=1)
    relationship_type: str = Field(default="RELEVANT_TO", max_length=32)
    target_type: str = Field(default="EVIDENCE_REQUIREMENT", max_length=32)
    target_id: str | None = Field(default=None, max_length=256)
    independence_status: str = Field(default="NOT_ASSESSED", max_length=24)
    independence_basis: str | None = Field(default=None, max_length=2000)
    dependency_group: str | None = Field(default=None, max_length=256)
    relevance_rationale: str = Field(min_length=16, max_length=2000)


class IECAcquisitionIntentRequest(_StrictRequest):
    institutional_profile_id: str = Field(min_length=3, max_length=128)
    system_connection_id: str = Field(min_length=3, max_length=128)


class IECSubmittedRequest(_StrictRequest):
    iec_request_id: str = Field(min_length=3, max_length=256)
    correlation_id: str = Field(min_length=3, max_length=128)


class IECResultReconcileRequest(_StrictRequest):
    status: str = Field(min_length=3, max_length=16)
    workspace_id: int = Field(gt=0, le=_MAX_BIGINT)
    institutional_profile_id: str = Field(min_length=3, max_length=128)
    system_connection_id: str = Field(min_length=3, max_length=128)
    request_id: str = Field(min_length=3, max_length=256)
    correlation_id: str = Field(min_length=3, max_length=128)
    result_id: str | None = Field(default=None, max_length=256)
    registered_evidence_refs: list[str] = Field(default_factory=list, max_length=250)
    registered_source_metric_refs: list[str] = Field(default_factory=list, max_length=250)
    limitations: list[str] = Field(default_factory=list, max_length=100)


class IECResponseErrorItem(_StrictRequest):
    stage: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=1, max_length=240)


class IECResponseCorrelationRequest(_StrictRequest):
    """Allowlisted projection of IEC's synchronous General Source Acquisition v1.1 response."""
    contract: str = Field(min_length=8, max_length=96)
    contract_version: str = Field(min_length=1, max_length=16)
    status: str = Field(min_length=3, max_length=16)
    workspace_id: int = Field(gt=0, le=_MAX_BIGINT)
    institutional_profile_id: str = Field(min_length=3, max_length=128)
    system_connection_id: str = Field(min_length=3, max_length=128)
    source_node_id: str = Field(min_length=3, max_length=256)
    psc_id: str = Field(min_length=3, max_length=256)
    source_environment: str = Field(min_length=2, max_length=32)
    source_contract_id: str = Field(min_length=3, max_length=256)
    source_contract_version: str = Field(min_length=1, max_length=64)
    request_id: str = Field(min_length=3, max_length=256)
    correlation_id: str = Field(min_length=8, max_length=128)
    idempotency_key: str = Field(min_length=8, max_length=128)
    transport_outcome: str = Field(min_length=2, max_length=64)
    registration_outcome: str = Field(min_length=2, max_length=64)
    canonical_availability_state: str = Field(min_length=2, max_length=64)
    source_contract_requirement_count: int = Field(ge=0, le=1000)
    registered_evidence_refs: list[str] = Field(default_factory=list, max_length=250)
    registered_source_metric_refs: list[str] = Field(default_factory=list, max_length=250)
    limitations: list[str] = Field(default_factory=list, max_length=100)
    errors: list[IECResponseErrorItem] = Field(default_factory=list, max_length=100)


class PreservationCreateRequest(_StrictRequest):
    action_type: str = Field(min_length=3, max_length=32)
    reason: str = Field(min_length=16, max_length=4000)
    handling_instruction: str = Field(min_length=12, max_length=4000)
    restricted_access_requirements: list[str] = Field(default_factory=list, max_length=100)
    transfer_from: str | None = Field(default=None, max_length=256)
    transfer_to: str | None = Field(default=None, max_length=256)
    transfer_occurred_at: datetime | None = None
    integrity_status: str = Field(default="NOT_ASSESSED", max_length=24)
    integrity_hash: str | None = Field(default=None, max_length=64)
    idempotency_key: str = Field(min_length=8, max_length=256)


class PreservationStatusRequest(_StrictRequest):
    status: str = Field(min_length=3, max_length=24)
    action_detail: str = Field(min_length=12, max_length=4000)
    integrity_status: str | None = Field(default=None, max_length=24)
    integrity_hash: str | None = Field(default=None, max_length=64)


class TemporalRecordCreateRequest(_StrictRequest):
    record_type: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=4, max_length=240)
    description: str = Field(default="", max_length=4000)
    source_domain: str | None = Field(default=None, max_length=96)
    source_event_id: str | None = Field(default=None, max_length=256)
    canonical_reference: dict[str, Any]
    source_timezone: str = Field(default="UTC", min_length=1, max_length=96)
    event_time_precision: str = Field(default="UNKNOWN", max_length=16)
    event_occurred_at: datetime | None = None
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    observation_period_start: date | None = None
    observation_period_end: date | None = None
    source_published_at: datetime | None = None
    source_as_of_at: datetime | None = None
    source_vintage_date: date | None = None
    acquired_at: datetime | None = None
    registered_at: datetime | None = None
    processed_at: datetime | None = None
    analyzed_at: datetime | None = None
    epistemic_support: str = Field(default="NOT_ESTABLISHED", max_length=32)
    evidence_condition: str = Field(default="PARTIAL", max_length=32)
    processing_lifecycle: str = Field(default="DETECTED", max_length=24)
    safe_context: dict[str, Any] = Field(default_factory=dict)
    supersedes_record_id: str | None = Field(default=None, max_length=256)
    idempotency_key: str = Field(min_length=8, max_length=256)


class TemporalWindowItemRequest(_StrictRequest):
    window_type: str = Field(min_length=1, max_length=24)
    starts_at: datetime
    ends_at: datetime
    timezone: str = Field(default="UTC", min_length=1, max_length=96)
    calendar_code: str = Field(default="UTC_24X7", min_length=1, max_length=48)
    methodology_name: str = Field(min_length=2, max_length=200)
    methodology_version: str = Field(min_length=1, max_length=96)
    allow_overlap: bool = False
    overlap_reason: str | None = Field(default=None, max_length=2000)


class TemporalWindowsCreateRequest(_StrictRequest):
    windows: list[TemporalWindowItemRequest] = Field(min_length=1, max_length=3)
    idempotency_key: str = Field(min_length=8, max_length=256)


class StrategyLifecycleCreateRequest(_StrictRequest):
    strategy_reference: dict[str, Any]
    phase: str = Field(min_length=1, max_length=24)
    starts_at: datetime
    ends_at: datetime | None = None
    timezone: str = Field(default="UTC", min_length=1, max_length=96)
    methodology_name: str = Field(min_length=2, max_length=200)
    methodology_version: str = Field(min_length=1, max_length=96)
    rationale: str = Field(min_length=12, max_length=4000)
    epistemic_support: str = Field(default="NOT_ESTABLISHED", max_length=32)
    limitations: list[str] = Field(default_factory=list, max_length=50)
    idempotency_key: str = Field(min_length=8, max_length=256)


class TemporalReconstructionCreateRequest(_StrictRequest):
    reconstruction_type: str = Field(min_length=1, max_length=24)
    statement: str = Field(min_length=12, max_length=8000)
    methodology_name: str = Field(min_length=2, max_length=200)
    methodology_version: str = Field(min_length=1, max_length=96)
    assumptions: list[str] = Field(default_factory=list, max_length=100)
    limitations: list[str] = Field(default_factory=list, max_length=100)
    uncertainty_statement: str = Field(default="", max_length=4000)
    supporting_temporal_record_ids: list[str] = Field(default_factory=list, max_length=250)
    epistemic_support: str = Field(default="NOT_ESTABLISHED", max_length=32)
    evidence_condition: str = Field(default="PARTIAL", max_length=32)
    idempotency_key: str = Field(min_length=8, max_length=256)


class HistoricalReplayCreateRequest(_StrictRequest):
    as_of_cutoff: datetime
    cutoff_timezone: str = Field(min_length=1, max_length=96)
    cutoff_granularity: str = Field(default="INSTANT", max_length=8)
    knowledge_basis: str = Field(default="INSTITUTIONAL_ACQUISITION", max_length=32)
    temporal_record_ids: list[str] = Field(default_factory=list, max_length=500)
    evidence_link_ids: list[str] = Field(default_factory=list, max_length=500)
    market_observation_ids: list[int] = Field(default_factory=list, max_length=500)
    market_state_snapshot_ids: list[str] = Field(default_factory=list, max_length=500)
    market_analytics_result_ids: list[int] = Field(default_factory=list, max_length=500)
    market_context_snapshot_id: str | None = Field(default=None, max_length=64)
    methodology_name: str = Field(default="IIS_TEMPORAL_AS_OF_REPLAY", min_length=1, max_length=200)
    methodology_version: str = Field(default="1.0.0", min_length=1, max_length=96)
    idempotency_key: str = Field(min_length=8, max_length=256)


class DerivedArtifactRequestCreate(_StrictRequest):
    artifact_type: str = Field(min_length=2, max_length=96)
    title: str = Field(min_length=5, max_length=240)
    producer_assignment_id: str = Field(min_length=3, max_length=256)
    input_evidence_link_ids: list[str] = Field(min_length=1, max_length=100)
    limitations: list[str] = Field(default_factory=list, max_length=100)
    access_policy: dict[str, Any] = Field(default_factory=dict)
    rationale: str = Field(min_length=16, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=256)


class DerivedArtifactApprovalRequest(_StrictRequest):
    rationale: str = Field(min_length=16, max_length=4000)


class DerivedArtifactApprovalAccessRequest(_StrictRequest):
    reason: str = Field(min_length=16, max_length=4000)


class DerivedArtifactReconcileRequest(_StrictRequest):
    canonical_evidence_id: str = Field(min_length=3, max_length=256)
    expected_evidence_version: int | None = Field(default=None, ge=1)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence")
def get_case_evidence_matrix(
    workspace_id: int,
    investigation_id: str,
    include_acquisitions: bool = Query(default=True),
    acquisition_page: int | None = Query(default=None, ge=1, le=100000),
    acquisition_page_size: Literal["10", "25", "50"] = Query(default="10"),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_EVIDENCE_READ),
    db: Session = Depends(get_db),
):
    try:
        service = EvidenceCoordinationService(db)
        actor_id = _actor_id(authorization)
        if acquisition_page is not None:
            # Reuse the existing case-authorized evidence-read route so the IIS
            # router remains a single stable surface; the page query is an
            # alternate read representation, not a new authorization operation.
            return service.list_iec_acquisition_requests(
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                page=acquisition_page,
                page_size=int(acquisition_page_size),
                actor_id=actor_id,
                purpose=access_purpose,
            )
        return service.get_matrix(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=access_purpose,
            include_acquisitions=include_acquisitions,
        )
    except Exception as exc:
        _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/context")
def get_case_evidence_context(
    workspace_id: int,
    investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_EVIDENCE_READ),
    db: Session = Depends(get_db),
):
    try:
        return EvidenceCoordinationService(db).get_evidence_context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )
    except Exception as exc:
        _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/registry-sources")
def list_case_registry_sources(
    workspace_id: int,
    investigation_id: str,
    source_category: str = Query(..., min_length=3, max_length=32),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_EVIDENCE_READ),
    db: Session = Depends(get_db),
):
    try:
        return EvidenceCoordinationService(db).get_registry_source_options(
            workspace_id=workspace_id, investigation_id=investigation_id,
            source_category=source_category, actor_id=_actor_id(authorization),
            purpose=access_purpose,
        )
    except Exception as exc:
        _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/registry-options")
def search_case_registry_evidence(
    workspace_id: int,
    investigation_id: str,
    q: str = Query(default="", max_length=120),
    evidence_type: str | None = Query(default=None, min_length=2, max_length=96),
    exclude_evidence_type: str | None = Query(default=None, min_length=2, max_length=96),
    source_category: str = Query(default="ALL", min_length=3, max_length=32),
    parent_source_ref: str | None = Query(default=None, min_length=3, max_length=256),
    requirement_id: str | None = Query(default=None, min_length=3, max_length=256),
    limit: int = Query(default=25, ge=1, le=25),
    # `offset` is retained for older API consumers; the IIS workbench uses
    # opaque keyset cursors so pages do not re-materialize earlier results.
    offset: int = Query(default=0, ge=0, le=5000, deprecated=True),
    cursor: str | None = Query(default=None, max_length=2048),
    direction: str = Query(default="next", pattern="^(next|previous)$"),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_EVIDENCE_READ),
    db: Session = Depends(get_db),
):
    try:
        return EvidenceCoordinationService(db).search_registry_candidates(
            workspace_id=workspace_id, investigation_id=investigation_id, query=q,
            evidence_type=evidence_type, exclude_evidence_type=exclude_evidence_type,
            source_category=source_category, parent_source_ref=parent_source_ref,
            requirement_id=requirement_id, limit=limit, offset=offset,
            cursor=cursor, direction=direction,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )
    except Exception as exc:
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/requirements", status_code=201)
def create_evidence_requirement(
    workspace_id: int,
    investigation_id: str,
    payload: EvidenceRequirementCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_EVIDENCE_MANAGE),
    db: Session = Depends(get_db),
):
    try:
        return {"requirement": EvidenceCoordinationService(db).create_requirement(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/requirements/{requirement_id}/assessment")
def assess_evidence_requirement(
    workspace_id: int,
    investigation_id: str,
    requirement_id: str,
    payload: EvidenceAssessmentRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_EVIDENCE_MANAGE),
    db: Session = Depends(get_db),
):
    try:
        return {"requirement": EvidenceCoordinationService(db).assess_requirement(
            workspace_id=workspace_id, investigation_id=investigation_id, requirement_id=requirement_id,
            assessment_status=payload.assessment_status, rationale=payload.rationale,
            next_action=payload.next_action, actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/requirements/{requirement_id}/links", status_code=201)
def link_canonical_registry_evidence(
    workspace_id: int,
    investigation_id: str,
    requirement_id: str,
    payload: EvidenceLinkCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_EVIDENCE_MANAGE),
    db: Session = Depends(get_db),
):
    try:
        return {"evidence_link": EvidenceCoordinationService(db).link_registry_evidence(
            workspace_id=workspace_id, investigation_id=investigation_id, requirement_id=requirement_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/requirements/{requirement_id}/iec-requests", status_code=201)
def prepare_iec_evidence_acquisition(
    workspace_id: int,
    investigation_id: str,
    requirement_id: str,
    payload: IECAcquisitionIntentRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_EVIDENCE_COORDINATE),
    db: Session = Depends(get_db),
):
    try:
        return {"acquisition_request": EvidenceCoordinationService(db).create_iec_acquisition_request(
            workspace_id=workspace_id, investigation_id=investigation_id, requirement_id=requirement_id,
            institutional_profile_id=payload.institutional_profile_id,
            system_connection_id=payload.system_connection_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/iec-requests/{request_id}/submitted")
def mark_iec_evidence_acquisition_submitted(
    workspace_id: int,
    investigation_id: str,
    request_id: str,
    payload: IECSubmittedRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_EVIDENCE_COORDINATE),
    db: Session = Depends(get_db),
):
    try:
        return {"acquisition_request": EvidenceCoordinationService(db).mark_iec_submitted(
            workspace_id=workspace_id, investigation_id=investigation_id, request_id=request_id,
            iec_request_id=payload.iec_request_id, correlation_id=payload.correlation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/iec-requests/{request_id}/reconcile")
def reconcile_iec_evidence_result(
    workspace_id: int,
    investigation_id: str,
    request_id: str,
    payload: IECResultReconcileRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_EVIDENCE_COORDINATE),
    db: Session = Depends(get_db),
):
    try:
        return {"acquisition_request": EvidenceCoordinationService(db).reconcile_iec_result(
            workspace_id=workspace_id, investigation_id=investigation_id, request_id=request_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/iec-requests/{request_id}/correlate")
def correlate_iec_evidence_response(
    workspace_id: int,
    investigation_id: str,
    request_id: str,
    payload: IECResponseCorrelationRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_EVIDENCE_COORDINATE),
    db: Session = Depends(get_db),
):
    """Verify IEC's exact response identity, then reconcile canonical Registry refs."""
    try:
        return {"acquisition_request": EvidenceCoordinationService(db).correlate_iec_response(
            workspace_id=workspace_id, investigation_id=investigation_id, request_id=request_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/links/{evidence_link_id}/preservation", status_code=201)
def create_evidence_preservation_record(
    workspace_id: int,
    investigation_id: str,
    evidence_link_id: str,
    payload: PreservationCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_PRESERVATION_MANAGE),
    db: Session = Depends(get_db),
):
    try:
        return {"preservation_record": EvidenceCoordinationService(db).create_preservation(
            workspace_id=workspace_id, investigation_id=investigation_id, evidence_link_id=evidence_link_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/preservation/{preservation_id}/status")
def update_evidence_preservation_status(
    workspace_id: int,
    investigation_id: str,
    preservation_id: str,
    payload: PreservationStatusRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_PRESERVATION_MANAGE),
    db: Session = Depends(get_db),
):
    if payload.status.strip().upper() == "VERIFIED":
        raise HTTPException(status_code=403, detail="Use the independent preservation verification endpoint")
    try:
        return {"preservation_record": EvidenceCoordinationService(db).update_preservation(
            workspace_id=workspace_id, investigation_id=investigation_id, preservation_id=preservation_id,
            status=payload.status, action_detail=payload.action_detail,
            integrity_status=payload.integrity_status, integrity_hash=payload.integrity_hash,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/preservation/{preservation_id}/verify")
def verify_evidence_preservation(
    workspace_id: int,
    investigation_id: str,
    preservation_id: str,
    payload: PreservationStatusRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_PRESERVATION_VERIFY),
    db: Session = Depends(get_db),
):
    if payload.status.strip().upper() != "VERIFIED":
        raise HTTPException(status_code=422, detail="Independent preservation verification must set status VERIFIED")
    try:
        return {"preservation_record": EvidenceCoordinationService(db).update_preservation(
            workspace_id=workspace_id, investigation_id=investigation_id, preservation_id=preservation_id,
            status="VERIFIED", action_detail=payload.action_detail,
            integrity_status=payload.integrity_status, integrity_hash=payload.integrity_hash,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/derived-artifact-approval-access")
def get_derived_artifact_approval_access_context(
    workspace_id: int,
    investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_DERIVED_EVIDENCE_REQUEST),
    resource_access: Any = Depends(_IIS_DERIVED_EVIDENCE_RESOURCE_BASE),
    db: Session = Depends(get_db),
):
    try:
        return EvidenceCoordinationService(db).get_derived_artifact_approval_access_context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
            effective_access=authorization.effective_access,
        )
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/derived-artifact-approval-access", status_code=201)
def request_derived_artifact_approval_access(
    workspace_id: int,
    investigation_id: str,
    payload: DerivedArtifactApprovalAccessRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_DERIVED_EVIDENCE_REQUEST),
    resource_access: Any = Depends(_IIS_DERIVED_EVIDENCE_RESOURCE_BASE),
    db: Session = Depends(get_db),
):
    try:
        return {"approval_access_request": EvidenceCoordinationService(db).request_derived_artifact_approval_access(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization),
            membership_id=int(authorization.membership.id),
            assignment_id=int(authorization.effective_access.assignment_id),
            workspace_iis_access=str(authorization.effective_access.domain_access.get("iis") or "no_access"),
            effective_access=authorization.effective_access,
            reason=payload.reason, purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/derived-artifact-context")
def get_derived_artifact_registration_context(
    workspace_id: int,
    investigation_id: str,
    input_evidence_link_ids: list[str] = Query(default=[]),
    artifact_type: str | None = Query(default=None, max_length=96),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_EVIDENCE_MANAGE),
    db: Session = Depends(get_db),
):
    try:
        return EvidenceCoordinationService(db).get_derived_artifact_registration_context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
            input_evidence_link_ids=input_evidence_link_ids, artifact_type=artifact_type,
        )
    except Exception as exc:
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/derived-artifacts", status_code=201)
def create_derived_artifact_registration_request(
    workspace_id: int,
    investigation_id: str,
    payload: DerivedArtifactRequestCreate,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_EVIDENCE_MANAGE),
    db: Session = Depends(get_db),
):
    try:
        return {"derived_artifact_request": EvidenceCoordinationService(db).create_derived_artifact_request(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/derived-artifacts/{request_id}/approve")
def approve_derived_artifact_registration_request(
    workspace_id: int,
    investigation_id: str,
    request_id: str,
    payload: DerivedArtifactApprovalRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    resource_access: Any = Depends(_IIS_DERIVED_EVIDENCE_RESOURCE_BASE),
    authorization: Any = Depends(_IIS_DERIVED_EVIDENCE_APPROVE),
    db: Session = Depends(get_db),
):
    try:
        return {"derived_artifact_request": EvidenceCoordinationService(db).approve_derived_artifact_request(
            workspace_id=workspace_id, investigation_id=investigation_id, request_id=request_id,
            rationale=payload.rationale, actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/derived-artifacts/{request_id}/reconcile")
def reconcile_derived_artifact_registration(
    workspace_id: int,
    investigation_id: str,
    request_id: str,
    payload: DerivedArtifactReconcileRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    workspace_access: Any = Depends(_IIS_BASE_ACCESS),
    authorization: Any = Depends(_IIS_EVIDENCE_COORDINATE),
    db: Session = Depends(get_db),
):
    try:
        return {"derived_artifact_request": EvidenceCoordinationService(db).reconcile_derived_artifact_registration(
            workspace_id=workspace_id, investigation_id=investigation_id, request_id=request_id,
            canonical_evidence_id=payload.canonical_evidence_id,
            expected_version=payload.expected_evidence_version,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


# ---------------------------------------------------------------------------
# IIS-05 — Temporal reconstruction, episode windows, lifecycle and replay
# ---------------------------------------------------------------------------

@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/timeline")
def get_investigation_temporal_timeline(
    workspace_id: int,
    investigation_id: str,
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    record_type: str | None = Query(default=None, max_length=40),
    market_context_snapshot_id: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_TEMPORAL_READ),
    db: Session = Depends(get_db),
):
    try:
        return TemporalReconstructionService(db).get_timeline(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
            start_at=start_at, end_at=end_at, record_type=record_type,
            market_context_snapshot_id=market_context_snapshot_id, limit=limit, offset=offset,
        )
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/temporal/records", status_code=201)
def create_temporal_record(
    workspace_id: int,
    investigation_id: str,
    payload: TemporalRecordCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_TEMPORAL_MANAGE),
    db: Session = Depends(get_db),
):
    try:
        return {"temporal_record": TemporalReconstructionService(db).create_record(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/temporal/records/{temporal_record_id}/windows", status_code=201)
def create_temporal_episode_windows(
    workspace_id: int,
    investigation_id: str,
    temporal_record_id: str,
    payload: TemporalWindowsCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_TEMPORAL_MANAGE),
    db: Session = Depends(get_db),
):
    try:
        return {"episode_windows": TemporalReconstructionService(db).create_windows(
            workspace_id=workspace_id, investigation_id=investigation_id, temporal_record_id=temporal_record_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/temporal/strategy-lifecycle", status_code=201)
def create_strategy_lifecycle_segment(
    workspace_id: int,
    investigation_id: str,
    payload: StrategyLifecycleCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_TEMPORAL_MANAGE),
    db: Session = Depends(get_db),
):
    try:
        return {"strategy_lifecycle_segment": TemporalReconstructionService(db).create_strategy_segment(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/temporal/records/{temporal_record_id}/reconstructions", status_code=201)
def create_temporal_reconstruction(
    workspace_id: int,
    investigation_id: str,
    temporal_record_id: str,
    payload: TemporalReconstructionCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_TEMPORAL_RECONSTRUCT),
    db: Session = Depends(get_db),
):
    try:
        return {"reconstruction": TemporalReconstructionService(db).create_reconstruction(
            workspace_id=workspace_id, investigation_id=investigation_id, temporal_record_id=temporal_record_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/temporal/replays", status_code=201)
def create_historical_temporal_replay(
    workspace_id: int,
    investigation_id: str,
    payload: HistoricalReplayCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_TEMPORAL_RECONSTRUCT),
    db: Session = Depends(get_db),
):
    try:
        return {"historical_replay": TemporalReconstructionService(db).create_historical_replay(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/temporal/replays/{replay_id}")
def get_historical_temporal_replay(
    workspace_id: int,
    investigation_id: str,
    replay_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_TEMPORAL_READ),
    db: Session = Depends(get_db),
):
    try:
        return {"historical_replay": TemporalReconstructionService(db).get_replay(
            workspace_id=workspace_id, investigation_id=investigation_id, replay_id=replay_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback()
        _raise_http(exc)


# ---------------------------------------------------------------------------
# IIS-06 — Investigative analysis and the six canonical analytical views.
# These routes compose governed inputs; they do not calculate TPS/DAS/TVS/ME metrics.
# ---------------------------------------------------------------------------
class AnalysisWorkpaperCreateRequest(_StrictRequest):
    analysis_code: str = Field(min_length=2, max_length=64)
    view_code: str = Field(min_length=3, max_length=48)
    title: str = Field(min_length=5, max_length=240)
    objective: str = Field(min_length=12, max_length=4000)
    methodology_name: str = Field(min_length=2, max_length=200)
    methodology_version: str = Field(min_length=1, max_length=96)
    assumptions: list[str] = Field(default_factory=list, max_length=100)
    limitations: list[str] = Field(default_factory=list, max_length=100)
    question_ids: list[str] = Field(default_factory=list, max_length=100)
    hypothesis_ids: list[str] = Field(default_factory=list, max_length=100)
    evidence_link_ids: list[str] = Field(default_factory=list, max_length=500)
    temporal_record_ids: list[str] = Field(default_factory=list, max_length=500)
    reconstruction_ids: list[str] = Field(default_factory=list, max_length=500)
    replay_ids: list[str] = Field(default_factory=list, max_length=100)
    claim_id: int | None = Field(default=None, gt=0, le=_MAX_BIGINT, strict=True)
    claim_version: int | None = Field(default=None, gt=0, le=2_147_483_647, strict=True)
    composite_snapshot_id: str | None = Field(default=None, max_length=256)
    idempotency_key: str = Field(min_length=8, max_length=256)


class AnalysisDiscrepancyRequest(_StrictRequest):
    discrepancy_type: str = Field(min_length=3, max_length=48)
    statement: str = Field(min_length=16, max_length=8000)
    observed_difference: str = Field(min_length=4, max_length=4000)
    alternative_explanations: list[str] = Field(default_factory=list, max_length=30)
    materiality_context: str = Field(min_length=8, max_length=2000)
    limitations: list[str] = Field(default_factory=list, max_length=50)
    source_reference_ids: list[str] = Field(min_length=2, max_length=100)
    idempotency_key: str = Field(min_length=8, max_length=256)


class HypothesisExaminationRequest(_StrictRequest):
    hypothesis_id: str = Field(min_length=5, max_length=256)
    support_assessment: str = Field(min_length=3, max_length=24)
    examination_basis: str = Field(min_length=16, max_length=6000)
    reasoning: str = Field(min_length=24, max_length=10000)
    source_reference_ids: list[str] = Field(min_length=1, max_length=200)
    limitations: list[str] = Field(default_factory=list, max_length=100)
    idempotency_key: str = Field(min_length=8, max_length=256)


class AnalysisOutputReferenceRequest(_StrictRequest):
    output_owner: str = Field(min_length=2, max_length=32)
    output_type: str = Field(min_length=3, max_length=48)
    output_id: str = Field(min_length=3, max_length=256)
    output_version: str | None = Field(default=None, max_length=128)
    reference_metadata: dict[str, Any]
    idempotency_key: str = Field(min_length=8, max_length=256)


class AnalysisReviewRequest(_StrictRequest):
    decision: str = Field(min_length=3, max_length=16)
    rationale: str = Field(min_length=24, max_length=6000)


class ClaimIntelligenceSnapshotPinRequest(_StrictRequest):
    rationale: str = Field(min_length=16, max_length=4000)


class ClaimIntelligenceSignalReviewRequest(_StrictRequest):
    signal_id: str = Field(min_length=3, max_length=256)
    disposition: str = Field(min_length=3, max_length=48)
    rationale: str = Field(min_length=16, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=256)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/workpapers")
def list_analysis_workpapers(
    workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    limit: int = Query(default=100, ge=1, le=250),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db),
):
    try:
        return {"workpapers": InvestigativeAnalysisService(db).list_workpapers(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=_actor_id(authorization),
            purpose=access_purpose, limit=limit)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/workpapers", status_code=201)
def create_analysis_workpaper(
    workspace_id: int, investigation_id: str, payload: AnalysisWorkpaperCreateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"workpaper": InvestigativeAnalysisService(db).create_workpaper(
            workspace_id=workspace_id, investigation_id=investigation_id, payload=payload.model_dump(mode="python"),
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/workpapers/{workpaper_id}")
def get_analysis_workpaper(
    workspace_id: int, investigation_id: str, workpaper_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db),
):
    try:
        return {"workpaper": InvestigativeAnalysisService(db).get_workpaper(
            workspace_id=workspace_id, investigation_id=investigation_id, workpaper_id=workpaper_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/workpapers/{workpaper_id}/discrepancies", status_code=201)
def add_analysis_discrepancy(
    workspace_id: int, investigation_id: str, workpaper_id: str, payload: AnalysisDiscrepancyRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"discrepancy": InvestigativeAnalysisService(db).add_discrepancy(
            workspace_id=workspace_id, investigation_id=investigation_id, workpaper_id=workpaper_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/workpapers/{workpaper_id}/hypothesis-examinations", status_code=201)
def examine_analysis_hypothesis(
    workspace_id: int, investigation_id: str, workpaper_id: str, payload: HypothesisExaminationRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"hypothesis_examination": InvestigativeAnalysisService(db).examine_hypothesis(
            workspace_id=workspace_id, investigation_id=investigation_id, workpaper_id=workpaper_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/workpapers/{workpaper_id}/output-references", status_code=201)
def add_analysis_output_reference(
    workspace_id: int, investigation_id: str, workpaper_id: str, payload: AnalysisOutputReferenceRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"output_reference": InvestigativeAnalysisService(db).add_output_reference(
            workspace_id=workspace_id, investigation_id=investigation_id, workpaper_id=workpaper_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/workpapers/{workpaper_id}/submit")
def submit_analysis_workpaper(
    workspace_id: int, investigation_id: str, workpaper_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"workpaper": InvestigativeAnalysisService(db).submit_workpaper(
            workspace_id=workspace_id, investigation_id=investigation_id, workpaper_id=workpaper_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/workpapers/{workpaper_id}/review")
def review_analysis_workpaper(
    workspace_id: int, investigation_id: str, workpaper_id: str, payload: AnalysisReviewRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_REVIEW), db: Session = Depends(get_db),
):
    try:
        return {"review": InvestigativeAnalysisService(db).review_workpaper(
            workspace_id=workspace_id, investigation_id=investigation_id, workpaper_id=workpaper_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


def _analysis_view(workspace_id: int, investigation_id: str, view_code: str, access_purpose: str, authorization: Any, db: Session):
    try:
        return InvestigativeAnalysisService(db).get_view(workspace_id=workspace_id, investigation_id=investigation_id,
            view_code=view_code, actor_id=_actor_id(authorization), purpose=access_purpose)
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/claim-intelligence")
def get_case_claim_intelligence_context(
    workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db),
):
    try:
        return InvestigativeAnalysisService(db).get_claim_intelligence_context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/claim-intelligence/pin")
def pin_case_claim_intelligence_snapshot(
    workspace_id: int, investigation_id: str, payload: ClaimIntelligenceSnapshotPinRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return InvestigativeAnalysisService(db).pin_claim_intelligence_snapshot(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
            rationale=payload.rationale,
        )
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/claim-intelligence/handoff-reviews", status_code=201)
def review_case_claim_intelligence_signal(
    workspace_id: int, investigation_id: str, payload: ClaimIntelligenceSignalReviewRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_REVIEW), db: Session = Depends(get_db),
):
    try:
        return InvestigativeAnalysisService(db).review_claim_intelligence_signal(
            workspace_id=workspace_id, investigation_id=investigation_id,
            signal_id=payload.signal_id, disposition=payload.disposition,
            rationale=payload.rationale, idempotency_key=payload.idempotency_key,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/views/market-environment")
def analysis_view_market_environment(workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db)):
    return _analysis_view(workspace_id, investigation_id, "MARKET_ENVIRONMENT", access_purpose, authorization, db)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/views/strategy-portfolio-exposures")
def analysis_view_strategy_portfolio_exposures(workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db)):
    return _analysis_view(workspace_id, investigation_id, "STRATEGY_PORTFOLIO_EXPOSURES", access_purpose, authorization, db)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/views/financing-liquidity")
def analysis_view_financing_liquidity(workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db)):
    return _analysis_view(workspace_id, investigation_id, "FINANCING_LIQUIDITY", access_purpose, authorization, db)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/views/observed-events")
def analysis_view_observed_events(workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db)):
    return _analysis_view(workspace_id, investigation_id, "OBSERVED_EVENTS", access_purpose, authorization, db)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/views/outcomes")
def analysis_view_outcomes(workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db)):
    return _analysis_view(workspace_id, investigation_id, "OUTCOMES", access_purpose, authorization, db)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/analysis/views/evidence-claim-context")
def analysis_view_evidence_claim_context(workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db)):
    return _analysis_view(workspace_id, investigation_id, "EVIDENCE_CLAIM_CONTEXT", access_purpose, authorization, db)


# ---------------------------------------------------------------------------
# IIS-07 — Recommendations, corrective actions, canonical completion evidence,
# independent validation and distinct issue-resolution assessment.
# Authorization V2 capability + IIS case assignment/purpose remain mandatory.
# ---------------------------------------------------------------------------
class RecommendationRequest(_StrictRequest):
    recommendation_id: str = Field(min_length=3, max_length=256)
    recommendation_version: int = Field(ge=1, le=2_147_483_647, strict=True)
    supersedes_version: int | None = Field(default=None, ge=1, le=2_147_483_647, strict=True)
    investigation_id: str = Field(min_length=3, max_length=256)
    scope_version_id: str = Field(min_length=3, max_length=256)
    scope_version_number: int = Field(ge=1, le=2_147_483_647, strict=True)
    recommendation_type: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=5, max_length=240)
    rationale: str = Field(min_length=16, max_length=5000)
    expected_outcome: str = Field(min_length=8, max_length=2000)
    priority: str = Field(min_length=3, max_length=16)
    finding_reference: dict[str, Any] | None = None
    workplan_reference: dict[str, Any] | None = None
    objective_text: str | None = Field(default=None, max_length=2000)
    action_plan: dict[str, Any]
    idempotency_key: str = Field(min_length=8, max_length=256)


class RecommendationSubmitRequest(_StrictRequest):
    idempotency_key: str = Field(min_length=8, max_length=256)


class ManagementResponseRequest(_StrictRequest):
    decision: str = Field(min_length=3, max_length=16)
    response_rationale: str = Field(min_length=16, max_length=5000)
    responding_party: dict[str, Any]
    authorization_reference: str = Field(min_length=8, max_length=256)
    modified_action_plan: dict[str, Any] | None = None
    deferred_until: datetime | None = None
    referred_to: str | None = Field(default=None, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=256)


class ActionStatusUpdateRequest(_StrictRequest):
    target_status: str = Field(min_length=3, max_length=32)
    progress_note: str = Field(min_length=8, max_length=3000)
    completion_assertion: str | None = Field(default=None, max_length=4000)
    milestone_updates: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    idempotency_key: str = Field(min_length=8, max_length=256)


class ActionPlanRevisionRequest(_StrictRequest):
    revision_rationale: str = Field(min_length=16, max_length=5000)
    action_plan: dict[str, Any]
    idempotency_key: str = Field(min_length=8, max_length=256)


class ActionCompletionEvidenceRequest(_StrictRequest):
    evidence_link_ids: list[str] = Field(min_length=1, max_length=50)
    submission_rationale: str = Field(min_length=16, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=256)


class ActionCompletionValidationRequest(_StrictRequest):
    submission_id: str = Field(min_length=3, max_length=256)
    decision: str = Field(min_length=5, max_length=16)
    validation_rationale: str = Field(min_length=16, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=256)


class ActionResolutionAssessmentRequest(_StrictRequest):
    resolution_status: str = Field(min_length=4, max_length=24)
    resolution_rationale: str = Field(min_length=16, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=256)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/recommendations")
def list_iis_recommendations(
    workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    limit: int = Query(default=100, ge=1, le=250),
    authorization: Any = Depends(_IIS_ACTION_READ), db: Session = Depends(get_db),
):
    try:
        return {"recommendations": RecommendationActionService(db).list_recommendations(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose, limit=limit)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/recommendations", status_code=201)
def create_iis_recommendation(
    workspace_id: int, investigation_id: str, payload: RecommendationRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ACTION_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"recommendation": RecommendationActionService(db).create_recommendation(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/recommendations/{recommendation_id}")
def get_iis_recommendation(
    workspace_id: int, investigation_id: str, recommendation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ACTION_READ), db: Session = Depends(get_db),
):
    try:
        return {"recommendation": RecommendationActionService(db).get_recommendation(
            workspace_id=workspace_id, investigation_id=investigation_id, recommendation_id=recommendation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/recommendations/{recommendation_id}/submit")
def submit_iis_recommendation(
    workspace_id: int, investigation_id: str, recommendation_id: str, payload: RecommendationSubmitRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ACTION_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"recommendation": RecommendationActionService(db).submit_recommendation(
            workspace_id=workspace_id, investigation_id=investigation_id, recommendation_id=recommendation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose, idempotency_key=payload.idempotency_key)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/recommendations/{recommendation_id}/revisions", status_code=201)
def revise_iis_recommendation(
    workspace_id: int, investigation_id: str, recommendation_id: str, payload: RecommendationRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ACTION_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"recommendation": RecommendationActionService(db).revise_recommendation(
            workspace_id=workspace_id, investigation_id=investigation_id, recommendation_id=recommendation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/recommendations/{recommendation_id}/management-response", status_code=201)
def record_iis_management_response(
    workspace_id: int, investigation_id: str, recommendation_id: str, payload: ManagementResponseRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ACTION_RESPOND), db: Session = Depends(get_db),
):
    try:
        return {"action": RecommendationActionService(db).record_management_response(
            workspace_id=workspace_id, investigation_id=investigation_id, recommendation_id=recommendation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions")
def list_iis_actions(
    workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    limit: int = Query(default=100, ge=1, le=250),
    authorization: Any = Depends(_IIS_ACTION_READ), db: Session = Depends(get_db),
):
    try:
        return {"actions": RecommendationActionService(db).list_actions(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose, limit=limit)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}")
def get_iis_action(
    workspace_id: int, investigation_id: str, action_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ACTION_READ), db: Session = Depends(get_db),
):
    try:
        return {"action": RecommendationActionService(db).get_action(
            workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}/status")
def update_iis_action_status(
    workspace_id: int, investigation_id: str, action_id: str, payload: ActionStatusUpdateRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ACTION_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"action": RecommendationActionService(db).record_action_update(
            workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}/plan-revisions", status_code=201)
def revise_iis_action_plan(
    workspace_id: int, investigation_id: str, action_id: str, payload: ActionPlanRevisionRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ACTION_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"action": RecommendationActionService(db).revise_action_plan(
            workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}/completion-history")
def get_iis_action_completion_history(
    workspace_id: int, investigation_id: str, action_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ACTION_READ), db: Session = Depends(get_db),
):
    try:
        return ActionCompletionEvidenceService(db).get_completion_history(
            workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}/completion-evidence", status_code=201)
def submit_iis_action_completion_evidence(
    workspace_id: int, investigation_id: str, action_id: str, payload: ActionCompletionEvidenceRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ACTION_EVIDENCE_SUBMIT), db: Session = Depends(get_db),
):
    try:
        return {"submission": ActionCompletionEvidenceService(db).submit_completion_evidence(
            workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}/completion-validations", status_code=201)
def validate_iis_action_completion_evidence(
    workspace_id: int, investigation_id: str, action_id: str, payload: ActionCompletionValidationRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ACTION_COMPLETION_VALIDATE), db: Session = Depends(get_db),
):
    try:
        return {"validation": ActionCompletionEvidenceService(db).validate_completion_evidence(
            workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}/resolution-assessments", status_code=201)
def assess_iis_action_issue_resolution(
    workspace_id: int, investigation_id: str, action_id: str, payload: ActionResolutionAssessmentRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ACTION_RESOLUTION_ASSESS), db: Session = Depends(get_db),
):
    try:
        return {"resolution_assessment": ActionCompletionEvidenceService(db).assess_issue_resolution(
            workspace_id=workspace_id, investigation_id=investigation_id, action_id=action_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)

# ---------------------------------------------------------------------------
# IIS-08-02 — investigation report contracts, versions and internal decisions.
# Audience is an intended recipient classification only. These endpoints do
# not authorize external disclosure or Public Trust Layer publication.
# ---------------------------------------------------------------------------

@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports")
def list_iis_investigation_reports(
    workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    limit: int = Query(default=100, ge=1, le=250),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    try:
        return {"reports": ReportContractService(db).list_reports(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose, limit=limit)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports", status_code=201)
def create_iis_investigation_report(
    workspace_id: int, investigation_id: str, payload: ReportContractRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"report": ReportContractService(db).create_report(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.contract, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}")
def get_iis_investigation_report(
    workspace_id: int, investigation_id: str, report_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    try:
        return {"report": ReportContractService(db).get_report(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions", status_code=201)
def create_iis_investigation_report_version(
    workspace_id: int, investigation_id: str, report_id: str, payload: ReportContractRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"report": ReportContractService(db).create_version(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            payload=payload.contract, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/submit")
def submit_iis_investigation_report_version(
    workspace_id: int, investigation_id: str, report_id: str, version_number: int,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
    _artifact_integrity_runtime: Any = Depends(get_iis_artifact_integrity_runtime),
):
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    try:
        return {"report": ReportContractService(db).submit_version(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/review", status_code=201)
def review_iis_investigation_report_version(
    workspace_id: int, investigation_id: str, report_id: str, version_number: int, payload: ReportReviewRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_REVIEW), db: Session = Depends(get_db),
):
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    try:
        return {"report": ReportContractService(db).review_version(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, payload=payload.model_dump(mode="python"),
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/approval", status_code=201)
def approve_iis_investigation_report_version(
    workspace_id: int, investigation_id: str, report_id: str, version_number: int, payload: ReportApprovalRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_APPROVE), db: Session = Depends(get_db),
    _elevated_action: Any = Depends(_IIS_APPROVE_ACTION),
):
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    try:
        return {"report": ReportContractService(db).approve_version(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, payload=payload.model_dump(mode="python"),
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)

# ---------------------------------------------------------------------------
# IIS-08-03 — immutable report document assembly and internal PDF rendering.
# Rendering uses the shared Reporting V2 engine. These endpoints never issue
# allocator, external, or Public Trust Layer publication/distribution rights.
# ---------------------------------------------------------------------------

@router.put("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/document", status_code=201)
def assemble_iis_investigation_report_document(
    workspace_id: int, investigation_id: str, report_id: str, version_number: int,
    payload: ReportAssemblyRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
):
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    try:
        return {"document": ReportAssemblyService(db).assemble_document(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, payload=payload.model_dump(mode="python"),
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/render", status_code=201)
def render_iis_investigation_report_pdf(
    request: Request,
    workspace_id: int, investigation_id: str, report_id: str, version_number: int,
    payload: ReportPDFRenderRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
    _artifact_integrity_runtime: Any = Depends(get_iis_artifact_integrity_runtime),
):
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    _assert_report_verification_same_origin(request, payload.verification_base_url)
    try:
        return {"artifact": ReportAssemblyService(db).render_pdf(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, idempotency_key=payload.idempotency_key,
            actor_id=_actor_id(authorization), purpose=access_purpose,
            verification_base_url=payload.verification_base_url)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/artifacts")
def list_iis_investigation_report_artifacts(
    workspace_id: int, investigation_id: str, report_id: str, version_number: int,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    try:
        return {"artifacts": ReportAssemblyService(db).list_artifacts(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/artifacts/{artifact_id}")
def download_iis_investigation_report_artifact(
    workspace_id: int, investigation_id: str, report_id: str, version_number: int, artifact_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
    _elevated_action: Any = Depends(_IIS_EXPORT_ACTION),
    _artifact_integrity_runtime: Any = Depends(get_iis_artifact_integrity_runtime),
):
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    try:
        artifact, content = ReportAssemblyService(db).read_artifact(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, artifact_id=artifact_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)
        safe_name = str(artifact["file_name"]).replace('"', "").replace("\\", "")
        return Response(
            content=content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_name}"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    except Exception as exc:
        db.rollback(); _raise_http(exc)

# ---------------------------------------------------------------------------
# IIS-08-04 — governed report generation and immutable version orchestration.
# Uses the IIS-08-02 report/version lifecycle and IIS-08-03 assembly/renderer.
# No second report-version store, PDF renderer, disclosure grant or PTL route.
# ---------------------------------------------------------------------------

@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/artifacts/{artifact_id}/verification")
def verify_iis_investigation_report_artifact(
    workspace_id: int, investigation_id: str, report_id: str, version_number: int, artifact_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
    _artifact_integrity_runtime: Any = Depends(get_iis_artifact_integrity_runtime),
):
    """Verify an internal PDF without returning document bytes or bypassing case access."""
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    try:
        return {"verification": ReportAssemblyService(db).verify_artifact(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, artifact_id=artifact_id,
            actor_id=_actor_id(authorization), purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/generate", status_code=201)
def generate_iis_investigation_report(
    request: Request,
    workspace_id: int, investigation_id: str, payload: ReportGenerationRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
    _artifact_integrity_runtime: Any = Depends(get_iis_artifact_integrity_runtime),
):
    _assert_report_verification_same_origin(request, payload.verification_base_url)
    try:
        return {"generation": ReportGenerationService(db).generate(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization),
            purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/generate", status_code=201)
def generate_iis_investigation_report_version(
    request: Request,
    workspace_id: int, investigation_id: str, report_id: str, payload: ReportGenerationRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
    _artifact_integrity_runtime: Any = Depends(get_iis_artifact_integrity_runtime),
):
    if payload.mode != "NEW_VERSION" or payload.report_id != report_id:
        raise HTTPException(status_code=422, detail="Version generation requires mode NEW_VERSION and a matching report_id")
    _assert_report_verification_same_origin(request, payload.verification_base_url)
    try:
        return {"generation": ReportGenerationService(db).generate(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization),
            purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/recover-generation")
def recover_iis_investigation_report_generation(
    request: Request,
    workspace_id: int, investigation_id: str, report_id: str, version_number: int,
    payload: ReportGenerationRecoveryRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
    _artifact_integrity_runtime: Any = Depends(get_iis_artifact_integrity_runtime),
):
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    _assert_report_verification_same_origin(request, payload.verification_base_url)
    try:
        return {"generation": ReportGenerationService(db).recover_existing_document(
            workspace_id=workspace_id, investigation_id=investigation_id,
            report_id=report_id, version_number=version_number,
            payload=payload.model_dump(mode="python"), actor_id=_actor_id(authorization),
            purpose=access_purpose,
        )}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/generation-runs")
def list_iis_investigation_report_generation_runs(
    workspace_id: int, investigation_id: str, report_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    try:
        return {"generation_runs": ReportGenerationService(db).list_generation_runs(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{from_version}/compare/{to_version}")
def compare_iis_investigation_report_versions(
    workspace_id: int, investigation_id: str, report_id: str, from_version: int, to_version: int,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    if from_version < 1 or to_version < 1:
        raise HTTPException(status_code=422, detail="Version numbers must be positive")
    try:
        return {"comparison": ReportGenerationService(db).compare_versions(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            from_version=from_version, to_version=to_version, actor_id=_actor_id(authorization),
            purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)

# ---------------------------------------------------------------------------
# IIS-08-05 — governed disclosure layers and audience-specific field projection.
# Produces immutable internal projection candidates only; does not authorize
# external delivery, allocator access, public URLs or PTL publication.
# ---------------------------------------------------------------------------

@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/disclosures", status_code=201)
def create_iis_investigation_report_disclosure(
    workspace_id: int, investigation_id: str, report_id: str, version_number: int,
    payload: ReportDisclosureRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
    _artifact_integrity_runtime: Any = Depends(get_iis_artifact_integrity_runtime),
):
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    try:
        return {"disclosure": ReportDisclosureService(db).create_projection(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, payload=payload.model_dump(mode="json"),
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/disclosures")
def list_iis_investigation_report_disclosures(
    workspace_id: int, investigation_id: str, report_id: str, version_number: int,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    try:
        return {"disclosures": ReportDisclosureService(db).list_projections(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/disclosures/{disclosure_id}")
def get_iis_investigation_report_disclosure(
    workspace_id: int, investigation_id: str, report_id: str, version_number: int, disclosure_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    try:
        return {"disclosure": ReportDisclosureService(db).get_projection(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, disclosure_id=disclosure_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/disclosures/{disclosure_id}/verify")
def verify_iis_investigation_report_disclosure(
    workspace_id: int, investigation_id: str, report_id: str, version_number: int, disclosure_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    if version_number < 1:
        raise HTTPException(status_code=422, detail="version_number must be positive")
    try:
        return {"verification": ReportDisclosureService(db).verify_projection(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, disclosure_id=disclosure_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)



# ---------------------------------------------------------------------------
# IIS-08-06 — recipient grants, independent approval, immutable distribution
# history and controlled hand-off records. PTL remains the publication owner.
# ---------------------------------------------------------------------------

@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/disclosures/{disclosure_id}/distributions", status_code=201)
def request_iis_investigation_report_distribution(
    workspace_id: int, investigation_id: str, report_id: str, version_number: int, disclosure_id: str,
    payload: ReportDistributionRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
):
    if version_number < 1: raise HTTPException(status_code=422, detail="version_number must be positive")
    try:
        return {"distribution": ReportDistributionService(db).request_distribution(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, disclosure_id=disclosure_id, payload=payload.model_dump(mode="json"),
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/report-distributions")
def list_iis_investigation_report_distributions(
    workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    try:
        return {"distributions": ReportDistributionService(db).list_distributions(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/report-distributions/{distribution_id}")
def get_iis_investigation_report_distribution(
    workspace_id: int, investigation_id: str, distribution_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    try:
        return {"distribution": ReportDistributionService(db).get_distribution(
            workspace_id=workspace_id, investigation_id=investigation_id, distribution_id=distribution_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/report-distributions/{distribution_id}/approvals")
def decide_iis_investigation_report_distribution(
    workspace_id: int, investigation_id: str, distribution_id: str, payload: ReportDistributionApprovalRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_APPROVE), db: Session = Depends(get_db),
    _elevated_action: Any = Depends(_IIS_APPROVE_ACTION),
):
    try:
        return {"distribution": ReportDistributionService(db).record_approval(
            workspace_id=workspace_id, investigation_id=investigation_id, distribution_id=distribution_id,
            payload=payload.model_dump(mode="json"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/report-distributions/{distribution_id}/handoff")
def record_iis_investigation_report_distribution_handoff(
    workspace_id: int, investigation_id: str, distribution_id: str, payload: ReportDistributionHandoffRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"distribution": ReportDistributionService(db).record_handoff(
            workspace_id=workspace_id, investigation_id=investigation_id, distribution_id=distribution_id,
            payload=payload.model_dump(mode="json"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/report-distributions/{distribution_id}/revoke")
def revoke_iis_investigation_report_distribution(
    workspace_id: int, investigation_id: str, distribution_id: str, payload: ReportDistributionRevokeRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_APPROVE), db: Session = Depends(get_db),
):
    try:
        return {"distribution": ReportDistributionService(db).revoke_distribution(
            workspace_id=workspace_id, investigation_id=investigation_id, distribution_id=distribution_id,
            payload=payload.model_dump(mode="json"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)

# ---------------------------------------------------------------------------
# IIS-08-07 — governed closure, immutable final snapshots, approved reopening
# and reassessment. Prior snapshots are never mutated by a reopening.
# ---------------------------------------------------------------------------

@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/closure/readiness")
def get_iis_case_closure_readiness(
    workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    try:
        return {"closure_readiness": CaseClosureService(db).get_closure_readiness(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/closure-requests", status_code=201)
def request_iis_case_closure(
    workspace_id: int, investigation_id: str, payload: CaseClosureRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"closure": CaseClosureService(db).request_closure(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="json"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/closure-requests/{lifecycle_id}/decision")
def decide_iis_case_closure(
    workspace_id: int, investigation_id: str, lifecycle_id: str, payload: CaseClosureDecision,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_APPROVE), db: Session = Depends(get_db),
    _elevated_action: Any = Depends(_IIS_APPROVE_ACTION),
):
    try:
        return {"closure": CaseClosureService(db).decide_closure(
            workspace_id=workspace_id, investigation_id=investigation_id, lifecycle_id=lifecycle_id,
            payload=payload.model_dump(mode="json"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/closure-history")
def list_iis_case_closure_history(
    workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    try:
        return CaseClosureService(db).list_case_lifecycle(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/closure-history/{lifecycle_id}")
def get_iis_case_lifecycle_detail(
    workspace_id: int, investigation_id: str, lifecycle_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    try:
        return CaseClosureService(db).get_lifecycle(
            workspace_id=workspace_id, investigation_id=investigation_id, lifecycle_id=lifecycle_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reopening-requests", status_code=201)
def request_iis_case_reopening(
    workspace_id: int, investigation_id: str, payload: CaseReopeningRequest,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"reopening": CaseClosureService(db).request_reopening(
            workspace_id=workspace_id, investigation_id=investigation_id,
            payload=payload.model_dump(mode="json"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reopening-requests/{lifecycle_id}/decision")
def decide_iis_case_reopening(
    workspace_id: int, investigation_id: str, lifecycle_id: str, payload: CaseReopeningDecision,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_APPROVE), db: Session = Depends(get_db),
    _elevated_action: Any = Depends(_IIS_APPROVE_ACTION),
):
    try:
        return {"reopening": CaseClosureService(db).decide_reopening(
            workspace_id=workspace_id, investigation_id=investigation_id, lifecycle_id=lifecycle_id,
            payload=payload.model_dump(mode="json"), actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/final-snapshots")
def list_iis_case_final_snapshots(
    workspace_id: int, investigation_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_REPORT_READ), db: Session = Depends(get_db),
):
    try:
        return {"final_snapshots": CaseClosureService(db).list_case_lifecycle(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose).get("final_snapshots", [])}
    except Exception as exc:
        db.rollback(); _raise_http(exc)



# ---------------------------------------------------------------------------
# IIS-07 findings, conclusions and independent review.
# The workspace Authorization V2 capability is only the first gate. The
# existing services enforce case-level access, current-scope binding,
# reviewer/approver assignments and separation of duties, including the
# service-level APPROVE check for final decisions. No parallel authorization
# system or capability is introduced here.
# ---------------------------------------------------------------------------


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/case-events")
def list_iis_case_events(
    workspace_id: int, investigation_id: str,
    limit: int = Query(default=250, ge=1, le=500),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_FINDING_APPROVAL_ACCESS), db: Session = Depends(get_db),
):
    try:
        return {"case_events": FindingsConclusionsService(db).list_case_events(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose, limit=limit)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/findings")
def list_iis_findings(
    workspace_id: int, investigation_id: str,
    limit: int = Query(default=100, ge=1, le=250),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db),
):
    try:
        return {"findings": FindingsConclusionsService(db).list_findings(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose, limit=limit)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/findings", status_code=201)
def create_iis_finding(
    workspace_id: int, investigation_id: str, payload: dict[str, Any],
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"finding": FindingsConclusionsService(db).create_finding(
            workspace_id=workspace_id, investigation_id=investigation_id, payload=payload,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/findings/{finding_id}")
def get_iis_finding(
    workspace_id: int, investigation_id: str, finding_id: str,
    finding_version: int | None = Query(default=None, ge=1),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db),
):
    try:
        return {"finding": FindingsConclusionsService(db).get_finding(
            workspace_id=workspace_id, investigation_id=investigation_id, finding_id=finding_id,
            finding_version=finding_version, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/findings/{finding_id}/submit")
def submit_iis_finding(
    workspace_id: int, investigation_id: str, finding_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"finding": FindingsConclusionsService(db).submit_finding(
            workspace_id=workspace_id, investigation_id=investigation_id, finding_id=finding_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/findings/{finding_id}/revisions", status_code=201)
def revise_iis_finding(
    workspace_id: int, investigation_id: str, finding_id: str, payload: dict[str, Any],
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"finding": FindingsConclusionsService(db).revise_finding(
            workspace_id=workspace_id, investigation_id=investigation_id, finding_id=finding_id,
            payload=payload, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/findings/{finding_id}/supersede", status_code=201)
def supersede_iis_finding(
    workspace_id: int, investigation_id: str, finding_id: str, payload: dict[str, Any],
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"finding": FindingsConclusionsService(db).supersede_finding(
            workspace_id=workspace_id, investigation_id=investigation_id, finding_id=finding_id,
            payload=payload, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conclusions")
def list_iis_conclusions(
    workspace_id: int, investigation_id: str,
    limit: int = Query(default=100, ge=1, le=250),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db),
):
    try:
        return {"conclusions": FindingsConclusionsService(db).list_conclusions(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=_actor_id(authorization), purpose=access_purpose, limit=limit)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conclusions", status_code=201)
def create_iis_conclusion(
    workspace_id: int, investigation_id: str, payload: dict[str, Any],
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"conclusion": FindingsConclusionsService(db).create_conclusion(
            workspace_id=workspace_id, investigation_id=investigation_id, payload=payload,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conclusions/{conclusion_id}")
def get_iis_conclusion(
    workspace_id: int, investigation_id: str, conclusion_id: str,
    conclusion_version: int | None = Query(default=None, ge=1),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db),
):
    try:
        return {"conclusion": FindingsConclusionsService(db).get_conclusion(
            workspace_id=workspace_id, investigation_id=investigation_id, conclusion_id=conclusion_id,
            conclusion_version=conclusion_version, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conclusions/{conclusion_id}/submit")
def submit_iis_conclusion(
    workspace_id: int, investigation_id: str, conclusion_id: str,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"conclusion": FindingsConclusionsService(db).submit_conclusion(
            workspace_id=workspace_id, investigation_id=investigation_id, conclusion_id=conclusion_id,
            actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conclusions/{conclusion_id}/revisions", status_code=201)
def revise_iis_conclusion(
    workspace_id: int, investigation_id: str, conclusion_id: str, payload: dict[str, Any],
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"conclusion": FindingsConclusionsService(db).revise_conclusion(
            workspace_id=workspace_id, investigation_id=investigation_id, conclusion_id=conclusion_id,
            payload=payload, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conclusions/{conclusion_id}/supersede", status_code=201)
def supersede_iis_conclusion(
    workspace_id: int, investigation_id: str, conclusion_id: str, payload: dict[str, Any],
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_MANAGE), db: Session = Depends(get_db),
):
    try:
        return {"conclusion": FindingsConclusionsService(db).supersede_conclusion(
            workspace_id=workspace_id, investigation_id=investigation_id, conclusion_id=conclusion_id,
            payload=payload, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/findings/{finding_id}/versions/{finding_version}/review")
def review_iis_finding(
    workspace_id: int, investigation_id: str, finding_id: str,
    finding_version: int = Path(..., ge=1), payload: dict[str, Any] = Body(...),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_REVIEW), db: Session = Depends(get_db),
):
    try:
        return {"review": FindingReviewService(db).review_finding(
            workspace_id=workspace_id, investigation_id=investigation_id, record_id=finding_id,
            version=finding_version, payload=payload, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conclusions/{conclusion_id}/versions/{conclusion_version}/review")
def review_iis_conclusion(
    workspace_id: int, investigation_id: str, conclusion_id: str,
    conclusion_version: int = Path(..., ge=1), payload: dict[str, Any] = Body(...),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_REVIEW), db: Session = Depends(get_db),
):
    try:
        return {"review": FindingReviewService(db).review_conclusion(
            workspace_id=workspace_id, investigation_id=investigation_id, record_id=conclusion_id,
            version=conclusion_version, payload=payload, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/findings/{finding_id}/versions/{finding_version}/decision")
def decide_iis_finding(
    workspace_id: int, investigation_id: str, finding_id: str,
    finding_version: int = Path(..., ge=1), payload: dict[str, Any] = Body(...),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_FINDING_APPROVAL_ACCESS), db: Session = Depends(get_db),
):
    try:
        return {"decision": FindingReviewService(db).decide_finding(
            workspace_id=workspace_id, investigation_id=investigation_id, record_id=finding_id,
            version=finding_version, payload=payload, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conclusions/{conclusion_id}/versions/{conclusion_version}/decision")
def decide_iis_conclusion(
    workspace_id: int, investigation_id: str, conclusion_id: str,
    conclusion_version: int = Path(..., ge=1), payload: dict[str, Any] = Body(...),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_FINDING_APPROVAL_ACCESS), db: Session = Depends(get_db),
):
    try:
        return {"decision": FindingReviewService(db).decide_conclusion(
            workspace_id=workspace_id, investigation_id=investigation_id, record_id=conclusion_id,
            version=conclusion_version, payload=payload, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/findings/{finding_id}/versions/{finding_version}/review-history")
def get_iis_finding_review_history(
    workspace_id: int, investigation_id: str, finding_id: str,
    finding_version: int = Path(..., ge=1),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db),
):
    try:
        return {"review_history": FindingReviewService(db).get_finding_review_history(
            workspace_id=workspace_id, investigation_id=investigation_id, finding_id=finding_id,
            finding_version=finding_version, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)


@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conclusions/{conclusion_id}/versions/{conclusion_version}/review-history")
def get_iis_conclusion_review_history(
    workspace_id: int, investigation_id: str, conclusion_id: str,
    conclusion_version: int = Path(..., ge=1),
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2000),
    authorization: Any = Depends(_IIS_ANALYSIS_READ), db: Session = Depends(get_db),
):
    try:
        return {"review_history": FindingReviewService(db).get_conclusion_review_history(
            workspace_id=workspace_id, investigation_id=investigation_id, conclusion_id=conclusion_id,
            conclusion_version=conclusion_version, actor_id=_actor_id(authorization), purpose=access_purpose)}
    except Exception as exc:
        db.rollback(); _raise_http(exc)
