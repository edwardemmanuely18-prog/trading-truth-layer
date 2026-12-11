"""Read-only, authorization-aware adapter for the canonical Evidence Registry V2."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import require_v2_domain_access
from app.api.evidence_registry_entitlement import require_registry_core_access
from app.schemas.dashboard_v2 import DashboardEvidenceRegistrySummary, DashboardOverviewSource
from app.services.evidence_registry_v2_service import get_v2_evidence_registry_summary
from app.services.dashboard_v2.diagnostics import emit_event, timed_stage

logger = logging.getLogger(__name__)
_SOURCE_REFERENCE = "EVIDENCE_REGISTRY_V2.WORKSPACE_SUMMARY"


@dataclass(frozen=True, slots=True)
class EvidenceRegistrySourceResult:
    source: DashboardOverviewSource
    data: DashboardEvidenceRegistrySummary | None


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _result(
    *,
    status: str,
    limitation_code: str | None = None,
    limitation_message: str | None = None,
    data: DashboardEvidenceRegistrySummary | None = None,
    retrieved_at: datetime | None = None,
) -> EvidenceRegistrySourceResult:
    return EvidenceRegistrySourceResult(
        source=DashboardOverviewSource(
            domain="evidence_registry",
            status=status,
            observed_at=None,
            source_updated_at=None,
            retrieved_at=retrieved_at,
            source_reference=_SOURCE_REFERENCE,
            limitation_code=limitation_code,
            limitation_message=limitation_message,
        ),
        data=data,
    )


def read_evidence_registry_summary(
    workspace_id: int,
    *,
    db: Session,
    workspace_access: Any,
) -> EvidenceRegistrySourceResult:
    """Read the existing summary only after source-domain and core entitlement checks.

    The caller must run inside ``with_workspace_rls_context``. The canonical
    persistence singleton opens its own SessionLocal session; the verified
    workspace RLS ContextVar is inherited by that session for this call only.
    """
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")

    # Reuse the existing Authorization V2 domain guard. A source-level denial
    # suppresses only this source; it does not block the executive projection.
    try:
        with timed_stage("evidence.authorization.domain"):
            require_v2_domain_access("evidence_registry", "read_only")(workspace_access)
    except HTTPException as exc:
        if exc.status_code == 403:
            return _result(
                status="not_authorized",
                limitation_code="EVIDENCE_REGISTRY_DOMAIN_ACCESS_DENIED",
                limitation_message=(
                    "The authenticated workspace principal lacks read-only Evidence Registry V2 domain access. "
                    "No Registry summary was queried."
                ),
            )
        raise

    # Preserve the Registry's canonical core entitlement and exact resource-map
    # checks. A missing/denied grant is represented as source-level non-access.
    try:
        with timed_stage("evidence.authorization.core_entitlement"):
            require_registry_core_access(workspace_id=workspace_id, db=db)
    except HTTPException as exc:
        if exc.status_code == 403:
            return _result(
                status="not_authorized",
                limitation_code="EVIDENCE_REGISTRY_CORE_ACCESS_DENIED",
                limitation_message=(
                    "The workspace does not have the required Evidence Registry V2 core access. "
                    "No Registry summary was queried."
                ),
            )
        if exc.status_code == 503:
            return _result(
                status="unavailable",
                limitation_code="EVIDENCE_REGISTRY_ENTITLEMENT_CONTROL_UNAVAILABLE",
                limitation_message=(
                    "The Evidence Registry core-entitlement control is not currently verifiable. "
                    "No Registry summary was queried."
                ),
            )
        raise

    try:
        with timed_stage("evidence.summary.query"):
            raw = get_v2_evidence_registry_summary(workspace_id)
    except SQLAlchemyError as exc:
        emit_event("evidence.summary.query", "failed", error_class=type(exc).__name__, limitation_code="EVIDENCE_REGISTRY_READ_FAILED")
        return _result(
            status="unavailable",
            limitation_code="EVIDENCE_REGISTRY_READ_FAILED",
            limitation_message=(
                "The canonical Evidence Registry V2 summary query failed. "
                "No evidence metrics are reported."
            ),
            retrieved_at=_now_utc(),
        )

    if (
        not isinstance(raw, Mapping)
        or type(raw.get("workspace_id")) is not int
        or raw.get("workspace_id") != workspace_id
    ):
        logger.warning("Dashboard V2 rejected a Registry summary with an invalid workspace identity.")
        return _result(
            status="unavailable",
            limitation_code="EVIDENCE_REGISTRY_SUMMARY_SCOPE_MISMATCH",
            limitation_message=(
                "The canonical Evidence Registry summary did not confirm the requested workspace scope. "
                "No evidence metrics are reported."
            ),
            retrieved_at=_now_utc(),
        )

    try:
        with timed_stage("evidence.summary.contract_validation"):
            data = DashboardEvidenceRegistrySummary.model_validate(
                {
                    "total_records": raw.get("total_records"),
                    "lifecycle_counts": raw.get("lifecycle_counts"),
                    "provider_counts": raw.get("provider_counts"),
                    "evidence_type_counts": raw.get("evidence_type_counts"),
                }
            )
    except ValidationError as exc:
        emit_event("evidence.summary.contract_validation", "failed", error_class=type(exc).__name__, limitation_code="EVIDENCE_REGISTRY_SUMMARY_CONTRACT_INVALID")
        return _result(
            status="unavailable",
            limitation_code="EVIDENCE_REGISTRY_SUMMARY_CONTRACT_INVALID",
            limitation_message=(
                "The canonical Evidence Registry summary did not satisfy the Dashboard's typed count contract. "
                "No evidence metrics are reported."
            ),
            retrieved_at=_now_utc(),
        )

    return _result(
        status="available",
        data=data,
        retrieved_at=_now_utc(),
    )
