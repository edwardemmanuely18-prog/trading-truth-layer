"""Institution topology service over repository ports; PSC remains the source identity."""
from __future__ import annotations

from typing import Protocol

from ..contracts.common import ContractValidationError
from ..contracts.topology import InstitutionalProfile, SourceNode, SourceRelationship


class TopologyRepository(Protocol):
    def put_profile(self, profile: InstitutionalProfile) -> None: ...
    def get_profile(self, workspace_id: int, profile_id: str) -> InstitutionalProfile | None: ...
    def put_node(self, node: SourceNode) -> None: ...
    def get_node(self, workspace_id: int, profile_id: str, node_id: str) -> SourceNode | None: ...
    def list_nodes(self, workspace_id: int, profile_id: str) -> tuple[SourceNode, ...]: ...
    def put_relationship(self, relationship: SourceRelationship) -> None: ...
    def list_relationships(self, workspace_id: int, profile_id: str) -> tuple[SourceRelationship, ...]: ...


class MemoryTopologyRepository:
    """Non-durable in-process repository for tests and local orchestration only.

    This implementation is not thread-safe and must not be used as production storage.
    Production persistence must use the application's canonical database and migrations.
    """

    def __init__(self) -> None:
        self._profiles: dict[tuple[int, str], InstitutionalProfile] = {}
        self._nodes: dict[tuple[int, str, str], SourceNode] = {}
        self._relationships: dict[tuple[int, str, str], SourceRelationship] = {}

    def put_profile(self, profile: InstitutionalProfile) -> None:
        self._profiles[(profile.workspace_id, profile.institutional_profile_id)] = profile

    def get_profile(self, workspace_id: int, profile_id: str) -> InstitutionalProfile | None:
        return self._profiles.get((workspace_id, profile_id))

    def put_node(self, node: SourceNode) -> None:
        key = (node.workspace_id, node.institutional_profile_id, node.source_node_id)
        for existing in self._nodes.values():
            if (
                existing.workspace_id == node.workspace_id
                and existing.institutional_profile_id == node.institutional_profile_id
                and existing.psc_id == node.psc_id
                and existing.source_node_id != node.source_node_id
            ):
                raise ContractValidationError(
                    "duplicate topology node for the same PSC; topology must compose existing PSCs"
                )
        self._nodes[key] = node

    def get_node(self, workspace_id: int, profile_id: str, node_id: str) -> SourceNode | None:
        return self._nodes.get((workspace_id, profile_id, node_id))

    def list_nodes(self, workspace_id: int, profile_id: str) -> tuple[SourceNode, ...]:
        return tuple(sorted(
            (node for node in self._nodes.values()
             if node.workspace_id == workspace_id and node.institutional_profile_id == profile_id),
            key=lambda node: node.source_node_id,
        ))

    def put_relationship(self, relationship: SourceRelationship) -> None:
        self._relationships[(relationship.workspace_id, relationship.institutional_profile_id, relationship.relationship_id)] = relationship

    def list_relationships(self, workspace_id: int, profile_id: str) -> tuple[SourceRelationship, ...]:
        return tuple(sorted(
            (rel for rel in self._relationships.values()
             if rel.workspace_id == workspace_id and rel.institutional_profile_id == profile_id),
            key=lambda rel: rel.relationship_id,
        ))


class InstitutionalTopologyService:
    def __init__(self, repository: TopologyRepository) -> None:
        self.repository = repository

    def register_profile(self, profile: InstitutionalProfile) -> InstitutionalProfile:
        self.repository.put_profile(profile)
        return profile

    def register_source_node(self, node: SourceNode) -> SourceNode:
        profile = self.repository.get_profile(node.workspace_id, node.institutional_profile_id)
        if profile is None:
            raise ContractValidationError("institutional profile does not exist in the requested workspace")
        if node.parent_source_node_id:
            parent = self.repository.get_node(node.workspace_id, node.institutional_profile_id, node.parent_source_node_id)
            if parent is None:
                raise ContractValidationError("parent source node does not exist in the same topology")
        self.repository.put_node(node)
        return node

    def register_relationship(self, relationship: SourceRelationship) -> SourceRelationship:
        source = self.repository.get_node(
            relationship.workspace_id, relationship.institutional_profile_id, relationship.source_node_id
        )
        target = self.repository.get_node(
            relationship.workspace_id, relationship.institutional_profile_id, relationship.related_source_node_id
        )
        if source is None or target is None:
            raise ContractValidationError("both source relationship endpoints must exist in the same workspace topology")
        self.repository.put_relationship(relationship)
        return relationship

    def get_topology(self, workspace_id: int, profile_id: str) -> tuple[tuple[SourceNode, ...], tuple[SourceRelationship, ...]]:
        profile = self.repository.get_profile(workspace_id, profile_id)
        if profile is None:
            raise KeyError("institutional profile not found in workspace")
        return (
            self.repository.list_nodes(workspace_id, profile_id),
            self.repository.list_relationships(workspace_id, profile_id),
        )
