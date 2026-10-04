from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .enums import (
    AcquisitionEngine,
    BindingRole,
    BindingState,
    CapabilityState,
    PSCState,
    ProvenanceStatus,
    SourceAuthorityBasis,
    SourceLifecycleActorType,
    SourceRole,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True, slots=True)
class SourceIdentity:
    provider_id: str
    provider_name: str
    vendor: str
    system_name: str
    environment: str
    source_type: str = "PROVIDER_BACKED"
    external_source_reference: str | None = None
    provider_version: str | None = None
    schema_identity: str | None = None


@dataclass(frozen=True, slots=True)
class ScopeDefinition:
    entity_ids: tuple[str, ...] = ()
    account_ids: tuple[str, ...] = ()
    portfolio_ids: tuple[str, ...] = ()
    strategy_ids: tuple[str, ...] = ()
    vehicle_ids: tuple[str, ...] = ()
    instrument_ids: tuple[str, ...] = ()
    symbols: tuple[str, ...] = ()
    asset_classes: tuple[str, ...] = ()
    currencies: tuple[str, ...] = ()
    jurisdictions: tuple[str, ...] = ()
    period_start: datetime | None = None
    period_end: datetime | None = None
    population_description: str | None = None
    ongoing: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "entity_ids": list(self.entity_ids),
            "account_ids": list(self.account_ids),
            "portfolio_ids": list(self.portfolio_ids),
            "strategy_ids": list(self.strategy_ids),
            "vehicle_ids": list(self.vehicle_ids),
            "instrument_ids": list(self.instrument_ids),
            "symbols": list(self.symbols),
            "asset_classes": list(self.asset_classes),
            "currencies": list(self.currencies),
            "jurisdictions": list(self.jurisdictions),
            "period_start": self.period_start.isoformat() if self.period_start else None,
            "period_end": self.period_end.isoformat() if self.period_end else None,
            "population_description": self.population_description,
            "ongoing": self.ongoing,
        }


@dataclass(frozen=True, slots=True)
class RepresentationContext:
    subject_type: str | None = None
    subject_ids: tuple[str, ...] = ()
    account_ids: tuple[str, ...] = ()
    portfolio_ids: tuple[str, ...] = ()
    strategy_ids: tuple[str, ...] = ()
    vehicle_ids: tuple[str, ...] = ()
    representation_notes: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "subject_type": self.subject_type,
            "subject_ids": list(self.subject_ids),
            "account_ids": list(self.account_ids),
            "portfolio_ids": list(self.portfolio_ids),
            "strategy_ids": list(self.strategy_ids),
            "vehicle_ids": list(self.vehicle_ids),
            "representation_notes": self.representation_notes,
        }


@dataclass(frozen=True, slots=True)
class AuthorityPosture:
    basis: SourceAuthorityBasis = SourceAuthorityBasis.UNKNOWN
    authority_status: ProvenanceStatus = ProvenanceStatus.UNESTABLISHED
    source_control: str | None = None
    independence: str | None = None
    dependency: str | None = None
    declared_by: str | None = None
    notes: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "basis": self.basis.value,
            "authority_status": self.authority_status.value,
            "source_control": self.source_control,
            "independence": self.independence,
            "dependency": self.dependency,
            "declared_by": self.declared_by,
            "notes": self.notes,
        }


@dataclass(frozen=True, slots=True)
class SourceProvenance:
    status: ProvenanceStatus = ProvenanceStatus.UNESTABLISHED
    acquisition_engines: tuple[AcquisitionEngine, ...] = ()
    acquisition_methods: tuple[str, ...] = ()
    source_reference: str | None = None
    connection_reference: str | None = None
    raw_source_reference: str | None = None
    provider_controlled: bool = False
    observed_at: datetime | None = None
    notes: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "acquisition_engines": [x.value for x in self.acquisition_engines],
            "acquisition_methods": list(self.acquisition_methods),
            "source_reference": self.source_reference,
            "connection_reference": self.connection_reference,
            "raw_source_reference": self.raw_source_reference,
            "provider_controlled": self.provider_controlled,
            "observed_at": self.observed_at.isoformat() if self.observed_at else None,
            "notes": self.notes,
        }


