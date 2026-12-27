"""
Trading Truth Layer (TTL)

Provider Connections

In-Memory Persistence

Reference implementation of the canonical persistence contract.

This implementation is intended for:

    • development
    • testing
    • bootstrapping

It may later be replaced by a database-backed implementation
without changing the Provider Connections Service.
"""

from __future__ import annotations

from typing import Dict
import threading
from datetime import datetime, timezone
from typing import List
from typing import Optional

from ..models import ProviderConnection
from .base import BaseConnectionPersistence


# ============================================================
# Memory Persistence
# ============================================================


class MemoryConnectionPersistence(BaseConnectionPersistence):
    """
    In-memory Provider Connection persistence.
    """

    def __init__(self) -> None:

        self._connections: Dict[str, ProviderConnection] = {}
        self._lock = threading.RLock()

    def transform_configuration_for_workspace(
        self,
        *,
        workspace_id: int,
        connection_id: str,
        transform,
    ):
        """Atomically transform one workspace-scoped configuration in memory."""
        with self._lock:
            connection = self._connections.get(str(connection_id))
            if connection is None or int(connection.workspace_id) != int(workspace_id):
                raise KeyError("Provider connection was not found in the requested workspace.")
            current = dict(connection.configuration or {})
            updated, result = transform(dict(current))
            if not isinstance(updated, dict):
                raise TypeError("Provider connection configuration transform must return a dictionary.")
            if updated != current:
                connection.configuration = dict(updated)
                connection.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
            return connection, result

    # --------------------------------------------------------
    # CRUD
    # --------------------------------------------------------

    def save(
        self,
        connection: ProviderConnection,
    ) -> None:

        self._connections[connection.id] = connection

    def update(
        self,
        connection: ProviderConnection,
    ) -> None:

        self._connections[connection.id] = connection

    def delete(
        self,
        connection_id: str,
    ) -> None:

        self._connections.pop(connection_id, None)

    # --------------------------------------------------------
    # Lookup
    # --------------------------------------------------------

    def get(
        self,
        connection_id: str,
        workspace_id: int | None = None,
    ) -> Optional[ProviderConnection]:

        with self._lock:
            connection = self._connections.get(str(connection_id))
            if connection is None:
                return None
            if workspace_id is not None and int(connection.workspace_id) != int(workspace_id):
                return None
            return connection

    def exists(
        self,
        connection_id: str,
    ) -> bool:

        return connection_id in self._connections

    # --------------------------------------------------------
    # Queries
    # --------------------------------------------------------

    def all(
        self,
    ) -> List[ProviderConnection]:

        return list(self._connections.values())

    def workspace_connection_summary(
        self,
        workspace_id: int,
        *,
        db=None,
    ) -> list[dict[str, object]]:
        """Return the same read-only aggregate contract as database persistence."""
        if isinstance(workspace_id, bool):
            raise ValueError("workspace_id must be a positive integer.")
        normalized_workspace_id = int(workspace_id)
        if normalized_workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer.")
        grouped: dict[tuple[str, str], dict[str, object]] = {}
        with self._lock:
            rows = [
                connection
                for connection in self._connections.values()
                if int(connection.workspace_id) == normalized_workspace_id
            ]
            for connection in rows:
                key = (
                    str(connection.engine or "").strip().lower(),
                    str(connection.provider or "").strip().lower(),
                )
                bucket = grouped.setdefault(key, {
                    "engine": key[0],
                    "provider": key[1],
                    "configured_connections": 0,
                    "connected_connections": 0,
                    "healthy_connections": 0,
                    "synchronizing_connections": 0,
                    "failed_connections": 0,
                    "verified_connections": 0,
                    "synchronization_count": 0,
                    "successful_synchronizations": 0,
                    "failed_synchronizations": 0,
                    "evidence_packages": 0,
                    "latest_synchronization": None,
                    "latest_connection_record_updated_at": None,
                })
                bucket["configured_connections"] = int(bucket["configured_connections"]) + 1
                bucket["connected_connections"] = int(bucket["connected_connections"]) + int(bool(connection.connected))
                health = getattr(connection.health, "value", connection.health)
                bucket["healthy_connections"] = int(bucket["healthy_connections"]) + int(str(health).lower() == "healthy")
                bucket["verified_connections"] = int(bucket["verified_connections"]) + int(bool(connection.verified))
                status = getattr(connection.status, "value", connection.status)
                bucket["synchronizing_connections"] = int(bucket["synchronizing_connections"]) + int(str(status).lower() == "synchronizing")
                bucket["failed_connections"] = int(bucket["failed_connections"]) + int(str(status).lower() == "failed")
                statistics = connection.statistics
                for key in (
                    "synchronization_count",
                    "successful_synchronizations",
                    "failed_synchronizations",
                    "evidence_packages",
                ):
                    bucket[key] = int(bucket[key]) + int(getattr(statistics, key, 0) or 0)
                last_sync = getattr(statistics, "last_synchronization", None)
                if last_sync is not None:
                    current_sync = bucket["latest_synchronization"]
                    if current_sync is None or last_sync > current_sync:
                        bucket["latest_synchronization"] = last_sync
                updated_at = connection.updated_at
                current = bucket["latest_connection_record_updated_at"]
                if updated_at is not None:
                    normalized_updated = (
                        updated_at.replace(tzinfo=timezone.utc)
                        if updated_at.tzinfo is None
                        else updated_at.astimezone(timezone.utc)
                    )
                    normalized_current = (
                        current.replace(tzinfo=timezone.utc)
                        if isinstance(current, datetime) and current.tzinfo is None
                        else current.astimezone(timezone.utc)
                        if isinstance(current, datetime)
                        else None
                    )
                    if normalized_current is None or normalized_updated > normalized_current:
                        bucket["latest_connection_record_updated_at"] = updated_at
        return [grouped[key] for key in sorted(grouped)]

    def workspace_connections_readonly(
        self,
        workspace_id: int,
        *,
        db=None,
    ) -> list[dict[str, object]]:
        """Return safe workspace-scoped display fields without runtime hydration."""
        if isinstance(workspace_id, bool):
            raise ValueError("workspace_id must be a positive integer.")
        normalized_workspace_id = int(workspace_id)
        if normalized_workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer.")
        result: list[dict[str, object]] = []
        with self._lock:
            rows = [
                connection for connection in self._connections.values()
                if int(connection.workspace_id) == normalized_workspace_id
            ]
            for connection in rows:
                configuration = connection.configuration if isinstance(connection.configuration, dict) else {}
                bridge = configuration.get("bridge") if isinstance(configuration.get("bridge"), dict) else {}
                mode = bridge.get("mode")
                result.append({
                    "id": connection.id,
                    "workspace_id": int(connection.workspace_id),
                    "connection_name": connection.connection_name,
                    "provider": connection.provider,
                    "engine": connection.engine,
                    "environment": getattr(connection.environment, "value", connection.environment),
                    "status": getattr(connection.status, "value", connection.status),
                    "health": getattr(connection.health, "value", connection.health),
                    "connected": bool(connection.connected),
                    "verified": bool(connection.verified),
                    "provider_source_context_id": configuration.get("provider_source_context_id"),
                    "bridge_required": mode in {"local_bridge", "pairing_agent", "provider_native_connector"},
                    "bridge_mode": mode,
                    "bridge_name": bridge.get("name"),
                    "bridge_version": bridge.get("version"),
                    "bridge_pairing_state": bridge.get("pairing_state") or "not_applicable",
                })
        return result
    def workspace_connections(
        self,
        workspace_id: int,
    ) -> List[ProviderConnection]:

        return [

            connection

            for connection in self._connections.values()

            if connection.workspace_id == workspace_id

        ]

    # --------------------------------------------------------
    # Utilities
    # --------------------------------------------------------

    def clear(
        self,
    ) -> None:

        self._connections.clear()


# ============================================================
# Global Persistence
# ============================================================

memory_connection_persistence = MemoryConnectionPersistence()


# ============================================================
# Public Exports
# ============================================================

__all__ = [

    "MemoryConnectionPersistence",

    "memory_connection_persistence",

]