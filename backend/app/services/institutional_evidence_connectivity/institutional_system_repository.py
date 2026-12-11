"""Persistence adapter for institutional system connection metadata.

No resolved credentials or source evidence are stored here. Raw evidence must
flow through the shared UEA and Evidence Registry path when acquisition is enabled.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.models.institutional_evidence_connectivity import (
    IECInstitutionalAcquisitionCheckpointModel,
    IECInstitutionalProfileModel,
    IECInstitutionalSystemConnectionModel,
)
from .contracts.common import ContractValidationError


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def institutional_system_to_dict(row: IECInstitutionalSystemConnectionModel) -> dict[str, Any]:
    """Safe API view. Credential references are presence-only, never returned."""
    return {
        "system_connection_id": row.system_connection_id,
        "workspace_id": row.workspace_id,
        "institutional_profile_id": row.institutional_profile_id,
        "source_node_id": row.source_node_id,
        "psc_id": row.psc_id,
        "system_key": row.system_key,
        "system_name": row.system_name,
        "vendor_name": row.vendor_name,
        "source_role": row.source_role,
        "environment": row.environment,
        "transport_type": row.transport_type,
        "base_url": row.base_url,
        "health_path": row.health_path,
        "capabilities_path": row.capabilities_path,
        "acquisition_path": row.acquisition_path,
        "auth_mode": row.auth_mode,
        "has_credential_reference": bool(row.credential_reference),
        "expected_schema_version": row.expected_schema_version,
        "declared_evidence_families": list(row.declared_evidence_families_json or []),
        "declared_record_types": list(row.declared_record_types_json or []),
        "declared_fields": list(row.declared_fields_json or []),
        "declared_source_metric_keys": list(row.declared_source_metric_keys_json or []),
        "discovered_capabilities": dict(row.discovered_capabilities_json or {}),
        "state": row.state,
        "lifecycle_status": str(row.lifecycle_status or "ACTIVE"),
        "decommissioned_at": _utc(row.decommissioned_at).isoformat() if row.decommissioned_at else None,
        "decommissioned_by": row.decommissioned_by,
        "decommission_reason": row.decommission_reason,
        "last_test_at": _utc(row.last_test_at).isoformat() if row.last_test_at else None,
        "last_discovery_at": _utc(row.last_discovery_at).isoformat() if row.last_discovery_at else None,
        "last_http_status": row.last_http_status,
        "last_error_code": row.last_error_code,
        "created_by": row.created_by,
        "created_at": _utc(row.created_at).isoformat() if row.created_at else None,
        "updated_at": _utc(row.updated_at).isoformat() if row.updated_at else None,
        "acquisition_enabled": False,
    }


class IECInstitutionalSystemRepository:
    def __init__(self, session_factory=SessionLocal) -> None:
        self.session_factory = session_factory

    def create(self, values: dict[str, Any], *, db: Session | None = None) -> dict[str, Any]:
        owns_session = db is None
        db = db or self.session_factory()
        try:
            parent = db.query(IECInstitutionalProfileModel).filter(
                IECInstitutionalProfileModel.workspace_id == int(values["workspace_id"]),
                IECInstitutionalProfileModel.institutional_profile_id == str(values["institutional_profile_id"]),
            ).first()
            if parent is None:
                raise ContractValidationError("institutional profile not found in requested workspace")
            if parent.lifecycle_status != "ACTIVE":
                raise ContractValidationError("internal systems cannot be registered under a retired institution")
            row = IECInstitutionalSystemConnectionModel(**values)
            db.add(row)
            db.flush()
            if owns_session:
                db.commit()
                db.refresh(row)
            return institutional_system_to_dict(row)
        except Exception:
            if owns_session:
                db.rollback()
            raise
        finally:
            if owns_session:
                db.close()

    def get(self, workspace_id: int, profile_id: str, system_connection_id: str) -> dict[str, Any] | None:
        db: Session = self.session_factory()
        try:
            row = db.query(IECInstitutionalSystemConnectionModel).filter(
                IECInstitutionalSystemConnectionModel.workspace_id == workspace_id,
                IECInstitutionalSystemConnectionModel.institutional_profile_id == profile_id,
                IECInstitutionalSystemConnectionModel.system_connection_id == system_connection_id,
            ).first()
            return institutional_system_to_dict(row) if row else None
        finally:
            db.close()

    def get_model(self, workspace_id: int, profile_id: str, system_connection_id: str) -> IECInstitutionalSystemConnectionModel | None:
        db: Session = self.session_factory()
        try:
            row = db.query(IECInstitutionalSystemConnectionModel).filter(
                IECInstitutionalSystemConnectionModel.workspace_id == workspace_id,
                IECInstitutionalSystemConnectionModel.institutional_profile_id == profile_id,
                IECInstitutionalSystemConnectionModel.system_connection_id == system_connection_id,
            ).first()
            # Return only primitive values from this model or update it within a
            # separate repository method; do not leak a detached ORM row.
            if row is None:
                return None
            return IECInstitutionalSystemConnectionModel(
                system_connection_id=row.system_connection_id,
                workspace_id=row.workspace_id,
                institutional_profile_id=row.institutional_profile_id,
                source_node_id=row.source_node_id,
                psc_id=row.psc_id,
                system_key=row.system_key,
                system_name=row.system_name,
                vendor_name=row.vendor_name,
                source_role=row.source_role,
                environment=row.environment,
                transport_type=row.transport_type,
                base_url=row.base_url,
                health_path=row.health_path,
                capabilities_path=row.capabilities_path,
                acquisition_path=row.acquisition_path,
                auth_mode=row.auth_mode,
                credential_reference=row.credential_reference,
                expected_schema_version=row.expected_schema_version,
                declared_evidence_families_json=list(row.declared_evidence_families_json or []),
                declared_record_types_json=list(row.declared_record_types_json or []),
                declared_fields_json=list(row.declared_fields_json or []),
                declared_source_metric_keys_json=list(row.declared_source_metric_keys_json or []),
                discovered_capabilities_json=dict(row.discovered_capabilities_json or {}),
                state=row.state,
                lifecycle_status=row.lifecycle_status,
                decommissioned_at=row.decommissioned_at,
                decommissioned_by=row.decommissioned_by,
                decommission_reason=row.decommission_reason,
                last_test_at=row.last_test_at,
                last_discovery_at=row.last_discovery_at,
                last_http_status=row.last_http_status,
                last_error_code=row.last_error_code,
                created_by=row.created_by,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
        finally:
            db.close()

    def list(self, workspace_id: int, profile_id: str) -> list[dict[str, Any]]:
        db: Session = self.session_factory()
        try:
            rows = db.query(IECInstitutionalSystemConnectionModel).filter(
                IECInstitutionalSystemConnectionModel.workspace_id == workspace_id,
                IECInstitutionalSystemConnectionModel.institutional_profile_id == profile_id,
            ).order_by(IECInstitutionalSystemConnectionModel.created_at.asc()).all()
            return [institutional_system_to_dict(row) for row in rows]
        finally:
            db.close()

    def decommission(
        self,
        workspace_id: int,
        profile_id: str,
        connection_id: str,
        *,
        actor_id: str,
        reason: str,
        decommissioned_at: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Record a terminal, non-destructive system decommission transition."""
        actor = str(actor_id or "").strip()
        detail = str(reason or "").strip()
        if not actor or len(detail) < 3:
            raise ContractValidationError("system decommission requires an authenticated actor and reason")
        transitioned_at = decommissioned_at or datetime.now(timezone.utc)
        db: Session = self.session_factory()
        try:
            row = db.query(IECInstitutionalSystemConnectionModel).filter(
                IECInstitutionalSystemConnectionModel.workspace_id == int(workspace_id),
                IECInstitutionalSystemConnectionModel.institutional_profile_id == str(profile_id),
                IECInstitutionalSystemConnectionModel.system_connection_id == str(connection_id),
            ).with_for_update().first()
            if row is None:
                return None
            if row.lifecycle_status != "ACTIVE":
                raise ContractValidationError("institutional system is already decommissioned")
            active_checkpoints = db.query(IECInstitutionalAcquisitionCheckpointModel).filter(
                IECInstitutionalAcquisitionCheckpointModel.workspace_id == int(workspace_id),
                IECInstitutionalAcquisitionCheckpointModel.institutional_profile_id == str(profile_id),
                IECInstitutionalAcquisitionCheckpointModel.connection_id == str(connection_id),
                IECInstitutionalAcquisitionCheckpointModel.state.in_(("IN_PROGRESS", "PARTIAL")),
                IECInstitutionalAcquisitionCheckpointModel.expires_at > transitioned_at,
            ).count()
            if active_checkpoints:
                raise ContractValidationError("resolve resumable acquisition checkpoints before decommissioning this system")
            row.lifecycle_status = "DECOMMISSIONED"
            row.decommissioned_at = transitioned_at
            row.decommissioned_by = actor
            row.decommission_reason = detail
            row.updated_at = transitioned_at
            try:
                db.commit()
            except Exception as exc:
                db.rollback()
                original = getattr(exc, "orig", None)
                sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
                if sqlstate in {"55000", "23514"}:
                    raise ContractValidationError(
                        "system decommission was rejected by lifecycle safeguards; resolve active acquisition checkpoints first"
                    ) from exc
                raise
            db.refresh(row)
            return institutional_system_to_dict(row)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def update_configuration(
        self,
        workspace_id: int,
        profile_id: str,
        connection_id: str,
        *,
        values: dict[str, Any],
        updated_at: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Persist a reviewed configuration edit and invalidate stale test/discovery state."""
        allowed = {
            "base_url", "health_path", "capabilities_path", "acquisition_path",
            "auth_mode", "credential_reference", "expected_schema_version", "transport_type",
        }
        if set(values) - allowed:
            raise ValueError("Unsupported institutional connection configuration field.")
        db: Session = self.session_factory()
        try:
            row = db.query(IECInstitutionalSystemConnectionModel).filter(
                IECInstitutionalSystemConnectionModel.workspace_id == workspace_id,
                IECInstitutionalSystemConnectionModel.institutional_profile_id == profile_id,
                IECInstitutionalSystemConnectionModel.system_connection_id == connection_id,
            ).first()
            if row is None:
                return None
            if row.lifecycle_status != "ACTIVE":
                raise ContractValidationError("decommissioned institutional systems are immutable")
            for key, value in values.items():
                setattr(row, key, value)
            # A config change invalidates both prior liveness and the API-declared
            # capability identity/snapshot. A fresh health check and discovery are required.
            row.discovered_capabilities_json = {}
            row.state = "DECLARED"
            row.last_test_at = None
            row.last_discovery_at = None
            row.last_http_status = None
            row.last_error_code = None
            row.updated_at = updated_at or datetime.now(timezone.utc)
            db.commit()
            db.refresh(row)
            return institutional_system_to_dict(row)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def update_health(self, workspace_id: int, profile_id: str, connection_id: str, *, state: str, tested_at: datetime, http_status: int | None, error_code: str | None) -> dict[str, Any] | None:
        db: Session = self.session_factory()
        try:
            row = db.query(IECInstitutionalSystemConnectionModel).filter(
                IECInstitutionalSystemConnectionModel.workspace_id == workspace_id,
                IECInstitutionalSystemConnectionModel.institutional_profile_id == profile_id,
                IECInstitutionalSystemConnectionModel.system_connection_id == connection_id,
            ).first()
            if row is None:
                return None
            if row.lifecycle_status != "ACTIVE":
                raise ContractValidationError("decommissioned institutional systems are immutable")
            
            current_state = str(row.state or "").upper()
            requested_state = str(state or "").upper()

            successful_health_check = (
                http_status is not None
                and 200 <= http_status < 300
                and not error_code
            )

            preserve_discovery_state = (
                current_state == "CAPABILITIES_DISCOVERED"
                and requested_state == "HEALTHY"
                and successful_health_check
                and row.last_discovery_at is not None
            )

            row.state = (
                "CAPABILITIES_DISCOVERED"
                if preserve_discovery_state
                else state
            )

            row.last_test_at = tested_at
            row.last_http_status = http_status
            row.last_error_code = error_code
            row.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(row)
            return institutional_system_to_dict(row)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def update_discovery_failure(
        self,
        workspace_id: int,
        profile_id: str,
        connection_id: str,
        *,
        error_code: str,
        discovered_at: datetime,
    ) -> dict[str, Any] | None:
        """Record a failed capability-discovery attempt without rewriting test history."""
        db: Session = self.session_factory()
        try:
            row = db.query(IECInstitutionalSystemConnectionModel).filter(
                IECInstitutionalSystemConnectionModel.workspace_id == workspace_id,
                IECInstitutionalSystemConnectionModel.institutional_profile_id == profile_id,
                IECInstitutionalSystemConnectionModel.system_connection_id == connection_id,
            ).first()
            if row is None:
                return None
            if row.lifecycle_status != "ACTIVE":
                raise ContractValidationError("decommissioned institutional systems are immutable")
            row.state = "DISCOVERY_FAILED"
            row.last_discovery_at = discovered_at
            row.last_error_code = error_code
            row.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(row)
            return institutional_system_to_dict(row)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def update_discovery(self, workspace_id: int, profile_id: str, connection_id: str, *, capabilities: dict[str, Any], schema_version: str, discovered_at: datetime) -> dict[str, Any] | None:
        db: Session = self.session_factory()
        try:
            row = db.query(IECInstitutionalSystemConnectionModel).filter(
                IECInstitutionalSystemConnectionModel.workspace_id == workspace_id,
                IECInstitutionalSystemConnectionModel.institutional_profile_id == profile_id,
                IECInstitutionalSystemConnectionModel.system_connection_id == connection_id,
            ).first()
            if row is None:
                return None
            if row.lifecycle_status != "ACTIVE":
                raise ContractValidationError("decommissioned institutional systems are immutable")
            row.discovered_capabilities_json = capabilities
            row.expected_schema_version = schema_version
            row.last_discovery_at = discovered_at
            row.state = "CAPABILITIES_DISCOVERED"
            row.last_error_code = None
            row.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(row)
            return institutional_system_to_dict(row)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


institutional_system_repository = IECInstitutionalSystemRepository()

__all__ = [
    "IECInstitutionalSystemRepository", "institutional_system_repository",
    "institutional_system_to_dict",
]