@dataclass(frozen=True, slots=True)
class HealthSnapshot:
    state: str = "UNKNOWN"
    observed_at: datetime = field(default_factory=utcnow)
    last_successful_acquisition_at: datetime | None = None
    degradation_reason: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "observed_at": self.observed_at.isoformat(),
            "last_successful_acquisition_at": (
                self.last_successful_acquisition_at.isoformat()
                if self.last_successful_acquisition_at else None
            ),
            "degradation_reason": self.degradation_reason,
            "details": dict(self.details),
        }


@dataclass(frozen=True, slots=True)
class ProviderSourceContext:
    psc_id: str
    workspace_id: int
    source_key: str
    source_identity: SourceIdentity
    source_role: SourceRole
    scope: ScopeDefinition = field(default_factory=ScopeDefinition)
    representation: RepresentationContext = field(default_factory=RepresentationContext)
    authority: AuthorityPosture = field(default_factory=AuthorityPosture)
    provenance: SourceProvenance = field(default_factory=SourceProvenance)
    state: PSCState = PSCState.DRAFT
    current_version: int = 1
    health: HealthSnapshot = field(default_factory=HealthSnapshot)
    created_by: str | None = None
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)
    revoked_at: datetime | None = None
    archived_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ProviderSourceConnectionBinding:
    binding_id: str
    workspace_id: int
    psc_id: str
    provider_connection_id: str
    role: BindingRole = BindingRole.PRIMARY
    state: BindingState = BindingState.ACTIVE
    credential_reference: str | None = None
    effective_from: datetime = field(default_factory=utcnow)
    effective_to: datetime | None = None
    authorization: dict[str, Any] = field(default_factory=dict)
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderCapability:
    capability_key: str
    workspace_id: int
    psc_id: str
    evidence_domain: str
    record_types: tuple[str, ...] = ()
    fields: tuple[str, ...] = ()
    acquisition_engines: tuple[AcquisitionEngine, ...] = ()
    supported_operations: tuple[str, ...] = ()
    historical_coverage: dict[str, Any] = field(default_factory=dict)
    state: CapabilityState = CapabilityState.NOT_REQUESTED
    discovered_at: datetime | None = None
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    evidence_basis: str | None = None
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderEvidenceProfile:
    profile_id: str
    workspace_id: int
    psc_id: str
    report_family: str
    version: int
    source_format: str | None = None
    expected_fields: tuple[str, ...] = ()
    native_identifiers: tuple[str, ...] = ()
    schema_identity: str | None = None
    fingerprints: dict[str, Any] = field(default_factory=dict)
    coverage_rules: dict[str, Any] = field(default_factory=dict)
    acquisition_methods: tuple[str, ...] = ()
    active: bool = True
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)


@dataclass(frozen=True, slots=True)
class PSCEvent:
    event_id: str
    workspace_id: int
    psc_id: str
    event_type: str
    old_state: PSCState | None
    new_state: PSCState | None
    before_hash: str | None
    after_hash: str | None
    actor_type: SourceLifecycleActorType
    actor_id: str | None
    reason: str | None
    metadata: dict[str, Any] = field(default_factory=dict)
    occurred_at: datetime = field(default_factory=utcnow)


__all__ = [
    "SourceIdentity",
    "ScopeDefinition",
    "RepresentationContext",
    "AuthorityPosture",
    "SourceProvenance",
    "HealthSnapshot",
    "ProviderSourceContext",
    "ProviderSourceConnectionBinding",
    "ProviderCapability",
    "ProviderEvidenceProfile",
    "PSCEvent",
    "utcnow",
]
