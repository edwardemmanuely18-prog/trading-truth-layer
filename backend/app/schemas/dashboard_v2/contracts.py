"""Typed, source-attributed response contracts for Dashboard V2 projections.

The initial foundation intentionally carries no fabricated operational metrics.
Source-domain adapters will populate the optional sections in later batches.
"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field


DashboardUpstreamDomain = Literal[
    "evidence_acquisition",
    "evidence_registry",
    "claim_operations_tvs",
    "trust_intelligence",
    "institutional_investigation_centre",
    "market_environment",
    "public_trust_layer",
    "administration",
]

DashboardSourceStatus = Literal[
    "available",
    "partial",
    "stale",
    "unavailable",
    "not_authorized",
    "not_reported",
    "not_applicable",
]


class DashboardOverviewScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope_kind: Literal["workspace"] = "workspace"
    workspace_id: int = Field(gt=0)


class DashboardOverviewSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: DashboardUpstreamDomain
    status: DashboardSourceStatus
    observed_at: datetime | None = None
    source_updated_at: datetime | None = None
    retrieved_at: datetime | None = None
    source_reference: str | None = None
    limitation_code: str | None = None
    limitation_message: str | None = None


NonNegativeCount = Annotated[int, Field(strict=True, ge=0)]


class DashboardEvidenceRegistrySummary(BaseModel):
    """Workspace-scoped aggregates returned by the canonical Evidence Registry V2."""
    model_config = ConfigDict(extra="forbid", strict=True)

    total_records: NonNegativeCount
    lifecycle_counts: dict[str, NonNegativeCount]
    provider_counts: dict[str, NonNegativeCount]
    evidence_type_counts: dict[str, NonNegativeCount]


class DashboardEvidenceAcquisitionEngineSummary(BaseModel):
    """Engine-level provider-definition and workspace connection counts."""
    model_config = ConfigDict(extra="forbid", strict=True)

    provider_definitions: NonNegativeCount
    eligible_validated_adapters: NonNegativeCount | None = None
    configured_connections: NonNegativeCount
    connected_connections: NonNegativeCount
    healthy_connections: NonNegativeCount
    verified_connections: NonNegativeCount


class DashboardEvidenceAcquisitionSummary(BaseModel):
    """Separate application-runtime provider definitions from workspace connections."""
    model_config = ConfigDict(extra="forbid", strict=True)

    provider_definitions: NonNegativeCount
    provider_catalogue_scope: Literal["application_runtime"]
    eligible_validated_adapters: NonNegativeCount | None = None
    configured_connections: NonNegativeCount
    connected_connections: NonNegativeCount
    healthy_connections: NonNegativeCount
    verified_connections: NonNegativeCount
    latest_connection_record_updated_at: datetime | None = None
    by_engine: dict[str, DashboardEvidenceAcquisitionEngineSummary]


class DashboardMarketEnvironmentSummary(BaseModel):
    """Workspace-scoped Market Environment acquisition-run counts only."""
    model_config = ConfigDict(extra="forbid", strict=True)

    total_runs: NonNegativeCount
    succeeded_runs: NonNegativeCount
    failed_runs: NonNegativeCount
    pending_runs: NonNegativeCount
    running_runs: NonNegativeCount
    cancelled_runs: NonNegativeCount
    last_success_at: datetime | None = None


class DashboardDataGovernanceSummary(BaseModel):
    """Workspace classification coverage and retention-policy register counts."""
    model_config = ConfigDict(extra="forbid", strict=True)

    eligible_record_families: NonNegativeCount
    classified_record_families: NonNegativeCount
    unclassified_record_families: NonNegativeCount
    coverage_percentage: Annotated[float, Field(strict=True, ge=0, le=100)]
    is_complete: bool
    stored_assignments: NonNegativeCount
    assignments_outside_effective_window: NonNegativeCount
    assignments_without_active_catalogue_entry: NonNegativeCount
    retention_policy_count: NonNegativeCount
    retention_policy_status_counts: dict[str, NonNegativeCount]


class DashboardTrustIntelligenceState(BaseModel):
    """Allowlisted canonical TI state labels; Dashboard does not calculate trust."""
    model_config = ConfigDict(extra="forbid")

    current: str | None = None
    historical: str | None = None
    confidence: str | None = None
    readiness: str | None = None
    stability: str | None = None
    trend: str | None = None
    state_id: str | None = None


class DashboardTrustIntelligencePillarState(BaseModel):
    """Selected source-owned state labels for one canonical TI pillar."""
    model_config = ConfigDict(extra="forbid")

    label: str
    current: str | None = None
    confidence: str | None = None
    readiness: str | None = None
    stability: str | None = None
    trend: str | None = None
    verification_state: str | None = None
    verification_band: str | None = None


class DashboardTrustIntelligenceSummary(BaseModel):
    """Workspace TI state, pillar labels and temporal status copied from TI V2."""
    model_config = ConfigDict(extra="forbid")

    state: DashboardTrustIntelligenceState
    pillar_states: dict[str, DashboardTrustIntelligencePillarState]
    temporal_status: str | None = None
    temporal_determination_state: str | None = None
    temporal_owner: str | None = None
    temporal_limitation: str | None = None
    canonical_generated_at: datetime | None = None


class DashboardAdministrationSettingsSummary(BaseModel):
    """Read-visible workspace Settings configuration; excludes raw preferences and audit rows."""
    model_config = ConfigDict(extra="forbid", strict=True)

    workspace_identity_configuration: str | None = None
    regional_reporting_configuration: str | None = None
    institutional_profile_configuration: str | None = None
    notifications_configuration: str | None = None
    data_governance_implementation_status: str | None = None
    workspace_lifecycle_implementation_status: str | None = None
    institutional_profile_readable: bool
    settings_audit_readable: bool
    last_settings_change_at: datetime | None = None


class DashboardAdministrationSummary(BaseModel):
    """Partial Administration coverage; only authorized subdomains are populated."""
    model_config = ConfigDict(extra="forbid", strict=True)

    data_governance: DashboardDataGovernanceSummary | None = None
    settings: DashboardAdministrationSettingsSummary | None = None


class DashboardTVSVerificationProjection(BaseModel):
    """Allowlisted values copied from one persisted canonical TVS summary."""

    model_config = ConfigDict(extra="forbid")

    available: bool | None = None
    version: str | None = None
    verification_score: int | float | None = None
    verification_maximum: int | float | None = None
    assessed_verification_score: int | float | None = None
    assessed_verification_maximum: int | float | None = None
    score_basis: str | None = None
    verification_band: str | None = None
    verification_state: str | None = None
    evidence_score: int | float | None = None
    integrity_score: int | float | None = None
    governance_score: int | float | None = None
    transparency_score: int | float | None = None
    stability_score: int | float | None = None
    network_score: int | float | None = None
    review_score: int | float | None = None
    dispute_score: int | float | None = None
    evidence_maximum: int | float | None = None
    integrity_maximum: int | float | None = None
    governance_maximum: int | float | None = None
    transparency_maximum: int | float | None = None
    stability_maximum: int | float | None = None
    network_maximum: int | float | None = None
    review_maximum: int | float | None = None
    dispute_maximum: int | float | None = None
    component_states: dict[str, str] | None = None
    component_details: dict[str, dict[str, Any]] | None = None
    certificate_id: str | None = None
    notes: list[str] | None = None
    limitations: list[str] | None = None
    registry_generated_at: str | None = None
    generated_at: str | None = None


class DashboardClaimPortfolioItem(BaseModel):
    """One current logical UCS claim version and its exact snapshot reference."""

    model_config = ConfigDict(extra="forbid")

    claim_id: int = Field(strict=True, gt=0)
    claim_number: int = Field(strict=True, gt=0)
    claim_type: str
    name: str
    version_number: int = Field(strict=True, ge=1)
    root_claim_id: int | None = None
    parent_claim_id: int | None = None
    version_relationship: str
    lifecycle: str
    visibility: str
    snapshot_status: Literal["available", "no_current_hash_match", "unavailable"]
    snapshot_reference: str | None = None
    snapshot_generated_at: datetime | None = None
    verification: DashboardTVSVerificationProjection | None = None


class DashboardClaimsVerificationSummary(BaseModel):
    """Workspace-scoped current-version counts and a bounded claim portfolio."""

    model_config = ConfigDict(extra="forbid", strict=True)

    total_logical_claims: NonNegativeCount
    lifecycle_counts: dict[str, NonNegativeCount]
    claims: list[DashboardClaimPortfolioItem]
    page_limit: NonNegativeCount
    has_more: bool
    snapshot_projection_status: Literal["available", "unavailable", "not_required"] = "available"


class DashboardClaimsVerificationOversightData(BaseModel):
    """Workspace-wide claim portfolio aggregates for institutional oversight.

    Snapshot counts refer only to the canonical latest-revision, source-hash-current
    projection. They do not imply that no historical or legacy snapshot exists.
    TVS values and distributions are copied from persisted projections only.
    The dashboard contract deliberately excludes claim records and record pagination;
    detailed claim inventory remains in the owning Claim Operations domain.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    total_logical_claims: NonNegativeCount
    lifecycle_counts: dict[str, NonNegativeCount]
    claim_type_counts: dict[str, NonNegativeCount]
    current_hash_matched_snapshot_count: NonNegativeCount | None = None
    no_current_hash_matched_snapshot_count: NonNegativeCount | None = None
    snapshot_revision_status_counts: dict[str, NonNegativeCount] | None = None
    no_immutable_revision_count: NonNegativeCount | None = None
    latest_revision_hash_mismatch_count: NonNegativeCount | None = None
    canonical_claim_hash_unavailable_count: NonNegativeCount | None = None
    current_claim_hash_missing_count: NonNegativeCount | None = None
    legacy_snapshot_reference_count: NonNegativeCount | None = None
    tvs_available_count: NonNegativeCount | None = None
    verification_state_counts: dict[str, NonNegativeCount] | None = None
    verification_band_counts: dict[str, NonNegativeCount] | None = None
    snapshot_projection_status: Literal["available", "unavailable", "not_required"] = "available"


class DashboardClaimsVerificationOversightResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: DashboardOverviewSource
    data: DashboardClaimsVerificationOversightData | None


class DashboardOverviewData(BaseModel):
    """Sections stay null until their canonical source adapters are connected.

    Null is intentionally different from an empty list: it does not assert that
    the source was queried and confirmed zero exceptions or actions.
    """
    model_config = ConfigDict(extra="forbid")

    trust_intelligence: DashboardTrustIntelligenceSummary | None = None
    evidence_acquisition: DashboardEvidenceAcquisitionSummary | None = None
    evidence_registry: DashboardEvidenceRegistrySummary | None = None
    claims_verification: DashboardClaimsVerificationSummary | None = None
    market_environment: DashboardMarketEnvironmentSummary | None = None
    administration: DashboardAdministrationSummary | None = None
    institutional_posture: list[dict] | None = None
    material_exceptions: list[dict] | None = None
    accountable_actions: list[dict] | None = None


class DashboardOverviewProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: int = Field(gt=0)
    projection_id: str = Field(min_length=1)
    projection_version: Literal["1.0"] = "1.0"
    generated_at: datetime
    reporting_scope: DashboardOverviewScope
    sources: list[DashboardOverviewSource]
    data: DashboardOverviewData
    limitations: list[str]