"""Human-authenticated IEC general acquisition HTTP route.

The provider acquisition business operation lives in the shared application
use case. This route contributes only the existing human route-policy,
Authorization V2 and human workspace RLS boundaries.
"""
# Policy and orchestration invariants now live in the shared use case:
# ensure_acquisition_adapter_access(..., adapter_key="institutional-https-json-v1"),
# _select_source_grant(...), and _require_runtime_scope(...). Keep this adapter's
# human route policy, capability, entitlement and RLS boundary unchanged.
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.workspace_rls_scope import with_workspace_rls_context
from app.api.deps import get_db
from app.api.route_policy_dependencies import require_route_policy
from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_capability,
    require_v2_capability_and_optional_entitlement,
    require_v2_optional_mapped_entitlement,
)
from app.services.authorization_v2.capabilities import EVIDENCE_ACQUISITION_MANAGE
from app.services.api_clients_v2.provider_dispatch_reconciliation import (
    ProviderDispatchReconciliationError,
    ProviderDispatchReconciliationNotFound,
    reconcile_provider_dispatch_attempt,
)
from app.services.institutional_evidence_connectivity.general_acquisition_use_case import (
    GeneralSourceAcquisitionBody,
    GeneralSourceAcquisitionResponse,
    _is_new_source_metric_registry_receipt,  # Backward-compatible export for existing tests/callers.
    _is_local_loopback_operator_request,
    _is_exact_local_sample_source,
    _is_local_test_http_source,
    _log_transport_policy_rejection,
    _require_runtime_scope,
    _scope_from_grant,
    _select_source_grant,
    _stable_ids,
    execute_general_institutional_source_evidence,
    validate_general_acquisition_activation,
)
from app.services.institutional_evidence_connectivity.general_acquisition_policy import (
    approved_general_mapping_binding_for,
)

router = APIRouter(tags=["Institutional Evidence Connectivity — General Acquisition"])

_IEC_STANDARD_SUBMISSION = require_v2_optional_mapped_entitlement(
    "feature.iec.standard_submission",
    "operation",
    "iec.general_acquisition.submit",
)


class ProviderDispatchReconciliationRequest(BaseModel):
    """Human-reviewed evidence needed to resolve one uncertain provider attempt."""

    model_config = ConfigDict(extra="forbid")

    outcome: Literal["confirmed_sent", "confirmed_not_sent"]
    evidence_reference: str = Field(min_length=8, max_length=128)
    reason: str = Field(min_length=1, max_length=2000)
    provider_sent_at: datetime | None = None
    provider_status_code: int | None = Field(default=None, ge=100, le=599)


@router.post(
    "/profiles/{profile_id}/institutional-sources/{system_connection_id}/general-acquisitions",
    response_model=GeneralSourceAcquisitionResponse,
    summary="Acquire institutional source evidence and metrics into the canonical Evidence Registry",
)
@with_workspace_rls_context
def acquire_general_institutional_source_evidence(
    workspace_id: int,
    profile_id: str,
    system_connection_id: str,
    body: GeneralSourceAcquisitionBody,
    request: Request,
    route_access: Any = Depends(require_route_policy("iec.general_acquisition")),
    capability_access: Any = Depends(require_v2_capability_and_optional_entitlement(
        EVIDENCE_ACQUISITION_MANAGE,
        "feature.evidence.acquisition.engine.iec",
    )),
    commercial_access: Any = Depends(_IEC_STANDARD_SUBMISSION),
    db: Session = Depends(get_db),
) -> GeneralSourceAcquisitionResponse:
    """Preserve the existing human route while delegating to the shared use case."""
    return execute_general_institutional_source_evidence(
        workspace_id=workspace_id,
        profile_id=profile_id,
        system_connection_id=system_connection_id,
        body=body,
        request=request,
        db=db,
        api_client_id=None,
    )


@router.post(
    "/dispatch-attempts/{dispatch_attempt_id}/reconcile",
    summary="Reconcile one uncertain provider dispatch using reviewed evidence",
)
@with_workspace_rls_context
def reconcile_uncertain_provider_dispatch(
    workspace_id: int,
    dispatch_attempt_id: str,
    payload: ProviderDispatchReconciliationRequest,
    route_access: V2WorkspaceAuthorization = Depends(
        require_route_policy("iec.provider_dispatch.reconcile")
    ),
    capability_access: V2WorkspaceAuthorization = Depends(
        require_v2_capability(EVIDENCE_ACQUISITION_MANAGE)
    ),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Resolve an uncertain attempt without ever replaying its provider request."""
    if route_access.user_id != capability_access.user_id or route_access.workspace_id != workspace_id:
        raise HTTPException(status_code=403, detail={"code": "provider_dispatch_reconciliation_actor_scope_mismatch"})
    try:
        return reconcile_provider_dispatch_attempt(
            db,
            workspace_id=workspace_id,
            dispatch_attempt_id=dispatch_attempt_id,
            actor_user_id=capability_access.user_id,
            outcome=payload.outcome,
            evidence_reference=payload.evidence_reference,
            reason=payload.reason,
            provider_sent_at=payload.provider_sent_at,
            provider_status_code=payload.provider_status_code,
        )
    except ProviderDispatchReconciliationNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    except ProviderDispatchReconciliationError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code}) from exc


__all__ = [
    "GeneralSourceAcquisitionBody",
    "GeneralSourceAcquisitionResponse",
    "_is_new_source_metric_registry_receipt",
    "ProviderDispatchReconciliationRequest",
    "reconcile_uncertain_provider_dispatch",
    "router",
    "validate_general_acquisition_activation",
]
