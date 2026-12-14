"""Read-only, source-attributed Dashboard V2 Operational Health projection."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable

from app.schemas.dashboard_v2.contracts import (
    DashboardAdministrationSummary,
    DashboardClaimsVerificationOversightData,
    DashboardEvidenceAcquisitionSummary,
    DashboardEvidenceRegistrySummary,
    DashboardMarketEnvironmentSummary,
    DashboardOverviewSource,
    DashboardOperationalHealthControlPostureData,
    DashboardOperationalHealthControlPostureResponse,
    DashboardTrustIntelligenceSummary,
)
from app.services.dashboard_v2.domain_adapters import (
    read_administration_summary,
    read_evidence_acquisition_summary,
    read_market_environment_summary,
    read_trust_intelligence_summary,
)
from app.services.dashboard_v2.evidence_registry import read_evidence_registry_summary
from app.services.dashboard_v2.claims_verification import read_claims_verification_oversight_summary
from app.services.dashboard_v2.diagnostics import emit_event, timed_stage
from app.services.dashboard_v2.overview import DashboardDomainSourceResult

logger = logging.getLogger(__name__)

_SOURCE_REFERENCES = {
    "evidence_acquisition": "EVIDENCE_ACQUISITION.READ_ONLY_WORKSPACE_CONNECTION_SUMMARY",
    "evidence_registry": "EVIDENCE_REGISTRY_V2.WORKSPACE_SUMMARY",
    "claim_operations_tvs": "UCS_V2.CURRENT_LOGICAL_CLAIM_OVERSIGHT_SUMMARY",
    "market_environment": "MARKET_ENVIRONMENT.WORKSPACE_ACQUISITION_SUMMARY",
    "trust_intelligence": "TRUST_INTELLIGENCE_V2.INSTITUTIONAL_DOMAIN_AND_WORKSPACE_TEMPORAL_MONITORING",
    "administration": "ADMINISTRATION_V2.DATA_GOVERNANCE_AND_SETTINGS_OVERVIEW",
}


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _unavailable_result(domain: str, error: Exception) -> DashboardDomainSourceResult:
    logger.exception(
        "Dashboard Operational Health source adapter failed",
        extra={"source_domain": domain, "error_class": type(error).__name__},
    )
    return DashboardDomainSourceResult(
        source=DashboardOverviewSource(
            domain=domain,
            status="unavailable",
            observed_at=None,
            source_updated_at=None,
            retrieved_at=_now_utc(),
            source_reference=_SOURCE_REFERENCES[domain],
            limitation_code=f"{domain.upper()}_READ_FAILED",
            limitation_message=(
                "The owning source could not provide a valid Operational Health summary. "
                "No source metrics are reported."
            ),
        ),
        data=None,
    )


def _read_source(domain: str, reader: Callable[[], Any]) -> Any:
    """Isolate unexpected source failures so one domain cannot blank the page."""
    try:
        with timed_stage(f"operational_health.source.{domain}"):
            result = reader()
        source = getattr(result, "source", None)
        if not isinstance(source, DashboardOverviewSource):
            raise TypeError("Source adapter did not return a DashboardOverviewSource envelope.")
        emit_event(
            f"operational_health.source.{domain}",
            "source_result",
            source_status=source.status,
            limitation_code=source.limitation_code,
        )
        return result
    except Exception as exc:
        return _unavailable_result(domain, exc)


def read_operational_health_control_posture(
    workspace_id: int,
    *,
    db: Any,
    workspace_access: Any,
    ucs: Any,
) -> DashboardOperationalHealthControlPostureResponse:
    """Assemble source-owned operational signals inside the verified workspace RLS context.

    The page intentionally retrieves IIS case/action oversight through the
    existing separate purpose-bound IIS endpoint. Dashboard does not create,
    edit, apply, or bypass an IIS access purpose. The browser adds the IIS
    source envelope only after reusing an already-applied workspace purpose.
    """
    evidence_acquisition = _read_source(
        "evidence_acquisition",
        lambda: read_evidence_acquisition_summary(
            workspace_id, db=db, workspace_access=workspace_access
        ),
    )
    evidence_registry = _read_source(
        "evidence_registry",
        lambda: read_evidence_registry_summary(
            workspace_id, db=db, workspace_access=workspace_access
        ),
    )
    claims_verification = _read_source(
        "claim_operations_tvs",
        lambda: read_claims_verification_oversight_summary(
            workspace_id, db=db, workspace_access=workspace_access
        ),
    )
    market_environment = _read_source(
        "market_environment",
        lambda: read_market_environment_summary(
            workspace_id, db=db, workspace_access=workspace_access
        ),
    )
    trust_intelligence = _read_source(
        "trust_intelligence",
        lambda: read_trust_intelligence_summary(
            workspace_id, db=db, workspace_access=workspace_access, ucs=ucs
        ),
    )
    administration = _read_source(
        "administration",
        lambda: read_administration_summary(
            workspace_id, db=db, workspace_access=workspace_access
        ),
    )

    source_results = [
        evidence_acquisition,
        evidence_registry,
        claims_verification,
        market_environment,
        trust_intelligence,
        administration,
    ]
    sources = [result.source for result in source_results]
    limitations = [
        f"{source.domain}: {source.limitation_message}"
        for source in sources
        if source.limitation_message
    ]
    limitations.extend([
        "No composite operational health score, severity score, or cross-domain pass/fail state is calculated.",
        "Trust Intelligence and claim verification remain source-owned assessment domains; their states are not operational health indicators.",
        "IIS investigation and action counts are retrieved separately and remain limited to the authenticated principal's authorized case portfolio and applied access purpose.",
    ])

    return DashboardOperationalHealthControlPostureResponse(
        sources=sources,
        data=DashboardOperationalHealthControlPostureData(
            workspace_id=workspace_id,
            generated_at=_now_utc(),
            evidence_acquisition=(
                evidence_acquisition.data
                if isinstance(evidence_acquisition.data, DashboardEvidenceAcquisitionSummary)
                else None
            ),
            evidence_registry=(
                evidence_registry.data
                if isinstance(evidence_registry.data, DashboardEvidenceRegistrySummary)
                else None
            ),
            claims_verification=(
                claims_verification.data
                if isinstance(claims_verification.data, DashboardClaimsVerificationOversightData)
                else None
            ),
            market_environment=(
                market_environment.data
                if isinstance(market_environment.data, DashboardMarketEnvironmentSummary)
                else None
            ),
            trust_intelligence=(
                trust_intelligence.data
                if isinstance(trust_intelligence.data, DashboardTrustIntelligenceSummary)
                else None
            ),
            administration=(
                administration.data
                if isinstance(administration.data, DashboardAdministrationSummary)
                else None
            ),
            limitations=limitations,
        ),
    )
