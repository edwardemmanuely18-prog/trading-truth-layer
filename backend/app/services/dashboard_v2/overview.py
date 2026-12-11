"""Institutional Overview projection assembly.

Authorized read-only adapters supply source-owned summaries. Unconnected or
unauthorized domains remain explicitly reported with nullable source data; the
projection never infers missing metrics or substitutes zeros for unknown state.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from app.services.dashboard_v2.evidence_registry import EvidenceRegistrySourceResult
from app.services.dashboard_v2.claims_verification import ClaimsVerificationSourceResult
from dataclasses import dataclass
from typing import Any

from app.schemas.dashboard_v2 import (
    DashboardOverviewData,
    DashboardOverviewProjection,
    DashboardOverviewScope,
    DashboardOverviewSource,
)

@dataclass(frozen=True, slots=True)
class DashboardDomainSourceResult:
    """One optional domain source envelope and its validated summary."""

    source: DashboardOverviewSource
    data: Any | None


_UPSTREAM_DOMAINS = (
    "evidence_acquisition",
    "evidence_registry",
    "claim_operations_tvs",
    "trust_intelligence",
    "institutional_investigation_centre",
    "market_environment",
    "public_trust_layer",
    "administration",
)


def build_institutional_overview(
    workspace_id: int,
    *,
    evidence_acquisition_source: DashboardDomainSourceResult | None = None,
    evidence_registry_source: EvidenceRegistrySourceResult | None = None,
    claims_verification_source: ClaimsVerificationSourceResult | None = None,
    market_environment_source: DashboardDomainSourceResult | None = None,
    administration_source: DashboardDomainSourceResult | None = None,
    trust_intelligence_source: DashboardDomainSourceResult | None = None,
) -> DashboardOverviewProjection:
    """Build a source-attributed projection without inventing unavailable metrics."""
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")

    generated_at = datetime.now(timezone.utc)
    source_results = {
        "evidence_acquisition": evidence_acquisition_source,
        "evidence_registry": evidence_registry_source,
        "claim_operations_tvs": claims_verification_source,
        "trust_intelligence": trust_intelligence_source,
        "market_environment": market_environment_source,
        "administration": administration_source,
    }
    sources = []
    for domain in _UPSTREAM_DOMAINS:
        source_result = source_results.get(domain)
        if source_result is not None:
            sources.append(source_result.source)
            continue
        sources.append(
            DashboardOverviewSource(
                domain=domain,
                status="not_reported",
                observed_at=None,
                source_updated_at=None,
                retrieved_at=None,
                source_reference=None,
                limitation_code="DASHBOARD_ADAPTER_PENDING",
                limitation_message=(
                    "The Dashboard V2 source adapter is not connected. "
                    "No upstream status or records were queried."
                ),
            )
        )

    pending_domains = [domain for domain in _UPSTREAM_DOMAINS if source_results.get(domain) is None]
    limitations = [
        "Not reported does not mean zero, healthy, complete, or not applicable."
    ]
    if pending_domains:
        limitations.append(
            "Canonical source adapters remain pending for: "
            + ", ".join(pending_domains)
            + "."
        )
    if evidence_registry_source is None:
        limitations.append(
            "No Evidence Registry V2 summary was queried in this projection context."
        )
    elif evidence_registry_source.source.limitation_message:
        limitations.append(evidence_registry_source.source.limitation_message)
    if claims_verification_source is None:
        limitations.append(
            "No Claim Operations/TVS summary was queried in this projection context."
        )
    elif claims_verification_source.source.limitation_message:
        limitations.append(claims_verification_source.source.limitation_message)
    for domain in ("evidence_acquisition", "market_environment", "administration", "trust_intelligence"):
        source_result = source_results.get(domain)
        if source_result is not None and source_result.source.limitation_message:
            limitations.append(source_result.source.limitation_message)

    return DashboardOverviewProjection(
        workspace_id=workspace_id,
        projection_id=str(uuid4()),
        projection_version="1.0",
        generated_at=generated_at,
        reporting_scope=DashboardOverviewScope(workspace_id=workspace_id),
        sources=sources,
        data=DashboardOverviewData(
            trust_intelligence=(
                trust_intelligence_source.data
                if trust_intelligence_source is not None
                else None
            ),
            evidence_acquisition=(
                evidence_acquisition_source.data
                if evidence_acquisition_source is not None
                else None
            ),
            evidence_registry=(
                evidence_registry_source.data
                if evidence_registry_source is not None
                else None
            ),
            claims_verification=(
                claims_verification_source.data
                if claims_verification_source is not None
                else None
            ),
            market_environment=(
                market_environment_source.data
                if market_environment_source is not None
                else None
            ),
            administration=(
                administration_source.data
                if administration_source is not None
                else None
            ),
            institutional_posture=None,
            material_exceptions=None,
            accountable_actions=None,
        ),
        limitations=limitations,
    )
