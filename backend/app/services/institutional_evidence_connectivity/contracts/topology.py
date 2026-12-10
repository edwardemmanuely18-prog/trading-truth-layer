"""Institution and source-topology contracts. Source nodes are always PSC-backed."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .common import ContractValidationError, assert_no_secret_material, require_non_empty, require_utc_aware, utc_now


@dataclass(frozen=True, slots=True)
class InstitutionalProfile:
    institutional_profile_id: str
    workspace_id: int
    legal_name: str
    institution_type: str
    jurisdiction: str | None = None
    operating_model: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    lifecycle_status: str = "ACTIVE"
    retired_at: datetime | None = None
    retired_by: str | None = None
    retirement_reason: str | None = None

    def __post_init__(self) -> None:
        require_non_empty(self.institutional_profile_id, "institutional_profile_id")
        require_non_empty(self.legal_name, "legal_name")
        require_non_empty(self.institution_type, "institution_type")
        if self.workspace_id <= 0:
            raise ContractValidationError("workspace_id must be positive")
        require_utc_aware(self.created_at, "created_at")
        require_utc_aware(self.updated_at, "updated_at")
        if self.lifecycle_status not in {"ACTIVE", "RETIRED"}:
            raise ContractValidationError("lifecycle_status must be ACTIVE or RETIRED")
        require_utc_aware(self.retired_at, "retired_at")
        if self.lifecycle_status == "ACTIVE":
            if self.retired_at is not None or self.retired_by is not None or self.retirement_reason is not None:
                raise ContractValidationError("active profiles cannot carry retirement metadata")
        elif (
            self.retired_at is None
            or not str(self.retired_by or "").strip()
            or len(str(self.retirement_reason or "").strip()) < 3
        ):
            raise ContractValidationError("retired profiles require a timestamp, actor and reason")
        assert_no_secret_material(self.metadata, field_name="institutional_profile.metadata")


@dataclass(frozen=True, slots=True)
class SourceNode:
    source_node_id: str
    workspace_id: int
    institutional_profile_id: str
    psc_id: str
    source_label: str
    source_category: str
    connection_id: str | None = None
    parent_source_node_id: str | None = None
    state: str = "ACTIVE"
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        for name in ("source_node_id", "institutional_profile_id", "psc_id", "source_label", "source_category"):
            require_non_empty(getattr(self, name), name)
        if self.workspace_id <= 0:
            raise ContractValidationError("workspace_id must be positive")
        if self.parent_source_node_id == self.source_node_id:
            raise ContractValidationError("source node cannot be its own parent")
        require_utc_aware(self.created_at, "created_at")
        require_utc_aware(self.updated_at, "updated_at")
        assert_no_secret_material(self.metadata, field_name="source_node.metadata")


@dataclass(frozen=True, slots=True)
class SourceRelationship:
    relationship_id: str
    workspace_id: int
    institutional_profile_id: str
    source_node_id: str
    related_source_node_id: str
    relationship_type: str
    effective_from: datetime = field(default_factory=utc_now)
    effective_to: datetime | None = None
    declared_by: str | None = None
    evidence_refs: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("relationship_id", "institutional_profile_id", "source_node_id", "related_source_node_id", "relationship_type"):
            require_non_empty(getattr(self, name), name)
        if self.source_node_id == self.related_source_node_id:
            raise ContractValidationError("source relationship cannot link a node to itself")
        if self.workspace_id <= 0:
            raise ContractValidationError("workspace_id must be positive")
        require_utc_aware(self.effective_from, "effective_from")
        require_utc_aware(self.effective_to, "effective_to")
        if self.effective_to and self.effective_from > self.effective_to:
            raise ContractValidationError("effective_from cannot be after effective_to")
        assert_no_secret_material(self.metadata, field_name="source_relationship.metadata")
