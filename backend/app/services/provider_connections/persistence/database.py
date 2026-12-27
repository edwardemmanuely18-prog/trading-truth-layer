"""
Trading Truth Layer (TTL)

Provider Connections

Database Persistence

SQLAlchemy-backed implementation of the canonical
Provider Connection persistence contract.

This adapter translates between:

    ProviderConnection
        <-->
    ProviderConnectionModel

The Provider Connections Service remains dependent on
BaseConnectionPersistence rather than SQLAlchemy directly.
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.models.provider_connection import ProviderConnectionModel

from ..models import (
    ConnectionEnvironment,
    ConnectionHealth,
    ConnectionStatus,
    ConnectionStatistics,
    ProviderConnection,
)

from .base import BaseConnectionPersistence


# ============================================================
# Database Persistence
# ============================================================


class DatabaseConnectionPersistence(BaseConnectionPersistence):
    """
    PostgreSQL-backed Provider Connection persistence.

    A fresh SQLAlchemy session is created for each operation.

    This is intentionally independent from the API request
    session because Provider Connections are an application-
    level persistence concern.
    """

    def __init__(
        self,
        session_factory=SessionLocal,
    ) -> None:

        self.session_factory = session_factory

    # ========================================================
    # Session
    # ========================================================

    def _session(self) -> Session:
        """
        Create a new database session.
        """

        return self.session_factory()

    @staticmethod
    def _require_workspace_id(workspace_id: int | None) -> int:
        """Normalize and require an explicit positive workspace boundary."""
        try:
            normalized = int(workspace_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("workspace_id is required for Provider Connection persistence.") from exc
        if normalized <= 0:
            raise ValueError("workspace_id must be a positive integer.")
        return normalized

    # ========================================================
    # Domain -> Database
    # ========================================================

    @staticmethod
    def _to_model(
        connection: ProviderConnection,
    ) -> ProviderConnectionModel:
        """
        Convert the domain ProviderConnection into its
        SQLAlchemy persistence representation.
        """

        statistics = connection.statistics

        return ProviderConnectionModel(
            id=connection.id,
            workspace_id=connection.workspace_id,
            connection_name=connection.connection_name,
            provider=connection.provider,
            engine=connection.engine,
            environment=connection.environment.value,
            configuration=dict(
                connection.configuration,
            ),
            status=connection.status.value,
            health=connection.health.value,
            verified=connection.verified,
            connected=connection.connected,
            statistics={
                "synchronization_count": (
                    statistics.synchronization_count
                ),
                "successful_synchronizations": (
                    statistics.successful_synchronizations
                ),
                "failed_synchronizations": (
                    statistics.failed_synchronizations
                ),
                "evidence_packages": (
                    statistics.evidence_packages
                ),
                "last_synchronization": (
                    statistics.last_synchronization.isoformat()
                    if statistics.last_synchronization
                    else None
                ),
            },
            created_at=connection.created_at,
            updated_at=connection.updated_at,
        )

    # ========================================================
    # Database -> Domain
    # ========================================================

    @staticmethod
    def _to_domain(
        record: ProviderConnectionModel,
    ) -> ProviderConnection:
        """
        Convert a SQLAlchemy persistence record back into
        the canonical ProviderConnection domain model.
        """

        raw_statistics = (
            record.statistics
            if isinstance(record.statistics, dict)
            else {}
        )

        last_synchronization = (
            raw_statistics.get(
                "last_synchronization",
            )
        )

        if last_synchronization:
            if isinstance(
                last_synchronization,
                datetime,
            ):
                parsed_last_synchronization = (
                    last_synchronization
                )
            else:
                parsed_last_synchronization = (
                    datetime.fromisoformat(
                        last_synchronization,
                    )
                )
        else:
            parsed_last_synchronization = None

        statistics = ConnectionStatistics(
            synchronization_count=int(
                raw_statistics.get(
                    "synchronization_count",
                    0,
                )
            ),
            successful_synchronizations=int(
                raw_statistics.get(
                    "successful_synchronizations",
                    0,
                )
            ),
            failed_synchronizations=int(
                raw_statistics.get(
                    "failed_synchronizations",
                    0,
                )
            ),
            evidence_packages=int(
                raw_statistics.get(
                    "evidence_packages",
                    0,
                )
            ),
            last_synchronization=(
                parsed_last_synchronization
            ),
        )

        return ProviderConnection(
            id=record.id,
            workspace_id=record.workspace_id,
            connection_name=record.connection_name,
            provider=record.provider,
            engine=record.engine,
            environment=ConnectionEnvironment(
                record.environment,
            ),
            configuration=dict(
                record.configuration
                if isinstance(
                    record.configuration,
                    dict,
                )
                else {}
            ),
            status=ConnectionStatus(
                record.status,
            ),
            health=ConnectionHealth(
                record.health,
            ),
            verified=bool(
                record.verified,
            ),
            connected=bool(
                record.connected,
            ),
            created_at=record.created_at,
            updated_at=record.updated_at,
            statistics=statistics,
        )

    # ========================================================
    # Request-transaction CRUD
    # ========================================================

    def get_for_workspace_in_session(
        self,
        db: Session,
        *,
        workspace_id: int,
        connection_id: str,
    ) -> Optional[ProviderConnection]:
        """Read and lock a connection in the authorized request transaction."""
        record = (
            db.query(ProviderConnectionModel)
            .filter(
                ProviderConnectionModel.id == connection_id,
                ProviderConnectionModel.workspace_id == int(workspace_id),
            )
            .with_for_update()
            .first()
        )
        return self._to_domain(record) if record is not None else None

    def get_for_workspace_readonly_in_session(
        self,
        db: Session,
        *,
        workspace_id: int,
        connection_id: str,
    ) -> Optional[ProviderConnection]:
        """Read one connection through the caller's verified workspace RLS session.

        Unlike the lifecycle lookup, this method does not acquire a row lock or
        require UPDATE privileges. The request session owns the RLS context.
        """
        record = (
            db.query(ProviderConnectionModel)
            .filter(
                ProviderConnectionModel.id == str(connection_id),
                ProviderConnectionModel.workspace_id == self._require_workspace_id(workspace_id),
            )
            .first()
        )
        return self._to_domain(record) if record is not None else None

    def save_in_session(
        self,
        db: Session,
        connection: ProviderConnection,
    ) -> None:
        """Stage a new connection without committing the caller's transaction."""
        existing = (
            db.query(ProviderConnectionModel)
            .filter(
                ProviderConnectionModel.id == connection.id,
                ProviderConnectionModel.workspace_id == self._require_workspace_id(connection.workspace_id),
            )
            .with_for_update()
            .first()
        )
        if existing is not None:
            raise ValueError("provider_connection_already_exists_or_identity_conflict")
        db.add(self._to_model(connection))
        db.flush()

    def update_in_session(
        self,
        db: Session,
        connection: ProviderConnection,
    ) -> None:
        """Stage a workspace-scoped update without opening/committing a session."""
        record = (
            db.query(ProviderConnectionModel)
            .filter(
                ProviderConnectionModel.id == connection.id,
                ProviderConnectionModel.workspace_id == int(connection.workspace_id),
            )
            .with_for_update()
            .first()
        )
        if record is None:
            raise KeyError("Provider Connection does not exist in the requested workspace.")
        source = self._to_model(connection)
        for attribute in (
            "connection_name", "provider", "engine", "environment", "configuration",
            "status", "health", "verified", "connected", "statistics", "updated_at",
        ):
            setattr(record, attribute, getattr(source, attribute))
        db.flush()

    def delete_for_workspace_in_session(
        self,
        db: Session,
        *,
        workspace_id: int,
        connection_id: str,
    ) -> bool:
        """Stage a workspace-scoped delete in the caller's transaction."""
        record = (
            db.query(ProviderConnectionModel)
            .filter(
                ProviderConnectionModel.id == connection_id,
                ProviderConnectionModel.workspace_id == int(workspace_id),
            )
            .with_for_update()
            .first()
        )
        if record is None:
            return False
        db.delete(record)
        db.flush()
        return True

    def transform_configuration_for_workspace(
        self,
        *,
        workspace_id: int,
        connection_id: str,
        transform,
    ):
        """Serialize credential rotation with a workspace-filtered row lock.

        SessionLocal's existing after-begin hook reapplies the active verified
        request RLS context. The explicit workspace predicate is an additional
        boundary; this method never weakens RLS or updates by ID alone.
        """
        db = self._session()
        try:
            record = (
                db.query(ProviderConnectionModel)
                .filter(
                    ProviderConnectionModel.id == str(connection_id),
                    ProviderConnectionModel.workspace_id == int(workspace_id),
                )
                .with_for_update()
                .first()
            )
            if record is None:
                raise KeyError("Provider connection was not found in the requested workspace.")
            current = dict(record.configuration) if isinstance(record.configuration, dict) else {}
            updated, result = transform(dict(current))
            if not isinstance(updated, dict):
                raise TypeError("Provider connection configuration transform must return a dictionary.")
            if updated != current:
                record.configuration = dict(updated)
                record.updated_at = datetime.utcnow()
            db.commit()
            return self._to_domain(record), result
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    # ========================================================
    # CRUD
    # ========================================================

    def save(
        self,
        connection: ProviderConnection,
    ) -> None:
        """
        Persist a new Provider Connection.
        """

        db = self._session()

        try:
            existing = (
                db.query(
                    ProviderConnectionModel,
                )
                .filter(
                    ProviderConnectionModel.id == connection.id,
                    ProviderConnectionModel.workspace_id == self._require_workspace_id(connection.workspace_id),
                )
                .first()
            )

            if existing is not None:
                raise ValueError(
                    f"Provider Connection "
                    f"'{connection.id}' already exists."
                )

            db.add(
                self._to_model(
                    connection,
                )
            )

            db.commit()

        except Exception:
            db.rollback()
            raise

        finally:
            db.close()

    def update(
        self,
        connection: ProviderConnection,
    ) -> None:
        """
        Update only the Provider Connection in its existing workspace.
        """

        db = self._session()

        try:
            record = (
                db.query(
                    ProviderConnectionModel,
                )
                .filter(
                    ProviderConnectionModel.id == connection.id,
                    ProviderConnectionModel.workspace_id == self._require_workspace_id(connection.workspace_id),
                )
                .first()
            )

            if record is None:
                raise KeyError(
                    f"Provider Connection "
                    f"'{connection.id}' does not exist."
                )

            record.connection_name = (
                connection.connection_name
            )

            record.provider = (
                connection.provider
            )

            record.engine = (
                connection.engine
            )

            record.environment = (
                connection.environment.value
            )

            record.configuration = dict(
                connection.configuration,
            )

            record.status = (
                connection.status.value
            )

            record.health = (
                connection.health.value
            )

            record.verified = (
                connection.verified
            )

            record.connected = (
                connection.connected
            )

            statistics = connection.statistics

            record.statistics = {
                "synchronization_count": (
                    statistics.synchronization_count
                ),
                "successful_synchronizations": (
                    statistics.successful_synchronizations
                ),
                "failed_synchronizations": (
                    statistics.failed_synchronizations
                ),
                "evidence_packages": (
                    statistics.evidence_packages
                ),
                "last_synchronization": (
                    statistics.last_synchronization.isoformat()
                    if statistics.last_synchronization
                    else None
                ),
            }

            record.updated_at = (
                connection.updated_at
            )

            db.commit()

        except Exception:
            db.rollback()
            raise

        finally:
            db.close()

    def delete(
        self,
        connection_id: str,
        workspace_id: int | None = None,
    ) -> None:
        """
        Remove a Provider Connection only from the specified workspace.
        """

        db = self._session()

        try:
            record = (
                db.query(
                    ProviderConnectionModel,
                )
                .filter(
                    ProviderConnectionModel.id == connection_id,
                    ProviderConnectionModel.workspace_id == self._require_workspace_id(workspace_id),
                )
                .first()
            )

            if record is not None:
                db.delete(record)
                db.commit()

        except Exception:
            db.rollback()
            raise

        finally:
            db.close()

    # ========================================================
    # Lookup
    # ========================================================

    def get(
        self,
        connection_id: str,
        workspace_id: int | None = None,
    ) -> Optional[ProviderConnection]:
        """
        Retrieve one Provider Connection.
        """

        db = self._session()

        try:
            record = (
                db.query(
                    ProviderConnectionModel,
                )
                .filter(
                    ProviderConnectionModel.id == connection_id,
                    ProviderConnectionModel.workspace_id == self._require_workspace_id(workspace_id),
                )
                .first()
            )

            if record is None:
                return None

            return self._to_domain(
                record,
            )

        finally:
            db.close()

    def exists(
        self,
        connection_id: str,
        workspace_id: int | None = None,
    ) -> bool:
        """
        Determine whether a Provider Connection exists.
        """

        db = self._session()

        try:
            return (
                db.query(
                    ProviderConnectionModel.id,
                )
                .filter(
                    ProviderConnectionModel.id == connection_id,
                    ProviderConnectionModel.workspace_id == self._require_workspace_id(workspace_id),
                )
                .first()
                is not None
            )

        finally:
            db.close()

    # ========================================================
    # Queries
    # ========================================================

    def all(
        self,
        workspace_id: int | None = None,
    ) -> List[ProviderConnection]:
        """
        Return every Provider Connection belonging to the specified workspace.
        """

        db = self._session()

        try:
            records = (
                db.query(
                    ProviderConnectionModel,
                )
                .filter(
                    ProviderConnectionModel.workspace_id == self._require_workspace_id(workspace_id),
                )
                .order_by(
                    ProviderConnectionModel.created_at.asc(),
                )
                .all()
            )

            return [
                self._to_domain(record)
                for record in records
            ]

        finally:
            db.close()

    def workspace_connection_summary(
        self,
        workspace_id: int,
        *,
        db: Session,
    ) -> list[dict[str, object]]:
        """Return a bounded read-only aggregate using the caller's authorized Session.

        Select only provider identity, connection-state counters and the
        connection-record update timestamp. Credentials/configuration and the
        runtime registry are never loaded. The caller owns transaction and RLS
        context; this method does not commit, close, repair or hydrate anything.
        """
        if isinstance(workspace_id, bool):
            raise ValueError("workspace_id must be a positive integer.")
        normalized_workspace_id = self._require_workspace_id(workspace_id)
        # Prevent unrelated pending ORM state in the request Session from being
        # flushed as a side effect of this read-only Dashboard projection.
        with db.no_autoflush:
            rows = (
                db.query(
                    ProviderConnectionModel.engine.label("engine"),
                    ProviderConnectionModel.provider.label("provider"),
                    func.count(ProviderConnectionModel.id).label("configured_connections"),
                    func.sum(case((ProviderConnectionModel.connected.is_(True), 1), else_=0)).label("connected_connections"),
                    func.sum(case((func.lower(ProviderConnectionModel.health) == "healthy", 1), else_=0)).label("healthy_connections"),
                    func.sum(case((func.lower(ProviderConnectionModel.status) == "synchronizing", 1), else_=0)).label("synchronizing_connections"),
                    func.sum(case((func.lower(ProviderConnectionModel.status) == "failed", 1), else_=0)).label("failed_connections"),
                    func.sum(case((ProviderConnectionModel.verified.is_(True), 1), else_=0)).label("verified_connections"),
                    func.sum(func.coalesce(ProviderConnectionModel.statistics["synchronization_count"].as_integer(), 0)).label("synchronization_count"),
                    func.sum(func.coalesce(ProviderConnectionModel.statistics["successful_synchronizations"].as_integer(), 0)).label("successful_synchronizations"),
                    func.sum(func.coalesce(ProviderConnectionModel.statistics["failed_synchronizations"].as_integer(), 0)).label("failed_synchronizations"),
                    func.sum(func.coalesce(ProviderConnectionModel.statistics["evidence_packages"].as_integer(), 0)).label("evidence_packages"),
                    func.max(ProviderConnectionModel.statistics["last_synchronization"].as_string()).label("latest_synchronization"),
                    func.max(ProviderConnectionModel.updated_at).label("latest_connection_record_updated_at"),
                )
                .filter(ProviderConnectionModel.workspace_id == normalized_workspace_id)
                .group_by(ProviderConnectionModel.engine, ProviderConnectionModel.provider)
                .order_by(ProviderConnectionModel.engine.asc(), ProviderConnectionModel.provider.asc())
                .all()
            )
        return [
            {
                "engine": str(row.engine or ""),
                "provider": str(row.provider or ""),
                "configured_connections": int(row.configured_connections or 0),
                "connected_connections": int(row.connected_connections or 0),
                "healthy_connections": int(row.healthy_connections or 0),
                "synchronizing_connections": int(row.synchronizing_connections or 0),
                "failed_connections": int(row.failed_connections or 0),
                "verified_connections": int(row.verified_connections or 0),
                "synchronization_count": int(row.synchronization_count or 0),
                "successful_synchronizations": int(row.successful_synchronizations or 0),
                "failed_synchronizations": int(row.failed_synchronizations or 0),
                "evidence_packages": int(row.evidence_packages or 0),
                "latest_synchronization": row.latest_synchronization,
                "latest_connection_record_updated_at": row.latest_connection_record_updated_at,
            }
            for row in rows
        ]

    def workspace_connections_readonly(
        self,
        workspace_id: int,
        *,
        db: Session,
    ) -> list[dict[str, object]]:
        """Return workspace-scoped display fields without loading credentials or provider runtimes.

        Uses the request Session so its verified workspace RLS context remains active.
        The query selects individual JSON display keys, never the configuration document.
        """
        if isinstance(workspace_id, bool):
            raise ValueError("workspace_id must be a positive integer.")
        normalized_workspace_id = self._require_workspace_id(workspace_id)
        configuration = ProviderConnectionModel.configuration
        bridge_mode = configuration["bridge"]["mode"].as_string()
        bridge_name = configuration["bridge"]["name"].as_string()
        bridge_version = configuration["bridge"]["version"].as_string()
        bridge_pairing_state = configuration["bridge"]["pairing_state"].as_string()
        provider_source_context_id = configuration["provider_source_context_id"].as_string()

        with db.no_autoflush:
            rows = (
                db.query(
                    ProviderConnectionModel.id.label("id"),
                    ProviderConnectionModel.workspace_id.label("workspace_id"),
                    ProviderConnectionModel.connection_name.label("connection_name"),
                    ProviderConnectionModel.provider.label("provider"),
                    ProviderConnectionModel.engine.label("engine"),
                    ProviderConnectionModel.environment.label("environment"),
                    ProviderConnectionModel.status.label("status"),
                    ProviderConnectionModel.health.label("health"),
                    ProviderConnectionModel.connected.label("connected"),
                    ProviderConnectionModel.verified.label("verified"),
                    ProviderConnectionModel.statistics["evidence_packages"].as_integer().label("evidence_packages"),
                    ProviderConnectionModel.statistics["successful_synchronizations"].as_integer().label("successful_synchronizations"),
                    ProviderConnectionModel.statistics["last_synchronization"].as_string().label("last_synchronization"),
                    provider_source_context_id.label("provider_source_context_id"),
                    bridge_mode.label("bridge_mode"),
                    bridge_name.label("bridge_name"),
                    bridge_version.label("bridge_version"),
                    bridge_pairing_state.label("bridge_pairing_state"),
                )
                .filter(ProviderConnectionModel.workspace_id == normalized_workspace_id)
                .order_by(ProviderConnectionModel.created_at.asc())
                .all()
            )

        return [
            {
                "id": row.id,
                "workspace_id": int(row.workspace_id),
                "connection_name": row.connection_name,
                "provider": row.provider,
                "engine": row.engine,
                "environment": row.environment,
                "status": row.status,
                "health": row.health,
                "connected": bool(row.connected),
                "verified": bool(row.verified),
                "evidence_packages": int(row.evidence_packages or 0),
                "successful_synchronizations": int(row.successful_synchronizations or 0),
                "last_synchronization": row.last_synchronization,
                "provider_source_context_id": row.provider_source_context_id,
                "bridge_required": row.bridge_mode in {"local_bridge", "pairing_agent", "provider_native_connector"},
                "bridge_mode": row.bridge_mode,
                "bridge_name": row.bridge_name,
                "bridge_version": row.bridge_version,
                "bridge_pairing_state": row.bridge_pairing_state or "not_applicable",
            }
            for row in rows
        ]
    def workspace_connections(
        self,
        workspace_id: int,
    ) -> List[ProviderConnection]:
        """
        Return all Provider Connections belonging to
        a workspace.
        """

        db = self._session()

        try:
            records = (
                db.query(
                    ProviderConnectionModel,
                )
                .filter(
                    ProviderConnectionModel.workspace_id
                    == workspace_id,
                )
                .order_by(
                    ProviderConnectionModel.created_at.asc(),
                )
                .all()
            )

            return [
                self._to_domain(record)
                for record in records
            ]

        finally:
            db.close()

    # ========================================================
    # Utilities
    # ========================================================

    def clear(
        self,
        workspace_id: int | None = None,
    ) -> None:
        """
        Remove Provider Connections belonging only to the specified workspace.

        Intended primarily for controlled development/testing; never clears all tenants.
        """

        db = self._session()

        try:
            db.query(
                ProviderConnectionModel,
            ).filter(
                ProviderConnectionModel.workspace_id == self._require_workspace_id(workspace_id),
            ).delete(
                synchronize_session=False,
            )

            db.commit()

        except Exception:
            db.rollback()
            raise

        finally:
            db.close()


# ============================================================
# Global Persistence
# ============================================================

database_connection_persistence = (
    DatabaseConnectionPersistence()
)


# ============================================================
# Public Exports
# ============================================================

__all__ = [
    "DatabaseConnectionPersistence",
    "database_connection_persistence",
]