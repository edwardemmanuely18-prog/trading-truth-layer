from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..models.enums import (
    PSCState,
    SourceAuthorityBasis,
    SourceLifecycleActorType,
    SourceRole,
)


class ScopeDefinitionSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_ids: list[str] = Field(default_factory=list)
    account_ids: list[str] = Field(default_factory=list)
    portfolio_ids: list[str] = Field(default_factory=list)
    strategy_ids: list[str] = Field(default_factory=list)
    vehicle_ids: list[str] = Field(default_factory=list)
    instrument_ids: list[str] = Field(default_factory=list)
    symbols: list[str] = Field(default_factory=list)
    asset_classes: list[str] = Field(default_factory=list)
    currencies: list[str] = Field(default_factory=list)
    jurisdictions: list[str] = Field(default_factory=list)
    period_start: datetime | None = None
    period_end: datetime | None = None
    population_description: str | None = None
    ongoing: bool = False


class RepresentationContextSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_type: str | None = None
    subject_ids: list[str] = Field(default_factory=list)
    account_ids: list[str] = Field(default_factory=list)
    portfolio_ids: list[str] = Field(default_factory=list)
    strategy_ids: list[str] = Field(default_factory=list)
    vehicle_ids: list[str] = Field(default_factory=list)
    representation_notes: str | None = None


class AuthorityPostureSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    basis: SourceAuthorityBasis = SourceAuthorityBasis.UNKNOWN
    authority_status: str = "UNESTABLISHED"
    source_control: str | None = None
    independence: str | None = None
    dependency: str | None = None
    declared_by: str | None = None
    notes: str | None = None


class SourceIdentitySchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str = Field(min_length=1, max_length=128)
    provider_name: str = Field(min_length=1, max_length=255)
    vendor: str = Field(min_length=1, max_length=255)
    system_name: str = Field(min_length=1, max_length=255)
    environment: str = Field(min_length=1, max_length=64)
    source_type: str = "PROVIDER_BACKED"
    external_source_reference: str | None = None
    provider_version: str | None = None
    schema_identity: str | None = None


class CreatePSCRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_connection_id: str | None = None
    source_identity: SourceIdentitySchema
    source_role: SourceRole
    scope: ScopeDefinitionSchema = Field(default_factory=ScopeDefinitionSchema)
    representation: RepresentationContextSchema = Field(default_factory=RepresentationContextSchema)
    authority: AuthorityPostureSchema = Field(default_factory=AuthorityPostureSchema)
    acquisition_methods: list[str] = Field(default_factory=list)
    source_reference: str | None = None


class DiscoverPSCRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor_type: SourceLifecycleActorType = SourceLifecycleActorType.SYSTEM
    actor_id: str | None = None
    reason: str | None = None
    scope: ScopeDefinitionSchema | None = None
    representation: RepresentationContextSchema | None = None
    authority: AuthorityPostureSchema | None = None
    provider_version: str | None = None
    schema_identity: str | None = None
    external_source_reference: str | None = None


class TransitionPSCRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_state: PSCState
    actor_type: SourceLifecycleActorType = SourceLifecycleActorType.USER
    actor_id: str | None = None
    reason: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


__all__ = [
    "ScopeDefinitionSchema",
    "RepresentationContextSchema",
    "AuthorityPostureSchema",
    "SourceIdentitySchema",
    "CreatePSCRequest",
    "DiscoverPSCRequest",
    "TransitionPSCRequest",
]
