"""Universal Evidence Contract request definitions."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .common import (
    assert_no_secret_material,
    AcquisitionPurpose,
    CONTRACT_NAME,
    CONTRACT_VERSION,
    ContractValidationError,
    MetricPolicy,
    Pillar,
    RouteSelectionMode,
    require_non_empty,
    require_utc_aware,
    utc_now,
)
from .source_environment import SourceEnvironmentScope


@dataclass(frozen=True, slots=True)
class TimeScope:
    start: datetime | None = None
    end: datetime | None = None
    as_of: datetime | None = None

    def __post_init__(self) -> None:
        for name in ("start", "end", "as_of"):
            require_utc_aware(getattr(self, name), f"time_scope.{name}")
        if self.start and self.end and self.start > self.end:
            raise ContractValidationError("time_scope.start cannot be after time_scope.end")


@dataclass(frozen=True, slots=True)
class EvidenceScope:
    """The population to which the requested evidence must apply."""

    entity_ids: tuple[str, ...] = ()
    account_ids: tuple[str, ...] = ()
    portfolio_ids: tuple[str, ...] = ()
    vehicle_ids: tuple[str, ...] = ()
    strategy_ids: tuple[str, ...] = ()
    instrument_ids: tuple[str, ...] = ()
    jurisdictions: tuple[str, ...] = ()
    currencies: tuple[str, ...] = ()
    description: str | None = None


@dataclass(frozen=True, slots=True)
class RoutePolicy:
    """Deterministic tie-breaking only; not a universal source-authority score."""

    selection_mode: RouteSelectionMode = RouteSelectionMode.ALL_ELIGIBLE
    preferred_source_ids: tuple[str, ...] = ()
    preferred_engine_order: tuple[str, ...] = ()
    max_routes_per_requirement: int | None = None
    allow_declared_capabilities: bool = False
    allow_partial_history: bool = False

    def __post_init__(self) -> None:
        if self.max_routes_per_requirement is not None and self.max_routes_per_requirement < 1:
            raise ContractValidationError("max_routes_per_requirement must be >= 1 when supplied")


@dataclass(frozen=True, slots=True)
class EvidenceRequirement:
    requirement_id: str
    pillar_refs: tuple[Pillar, ...]
    claim_family: str
    evidence_family: str
    record_types: tuple[str, ...] = ()
    required_fields: tuple[str, ...] = ()
    optional_fields: tuple[str, ...] = ()
    granularity: str | None = None
    evidence_role: str = "SUPPORTING"
    scope: EvidenceScope = field(default_factory=EvidenceScope)
    time_scope: TimeScope = field(default_factory=TimeScope)
    minimum_coverage_ratio: float = 1.0
    minimum_independent_sources: int = 1
    source_metric_policy: MetricPolicy = MetricPolicy.RAW_EVIDENCE_REQUIRED
    accepted_source_metric_keys: tuple[str, ...] = ()
    maximum_age_seconds: int | None = None
    required_authority_bases: tuple[str, ...] = ()
    independence_expectation: str | None = None
    alternatives: tuple[str, ...] = ()
    applicability_rule_ref: str | None = None
    failure_policy: str = "REPORT_LIMITATION"
    source_acquisition_required: bool = True
    proof_alternative_group_id: str | None = None
    proof_alternative_id: str | None = None
    source_profile_id: str | None = None
    source_evidence_profile_version: int | None = None
    source_schema_version: str | None = None
    source_adapter_ref: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        require_non_empty(self.requirement_id, "requirement_id")
        require_non_empty(self.claim_family, "claim_family")
        require_non_empty(self.evidence_family, "evidence_family")
        if not self.pillar_refs:
            # Source-native ingestion deliberately preserves an unfamiliar source
            # family without assigning an unsupported canonical pillar. This
            # exception is valid only for claim-independent IEC ingestion and is
            # never a semantic mapping or verification decision.
            source_native_unmapped = (
                self.claim_family == "INSTITUTIONAL_SOURCE_INGESTION"
                and self.source_acquisition_required is True
                and self.metadata.get("source_native_only") is True
                and self.metadata.get("semantic_mapping_status") == "UNMAPPED"
            )
            if not source_native_unmapped:
                raise ContractValidationError("pillar_refs must contain at least one pillar unless this is explicitly unmapped source-native ingestion")
        if not 0.0 <= self.minimum_coverage_ratio <= 1.0:
            raise ContractValidationError("minimum_coverage_ratio must be between 0 and 1")
        if self.minimum_independent_sources < 1:
            raise ContractValidationError("minimum_independent_sources must be >= 1")
        if self.maximum_age_seconds is not None and self.maximum_age_seconds < 0:
            raise ContractValidationError("maximum_age_seconds cannot be negative")
        if self.source_metric_policy in {MetricPolicy.SOURCE_METRIC_ACCEPTABLE, MetricPolicy.RAW_AND_SOURCE_METRIC} and not self.accepted_source_metric_keys:
            raise ContractValidationError(
                "accepted_source_metric_keys must be explicit when source metrics can satisfy the requirement"
            )
        if self.source_acquisition_required and Pillar.TRUST_INTELLIGENCE in self.pillar_refs:
            raise ContractValidationError(
                "IEC cannot acquire raw evidence directly for TRUST_INTELLIGENCE; "
                "that pillar consumes canonical lower-pillar states"
            )
        if bool(self.proof_alternative_group_id) != bool(self.proof_alternative_id):
            raise ContractValidationError("proof alternative group and alternative IDs must be supplied together")
        for name in ("proof_alternative_group_id", "proof_alternative_id"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ContractValidationError(f"{name} must be a non-empty string")
        source_selectors = (
            self.source_profile_id,
            self.source_evidence_profile_version,
            self.source_schema_version,
            self.source_adapter_ref,
        )
        if any(value is not None for value in source_selectors) and self.proof_alternative_id is None:
            raise ContractValidationError("source-qualified selectors require an explicit proof alternative")
        if self.proof_alternative_id is not None:
            if (
                not isinstance(self.source_profile_id, str) or not self.source_profile_id.strip()
                or isinstance(self.source_evidence_profile_version, bool)
                or not isinstance(self.source_evidence_profile_version, int)
                or self.source_evidence_profile_version < 1
                or not isinstance(self.source_schema_version, str) or not self.source_schema_version.strip()
                or not isinstance(self.source_adapter_ref, str) or not self.source_adapter_ref.strip()
            ):
                raise ContractValidationError(
                    "source-qualified requirements require profile ID, positive profile version, schema version and adapter reference"
                )


@dataclass(frozen=True, slots=True)
class EvidenceAcquisitionRequest:
    workspace_id: int
    institutional_profile_id: str
    purpose: AcquisitionPurpose
    requirements: tuple[EvidenceRequirement, ...]
    request_id: str
    idempotency_key: str
    correlation_id: str
    scope: EvidenceScope = field(default_factory=EvidenceScope)
    claim_ref: str | None = None
    requirement_profile_ref: str | None = None
    requirement_profile_version: str | None = None
    eligible_source_ids: tuple[str, ...] = ()
    authorization_scope_ref: str | None = None
    route_policy: RoutePolicy = field(default_factory=RoutePolicy)
    allow_partial_results: bool = False
    created_at: datetime = field(default_factory=utc_now)
    contract_name: str = CONTRACT_NAME
    contract_version: str = CONTRACT_VERSION
    metadata: dict[str, Any] = field(default_factory=dict)
    # Must be derived from the persisted canonical UCS ClaimScope by a server-side caller.
    # None means the canonical claim has no SOURCE_ENVIRONMENT boundary.
    source_environment_scope: SourceEnvironmentScope | None = None
    # Set only by the server-side UCS adapter after resolving the persisted claim scope.
    canonical_claim_scope_resolved: bool = False

    def __post_init__(self) -> None:
        if self.workspace_id <= 0:
            raise ContractValidationError("workspace_id must be positive")
        for name in ("institutional_profile_id", "request_id", "idempotency_key", "correlation_id"):
            require_non_empty(getattr(self, name), name)
        if not self.requirements:
            raise ContractValidationError("requirements cannot be empty")
        ids = [requirement.requirement_id for requirement in self.requirements]
        if len(ids) != len(set(ids)):
            raise ContractValidationError("requirement_id values must be unique within a request")
        if self.contract_name != CONTRACT_NAME:
            raise ContractValidationError(f"unsupported contract_name: {self.contract_name}")
        if self.contract_version != CONTRACT_VERSION:
            raise ContractValidationError(f"unsupported contract_version: {self.contract_version}")
        require_utc_aware(self.created_at, "created_at")
        assert_no_secret_material(self.metadata, field_name="evidence_request.metadata")
        if self.source_environment_scope is not None and not isinstance(self.source_environment_scope, SourceEnvironmentScope):
            raise ContractValidationError("source_environment_scope must be derived into the canonical SourceEnvironmentScope contract")
        if self.canonical_claim_scope_resolved and not self.claim_ref:
            raise ContractValidationError("canonical_claim_scope_resolved requires a canonical claim reference")
