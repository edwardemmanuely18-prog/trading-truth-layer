"""Source artifact, provenance, and transformation reference contracts."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .common import AcquisitionDispatchFamily, InformationClass, assert_no_secret_material, require_non_empty, require_utc_aware


@dataclass(frozen=True, slots=True)
class RawArtifactRef:
    artifact_id: str
    information_class: InformationClass
    storage_ref: str
    media_type: str
    byte_length: int | None
    content_hash: str
    source_native_id: str | None = None
    source_filename: str | None = None
    source_observed_at: datetime | None = None
    captured_at: datetime | None = None
    immutable: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("artifact_id", "storage_ref", "media_type", "content_hash"):
            require_non_empty(getattr(self, name), name)
        if self.byte_length is not None and self.byte_length < 0:
            raise ValueError("byte_length cannot be negative")
        if not self.immutable:
            raise ValueError("raw source artifact references must be immutable/versioned")
        assert_no_secret_material(self.metadata, field_name="raw_artifact.metadata")
        for name in ("source_observed_at", "captured_at"):
            require_utc_aware(getattr(self, name), name)
        if self.information_class == InformationClass.TTL_DERIVED_ANALYTIC and not self.metadata.get("derivation_ref"):
            raise ValueError("TTL-derived analytics must reference their derivation lineage")


@dataclass(frozen=True, slots=True)
class TransformationRecord:
    transformation_id: str
    operation: str
    version: str
    input_artifact_refs: tuple[str, ...]
    output_artifact_refs: tuple[str, ...]
    executed_at: datetime
    parameters_ref: str | None = None
    code_ref: str | None = None
    lossiness_notes: tuple[str, ...] = ()
    operator_ref: str | None = None

    def __post_init__(self) -> None:
        for name in ("transformation_id", "operation", "version"):
            require_non_empty(getattr(self, name), name)
        require_utc_aware(self.executed_at, "executed_at")
        if not self.input_artifact_refs or not self.output_artifact_refs:
            raise ValueError("transformation lineage requires explicit input and output artifact references")


@dataclass(frozen=True, slots=True)
class EvidenceProvenance:
    provenance_id: str
    workspace_id: int
    institutional_profile_id: str
    source_node_id: str
    psc_id: str
    connection_id: str | None
    request_id: str
    run_id: str
    route_id: str
    engine_name: str | None
    adapter_ref: str
    authorization_grant_ref: str
    source_observed_at: datetime | None
    acquired_at: datetime
    source_authority_basis: str | None = None
    source_independence_anchor: str | None = None
    dependency_anchor: str | None = None
    transformations: tuple[TransformationRecord, ...] = ()
    source_native_metadata: dict[str, Any] = field(default_factory=dict)
    limitations: tuple[str, ...] = ()
    dispatch_family: AcquisitionDispatchFamily = AcquisitionDispatchFamily.EXISTING_ENGINE

    def __post_init__(self) -> None:
        for name in (
            "provenance_id", "institutional_profile_id", "source_node_id", "psc_id",
            "request_id", "run_id", "route_id", "adapter_ref", "authorization_grant_ref",
        ):
            require_non_empty(getattr(self, name), name)
        if self.dispatch_family == AcquisitionDispatchFamily.EXISTING_ENGINE:
            require_non_empty(self.engine_name or "", "engine_name")
        elif self.engine_name is not None:
            raise ValueError("institutional adapter provenance must not claim an acquisition engine")
        if self.workspace_id <= 0:
            raise ValueError("workspace_id must be positive")
        require_utc_aware(self.source_observed_at, "source_observed_at")
        require_utc_aware(self.acquired_at, "acquired_at")
        assert_no_secret_material(self.source_native_metadata, field_name="evidence_provenance.source_native_metadata")
