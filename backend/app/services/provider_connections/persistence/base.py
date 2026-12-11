"""
Trading Truth Layer (TTL)

Provider Connections

Persistence Contract

Defines the canonical persistence interface for
Provider Connections.

Persistence implementations may store provider
connections in memory, databases, cloud storage,
or any future backend.

The Provider Connections Service depends only on
this contract.
"""

from __future__ import annotations

from abc import ABC
from abc import abstractmethod

from typing import List
from typing import Optional

from ..models import ProviderConnection


# ============================================================
# Base Persistence
# ============================================================


class BaseConnectionPersistence(ABC):
    """
    Canonical persistence contract for Provider Connections.
    """

    @abstractmethod
    def save(
        self,
        connection: ProviderConnection,
    ) -> None:
        """
        Persist a Provider Connection.
        """

    @abstractmethod
    def update(
        self,
        connection: ProviderConnection,
    ) -> None:
        """
        Update a persisted Provider Connection.
        """

    @abstractmethod
    def delete(
        self,
        connection_id: str,
    ) -> None:
        """
        Remove a Provider Connection.
        """

    @abstractmethod
    def get(
        self,
        connection_id: str,
        workspace_id: int | None = None,
    ) -> Optional[ProviderConnection]:
        """
        Retrieve a Provider Connection.
        """

    @abstractmethod
    def exists(
        self,
        connection_id: str,
    ) -> bool:
        """
        Determine whether a Provider Connection exists.
        """

    @abstractmethod
    def all(
        self,
    ) -> List[ProviderConnection]:
        """
        Return every Provider Connection.
        """

    @abstractmethod
    def workspace_connections(
        self,
        workspace_id: int,
    ) -> List[ProviderConnection]:
        """
        Return all Provider Connections for a workspace.
        """

    def workspace_connections_readonly(
        self,
        workspace_id: int,
        *,
        db,
    ) -> list[dict[str, object]]:
        """Return safe connection display fields using the caller's RLS-bound Session."""
        raise NotImplementedError("Read-only workspace connection listing is not supported.")
    def transform_configuration_for_workspace(
        self,
        *,
        workspace_id: int,
        connection_id: str,
        transform,
    ):
        """Atomically transform one workspace-scoped connection configuration.

        Implementations serialize concurrent transforms for the same row.
        The transform receives a defensive config copy and returns
        ``(new_config, result)``. Used for single-use OAuth token rotation.
        """
        raise NotImplementedError(
            "Workspace-scoped atomic configuration transforms are not supported by this persistence backend."
        )

    @abstractmethod
    def clear(
        self,
    ) -> None:
        """
        Remove all persisted connections.
        """