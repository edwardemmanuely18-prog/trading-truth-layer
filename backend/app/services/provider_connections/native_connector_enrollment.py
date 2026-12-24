"""Enrollment-first finalization for native desktop provider connectors.

Native account identities are discovered by the customer-side connector,
encrypted before persistence and selected by a human workspace operator.
This adapter creates only a disconnected canonical ProviderConnection; it
never opens a provider session or accepts browser-supplied credentials.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models.provider_enrollment import (
    ProviderAccountDiscoverySnapshotModel,
    ProviderConnectionAccountBindingModel,
    ProviderConnectorModel,
)
from app.services.provider_connections.enrollment_v2 import (
    PROVIDER_ENROLLMENT_CATALOG,
    ProviderEnrollmentError,
    provider_enrollment_service,
)
from app.services.provider_connections.service import provider_connections_service


class NativeConnectorEnrollmentAdapter:
    """Bind an approved connector snapshot to one canonical desktop connection."""

    def finalize(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
    ) -> dict[str, Any]:
        enrollment = provider_enrollment_service._get(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            lock=True,
        )
        provider_enrollment_service._require_owner(enrollment, user_id=user_id)
        descriptor = PROVIDER_ENROLLMENT_CATALOG.get(enrollment.provider_key)
        if (
            descriptor is None
            or not descriptor.get("connector_required")
            or descriptor.get("authorization_method") != "native_connector"
        ):
            raise ProviderEnrollmentError(
                "native_connector_provider_required",
                "This enrollment is not a native connector provider.",
                http_status=422,
            )
        if descriptor.get("availability") != "available":
            raise ProviderEnrollmentError(
                "connector_not_available",
                str(descriptor.get("notes") or "This native provider is not yet available."),
                http_status=409,
            )

        binding = (
            db.query(ProviderConnectionAccountBindingModel)
            .filter(
                ProviderConnectionAccountBindingModel.workspace_id == int(workspace_id),
                ProviderConnectionAccountBindingModel.enrollment_id == enrollment.id,
            )
            .with_for_update()
            .first()
        )
        if enrollment.status == "completed":
            if binding is None:
                raise ProviderEnrollmentError(
                    "finalization_incomplete",
                    "The completed native enrollment has no account binding.",
                    http_status=503,
                )
            connection = next(
                (
                    item
                    for item in provider_connections_service.persistence.workspace_connections(int(workspace_id))
                    if str(item.id) == str(binding.provider_connection_id)
                ),
                None,
            )
            if connection is None:
                raise ProviderEnrollmentError(
                    "canonical_connection_missing",
                    "The native enrollment binding exists, but its canonical Provider Connection is missing.",
                    http_status=503,
                )
            return self._result(enrollment, binding, connection)

        if enrollment.status != "account_selected":
            raise ProviderEnrollmentError(
                "account_selection_required",
                "Select a discovered provider account before finalizing the native connection.",
            )
        if binding is not None:
            raise ProviderEnrollmentError(
                "finalization_conflict",
                "This enrollment is already bound to a canonical Provider Connection.",
            )

        snapshot = (
            db.query(ProviderAccountDiscoverySnapshotModel)
            .filter(
                ProviderAccountDiscoverySnapshotModel.workspace_id == int(workspace_id),
                ProviderAccountDiscoverySnapshotModel.enrollment_id == enrollment.id,
                ProviderAccountDiscoverySnapshotModel.id == enrollment.selected_snapshot_id,
                ProviderAccountDiscoverySnapshotModel.revision == enrollment.selected_snapshot_revision,
                ProviderAccountDiscoverySnapshotModel.connector_id.is_not(None),
                ProviderAccountDiscoverySnapshotModel.expires_at > provider_enrollment_service._utcnow()
                if hasattr(provider_enrollment_service, "_utcnow")
                else ProviderAccountDiscoverySnapshotModel.expires_at > __import__("datetime").datetime.now(__import__("datetime").timezone.utc),
            )
            .with_for_update()
            .first()
        )
        if snapshot is None or not snapshot.connector_id:
            raise ProviderEnrollmentError(
                "native_account_snapshot_stale",
                "The selected native connector account snapshot is missing or expired. Refresh discovery and select again.",
            )

        connector = (
            db.query(ProviderConnectorModel)
            .filter(
                ProviderConnectorModel.workspace_id == int(workspace_id),
                ProviderConnectorModel.enrollment_id == enrollment.id,
                ProviderConnectorModel.id == snapshot.connector_id,
            )
            .with_for_update()
            .first()
        )
        if connector is None or connector.status not in {"paired", "connected", "degraded", "disconnected"}:
            raise ProviderEnrollmentError(
                "connector_not_operational",
                "The native connector that supplied the selected account is no longer paired.",
            )

        selected = next(
            (
                item
                for item in (snapshot.accounts_json or [])
                if str(item.get("account_ref") or "") == str(enrollment.selected_account_ref)
            ),
            None,
        )
        if selected is None or not selected.get("eligible"):
            raise ProviderEnrollmentError(
                "native_account_not_in_snapshot",
                "The selected account is not part of the current eligible connector snapshot.",
                http_status=422,
            )
        account_identity_ciphertext = str(selected.get("account_identity_ciphertext") or "")
        if not account_identity_ciphertext:
            raise ProviderEnrollmentError(
                "native_account_identity_missing",
                "The selected account does not have a protected identity envelope.",
                http_status=503,
            )
        # Validate that the ciphertext is decryptable at the approval boundary.
        # The raw identifier is intentionally discarded and never passed to
        # ProviderConnectionsService or persisted in canonical connection JSON.
        provider_enrollment_service.selected_account_identity(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment.id,
            user_id=user_id,
        )

        metadata = dict(enrollment.metadata_json or {})
        environment = str(metadata.get("environment") or "demo").strip().lower()
        provider_label = str(descriptor.get("label") or enrollment.provider_key)
        account_ref = str(enrollment.selected_account_ref)
        projection = {
            "account_ref": account_ref,
            "account_name": selected.get("account_name"),
            "account_type": selected.get("account_type"),
            "currency": selected.get("currency"),
            "status": selected.get("status"),
            "environment": selected.get("environment") or environment,
        }
        # Never materialize raw account IDs or credentials in this payload.
        connection_id = f"{int(workspace_id)}:{provider_label}:{enrollment.connection_name}"
        existing = next(
            (
                item
                for item in provider_connections_service.persistence.workspace_connections(int(workspace_id))
                if str(item.id) == connection_id
            ),
            None,
        )
        if existing is not None:
            configuration = dict(existing.configuration or {})
            native = configuration.get("native_connector_enrollment")
            if (
                str(existing.provider).strip().lower() != provider_label.strip().lower()
                or not isinstance(native, dict)
                or str(native.get("enrollment_id") or "") != str(enrollment.id)
                or str(native.get("connector_id") or "") != str(connector.id)
                or str(native.get("account_ref") or "") != account_ref
            ):
                raise ProviderEnrollmentError(
                    "connection_name_conflict",
                    "A Provider Connection with this name already exists but is not owned by this native enrollment and selected account. Choose a different connection name.",
                )
            created_connection_id = str(existing.id)
        else:
            created = provider_connections_service.create_desktop_connection(
                workspace_id=int(workspace_id),
                provider=provider_label,
                connection_name=enrollment.connection_name,
                environment=environment,
                synchronization_profile=enrollment.synchronization_profile,
                evidence_categories=list(enrollment.requested_evidence_categories or []),
                credentials={},
                credential_reference=None,
                db=db,
                actor_user_id=int(user_id),
                defer_runtime_activation=True,
                native_connector_enrollment_id=str(enrollment.id),
                native_connector_id=str(connector.id),
                native_account_identity_ciphertext=account_identity_ciphertext,
                native_account_ref=account_ref,
                native_account_projection=projection,
            )
            created_connection_id = str(getattr(created, "id", "") or "")
            if not created_connection_id:
                raise ProviderEnrollmentError(
                    "canonical_connection_create_failed",
                    "TTL did not create a canonical native Provider Connection.",
                    http_status=503,
                )

        binding_result = provider_enrollment_service.finalize_enrollment(
            db,
            workspace_id=int(workspace_id),
            enrollment_id=str(enrollment.id),
            user_id=int(user_id),
            provider_connection_id=created_connection_id,
        )
        connection = next(
            (
                item
                for item in provider_connections_service.persistence.workspace_connections(int(workspace_id))
                if str(item.id) == created_connection_id
            ),
            None,
        )
        return {
            **binding_result,
            "connection": {
                "id": created_connection_id,
                "provider": provider_label,
                "connection_name": enrollment.connection_name,
                "environment": environment,
                "status": "disconnected",
                "verified": False,
                "connector_id": str(connector.id),
            },
        }

    @staticmethod
    def _result(enrollment: Any, binding: ProviderConnectionAccountBindingModel, connection: Any) -> dict[str, Any]:
        return {
            "enrollment_id": str(enrollment.id),
            "provider_connection_id": str(binding.provider_connection_id),
            "status": "completed",
            "account_ref": str(binding.account_ref),
            "connection": {
                "id": str(connection.id),
                "provider": str(connection.provider),
                "connection_name": str(connection.connection_name),
                "environment": str(connection.environment.value),
                "status": str(connection.status.value),
                "verified": bool(connection.verified),
                "connector_id": str(binding.connector_id) if binding.connector_id else None,
            },
        }


native_connector_enrollment_adapter = NativeConnectorEnrollmentAdapter()


__all__ = ["NativeConnectorEnrollmentAdapter", "native_connector_enrollment_adapter"]
