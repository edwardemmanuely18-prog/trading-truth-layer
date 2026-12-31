"""Provider Enrollment V2 shared lifecycle service.

The enrollment control plane is deliberately separate from ProviderConnection:
an enrollment is temporary, workspace-scoped and idempotent; a canonical
ProviderConnection is created only after authorization, account discovery and
explicit account selection have passed their provider-specific gates.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping
from uuid import uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.models.provider_enrollment import (
    ProviderEnrollmentModel,
    ProviderAuthorizationModel,
    ProviderConnectorModel,
    ProviderAccountDiscoverySnapshotModel,
    ProviderConnectionAccountBindingModel,
    ProviderConnectorCommandModel,
)
from app.services.provider_connections.credential_references import (
    CredentialReferenceError,
    open_provider_account_identity,
    open_provider_enrollment_credentials,
    seal_provider_account_identity,
    seal_provider_enrollment_credentials,
)


# These provider records are append-only. The runtime role intentionally has
# SELECT/INSERT but no UPDATE privilege on them; mutable enrollment and connector
# parent rows are locked instead to serialize state transitions without widening
# database privileges.

ENROLLMENT_TTL_MINUTES = 20
DISCOVERY_SNAPSHOT_TTL_MINUTES = 10
_IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
_PROVIDER_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


class ProviderEnrollmentError(RuntimeError):
    def __init__(self, code: str, message: str, *, http_status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


# These values describe implementation state, not marketing availability.
# An entry is enrollable only when availability == "available".
PROVIDER_ENROLLMENT_CATALOG: dict[str, dict[str, Any]] = {
    "ctrader": {
        "label": "cTrader",
        "authorization_method": "oauth",
        "availability": "available",
        "connector_required": False,
        "notes": "Customer OAuth, read-only accounts scope, opaque account discovery and explicit account selection.",
    },
    "tradestation": {
        "label": "TradeStation",
        "authorization_method": "oauth",
        "availability": "external_approval_required",
        "connector_required": False,
        "notes": "Public SaaS/read-only application approval must be confirmed with TradeStation Client Experience.",
    },
    "metatrader_4": {
        "label": "MetaTrader 4",
        "authorization_method": "native_connector",
        "availability": "connector_implementation_pending",
        "connector_required": True,
        "notes": "Secure local bridge and outbound connector transport are not yet accepted.",
    },
    "metatrader_5": {
        "label": "MetaTrader 5",
        "authorization_method": "native_connector",
        "availability": "connector_implementation_pending",
        "connector_required": True,
        "notes": "Secure native connector transport and runtime acceptance are not yet complete.",
    },
    "motivewave": {
        "label": "MotiveWave",
        "authorization_method": "native_connector",
        "availability": "connector_implementation_pending",
        "connector_required": True,
        "notes": "Native connector and runtime acceptance are not yet complete.",
    },
    "ninjatrader": {
        "label": "NinjaTrader",
        "authorization_method": "native_connector",
        "availability": "connector_implementation_pending",
        "connector_required": True,
        "notes": "Customer AddOn and secure local transport acceptance are not yet complete.",
    },
    "quantower": {
        "label": "Quantower",
        "authorization_method": "native_connector",
        "availability": "connector_implementation_pending",
        "connector_required": True,
        "notes": "Native extension and account-binding acceptance are not yet complete.",
    },
    "sierra_chart": {
        "label": "Sierra Chart",
        "authorization_method": "native_connector",
        "availability": "connector_implementation_pending",
        "connector_required": True,
        "notes": "Secure DTC local relay acceptance is not yet complete.",
    },
    "multicharts": {
        "label": "MultiCharts",
        "authorization_method": "native_connector",
        "availability": "edition_confirmation_required",
        "connector_required": True,
        "notes": "Initial target is MultiCharts x .NET; edition must be explicitly confirmed.",
    },
    "interactive_brokers": {
        "label": "Interactive Brokers Desktop",
        "authorization_method": "native_connector",
        "availability": "connector_implementation_pending",
        "connector_required": True,
        "notes": "TWS/IB Gateway local relay and account discovery acceptance are not yet complete.",
    },
    "trading_technologies": {
        "label": "Trading Technologies",
        "authorization_method": "native_connector",
        "availability": "runtime_unavailable",
        "connector_required": True,
        "notes": "The current hosted SDK/client factory is unavailable.",
    },
}

_ALLOWED_CATEGORIES = {
    # Canonical Desktop form categories.
    "trades", "orders", "deals", "positions", "account", "balance", "equity",
    "margin", "buying_power", "broker", "server", "terminal", "user",
    "symbols", "prices", "activity", "history",
    # Additional provider-normalized categories supported by the enrollment contract.
    "execution", "sessions",
}
_ALLOWED_SYNCHRONIZATION_PROFILES = {
    "full_history", "incremental", "history_and_incremental", "read_only",
    "complete_verification", "performance_analytics", "risk_monitoring",
    "standard", "custom",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _is_expired(value: datetime) -> bool:
    normalized = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    return normalized <= _utcnow()


def _normalize_provider(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")
    if not _PROVIDER_RE.fullmatch(normalized):
        raise ProviderEnrollmentError("provider_key_invalid", "The selected provider is invalid.", http_status=422)
    return normalized


def _safe_metadata(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ProviderEnrollmentError("metadata_invalid", "Enrollment metadata must be an object.", http_status=422)
    allowed = {"provider_region", "device_label", "provider_edition", "client_request_id"}
    result: dict[str, Any] = {}
    for raw_key, item in value.items():
        key = str(raw_key).strip().lower()
        if key not in allowed:
            raise ProviderEnrollmentError(
                "metadata_field_not_allowed",
                "Enrollment metadata contains a field that is not on the allowlist.",
                http_status=422,
            )
        if not isinstance(item, (str, int, float, bool, type(None))):
            raise ProviderEnrollmentError("metadata_invalid", "Enrollment metadata contains an unsupported field.", http_status=422)
        if isinstance(item, str) and len(item) > 128:
            raise ProviderEnrollmentError("metadata_invalid", "Enrollment metadata values are limited to 128 characters.", http_status=422)
        result[key] = item
    return result


def provider_catalog() -> list[dict[str, Any]]:
    return [
        {"provider_key": key, **value}
        for key, value in sorted(PROVIDER_ENROLLMENT_CATALOG.items())
    ]


class ProviderEnrollmentService:
    """Workspace-scoped provider enrollment and connector persistence operations."""

    def create_enrollment(
        self,
        db: Session,
        *,
        workspace_id: int,
        user_id: int,
        provider_key: str,
        connection_name: str,
        environment: str,
        synchronization_profile: str,
        evidence_categories: list[str],
        idempotency_key: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        provider = _normalize_provider(provider_key)
        descriptor = PROVIDER_ENROLLMENT_CATALOG.get(provider)
        if descriptor is None:
            raise ProviderEnrollmentError("provider_not_registered", "This provider is not registered for enrollment.", http_status=422)
        if descriptor["availability"] != "available":
            raise ProviderEnrollmentError(
                "provider_not_available",
                str(descriptor["notes"]),
                http_status=409,
            )
        idem = str(idempotency_key or "").strip()
        if not _IDEMPOTENCY_RE.fullmatch(idem):
            raise ProviderEnrollmentError(
                "idempotency_key_invalid",
                "A stable 8–128 character Idempotency-Key is required.",
                http_status=422,
            )
        name = " ".join(str(connection_name or "").split())
        if not name or len(name) > 160:
            raise ProviderEnrollmentError("connection_name_invalid", "Provide a connection name up to 160 characters.", http_status=422)
        environment_key = str(environment or "").strip().lower()
        if environment_key not in {"live", "demo", "paper", "sandbox"}:
            raise ProviderEnrollmentError("environment_invalid", "Choose Live or Demo environment.", http_status=422)
        profile = str(synchronization_profile or "").strip().lower()
        if profile not in _ALLOWED_SYNCHRONIZATION_PROFILES:
            raise ProviderEnrollmentError("synchronization_profile_invalid", "The selected synchronization profile is not supported.", http_status=422)
        categories = sorted({str(x).strip().lower() for x in (evidence_categories or [])})
        if not categories or any(x not in _ALLOWED_CATEGORIES for x in categories):
            raise ProviderEnrollmentError("evidence_categories_invalid", "Select one or more supported evidence categories.", http_status=422)
        safe_metadata = _safe_metadata(metadata)
        existing = (
            db.query(ProviderEnrollmentModel)
            .filter(
                ProviderEnrollmentModel.workspace_id == int(workspace_id),
                ProviderEnrollmentModel.idempotency_key == idem,
            )
            .with_for_update()
            .first()
        )
        if existing is not None:
            same_request = (
                existing.provider_key == provider
                and existing.connection_name == name
                and existing.synchronization_profile == profile
                and list(existing.requested_evidence_categories or []) == categories
                and dict(existing.metadata_json or {}) == {**safe_metadata, "environment": environment_key}
            )
            if not same_request:
                raise ProviderEnrollmentError("idempotency_conflict", "This Idempotency-Key was already used for a different enrollment.", http_status=409)
            return self._serialize_enrollment(existing)
        now = _utcnow()
        row = ProviderEnrollmentModel(
            id=str(uuid4()),
            workspace_id=int(workspace_id),
            created_by_user_id=int(user_id),
            provider_key=provider,
            authorization_method=str(descriptor["authorization_method"]),
            status="created",
            connection_name=name,
            synchronization_profile=profile,
            requested_evidence_categories=categories,
            idempotency_key=idem,
            expires_at=now + timedelta(minutes=ENROLLMENT_TTL_MINUTES),
            metadata_json={**safe_metadata, "environment": environment_key},
            created_at=now,
            updated_at=now,
        )
        # Savepoint keeps the surrounding workspace RLS transaction intact
        # if two identical requests race on the unique idempotency constraint.
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
        except IntegrityError:
            existing = (
                db.query(ProviderEnrollmentModel)
                .filter(
                    ProviderEnrollmentModel.workspace_id == int(workspace_id),
                    ProviderEnrollmentModel.idempotency_key == idem,
                )
                .first()
            )
            if existing is None:
                raise
            same_request = (
                existing.provider_key == provider
                and existing.connection_name == name
                and existing.synchronization_profile == profile
                and list(existing.requested_evidence_categories or []) == categories
                and dict(existing.metadata_json or {}) == {**safe_metadata, "environment": environment_key}
            )
            if not same_request:
                raise ProviderEnrollmentError("idempotency_conflict", "This Idempotency-Key was already used for a different enrollment.", http_status=409)
            return self._serialize_enrollment(existing)
        return self._serialize_enrollment(row)

    def get_enrollment(self, db: Session, *, workspace_id: int, enrollment_id: str) -> dict[str, Any]:
        row = self._get(db, workspace_id=workspace_id, enrollment_id=enrollment_id, lock=False)
        result = self._serialize_enrollment(row)
        connectors = (
            db.query(ProviderConnectorModel)
            .filter(
                ProviderConnectorModel.workspace_id == int(workspace_id),
                ProviderConnectorModel.enrollment_id == row.id,
            )
            .order_by(ProviderConnectorModel.created_at.asc())
            .all()
        )
        # Operator-visible lifecycle metadata only. Never return public key
        # material, challenge hashes, token hashes or the one-time bearer.
        # Include a bounded status projection so the workspace UI can poll
        # discovery/verification/synchronization commands without a second API.
        connector_projection = []
        for connector in connectors:
            commands = (
                db.query(ProviderConnectorCommandModel)
                .filter(
                    ProviderConnectorCommandModel.workspace_id == int(workspace_id),
                    ProviderConnectorCommandModel.connector_id == connector.id,
                )
                .order_by(ProviderConnectorCommandModel.created_at.desc())
                .limit(20)
                .all()
            )
            connector_projection.append({
                "connector_id": connector.id,
                "provider_key": connector.provider_key,
                "fingerprint": connector.public_key_fingerprint,
                "software_name": connector.software_name,
                "software_version": connector.software_version,
                "device_label": connector.device_label,
                "status": connector.status,
                "paired_at": connector.paired_at.isoformat() if connector.paired_at else None,
                "last_seen_at": connector.last_seen_at.isoformat() if connector.last_seen_at else None,
                "credential_expires_at": (
                    connector.credential_expires_at.isoformat()
                    if connector.credential_expires_at else None
                ),
                "revoked_at": connector.revoked_at.isoformat() if connector.revoked_at else None,
                "revocation_reason": connector.revocation_reason,
                "commands": [
                    self._serialize_connector_command_summary(command)
                    for command in commands
                ],
            })
        result["connectors"] = connector_projection
        binding = (
            db.query(ProviderConnectionAccountBindingModel)
            .filter(
                ProviderConnectionAccountBindingModel.workspace_id == int(workspace_id),
                ProviderConnectionAccountBindingModel.enrollment_id == row.id,
            )
            .first()
        )
        if binding is not None:
            # The canonical connection ID is an operator-facing reference,
            # not a credential. It lets the workspace UI resume a finalized
            # enrollment after a page refresh without exposing account identity.
            result["provider_connection_id"] = str(binding.provider_connection_id)
        return result

    def list_enrollments(self, db: Session, *, workspace_id: int, limit: int = 50) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 100))
        rows = (
            db.query(ProviderEnrollmentModel)
            .filter(ProviderEnrollmentModel.workspace_id == int(workspace_id))
            .order_by(ProviderEnrollmentModel.created_at.desc())
            .limit(bounded)
            .all()
        )
        return [self._serialize_enrollment(row) for row in rows]

    def list_agent_connector_enrollments(
        self,
        db: Session,
        *,
        workspace_id: int,
        user_id: int,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List only live native enrollments created by this Agent's owner.

        The Agent authentication bridge supplies the workspace and creator only
        after verifying the active bearer and active workspace membership.
        Provider capability gates are checked again here so unavailable
        providers can never be surfaced to a device.
        """
        bounded = max(1, min(int(limit), 50))
        now = _utcnow()
        rows = (
            db.query(ProviderEnrollmentModel)
            .filter(
                ProviderEnrollmentModel.workspace_id == int(workspace_id),
                ProviderEnrollmentModel.created_by_user_id == int(user_id),
                ProviderEnrollmentModel.status.notin_([
                    "cancelled", "expired", "failed",
                ]),
            )
            .order_by(ProviderEnrollmentModel.created_at.desc())
            .limit(bounded * 4)
            .all()
        )
        result: list[dict[str, Any]] = []
        for row in rows:
            descriptor = PROVIDER_ENROLLMENT_CATALOG.get(str(row.provider_key))
            if (
                descriptor is None
                or descriptor.get("connector_required") is not True
                or descriptor.get("availability") != "available"
            ):
                continue

            connector = (
                db.query(ProviderConnectorModel)
                .filter(
                    ProviderConnectorModel.workspace_id == int(workspace_id),
                    ProviderConnectorModel.enrollment_id == row.id,
                )
                .order_by(ProviderConnectorModel.created_at.desc())
                .first()
            )
            if connector is not None and (
                connector.revoked_at is not None
                or connector.status in {"revoked", "failed"}
            ):
                # An operator-revoked device must not be silently re-paired by
                # the background Agent discovery loop.
                continue

            if str(row.status) == "completed":
                # A finalized connector remains discoverable only while it is
                # bound to the exact account selected by the human operator
                # and the canonical Provider Connection.
                binding = (
                    db.query(ProviderConnectionAccountBindingModel)
                    .filter(
                        ProviderConnectionAccountBindingModel.workspace_id == int(workspace_id),
                        ProviderConnectionAccountBindingModel.enrollment_id == row.id,
                    )
                    .first()
                )
                if (
                    connector is None
                    or connector.status not in {
                        "paired", "connected", "degraded", "disconnected",
                        "pending", "reauth_required",
                    }
                    or binding is None
                    or not row.selected_account_ref
                    or str(binding.connector_id or "") != str(connector.id)
                    or str(binding.account_ref or "") != str(row.selected_account_ref)
                    or not str(binding.provider_connection_id or "").strip()
                    or not binding.account_identity_ciphertext
                ):
                    continue
            elif _is_expired(row.expires_at):
                # Non-finalized enrollments are still bounded by their
                # original 20-minute enrollment TTL.
                continue

            result.append({
                "enrollment_id": str(row.id),
                "provider_key": str(row.provider_key),
                "status": str(row.status),
                "connection_name": str(row.connection_name),
                "environment": str((row.metadata_json or {}).get("environment") or "demo"),
                "expires_at": row.expires_at.isoformat() if row.expires_at else None,
                "connector_id": str(connector.id) if connector is not None else None,
                "connector_status": str(connector.status) if connector is not None else None,
            })
            if len(result) >= bounded:
                break
        return result

    def cancel_enrollment(self, db: Session, *, workspace_id: int, user_id: int, enrollment_id: str) -> dict[str, Any]:
        row = self._get(db, workspace_id=workspace_id, enrollment_id=enrollment_id, lock=True)
        self._require_owner(row, user_id=user_id)
        if row.status in {"completed", "cancelled", "expired", "failed"}:
            raise ProviderEnrollmentError("enrollment_terminal", "This enrollment is already closed.")
        authorization = (
            db.query(ProviderAuthorizationModel)
            .filter(
                ProviderAuthorizationModel.workspace_id == int(workspace_id),
                ProviderAuthorizationModel.enrollment_id == row.id,
            )
            .with_for_update()
            .first()
        )
        if authorization is not None:
            authorization.status = "revoked"
            authorization.revoked_at = _utcnow()
            authorization.credential_ciphertext = None
            authorization.updated_at = _utcnow()
        for connector in (
            db.query(ProviderConnectorModel)
            .filter(
                ProviderConnectorModel.workspace_id == int(workspace_id),
                ProviderConnectorModel.enrollment_id == row.id,
                ProviderConnectorModel.status.notin_([ "revoked", "failed" ]),
            )
            .with_for_update()
            .all()
        ):
            connector.status = "revoked"
            connector.revoked_at = _utcnow()
            connector.revocation_reason = "enrollment_cancelled"
            connector.updated_at = _utcnow()
        row.status = "cancelled"
        row.terminal_reason_code = "cancelled_by_user"
        row.updated_at = _utcnow()
        db.flush()
        return self._serialize_enrollment(row)

    def get_authorization_credentials(
        self, db: Session, *, workspace_id: int, enrollment_id: str, user_id: int
    ) -> dict[str, str]:
        row = self._get(db, workspace_id=workspace_id, enrollment_id=enrollment_id, lock=True)
        self._require_owner(row, user_id=user_id)
        if row.status not in {"account_discovery_required", "account_selection_required"}:
            raise ProviderEnrollmentError("enrollment_not_active", "This enrollment is not authorized for account discovery.")
        authorization = (
            db.query(ProviderAuthorizationModel)
            .filter(
                ProviderAuthorizationModel.workspace_id == int(workspace_id),
                ProviderAuthorizationModel.enrollment_id == row.id,
                ProviderAuthorizationModel.status == "authorized",
            )
            .first()
        )
        if authorization is None or not authorization.credential_ciphertext:
            raise ProviderEnrollmentError("authorization_required", "Authorize the provider before requesting account discovery.")
        try:
            return open_provider_enrollment_credentials(authorization.credential_ciphertext)
        except CredentialReferenceError as exc:
            raise ProviderEnrollmentError("authorization_vault_unavailable", str(exc), http_status=503) from None

    def persist_authorization(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
        access_token: str,
        refresh_token: str,
        scopes: list[str],
        provider_subject_ref_hash: str | None = None,
        expires_at: datetime | None = None,
    ) -> dict[str, Any]:
        row = self._get(db, workspace_id=workspace_id, enrollment_id=enrollment_id, lock=True)
        self._require_owner(row, user_id=user_id)
        descriptor = PROVIDER_ENROLLMENT_CATALOG.get(row.provider_key)
        if descriptor is None or descriptor.get("availability") != "available":
            raise ProviderEnrollmentError("provider_not_available", "This provider is not approved for Provider Enrollment V2.")
        if row.status not in {"created", "authorizing", "authorized", "account_selection_required"}:
            raise ProviderEnrollmentError("enrollment_state_conflict", "This enrollment cannot accept an authorization grant.")
        normalized_scopes = sorted({str(scope).strip() for scope in (scopes or []) if str(scope).strip()})
        if not normalized_scopes or len(normalized_scopes) > 30:
            raise ProviderEnrollmentError("authorization_scopes_invalid", "The provider did not return a valid authorization scope set.", http_status=422)
        if row.provider_key == "tradestation" and any(scope.lower() == "trade" or "trade" in scope.lower().split(":") for scope in normalized_scopes):
            raise ProviderEnrollmentError("authorization_scope_forbidden", "TradeStation enrollment is read-only and cannot accept trading permissions.", http_status=403)
        ciphertext = seal_provider_enrollment_credentials({"access_token": access_token, "refresh_token": refresh_token})
        now = _utcnow()
        authorization = (
            db.query(ProviderAuthorizationModel)
            .filter(
                ProviderAuthorizationModel.workspace_id == int(workspace_id),
                ProviderAuthorizationModel.enrollment_id == row.id,
            )
            .with_for_update()
            .first()
        )
        if authorization is None:
            authorization = ProviderAuthorizationModel(
                id=str(uuid4()),
                workspace_id=int(workspace_id),
                enrollment_id=row.id,
                provider_key=row.provider_key,
                status="authorized",
                created_at=now,
            )
            db.add(authorization)
        authorization.credential_ciphertext = ciphertext
        authorization.scopes = normalized_scopes
        authorization.provider_subject_ref_hash = provider_subject_ref_hash
        authorization.status = "authorized"
        authorization.authorized_at = now
        authorization.expires_at = expires_at
        authorization.updated_at = now
        row.selected_snapshot_id = None
        row.selected_snapshot_revision = None
        row.selected_account_ref = None
        row.status = "account_discovery_required"
        row.updated_at = now
        db.flush()
        return self._serialize_enrollment(row)

    def persist_discovery_snapshot(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int | None = None,
        connector_id: str | None = None,
        accounts: list[Mapping[str, Any]],
    ) -> dict[str, Any]:
        row = self._get(db, workspace_id=workspace_id, enrollment_id=enrollment_id, lock=True)
        connector = None
        authorization = None
        if connector_id is not None:
            if user_id is not None:
                raise ProviderEnrollmentError(
                    "account_discovery_identity_conflict",
                    "Connector account discovery cannot be combined with a human user identity.",
                )
            connector = (
                db.query(ProviderConnectorModel)
                .filter(
                    ProviderConnectorModel.workspace_id == int(workspace_id),
                    ProviderConnectorModel.enrollment_id == row.id,
                    ProviderConnectorModel.id == str(connector_id),
                )
                .with_for_update()
                .first()
            )
            descriptor = PROVIDER_ENROLLMENT_CATALOG.get(row.provider_key, {})
            if (
                connector is None
                or not descriptor.get("connector_required")
                or descriptor.get("authorization_method") != "native_connector"
                or connector.status not in {"paired", "connected", "degraded", "disconnected"}
            ):
                raise ProviderEnrollmentError(
                    "native_connector_required",
                    "A paired native provider connector is required to discover this enrollment's accounts.",
                    http_status=403,
                )
        else:
            if user_id is None:
                raise ProviderEnrollmentError(
                    "enrollment_owner_required",
                    "A verified workspace owner is required for direct provider account discovery.",
                    http_status=403,
                )
            self._require_owner(row, user_id=user_id)

        if row.status not in {"account_discovery_required", "account_selection_required"}:
            raise ProviderEnrollmentError("enrollment_state_conflict", "Provider authorization must complete before account discovery.")
        if not accounts or len(accounts) > 500:
            raise ProviderEnrollmentError("account_discovery_empty", "No eligible provider accounts were returned.", http_status=422)
        if connector is None:
            authorization = (
                db.query(ProviderAuthorizationModel)
                .filter(
                    ProviderAuthorizationModel.workspace_id == int(workspace_id),
                    ProviderAuthorizationModel.enrollment_id == row.id,
                    ProviderAuthorizationModel.status == "authorized",
                )
                .with_for_update()
                .first()
            )
            if authorization is None:
                raise ProviderEnrollmentError("authorization_required", "Authorize the provider before account discovery.")
        if authorization is not None and authorization.expires_at is not None and _is_expired(authorization.expires_at):
            authorization.status = "expired"
            authorization.credential_ciphertext = None
            authorization.updated_at = _utcnow()
            row.status = "failed"
            row.terminal_reason_code = "provider_authorization_expired"
            row.updated_at = _utcnow()
            db.flush()
            raise ProviderEnrollmentError("authorization_expired", "Provider authorization expired. Reauthorize before account discovery.")

        secret = _enrollment_reference_secret()
        projected: list[dict[str, Any]] = []
        seen: set[str] = set()
        for source in accounts:
            account_id = str(source.get("account_id") or "").strip()
            if not account_id or len(account_id) > 256:
                continue
            identity_scope = f"{workspace_id}:{row.id}:{account_id}"
            installation_hint = str(source.get("agent_installation_ref") or "").strip()
            if connector is not None and row.provider_key in {"mt5", "metatrader_5", "ninjatrader"}:
                if (
                    len(installation_hint) != 64
                    or any(character not in "0123456789abcdef" for character in installation_hint)
                ):
                    raise ProviderEnrollmentError(
                        "agent_inventory_reference_invalid",
                        "Native desktop account discovery must include a valid opaque installation reference.",
                        http_status=422,
                    )
                identity_scope = f"{identity_scope}:{installation_hint}"
            reference = hmac.new(
                secret,
                identity_scope.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            if reference in seen:
                continue
            seen.add(reference)
            agent_projection: dict[str, str] = {}
            agent_reference_fields = (
                ("agent_account_ref", "agent_account_ref"),
                ("agent_installation_ref", "agent_installation_ref"),
                ("agent_inventory_sha256", "agent_inventory_sha256"),
            )
            for source_key, stored_key in agent_reference_fields:
                value = source.get(source_key)
                if value is None:
                    continue
                candidate = str(value).strip()
                if (
                    len(candidate) != 64
                    or any(character not in "0123456789abcdef" for character in candidate)
                ):
                    raise ProviderEnrollmentError(
                        "agent_inventory_reference_invalid",
                        "The Windows Agent returned an invalid opaque inventory reference.",
                        http_status=422,
                    )
                agent_projection[stored_key] = candidate

            if connector is not None and row.provider_key in {"mt5", "metatrader_5", "ninjatrader"} and (
                set(agent_projection) != {
                    "agent_account_ref", "agent_installation_ref", "agent_inventory_sha256"
                }
            ):
                raise ProviderEnrollmentError(
                    "agent_mt5_inventory_binding_required",
                    "MT5 connector discovery must include the Agent's opaque account, installation and inventory references.",
                    http_status=422,
                )

            projected.append({
                "account_ref": reference,
                "account_identity_ciphertext": seal_provider_account_identity(account_id),
                "account_name": _safe_label(source.get("account_name"), 128),
                "account_type": _safe_label(source.get("account_type"), 64),
                "currency": _safe_label(source.get("currency"), 16),
                "status": _safe_label(source.get("status"), 48),
                "environment": str(source.get("environment") or (row.metadata_json or {}).get("environment") or "unknown"),
                "eligible": bool(source.get("eligible", True)),
                **agent_projection,
            })
        if not projected:
            raise ProviderEnrollmentError("account_discovery_empty", "No usable provider account identities were returned.", http_status=422)
        now = _utcnow()
        canonical_accounts = [
            {
                "account_ref": item["account_ref"],
                "account_name": item["account_name"],
                "account_type": item["account_type"],
                "currency": item["currency"],
                "status": item["status"],
                "environment": item["environment"],
                **{
                    key: item[key]
                    for key in (
                        "agent_account_ref",
                        "agent_installation_ref",
                        "agent_inventory_sha256",
                    )
                    if key in item
                },
            }
            for item in projected
        ]
        snapshot_sha256 = hashlib.sha256(
            json.dumps(
                canonical_accounts,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()

        # Reuse an identical, still-valid snapshot. A refresh after expiry must
        # receive a new revision even when the provider's account set is
        # unchanged; otherwise the workspace/enrollment/revision unique key
        # would reject the next discovery attempt.
        existing_snapshot = (
            db.query(ProviderAccountDiscoverySnapshotModel)
            .filter(
                ProviderAccountDiscoverySnapshotModel.workspace_id == int(workspace_id),
                ProviderAccountDiscoverySnapshotModel.enrollment_id == row.id,
                ProviderAccountDiscoverySnapshotModel.connector_id == (connector.id if connector is not None else None),
                ProviderAccountDiscoverySnapshotModel.snapshot_sha256 == snapshot_sha256,
                ProviderAccountDiscoverySnapshotModel.expires_at > now,
            )
            .order_by(ProviderAccountDiscoverySnapshotModel.observed_at.desc())
            .first()
        )
        if existing_snapshot is not None:
            snapshot = existing_snapshot
        else:
            revision = hashlib.sha256(
                f"{snapshot_sha256}:{uuid4().hex}".encode("utf-8")
            ).hexdigest()
            snapshot = ProviderAccountDiscoverySnapshotModel(
                id=str(uuid4()),
                workspace_id=int(workspace_id),
                enrollment_id=row.id,
                connector_id=connector.id if connector is not None else None,
                authorization_id=authorization.id if authorization is not None else None,
                provider_key=row.provider_key,
                revision=revision,
                snapshot_sha256=snapshot_sha256,
                accounts_json=projected,
                observed_at=now,
                expires_at=now + timedelta(minutes=DISCOVERY_SNAPSHOT_TTL_MINUTES),
                created_at=now,
            )
            db.add(snapshot)

        row.status = "account_selection_required"
        row.updated_at = now
        db.flush()
        return {
            "snapshot_id": snapshot.id,
            "revision": snapshot.revision,
            "observed_at": snapshot.observed_at.isoformat(),
            "expires_at": snapshot.expires_at.isoformat(),
            "accounts": [
                {key: value for key, value in item.items() if key not in {"account_identity_ciphertext"}}
                for item in (snapshot.accounts_json or [])
            ],
        }

    def select_account(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
        snapshot_id: str,
        revision: str,
        account_ref: str,
    ) -> dict[str, Any]:
        row = self._get(db, workspace_id=workspace_id, enrollment_id=enrollment_id, lock=True)
        self._require_owner(row, user_id=user_id)
        if row.status not in {"account_selection_required", "account_selected"}:
            raise ProviderEnrollmentError("account_selection_not_ready", "This enrollment is not awaiting account selection.")
        now = _utcnow()
        snapshot = (
            db.query(ProviderAccountDiscoverySnapshotModel)
            .filter(
                ProviderAccountDiscoverySnapshotModel.workspace_id == int(workspace_id),
                ProviderAccountDiscoverySnapshotModel.enrollment_id == row.id,
                ProviderAccountDiscoverySnapshotModel.id == str(snapshot_id),
                ProviderAccountDiscoverySnapshotModel.revision == str(revision),
                ProviderAccountDiscoverySnapshotModel.expires_at > now,
            )
            
            .first()
        )
        if snapshot is None:
            raise ProviderEnrollmentError("account_snapshot_stale", "Refresh account discovery before choosing an account.")
        if snapshot.connector_id is not None:
            # Native connector account discovery is authorized by the signed
            # connector identity that created this snapshot. The human user is
            # still required to review and select the account explicitly.
            connector = (
                db.query(ProviderConnectorModel)
                .filter(
                    ProviderConnectorModel.workspace_id == int(workspace_id),
                    ProviderConnectorModel.enrollment_id == row.id,
                    ProviderConnectorModel.id == snapshot.connector_id,
                )
                .first()
            )
            if connector is None or connector.status not in {"paired", "connected", "degraded", "disconnected"}:
                raise ProviderEnrollmentError("connector_not_operational", "The native connector that supplied this snapshot is no longer paired.")
            authorization = None
        else:
            authorization = (
                db.query(ProviderAuthorizationModel)
                .filter(
                    ProviderAuthorizationModel.workspace_id == int(workspace_id),
                    ProviderAuthorizationModel.enrollment_id == row.id,
                    ProviderAuthorizationModel.status == "authorized",
                )
                .with_for_update()
                .first()
            )
            if authorization is None:
                raise ProviderEnrollmentError("authorization_required", "Provider authorization is no longer active.")
        if authorization is not None and authorization.expires_at is not None and _is_expired(authorization.expires_at):
            authorization.status = "expired"
            authorization.credential_ciphertext = None
            authorization.updated_at = now
            row.status = "failed"
            row.terminal_reason_code = "provider_authorization_expired"
            row.updated_at = now
            db.flush()
            raise ProviderEnrollmentError("authorization_expired", "Provider authorization expired. Reauthorize before selecting an account.")
        selected = next(
            (x for x in (snapshot.accounts_json or []) if hmac.compare_digest(str(x.get("account_ref") or ""), str(account_ref))),
            None,
        )
        if selected is None or not selected.get("eligible"):
            raise ProviderEnrollmentError("account_not_in_snapshot", "The selected account is not in the current authorized account snapshot.", http_status=422)
        if row.status == "account_selected":
            # The browser may lose the response after this transaction commits.
            # Treat an exact replay of the same snapshot/account as success,
            # but never allow a retry to silently switch the selected account.
            if (
                str(row.selected_snapshot_id or "") != str(snapshot.id)
                or str(row.selected_snapshot_revision or "") != str(snapshot.revision)
                or not hmac.compare_digest(str(row.selected_account_ref or ""), str(account_ref))
            ):
                raise ProviderEnrollmentError(
                    "account_selection_conflict",
                    "A different cTrader account is already selected for this enrollment. Start a fresh enrollment to change the approved account.",
                )
        else:
            row.selected_snapshot_id = snapshot.id
            row.selected_snapshot_revision = snapshot.revision
            row.selected_account_ref = str(account_ref)
            row.status = "account_selected"
            row.updated_at = now
            db.flush()
        return {
            "enrollment_id": row.id,
            "status": row.status,
            "selected_account": {
                key: selected.get(key)
                for key in ("account_ref", "account_name", "account_type", "currency", "environment")
            },
        }

    def selected_account_identity(
        self, db: Session, *, workspace_id: int, enrollment_id: str, user_id: int
    ) -> str:
        row = self._get(db, workspace_id=workspace_id, enrollment_id=enrollment_id, lock=True)
        self._require_owner(row, user_id=user_id)
        if row.status in {"cancelled", "expired", "failed"}:
            raise ProviderEnrollmentError("enrollment_not_active", "This enrollment is no longer active.")
        if row.status != "account_selected" or not row.selected_snapshot_id or not row.selected_account_ref:
            raise ProviderEnrollmentError("account_selection_required", "Select an account before finalizing this enrollment.")
        snapshot = (
            db.query(ProviderAccountDiscoverySnapshotModel)
            .filter(
                ProviderAccountDiscoverySnapshotModel.workspace_id == int(workspace_id),
                ProviderAccountDiscoverySnapshotModel.enrollment_id == row.id,
                ProviderAccountDiscoverySnapshotModel.id == row.selected_snapshot_id,
                ProviderAccountDiscoverySnapshotModel.revision == row.selected_snapshot_revision,
                ProviderAccountDiscoverySnapshotModel.expires_at > _utcnow(),
            )
            .first()
        )
        if snapshot is None:
            raise ProviderEnrollmentError("account_snapshot_stale", "The selected account snapshot expired. Refresh and select again.")
        selected = next(
            (x for x in (snapshot.accounts_json or []) if x.get("account_ref") == row.selected_account_ref),
            None,
        )
        if selected is None:
            raise ProviderEnrollmentError("account_not_in_snapshot", "The selected account is no longer in the authorized snapshot.")
        try:
            return open_provider_account_identity(str(selected["account_identity_ciphertext"]))
        except (KeyError, CredentialReferenceError):
            raise ProviderEnrollmentError("account_identity_unavailable", "The selected provider account identity is unavailable.", http_status=503) from None

    @staticmethod
    def _provider_display_name(provider_key: str) -> str:
        labels = {
            "ctrader": "cTrader",
            "tradestation": "TradeStation",
            "metatrader_4": "MetaTrader 4",
            "metatrader_5": "MetaTrader 5",
            "interactive_brokers": "Interactive Brokers",
            "binance": "Binance",
        }
        normalized = str(provider_key or "").strip().lower()
        return labels.get(normalized, normalized.replace("_", " ").title())

    def _ensure_oauth_authentication_evidence(
        self,
        db: Session,
        *,
        row: ProviderEnrollmentModel,
        binding: ProviderConnectionAccountBindingModel,
        authorization: ProviderAuthorizationModel,
    ) -> tuple[str | None, bool]:
        """Project the finalized, provider-authorized account into the canonical V2 Registry.

        OAuth authorization and account selection are durable source facts, not
        merely connection metadata. The projection deliberately contains no
        authorization code, access/refresh token, ciphertext or vault reference.
        """
        authorization_method = str(getattr(row, "authorization_method", "") or "").strip().lower()
        if authorization_method != "oauth":
            # Native connectors must supply their own authenticated-handshake
            # evidence; an OAuth record must never be invented for them.
            return None, False
        if authorization is None or str(authorization.status or "").lower() != "authorized":
            return None, False
        if (
            int(binding.workspace_id) != int(row.workspace_id)
            or str(binding.enrollment_id) != str(row.id)
            or str(binding.provider_connection_id) == ""
            or str(binding.authorization_id or "") != str(authorization.id)
        ):
            raise ProviderEnrollmentError(
                "authentication_evidence_binding_mismatch",
                "The provider authorization is not bound to the finalized enrollment and selected account.",
                http_status=409,
            )
        if authorization.authorized_at is None:
            raise ProviderEnrollmentError(
                "authentication_observation_missing",
                "The provider did not persist an authorization timestamp. Reauthorize before using this account for claim verification.",
                http_status=409,
            )

        from app.models.evidence_registry import EvidenceRegistryModel
        from app.services.evidence_registry_v2.persistence.database import (
            database_evidence_registry_persistence,
        )
        from app.services.provider_source_context.service import provider_source_context_service
        from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
            EvidenceLifecycle,
            EvidenceRegistryRecord,
            ProviderIdentity,
        )

        authorized_at = authorization.authorized_at
        if authorized_at.tzinfo is None or authorized_at.utcoffset() is None:
            authorized_at = authorized_at.replace(tzinfo=timezone.utc)
        else:
            authorized_at = authorized_at.astimezone(timezone.utc)
        now = _utcnow()
        # The source event time is preserved in observed_at; registered_at is
        # the actual time this canonical projection is written to the Registry.
        registered_at = now

        projection = dict(binding.account_projection_json or {})
        try:
            provider_account_id = open_provider_account_identity(
                str(binding.account_identity_ciphertext or "")
            )
        except (CredentialReferenceError, ValueError, TypeError):
            raise ProviderEnrollmentError(
                "authentication_account_identity_unavailable",
                "The selected provider account identity could not be opened from its protected binding. Refresh account discovery and select the account again.",
                http_status=503,
            ) from None
        if not provider_account_id:
            raise ProviderEnrollmentError(
                "authentication_account_identity_unavailable",
                "The selected provider account identity is missing from its protected binding.",
                http_status=503,
            )

        authorization_context = dict(authorization.authorization_context_json or {})
        scopes = sorted({
            str(value).strip()
            for value in (authorization.scopes or [])
            if str(value).strip()
        })
        if not scopes:
            raise ProviderEnrollmentError(
                "authentication_permissions_unavailable",
                "The provider authorization has no persisted permission scopes. Reauthorize before using this account for claim verification.",
                http_status=409,
            )

        source_binding = provider_source_context_service.get_connection_binding(
            workspace_id=int(row.workspace_id),
            provider_connection_id=str(binding.provider_connection_id),
            db_session=db,
        )
        psc_id = str(source_binding.get("psc_id") or "").strip() if source_binding else None
        provider_name = self._provider_display_name(str(row.provider_key))
        provider_platform = str(row.provider_key).strip().lower()
        environment = str(
            projection.get("environment")
            or dict(row.metadata_json or {}).get("environment")
            or authorization_context.get("environment")
            or ""
        ).strip().lower() or None
        account_name = str(projection.get("account_name") or "").strip() or None
        account_currency = str(projection.get("currency") or "").strip().upper() or None
        account_type = str(projection.get("account_type") or "").strip() or None
        subject_ref_hash = str(authorization.provider_subject_ref_hash or "").strip() or None
        authorization_id = str(authorization.id)
        enrollment_id_value = str(row.id)
        connection_id = str(binding.provider_connection_id)
        binding_id = str(binding.id)

        identity_material = {
            "evidence_type": "AUTHENTICATION",
            "workspace_id": int(row.workspace_id),
            "provider_key": provider_platform,
            "provider_authorization_id": authorization_id,
            "provider_enrollment_id": enrollment_id_value,
            "provider_connection_id": connection_id,
            "provider_account_id": str(provider_account_id),
            "binding_id": binding_id,
            "authorized_at": authorized_at.isoformat(),
            "scopes": scopes,
            "provider_subject_ref_hash": subject_ref_hash,
        }
        identity_json = json.dumps(
            identity_material,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        evidence_hash = hashlib.sha256(identity_json.encode("utf-8")).hexdigest()
        canonical_key = (
            f"provider-authentication:{int(row.workspace_id)}:"
            f"{authorization_id}:{binding_id}:{authorized_at.isoformat()}"
        )
        canonical_evidence_id = "CE-" + hashlib.sha256(
            canonical_key.encode("utf-8")
        ).hexdigest()[:32].upper()

        existing = (
            db.query(EvidenceRegistryModel)
            .filter(
                EvidenceRegistryModel.workspace_id == int(row.workspace_id),
                EvidenceRegistryModel.canonical_evidence_id == canonical_evidence_id,
            )
            .first()
        )
        if existing is not None:
            if (
                str(existing.evidence_hash) != evidence_hash
                or str(existing.evidence_type).strip().upper() != "AUTHENTICATION"
            ):
                raise ProviderEnrollmentError(
                    "authentication_evidence_identity_conflict",
                    "An existing canonical authentication record conflicts with the finalized provider authorization.",
                    http_status=409,
                )
            return canonical_evidence_id, False

        observed_at = authorized_at.isoformat()
        synchronized_at = now.isoformat()
        auth_metadata = {
            "active": True,
            "authenticated": True,
            "authentication_id": authorization_id,
            "token_present": True,
            "api_key_present": False,
            "certificate_present": False,
            "authentication_method": authorization_method,
            "authentication_state": "AUTHORIZED",
            "authorization_status_at_observation": "AUTHORIZED",
            "authorization_record_id": authorization_id,
            "authorization_permissions": scopes,
            "authentication_permissions": scopes,
            "permissions": scopes,
            "provider_reference": authorization_id,
            "provider_reference_type": "ttl_authorization_record_id",
            "provider_authorization_id": authorization_id,
            "provider_enrollment_id": enrollment_id_value,
            "provider_connection_id": connection_id,
            "provider_account_binding_id": binding_id,
            "provider_subject_ref_hash": subject_ref_hash,
            "account_id": str(provider_account_id),
            "provider_account_id": str(provider_account_id),
            "account_name": account_name,
            "account_type": account_type,
            "environment": environment,
            "account_environment": environment,
            "account_currency": account_currency,
            "currency": account_currency,
            "account_state": environment,
            "source": provider_name,
            "provenance_level": "PROVIDER_AUTHORIZATION",
            "native_identifiers": {"provider_account_id": str(provider_account_id)},
            "synchronization": {
                "source_engine": "DESKTOP_TRADING_ENGINE",
                "method": "provider_enrollment_oauth",
                "batch": enrollment_id_value,
                "session": f"{provider_platform}:{provider_account_id}:authorization",
                "observed_at": observed_at,
                "registered_at": synchronized_at,
            },
            "timestamp": observed_at,
            "observed_at": observed_at,
            "authorized_at": observed_at,
            "registered_at": synchronized_at,
            "synchronized_at": synchronized_at,
            "source_engine": "DESKTOP_TRADING_ENGINE",
            "acquisition_engine": "DESKTOP_TRADING_ENGINE",
            "evidence_origin": "PROVIDER_ENROLLMENT",
            "origin": "ACQUISITION",
            "synchronization_method": "provider_enrollment_oauth",
            "synchronization_id": authorization_id,
            "synchronization_batch": enrollment_id_value,
            "synchronization_session": f"{provider_platform}:{provider_account_id}:authorization",
            "credential_material_exposed": False,
            "provider_source_context_id": psc_id,
        }
        access_token_expiry = str(
            authorization_context.get("access_token_expires_at") or ""
        ).strip() or None
        if access_token_expiry:
            auth_metadata["access_token_expiry"] = access_token_expiry
            auth_metadata["token_expiration"] = access_token_expiry
        grant_expiry = getattr(authorization, "expires_at", None)
        if grant_expiry is not None:
            if grant_expiry.tzinfo is None or grant_expiry.utcoffset() is None:
                grant_expiry = grant_expiry.replace(tzinfo=timezone.utc)
            else:
                grant_expiry = grant_expiry.astimezone(timezone.utc)
            auth_metadata["authorization_expires_at"] = grant_expiry.isoformat()

        provider_identity = ProviderIdentity(
            provider_name=provider_name,
            provider_platform=provider_platform,
            broker_server=None,
            broker_account_id=str(provider_account_id),
            broker_account_name=account_name,
            account_state=environment,
            account_currency=account_currency,
        )
        record = EvidenceRegistryRecord(
            canonical_evidence_id=canonical_evidence_id,
            provider=provider_identity,
            workspace_id=int(row.workspace_id),
            provider_id=f"{provider_platform}:{provider_account_id}:authorization",
            evidence_hash=evidence_hash,
            evidence_type="AUTHENTICATION",
            evidence_version=1,
            lifecycle=EvidenceLifecycle.REGISTERED,
            synchronization_batch=enrollment_id_value,
            synchronization_session=f"{provider_platform}:{provider_account_id}:authorization",
            registered_at=registered_at,
            metadata=dict(auth_metadata),
        )
        canonical_payload = {
            "timing": {"observed_at": observed_at},
            "identity": {
                "evidence_hash": evidence_hash,
                "evidence_version": 1,
                "canonical_evidence_id": canonical_evidence_id,
            },
            "metadata": {
                **auth_metadata,
                "authenticated_principal_ref_hash": subject_ref_hash,
                "account_context": {
                    "provider_connection_id": connection_id,
                    "provider_account_id": str(provider_account_id),
                    "account_name": account_name,
                    "account_type": account_type,
                    "environment": environment,
                    "currency": account_currency,
                },
                "authorization_context": {
                    "authorization_id": authorization_id,
                    "method": authorization_method,
                    "status": "AUTHORIZED",
                    "permissions": scopes,
                    "authorized_at": observed_at,
                    "provider_subject_ref_hash": subject_ref_hash,
                },
            },
            "provider": {
                "provider_name": provider_name,
                "provider_platform": provider_platform,
                "broker_account_id": str(provider_account_id),
                "broker_account_name": account_name,
                "account_state": environment,
                "account_currency": account_currency,
            },
            "provenance": {
                "workspace_id": int(row.workspace_id),
                "provider_enrollment_id": enrollment_id_value,
                "provider_authorization_id": authorization_id,
                "provider_connection_id": connection_id,
                "provider_account_binding_id": binding_id,
                "provider_source_context_id": psc_id,
                "source_engine": "DESKTOP_TRADING_ENGINE",
                "evidence_origin": "PROVIDER_ENROLLMENT",
                "observed_at": observed_at,
                "received_at": synchronized_at,
            },
        }
        provenance_payload = {
            "workspace_id": int(row.workspace_id),
            "canonical_evidence_id": canonical_evidence_id,
            "evidence_hash": evidence_hash,
            "provider_name": provider_name,
            "provider_platform": provider_platform,
            "broker_account_id": str(provider_account_id),
            "source_engine": "DESKTOP_TRADING_ENGINE",
            "evidence_origin": "PROVIDER_ENROLLMENT",
            "provider_enrollment_id": enrollment_id_value,
            "provider_authorization_id": authorization_id,
            "provider_connection_id": connection_id,
            "provider_account_binding_id": binding_id,
            "provider_source_context_id": psc_id,
            "observed_at": observed_at,
            "received_at": synchronized_at,
        }
        payload_json = json.dumps(
            {"canonical": canonical_payload, "provenance": provenance_payload},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        database_evidence_registry_persistence.save(
            record,
            canonical_payload=canonical_payload,
            provenance_payload=provenance_payload,
            payload_hash=hashlib.sha256(payload_json.encode("utf-8")).hexdigest(),
            evidence_payload_size=len(payload_json.encode("utf-8")),
            db_session=db,
        )
        return canonical_evidence_id, True

    def reconcile_completed_enrollment_authentication_evidence(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
    ) -> dict[str, Any]:
        """Idempotently backfill a verified OAuth event for completed enrollments."""
        row = self._get(
            db,
            workspace_id=workspace_id,
            enrollment_id=enrollment_id,
            lock=True,
        )
        self._require_owner(row, user_id=user_id)
        if str(row.status).lower() != "completed":
            raise ProviderEnrollmentError(
                "enrollment_not_completed",
                "Only a completed provider enrollment can reconcile its authentication evidence.",
            )
        binding = (
            db.query(ProviderConnectionAccountBindingModel)
            .filter(
                ProviderConnectionAccountBindingModel.workspace_id == int(workspace_id),
                ProviderConnectionAccountBindingModel.enrollment_id == row.id,
            )
            .first()
        )
        if binding is None:
            raise ProviderEnrollmentError(
                "provider_account_binding_missing",
                "The completed enrollment has no canonical provider-account binding.",
                http_status=409,
            )
        if not binding.authorization_id:
            return {
                "enrollment_id": row.id,
                "status": "not_applicable",
                "reason": "The binding is not backed by OAuth authorization.",
            }
        authorization = (
            db.query(ProviderAuthorizationModel)
            .filter(
                ProviderAuthorizationModel.workspace_id == int(workspace_id),
                ProviderAuthorizationModel.enrollment_id == row.id,
                ProviderAuthorizationModel.id == binding.authorization_id,
            )
            .first()
        )
        if authorization is None:
            raise ProviderEnrollmentError(
                "provider_authorization_missing",
                "The account binding references a provider authorization record that is unavailable.",
                http_status=409,
            )
        evidence_id, created = self._ensure_oauth_authentication_evidence(
            db,
            row=row,
            binding=binding,
            authorization=authorization,
        )
        db.flush()
        return {
            "enrollment_id": row.id,
            "provider_connection_id": str(binding.provider_connection_id),
            "evidence_type": "AUTHENTICATION",
            "canonical_evidence_id": evidence_id,
            "status": "registered" if created else "already_registered",
            "provider_source_context_linked": bool(
                evidence_id and self._authentication_evidence_has_source_context(db, evidence_id)
            ),
        }

    @staticmethod
    def _authentication_evidence_has_source_context(db: Session, evidence_id: str) -> bool:
        from app.models.evidence_registry import EvidenceRegistryModel

        record = (
            db.query(EvidenceRegistryModel)
            .filter(EvidenceRegistryModel.canonical_evidence_id == str(evidence_id))
            .first()
        )
        return bool(
            record
            and isinstance(record.metadata_payload, dict)
            and record.metadata_payload.get("provider_source_context_id")
        )

    def finalize_enrollment(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
        provider_connection_id: str,
    ) -> dict[str, Any]:
        """Bind the selected account to one canonical ProviderConnection exactly once."""
        row = self._get(db, workspace_id=workspace_id, enrollment_id=enrollment_id, lock=True)
        self._require_owner(row, user_id=user_id)
        existing = (
            db.query(ProviderConnectionAccountBindingModel)
            .filter(
                ProviderConnectionAccountBindingModel.workspace_id == int(workspace_id),
                ProviderConnectionAccountBindingModel.enrollment_id == row.id,
            )
            
            .first()
        )
        if row.status == "completed" and existing is not None:
            if str(existing.provider_connection_id) != str(provider_connection_id):
                raise ProviderEnrollmentError("finalization_conflict", "This enrollment was already finalized to a different Provider Connection.")
            authorization = (
                db.query(ProviderAuthorizationModel)
                .filter(
                    ProviderAuthorizationModel.workspace_id == int(workspace_id),
                    ProviderAuthorizationModel.enrollment_id == row.id,
                    ProviderAuthorizationModel.id == existing.authorization_id,
                )
                .first()
                if existing.authorization_id
                else None
            )
            if authorization is not None:
                self._ensure_oauth_authentication_evidence(
                    db,
                    row=row,
                    binding=existing,
                    authorization=authorization,
                )
                db.flush()
            return {
                "enrollment_id": row.id,
                "provider_connection_id": existing.provider_connection_id,
                "status": "completed",
                "account_ref": existing.account_ref,
            }
        if row.status != "account_selected" or not row.selected_snapshot_id or not row.selected_account_ref:
            raise ProviderEnrollmentError("account_selection_required", "Select an authorized cTrader account before finalizing.")
        if existing is not None:
            if str(existing.provider_connection_id) != str(provider_connection_id):
                raise ProviderEnrollmentError("finalization_conflict", "This enrollment is already bound to another Provider Connection.")
            row.status = "completed"
            row.updated_at = _utcnow()
            db.flush()
            authorization = (
                db.query(ProviderAuthorizationModel)
                .filter(
                    ProviderAuthorizationModel.workspace_id == int(workspace_id),
                    ProviderAuthorizationModel.enrollment_id == row.id,
                    ProviderAuthorizationModel.id == existing.authorization_id,
                )
                .first()
                if existing.authorization_id
                else None
            )
            if authorization is not None:
                self._ensure_oauth_authentication_evidence(
                    db,
                    row=row,
                    binding=existing,
                    authorization=authorization,
                )
                db.flush()
            return {
                "enrollment_id": row.id,
                "provider_connection_id": existing.provider_connection_id,
                "status": "completed",
                "account_ref": existing.account_ref,
            }
        snapshot = (
            db.query(ProviderAccountDiscoverySnapshotModel)
            .filter(
                ProviderAccountDiscoverySnapshotModel.workspace_id == int(workspace_id),
                ProviderAccountDiscoverySnapshotModel.enrollment_id == row.id,
                ProviderAccountDiscoverySnapshotModel.id == row.selected_snapshot_id,
                ProviderAccountDiscoverySnapshotModel.revision == row.selected_snapshot_revision,
                ProviderAccountDiscoverySnapshotModel.expires_at > _utcnow(),
            )
            
            .first()
        )
        if snapshot is None:
            raise ProviderEnrollmentError("account_snapshot_stale", "The selected cTrader account snapshot expired. Discover accounts again.")
        selected = next(
            (
                item for item in (snapshot.accounts_json or [])
                if hmac.compare_digest(str(item.get("account_ref") or ""), str(row.selected_account_ref))
            ),
            None,
        )
        if selected is None or not selected.get("eligible"):
            raise ProviderEnrollmentError("account_not_in_snapshot", "The selected cTrader account is no longer in the authorized snapshot.")
        if snapshot.connector_id is not None:
            # Native connector snapshots have no OAuth authorization row.
            # Require the same connector to remain operational at finalization.
            connector = (
                db.query(ProviderConnectorModel)
                .filter(
                    ProviderConnectorModel.workspace_id == int(workspace_id),
                    ProviderConnectorModel.enrollment_id == row.id,
                    ProviderConnectorModel.id == snapshot.connector_id,
                )
                .with_for_update()
                .first()
            )
            if connector is None or connector.status not in {"paired", "connected", "degraded", "disconnected"}:
                raise ProviderEnrollmentError(
                    "connector_not_operational",
                    "The native connector that supplied this account snapshot is no longer paired.",
                )
            authorization = None
        else:
            authorization = (
                db.query(ProviderAuthorizationModel)
                .filter(
                    ProviderAuthorizationModel.workspace_id == int(workspace_id),
                    ProviderAuthorizationModel.enrollment_id == row.id,
                )
                .with_for_update()
                .first()
            )
            if authorization is None or authorization.status != "authorized":
                raise ProviderEnrollmentError("authorization_required", "The provider OAuth grant is no longer active.")
            if authorization.expires_at is not None and _is_expired(authorization.expires_at):
                authorization.status = "expired"
                authorization.credential_ciphertext = None
                authorization.updated_at = _utcnow()
                row.status = "failed"
                row.terminal_reason_code = "provider_authorization_expired"
                row.updated_at = _utcnow()
                db.flush()
                raise ProviderEnrollmentError(
                    "authorization_expired",
                    "Provider authorization expired before enrollment finalization.",
                )
            authorization.credential_ciphertext = None
            authorization.credential_vault_ref = f"provider_connection:{provider_connection_id}"
            authorization.updated_at = _utcnow()
        binding = ProviderConnectionAccountBindingModel(
            id=str(uuid4()),
            workspace_id=int(workspace_id),
            provider_connection_id=str(provider_connection_id),
            enrollment_id=row.id,
            authorization_id=authorization.id if authorization is not None else None,
            connector_id=snapshot.connector_id,
            snapshot_id=snapshot.id,
            account_ref=str(row.selected_account_ref),
            account_identity_ciphertext=str(selected.get("account_identity_ciphertext") or ""),
            account_projection_json={
                key: selected.get(key)
                for key in (
                    "account_name", "account_type", "currency", "status", "environment",
                    "agent_account_ref", "agent_installation_ref", "agent_inventory_sha256",
                )
                if key in selected
            },
            approved_by_user_id=int(user_id),
            approved_at=_utcnow(),
            created_at=_utcnow(),
        )
        db.add(binding)
        row.status = "completed"
        row.metadata_json = {
            **dict(row.metadata_json or {}),
            "finalized_provider_connection_id": str(provider_connection_id),
        }
        row.updated_at = _utcnow()
        db.flush()
        if authorization is not None:
            self._ensure_oauth_authentication_evidence(
                db,
                row=row,
                binding=binding,
                authorization=authorization,
            )
            db.flush()
        return {
            "enrollment_id": row.id,
            "provider_connection_id": str(provider_connection_id),
            "status": "completed",
            "account_ref": str(row.selected_account_ref),
            "selected_account": {
                key: selected.get(key)
                for key in ("account_name", "account_type", "currency", "environment")
            },
        }

    @staticmethod
    def connector_pairing_proof_message(
        *,
        workspace_id: int,
        enrollment_id: str,
        connector_id: str,
        public_key_fingerprint: str,
        challenge: str,
    ) -> bytes:
        """Canonical Ed25519 proof payload for one enrollment-bound challenge."""
        payload = {
            "type": "ttl-provider-connector-pairing-v1",
            "workspace_id": int(workspace_id),
            "enrollment_id": str(enrollment_id),
            "connector_id": str(connector_id),
            "public_key_fingerprint": str(public_key_fingerprint),
            "challenge": str(challenge),
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")

    @staticmethod
    def _connector_public_key(value: str) -> tuple[Ed25519PublicKey, str, str]:
        pem = str(value or "").strip()
        if not pem or len(pem) > 4096:
            raise ProviderEnrollmentError(
                "connector_public_key_invalid",
                "Provide a valid Ed25519 public key in PEM format.",
                http_status=422,
            )
        try:
            loaded = serialization.load_pem_public_key(pem.encode("ascii"))
        except Exception:
            raise ProviderEnrollmentError(
                "connector_public_key_invalid",
                "The connector public key PEM could not be parsed.",
                http_status=422,
            ) from None
        if not isinstance(loaded, Ed25519PublicKey):
            raise ProviderEnrollmentError(
                "connector_public_key_algorithm_invalid",
                "Only Ed25519 connector public keys are supported.",
                http_status=422,
            )
        raw = loaded.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        fingerprint = hashlib.sha256(raw).hexdigest()
        normalized_pem = loaded.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")
        return loaded, normalized_pem, fingerprint

    @staticmethod
    def _connector_command_safe_json(
        value: Mapping[str, Any] | None,
        *,
        maximum_bytes: int,
    ) -> dict[str, Any]:
        if value is None:
            return {}
        if not isinstance(value, Mapping):
            raise ProviderEnrollmentError(
                "connector_payload_invalid",
                "Connector command payloads and responses must be JSON objects.",
                http_status=422,
            )
        blocked = {
            "password", "passwd", "secret", "client_secret", "access_token",
            "refresh_token", "authorization", "private_key", "credential",
            "pairing_token", "connector_token", "bearer_token",
        }

        def validate(item: Any, depth: int = 0) -> Any:
            if depth > 8:
                raise ProviderEnrollmentError(
                    "connector_payload_too_deep",
                    "Connector JSON nesting exceeds the allowed depth.",
                    http_status=422,
                )
            if item is None or isinstance(item, (str, int, float, bool)):
                if isinstance(item, str) and len(item) > 8192:
                    raise ProviderEnrollmentError(
                        "connector_payload_value_too_large",
                        "Connector string values are limited to 8192 characters.",
                        http_status=422,
                    )
                return item
            if isinstance(item, list):
                if len(item) > 500:
                    raise ProviderEnrollmentError(
                        "connector_payload_array_too_large",
                        "Connector arrays are limited to 500 entries.",
                        http_status=422,
                    )
                return [validate(child, depth + 1) for child in item]
            if isinstance(item, Mapping):
                result: dict[str, Any] = {}
                for key, child in item.items():
                    normalized = re.sub(r"[^a-z0-9]+", "_", str(key).lower()).strip("_")
                    if normalized in blocked or any(
                        marker in normalized
                        for marker in ("password", "secret", "token", "private_key", "credential")
                    ):
                        raise ProviderEnrollmentError(
                            "connector_payload_secret_field",
                            "Connector payloads cannot contain secrets, credentials or bearer tokens.",
                            http_status=422,
                        )
                    result[str(key)[:128]] = validate(child, depth + 1)
                return result
            raise ProviderEnrollmentError(
                "connector_payload_type_invalid",
                "Connector payload contains an unsupported value type.",
                http_status=422,
            )

        cleaned = validate(value)
        encoded = json.dumps(cleaned, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(encoded) > maximum_bytes:
            raise ProviderEnrollmentError(
                "connector_payload_too_large",
                f"Connector payloads are limited to {maximum_bytes} bytes.",
                http_status=413,
            )
        return cleaned

    @staticmethod
    def _redact_native_records_for_storage(records: list[Any]) -> list[dict[str, Any]]:
        """Validate bounded native records and redact raw account identifiers before storage."""
        if not isinstance(records, list) or len(records) > 500:
            raise ProviderEnrollmentError(
                "connector_sync_records_invalid",
                "A successful synchronization command must return a records array containing at most 500 evidence records.",
                http_status=422,
            )
        blocked_account_keys = {
            "accountid", "ctidtraderaccountid", "brokeraccountid",
            "provideraccountid", "accountnumber", "login",
        }

        def redact_raw_payload(value: Any) -> Any:
            if isinstance(value, Mapping):
                sanitized: dict[str, Any] = {}
                for key, item in value.items():
                    normalized_key = "".join(
                        character for character in str(key).strip().lower()
                        if character.isalnum()
                    )
                    if normalized_key in blocked_account_keys:
                        continue
                    sanitized[str(key)] = redact_raw_payload(item)
                return sanitized
            if isinstance(value, list):
                return [redact_raw_payload(item) for item in value]
            return value

        sanitized_records: list[dict[str, Any]] = []
        for record in records:
            if not isinstance(record, Mapping):
                raise ProviderEnrollmentError(
                    "connector_sync_record_invalid",
                    "Every synchronization record must be a JSON object.",
                    http_status=422,
                )
            sanitized = dict(record)
            if "raw_payload" in sanitized:
                if not isinstance(sanitized["raw_payload"], Mapping):
                    raise ProviderEnrollmentError(
                        "connector_sync_raw_payload_invalid",
                        "The raw_payload field must be a JSON object.",
                        http_status=422,
                    )
                sanitized["raw_payload"] = redact_raw_payload(sanitized["raw_payload"])
            sanitized_records.append(sanitized)
        return sanitized_records

    def attach_connector(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        user_id: int,
        public_key: str,
        software_name: str,
        software_version: str,
        device_label: str,
    ) -> dict[str, Any]:
        row = self._get(db, workspace_id=workspace_id, enrollment_id=enrollment_id, lock=True)
        self._require_owner(row, user_id=user_id)
        if row.status in {"cancelled", "expired", "failed"}:
            raise ProviderEnrollmentError(
                "enrollment_terminal",
                "A cancelled, expired or failed enrollment cannot register or renew a connector.",
            )
        descriptor = PROVIDER_ENROLLMENT_CATALOG[row.provider_key]
        if not descriptor["connector_required"]:
            raise ProviderEnrollmentError("connector_not_required", "This provider uses a direct authorization flow.")
        if descriptor["availability"] != "available":
            raise ProviderEnrollmentError("connector_not_available", str(descriptor["notes"]))

        _key, normalized_pem, fingerprint = self._connector_public_key(public_key)
        connector = (
            db.query(ProviderConnectorModel)
            .filter(
                ProviderConnectorModel.workspace_id == int(workspace_id),
                ProviderConnectorModel.public_key_fingerprint == fingerprint,
            )
            .with_for_update()
            .first()
        )
        now = _utcnow()
        challenge = secrets.token_urlsafe(32)
        challenge_expires = now + timedelta(minutes=10)
        if connector is not None:
            if str(connector.enrollment_id) != str(row.id):
                raise ProviderEnrollmentError(
                    "connector_key_already_registered",
                    "This public key is already registered to another enrollment in the workspace.",
                )
            if connector.status == "revoked":
                raise ProviderEnrollmentError(
                    "connector_revoked",
                    "A revoked connector identity cannot be paired again. Create a new key pair.",
                )
            connector.pairing_challenge_hash = hashlib.sha256(challenge.encode("utf-8")).hexdigest()
            connector.pairing_expires_at = challenge_expires
            connector.credential_token_hash = None
            connector.credential_issued_at = None
            connector.credential_expires_at = None
            connector.status = "pending"
            connector.updated_at = now
        else:
            connector = ProviderConnectorModel(
                id=str(uuid4()),
                workspace_id=int(workspace_id),
                enrollment_id=row.id,
                provider_key=row.provider_key,
                public_key=normalized_pem,
                public_key_fingerprint=fingerprint,
                software_name=_safe_label(software_name, 96) or "TTL Connector",
                software_version=_safe_label(software_version, 64) or "unknown",
                device_label=_safe_label(device_label, 128) or "Customer device",
                status="pending",
                pairing_challenge_hash=hashlib.sha256(challenge.encode("utf-8")).hexdigest(),
                pairing_expires_at=challenge_expires,
                created_at=now,
                updated_at=now,
            )
            db.add(connector)
        # Re-pairing an expired credential on a finalized enrollment must
        # not reopen the enrollment or discard its approved account binding.
        if row.status != "completed":
            row.status = "connector_pairing_required"
            row.updated_at = now
        proof_message = self.connector_pairing_proof_message(
            workspace_id=workspace_id,
            enrollment_id=row.id,
            connector_id=connector.id,
            public_key_fingerprint=fingerprint,
            challenge=challenge,
        )
        db.flush()
        return {
            "connector_id": connector.id,
            "status": connector.status,
            "fingerprint": fingerprint,
            "challenge": challenge,
            "proof_message": base64.urlsafe_b64encode(proof_message).decode("ascii").rstrip("="),
            "challenge_expires_at": challenge_expires.isoformat(),
        }

    def pair_connector(
        self,
        db: Session,
        *,
        workspace_id: int,
        connector_id: str,
        challenge: str,
        signature: str,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        # Human callers must still own the enrollment. The device route may
        # omit user_id only after the database pairing verifier has returned
        # the exact connector/workspace identity and the connector RLS scope
        # has been established for this request.
        # Discover the enrollment identity without locking the connector,
        # then lock in the same enrollment -> connector order used by human
        # enrollment operations. Expiry processing can revoke the connector
        # before a pairing proof is accepted.
        connector_identity = (
            db.query(ProviderConnectorModel)
            .filter(
                ProviderConnectorModel.workspace_id == int(workspace_id),
                ProviderConnectorModel.id == str(connector_id),
            )
            .first()
        )
        if connector_identity is None:
            raise ProviderEnrollmentError("connector_not_found", "The connector was not found in this workspace.", http_status=404)
        enrollment = self._get(
            db,
            workspace_id=workspace_id,
            enrollment_id=connector_identity.enrollment_id,
            lock=True,
        )
        if user_id is not None:
            self._require_owner(enrollment, user_id=user_id)
        if enrollment.status in {"cancelled", "expired", "failed"}:
            raise ProviderEnrollmentError(
                "connector_enrollment_closed",
                "A connector cannot be paired for a cancelled, expired or failed enrollment.",
            )
        connector = (
            db.query(ProviderConnectorModel)
            .filter(
                ProviderConnectorModel.workspace_id == int(workspace_id),
                ProviderConnectorModel.id == str(connector_id),
                ProviderConnectorModel.enrollment_id == enrollment.id,
            )
            .with_for_update()
            .first()
        )
        if connector is None:
            raise ProviderEnrollmentError("connector_not_found", "The connector no longer belongs to this enrollment.", http_status=404)
        if connector.status != "pending" or not connector.pairing_challenge_hash:
            raise ProviderEnrollmentError("connector_pairing_not_pending", "This connector has no active pairing challenge.")
        now = _utcnow()
        if connector.pairing_expires_at is None or _is_expired(connector.pairing_expires_at):
            connector.status = "failed"
            connector.pairing_challenge_hash = None
            connector.pairing_expires_at = None
            connector.updated_at = now
            db.flush()
            raise ProviderEnrollmentError("connector_pairing_expired", "The connector pairing challenge expired. Start pairing again.")
        normalized_challenge = str(challenge or "").strip()
        digest = hashlib.sha256(normalized_challenge.encode("utf-8")).hexdigest()
        if not normalized_challenge or not hmac.compare_digest(
            str(connector.pairing_challenge_hash), digest
        ):
            raise ProviderEnrollmentError("connector_pairing_challenge_invalid", "The connector pairing challenge is invalid.", http_status=403)
        try:
            signature_raw = base64.urlsafe_b64decode(
                str(signature or "").strip() + "=" * (-len(str(signature or "").strip()) % 4)
            )
            public_key = serialization.load_pem_public_key(str(connector.public_key).encode("ascii"))
            if not isinstance(public_key, Ed25519PublicKey):
                raise ValueError("unsupported public key")
            message = self.connector_pairing_proof_message(
                workspace_id=workspace_id,
                enrollment_id=connector.enrollment_id,
                connector_id=connector.id,
                public_key_fingerprint=connector.public_key_fingerprint,
                challenge=normalized_challenge,
            )
            public_key.verify(signature_raw, message)
        except (ValueError, TypeError, InvalidSignature, Exception):
            raise ProviderEnrollmentError(
                "connector_pairing_proof_invalid",
                "The connector could not prove possession of the registered private key.",
                http_status=403,
            ) from None
        # The bearer credential is revealed once to the customer connector.
        # Only its SHA-256 digest is persisted by TTL.
        token = secrets.token_urlsafe(48)
        connector.credential_token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        connector.credential_issued_at = now
        connector.credential_expires_at = now + timedelta(days=30)
        connector.pairing_challenge_hash = None
        connector.pairing_expires_at = None
        connector.paired_at = now
        connector.last_seen_at = now
        connector.status = "paired"
        connector.updated_at = now
        if enrollment.status == "connector_pairing_required":
            enrollment.status = "account_discovery_required"
            enrollment.updated_at = now
        db.flush()
        return {
            "connector_id": connector.id,
            "status": connector.status,
            "credential_token": token,
            "credential_expires_at": connector.credential_expires_at.isoformat(),
        }

    def _authenticate_connector(
        self,
        db: Session,
        *,
        workspace_id: int,
        connector_id: str,
        credential_token: str,
        lock: bool,
    ) -> ProviderConnectorModel:
        query = db.query(ProviderConnectorModel).filter(
            ProviderConnectorModel.workspace_id == int(workspace_id),
            ProviderConnectorModel.id == str(connector_id),
        )
        if lock:
            query = query.with_for_update()
        connector = query.first()
        if connector is None:
            raise ProviderEnrollmentError("connector_not_found", "The connector was not found in this workspace.", http_status=404)
        token = str(credential_token or "").strip()
        supplied_hash = hashlib.sha256(token.encode("utf-8")).hexdigest() if token else ""
        stored_hash = str(connector.credential_token_hash or "")
        if (
            connector.revoked_at is not None
            or connector.status not in {"paired", "connected", "degraded", "disconnected", "reauth_required"}
            or not stored_hash
            or not hmac.compare_digest(stored_hash, supplied_hash)
        ):
            raise ProviderEnrollmentError("connector_credential_invalid", "The connector credential is invalid or revoked.", http_status=401)
        if (
            connector.status == "reauth_required"
            or connector.credential_expires_at is None
            or _is_expired(connector.credential_expires_at)
        ):
            connector.status = "reauth_required"
            connector.credential_token_hash = None
            connector.updated_at = _utcnow()
            db.flush()
            raise ProviderEnrollmentError("connector_credential_expired", "The connector credential expired. Re-pair the connector.", http_status=401)
        return connector

    def heartbeat_connector(
        self,
        db: Session,
        *,
        workspace_id: int,
        connector_id: str,
        credential_token: str,
    ) -> dict[str, Any]:
        connector = self._authenticate_connector(
            db, workspace_id=workspace_id, connector_id=connector_id,
            credential_token=credential_token, lock=True,
        )
        if connector.status not in {"paired", "connected", "degraded", "disconnected"}:
            raise ProviderEnrollmentError("connector_state_invalid", "This connector cannot send a heartbeat in its current state.")
        now = _utcnow()
        connector.last_seen_at = now
        connector.status = "connected"
        connector.updated_at = now
        db.flush()
        return {
            "connector_id": connector.id,
            "status": connector.status,
            "server_time": now.isoformat(),
            "credential_expires_at": connector.credential_expires_at.isoformat(),
        }

    def enqueue_connector_command(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        connector_id: str,
        user_id: int,
        command_type: str,
        idempotency_key: str,
        payload: Mapping[str, Any] | None = None,
        account_ref: str | None = None,
        ttl_seconds: int = 300,
    ) -> dict[str, Any]:
        enrollment = self._get(
            db, workspace_id=workspace_id, enrollment_id=enrollment_id, lock=True
        )
        self._require_owner(enrollment, user_id=user_id)
        connector = (
            db.query(ProviderConnectorModel)
            .filter(
                ProviderConnectorModel.workspace_id == int(workspace_id),
                ProviderConnectorModel.enrollment_id == enrollment.id,
                ProviderConnectorModel.id == str(connector_id),
            )
            .with_for_update()
            .first()
        )
        if connector is None:
            raise ProviderEnrollmentError("connector_not_found", "The connector is not attached to this enrollment.", http_status=404)
        if connector.status not in {"paired", "connected", "degraded"}:
            raise ProviderEnrollmentError("connector_not_operational", "Pair the connector before queuing commands.")
        allowed_commands = {
            "discover_accounts", "verify_connection",
            "synchronize_history", "synchronize_incremental", "heartbeat",
        }
        kind = str(command_type or "").strip().lower()
        if kind not in allowed_commands:
            raise ProviderEnrollmentError("connector_command_type_invalid", "This connector command is not on the allowlist.", http_status=422)
        key = str(idempotency_key or "").strip()
        if not _IDEMPOTENCY_RE.fullmatch(key):
            raise ProviderEnrollmentError("connector_command_idempotency_invalid", "A stable 8–128 character Idempotency-Key is required.", http_status=422)
        safe_payload = self._connector_command_safe_json(payload, maximum_bytes=16_384)
        # A device or browser may never choose the incremental cursor.
        safe_payload.pop("history_since", None)
        if kind in {"synchronize_history", "synchronize_incremental"}:
            # Historical and incremental acquisition must remain bound to the
            # exact account approved by the workspace operator. A newer
            # discovery snapshot must never silently switch the runtime account.
            if enrollment.status != "completed" or not enrollment.selected_account_ref:
                raise ProviderEnrollmentError(
                    "connector_enrollment_not_finalized",
                    "Finalize the human-selected provider account before requesting synchronization.",
                )
            binding = (
                db.query(ProviderConnectionAccountBindingModel)
                .filter(
                    ProviderConnectionAccountBindingModel.workspace_id == int(workspace_id),
                    ProviderConnectionAccountBindingModel.enrollment_id == enrollment.id,
                )
                
                .first()
            )
            selected_ref = str(enrollment.selected_account_ref)
            if (
                binding is None
                or str(binding.connector_id or "") != str(connector.id)
                or not hmac.compare_digest(str(binding.account_ref or ""), selected_ref)
                or account_ref is None
                or not hmac.compare_digest(str(account_ref).strip(), selected_ref)
            ):
                raise ProviderEnrollmentError(
                    "connector_account_binding_mismatch",
                    "Synchronization commands must target the exact account selected and bound to this canonical Provider Connection.",
                    http_status=403,
                )

            if connector.provider_key in {"mt5", "metatrader_5", "ninjatrader"}:
                is_ninjatrader = connector.provider_key == "ninjatrader"
                runtime_provider_key = "ninjatrader" if is_ninjatrader else "mt5"
                projection = dict(binding.account_projection_json or {})
                local_account_ref = str(projection.get("agent_account_ref") or "")
                local_installation_ref = str(projection.get("agent_installation_ref") or "")
                inventory_sha256 = str(projection.get("agent_inventory_sha256") or "")
                for name, value in (
                    ("Agent account", local_account_ref),
                    ("Agent installation", local_installation_ref),
                    ("Agent inventory", inventory_sha256),
                ):
                    if (
                        len(value) != 64
                        or any(character not in "0123456789abcdef" for character in value)
                    ):
                        raise ProviderEnrollmentError(
                            "agent_native_inventory_binding_unavailable",
                            f"The finalized native desktop connection is missing its approved opaque {name.lower()} reference. Refresh Agent discovery and finalize again.",
                            http_status=409,
                        )

                allowed_categories = (
                    {"orders", "executions", "account"}
                    if is_ninjatrader
                    else {
                        "trades", "orders", "deals", "positions", "account", "balance",
                        "equity", "margin", "buying_power", "broker", "server",
                        "terminal", "symbols", "prices", "history",
                    }
                )
                categories = safe_payload.get("evidence_categories")
                if categories is None:
                    categories = (
                        ["orders", "executions"]
                        if is_ninjatrader
                        else [
                            "trades", "orders", "deals", "positions", "account",
                            "balance", "equity", "margin", "buying_power", "prices",
                        ]
                    )
                if (
                    not isinstance(categories, list)
                    or not categories
                    or any(not isinstance(item, str) or item not in allowed_categories for item in categories)
                ):
                    raise ProviderEnrollmentError(
                        "native_evidence_scope_invalid",
                        "The requested native provider evidence scope is invalid.",
                        http_status=422,
                    )
                history_days = safe_payload.get("history_days", 30)
                if isinstance(history_days, bool) or not isinstance(history_days, int) or not 1 <= history_days <= 90:
                    raise ProviderEnrollmentError(
                        "native_history_window_invalid",
                        "The native provider history window must be between 1 and 90 days.",
                        http_status=422,
                    )
                # Replace all provider/installation/account selectors with
                # values retained in the signed Agent discovery snapshot and
                # the human-approved account binding. The browser cannot
                # supply or switch the local MT5 account identity.
                safe_payload.update({
                    "provider_key": runtime_provider_key,
                    "installation_id": local_installation_ref,
                    "account_ref": local_account_ref,
                    "inventory_sha256": inventory_sha256,
                    "environment": str((enrollment.metadata_json or {}).get("environment") or "demo").lower(),
                    "evidence_categories": list(dict.fromkeys(categories)),
                    "history_days": history_days,
                })

                if kind in {"synchronize_history", "synchronize_incremental"}:
                    # Preserve idempotency before checking outstanding work. A retry
                    # of the same request must return its original command/cursor.
                    existing_sync = (
                        db.query(ProviderConnectorCommandModel)
                        .filter(
                            ProviderConnectorCommandModel.workspace_id == int(workspace_id),
                            ProviderConnectorCommandModel.connector_id == connector.id,
                            ProviderConnectorCommandModel.idempotency_key == key,
                        )
                        .with_for_update()
                        .first()
                    )
                    if existing_sync is not None:
                        stored_payload = dict(existing_sync.payload_json or {})
                        stored_payload.pop("history_since", None)
                        same_request = (
                            existing_sync.command_type == kind
                            and existing_sync.account_ref == str(account_ref)
                            and stored_payload == safe_payload
                        )
                        if same_request:
                            return self._serialize_connector_command(existing_sync)
                        raise ProviderEnrollmentError(
                            "connector_command_idempotency_conflict",
                            "This command key is already bound to a different command.",
                        )

                    sync_commands = (
                        db.query(ProviderConnectorCommandModel)
                        .filter(
                            ProviderConnectorCommandModel.workspace_id == int(workspace_id),
                            ProviderConnectorCommandModel.connector_id == connector.id,
                            ProviderConnectorCommandModel.account_ref == str(account_ref),
                            ProviderConnectorCommandModel.command_type.in_([
                                "synchronize_history", "synchronize_incremental",
                            ]),
                            ProviderConnectorCommandModel.status.in_([
                                "queued", "claimed", "completed",
                            ]),
                        )
                        .order_by(ProviderConnectorCommandModel.created_at.desc())
                        .limit(100)
                        .with_for_update()
                        .all()
                    )
                    accepted_statuses = {"completed", "completed_empty"}
                    for prior in sync_commands:
                        prior_response = dict(prior.response_json or {})
                        prior_ingestion = prior_response.get("ingestion")
                        accepted = (
                            isinstance(prior_ingestion, Mapping)
                            and prior_ingestion.get("status") in accepted_statuses
                        )
                        if prior.status in {"queued", "claimed"} or (
                            prior.status == "completed" and not accepted
                        ):
                            raise ProviderEnrollmentError(
                                "connector_sync_ingestion_pending",
                                "A prior native desktop synchronization is still queued, claimed, or awaiting complete Evidence Registry ingestion. Finish that batch before starting another synchronization.",
                                http_status=409,
                            )

                    if kind == "synchronize_incremental":
                        checkpoint = None
                        for prior in sync_commands:
                            if prior.status != "completed":
                                continue
                            prior_response = dict(prior.response_json or {})
                            prior_ingestion = prior_response.get("ingestion")
                            if not isinstance(prior_ingestion, Mapping) or prior_ingestion.get("status") not in accepted_statuses:
                                continue
                            prior_window = prior_ingestion.get("sync_window")
                            if not isinstance(prior_window, Mapping):
                                raise ProviderEnrollmentError(
                                    "connector_incremental_checkpoint_unavailable",
                                    "The last accepted native synchronization has no validated time window. Run a fresh historical synchronization before incremental acquisition.",
                                    http_status=409,
                                )
                            raw_checkpoint = prior_window.get("end_at")
                            try:
                                checkpoint = datetime.fromisoformat(
                                    str(raw_checkpoint or "").strip().replace("Z", "+00:00")
                                )
                                if checkpoint.tzinfo is None or checkpoint.utcoffset() is None:
                                    raise ValueError("timezone required")
                                checkpoint = checkpoint.astimezone(timezone.utc)
                            except (TypeError, ValueError):
                                raise ProviderEnrollmentError(
                                    "connector_incremental_checkpoint_invalid",
                                    "The last accepted native synchronization checkpoint is invalid. Run a fresh historical synchronization.",
                                    http_status=409,
                                ) from None
                            break

                        if checkpoint is None:
                            raise ProviderEnrollmentError(
                                "connector_incremental_checkpoint_unavailable",
                                "Native incremental synchronization requires a completed historical or incremental batch that has already passed UEA and Evidence Registry acceptance.",
                                http_status=409,
                            )
                        safe_payload["history_since"] = checkpoint.isoformat().replace("+00:00", "Z")

        elif account_ref is not None:
            ref = str(account_ref).strip()
            snapshot = (
                db.query(ProviderAccountDiscoverySnapshotModel)
                .filter(
                    ProviderAccountDiscoverySnapshotModel.workspace_id == int(workspace_id),
                    ProviderAccountDiscoverySnapshotModel.enrollment_id == enrollment.id,
                    ProviderAccountDiscoverySnapshotModel.expires_at > _utcnow(),
                )
                .order_by(ProviderAccountDiscoverySnapshotModel.observed_at.desc())
                .first()
            )
            authorized = snapshot and any(
                hmac.compare_digest(str(item.get("account_ref") or ""), ref)
                for item in (snapshot.accounts_json or [])
            )
            if not authorized:
                raise ProviderEnrollmentError("connector_account_ref_invalid", "The account reference is not present in the current enrollment snapshot.", http_status=422)
        bounded_ttl = max(30, min(int(ttl_seconds), 900))
        existing = (
            db.query(ProviderConnectorCommandModel)
            .filter(
                ProviderConnectorCommandModel.workspace_id == int(workspace_id),
                ProviderConnectorCommandModel.connector_id == connector.id,
                ProviderConnectorCommandModel.idempotency_key == key,
            )
            .with_for_update()
            .first()
        )
        if existing is not None:
            same = (
                existing.command_type == kind
                and existing.account_ref == (str(account_ref) if account_ref is not None else None)
                and dict(existing.payload_json or {}) == safe_payload
            )
            if not same:
                raise ProviderEnrollmentError("connector_command_idempotency_conflict", "This command key is already bound to a different command.")
            return self._serialize_connector_command(existing)
        now = _utcnow()
        command = ProviderConnectorCommandModel(
            id=str(uuid4()),
            workspace_id=int(workspace_id),
            connector_id=connector.id,
            provider_key=connector.provider_key,
            account_ref=str(account_ref) if account_ref is not None else None,
            command_type=kind,
            idempotency_key=key,
            payload_json=safe_payload,
            status="queued",
            expires_at=now + timedelta(seconds=bounded_ttl),
            created_at=now,
            updated_at=now,
        )
        db.add(command)
        db.flush()
        return self._serialize_connector_command(command)

    def claim_connector_commands(
        self,
        db: Session,
        *,
        workspace_id: int,
        connector_id: str,
        credential_token: str,
        limit: int = 10,
    ) -> dict[str, Any]:
        connector = self._authenticate_connector(
            db, workspace_id=workspace_id, connector_id=connector_id,
            credential_token=credential_token, lock=True,
        )
        if connector.status not in {"paired", "connected", "degraded"}:
            raise ProviderEnrollmentError("connector_not_operational", "The connector is not eligible to claim commands.")
        now = _utcnow()
        rows = (
            db.query(ProviderConnectorCommandModel)
            .filter(
                ProviderConnectorCommandModel.workspace_id == int(workspace_id),
                ProviderConnectorCommandModel.connector_id == connector.id,
                ProviderConnectorCommandModel.status.in_(["queued", "claimed"]),
            )
            .order_by(ProviderConnectorCommandModel.created_at.asc())
            .with_for_update(skip_locked=True)
            .limit(max(1, min(int(limit), 50)))
            .all()
        )
        claimed: list[dict[str, Any]] = []
        for command in rows:
            if command.expires_at is None or _is_expired(command.expires_at):
                command.status = "expired"
                command.updated_at = now
                continue
            if command.status == "claimed" and command.claimed_at is not None:
                if not _is_expired(command.claimed_at + timedelta(seconds=60)):
                    continue
            command.status = "claimed"
            command.claimed_at = now
            command.updated_at = now
            claimed.append(self._serialize_connector_command(command))
        connector.last_seen_at = now
        connector.status = "connected"
        connector.updated_at = now
        db.flush()
        return {"connector_id": connector.id, "commands": claimed, "server_time": now.isoformat()}

    def complete_connector_command(
        self,
        db: Session,
        *,
        workspace_id: int,
        connector_id: str,
        credential_token: str,
        command_id: str,
        response: Mapping[str, Any] | None,
        failed: bool = False,
    ) -> dict[str, Any]:
        connector = self._authenticate_connector(
            db, workspace_id=workspace_id, connector_id=connector_id,
            credential_token=credential_token, lock=True,
        )
        command = (
            db.query(ProviderConnectorCommandModel)
            .filter(
                ProviderConnectorCommandModel.workspace_id == int(workspace_id),
                ProviderConnectorCommandModel.connector_id == connector.id,
                ProviderConnectorCommandModel.id == str(command_id),
            )
            .with_for_update()
            .first()
        )
        if command is None:
            raise ProviderEnrollmentError("connector_command_not_found", "The command was not found for this connector.", http_status=404)
        if command.status == "completed" or command.status == "failed":
            return self._serialize_connector_command(command)
        if command.status != "claimed":
            raise ProviderEnrollmentError("connector_command_not_claimed", "Claim the command before completing it.")
        if command.expires_at is None or _is_expired(command.expires_at):
            command.status = "expired"
            command.updated_at = _utcnow()
            db.flush()
            raise ProviderEnrollmentError("connector_command_expired", "The command expired before completion.")
        safe_response = self._connector_command_safe_json(response, maximum_bytes=256_000)
        if not failed and command.command_type == "discover_accounts":
            accounts = safe_response.get("accounts")
            if not isinstance(accounts, list):
                raise ProviderEnrollmentError(
                    "connector_account_discovery_response_invalid",
                    "A successful discover_accounts command must return an accounts array.",
                    http_status=422,
                )
            if not accounts or len(accounts) > 500:
                raise ProviderEnrollmentError(
                    "connector_account_discovery_response_invalid",
                    "Connector account discovery must return between 1 and 500 accounts.",
                    http_status=422,
                )
            discovery = self.persist_discovery_snapshot(
                db,
                workspace_id=int(workspace_id),
                enrollment_id=connector.enrollment_id,
                user_id=None,
                connector_id=connector.id,
                accounts=accounts,
            )
            # Raw provider account IDs are encrypted in the discovery snapshot.
            # The command result stores only opaque references and safe display
            # metadata, never the raw account identifiers.
            safe_response = {
                "snapshot_id": discovery["snapshot_id"],
                "revision": discovery["revision"],
                "observed_at": discovery["observed_at"],
                "expires_at": discovery["expires_at"],
                "accounts": discovery["accounts"],
            }
        if not failed and command.command_type in {"synchronize_history", "synchronize_incremental"}:
            records = safe_response.get("records")
            if not isinstance(records, list) or len(records) > 500:
                raise ProviderEnrollmentError(
                    "connector_sync_records_invalid",
                    "A successful synchronization command must return a records array containing at most 500 evidence records.",
                    http_status=422,
                )

            safe_response["records"] = self._redact_native_records_for_storage(records)

        now = _utcnow()
        command.response_json = safe_response
        command.status = "failed" if failed else "completed"
        command.completed_at = now
        command.updated_at = now
        connector.last_seen_at = now
        connector.updated_at = now
        db.flush()
        return self._serialize_connector_command(command)

    def revoke_connector(
        self,
        db: Session,
        *,
        workspace_id: int,
        enrollment_id: str,
        connector_id: str,
        user_id: int,
        reason: str = "revoked_by_workspace_operator",
    ) -> dict[str, Any]:
        enrollment = self._get(
            db, workspace_id=workspace_id, enrollment_id=enrollment_id, lock=True
        )
        self._require_owner(enrollment, user_id=user_id)
        connector = (
            db.query(ProviderConnectorModel)
            .filter(
                ProviderConnectorModel.workspace_id == int(workspace_id),
                ProviderConnectorModel.enrollment_id == enrollment.id,
                ProviderConnectorModel.id == str(connector_id),
            )
            .with_for_update()
            .first()
        )
        if connector is None:
            raise ProviderEnrollmentError("connector_not_found", "The connector is not attached to this enrollment.", http_status=404)
        now = _utcnow()
        connector.status = "revoked"
        connector.revoked_at = now
        connector.revocation_reason = _safe_label(reason, 96) or "revoked"
        connector.credential_token_hash = None
        connector.pairing_challenge_hash = None
        connector.pairing_expires_at = None
        connector.updated_at = now
        commands = (
            db.query(ProviderConnectorCommandModel)
            .filter(
                ProviderConnectorCommandModel.workspace_id == int(workspace_id),
                ProviderConnectorCommandModel.connector_id == connector.id,
                ProviderConnectorCommandModel.status.in_(["queued", "claimed"]),
            )
            .with_for_update()
            .all()
        )
        for command in commands:
            command.status = "cancelled"
            command.updated_at = now
        db.flush()
        return {"connector_id": connector.id, "status": connector.status, "revoked_at": now.isoformat()}

    @staticmethod
    def _serialize_connector_command(row: ProviderConnectorCommandModel) -> dict[str, Any]:
        return {
            "command_id": row.id,
            "connector_id": row.connector_id,
            "provider_key": row.provider_key,
            "account_ref": row.account_ref,
            "command_type": row.command_type,
            "payload": dict(row.payload_json or {}),
            "response": dict(row.response_json or {}) if row.response_json is not None else None,
            "status": row.status,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "claimed_at": row.claimed_at.isoformat() if row.claimed_at else None,
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        }

    @staticmethod
    def _serialize_connector_command_summary(row: ProviderConnectorCommandModel) -> dict[str, Any]:
        """Return bounded command status for the workspace enrollment view."""
        response = dict(row.response_json or {})
        summary_keys = {
            "verified", "connected", "environment", "records_acquired",
            "evidence_published", "registered", "duplicates", "failed",
            "error_code", "message", "snapshot_id", "revision",
            "observed_at", "expires_at",
        }
        summary = {key: response[key] for key in summary_keys if key in response}
        ingestion = response.get("ingestion")
        if isinstance(ingestion, Mapping):
            ingestion_keys = {
                "status", "uea_status", "raw_evidence_count", "processed",
                "registered", "duplicates", "canonicalized", "published",
                "failed", "registry_receipt_count", "processed_at",
                "provider_source_context_id", "sync_window",
            }
            summary["ingestion"] = {
                key: ingestion[key]
                for key in ingestion_keys
                if key in ingestion
            }
        if row.command_type == "discover_accounts" and isinstance(response.get("accounts"), list):
            # Discovery accounts are already redacted projections containing
            # opaque refs. Do not expose encrypted account identity envelopes.
            summary["accounts"] = [
                {
                    key: item.get(key)
                    for key in ("account_ref", "account_name", "account_type", "currency", "status", "environment", "eligible")
                    if key in item
                }
                for item in response["accounts"][:500]
                if isinstance(item, Mapping)
            ]
        return {
            "command_id": row.id,
            "command_type": row.command_type,
            "account_ref": row.account_ref,
            "status": row.status,
            "response_summary": summary or None,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "claimed_at": row.claimed_at.isoformat() if row.claimed_at else None,
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        }


    def _get(self, db: Session, *, workspace_id: int, enrollment_id: str, lock: bool = False) -> ProviderEnrollmentModel:
        query = db.query(ProviderEnrollmentModel).filter(
            ProviderEnrollmentModel.id == str(enrollment_id),
            ProviderEnrollmentModel.workspace_id == int(workspace_id),
        )
        if lock:
            query = query.with_for_update()
        row = query.first()
        if row is None:
            raise ProviderEnrollmentError("enrollment_not_found", "Provider enrollment was not found in this workspace.", http_status=404)
        if lock:
            self._expire_if_needed(db, row)
        return row

    def _expire_if_needed(self, db: Session, row: ProviderEnrollmentModel) -> None:
        if row.status in {"completed", "cancelled", "expired", "failed"} or not _is_expired(row.expires_at):
            return
        now = _utcnow()
        authorization = (
            db.query(ProviderAuthorizationModel)
            .filter(
                ProviderAuthorizationModel.workspace_id == int(row.workspace_id),
                ProviderAuthorizationModel.enrollment_id == row.id,
            )
            .with_for_update()
            .first()
        )
        if authorization is not None:
            authorization.status = "revoked"
            authorization.revoked_at = now
            authorization.credential_ciphertext = None
            authorization.updated_at = now
        connectors = (
            db.query(ProviderConnectorModel)
            .filter(
                ProviderConnectorModel.workspace_id == int(row.workspace_id),
                ProviderConnectorModel.enrollment_id == row.id,
                ProviderConnectorModel.status.notin_(["revoked", "failed"]),
            )
            .with_for_update()
            .all()
        )
        for connector in connectors:
            connector.status = "revoked"
            connector.revoked_at = now
            connector.revocation_reason = "enrollment_expired"
            connector.updated_at = now
            commands = (
                db.query(ProviderConnectorCommandModel)
                .filter(
                    ProviderConnectorCommandModel.workspace_id == int(row.workspace_id),
                    ProviderConnectorCommandModel.connector_id == connector.id,
                    ProviderConnectorCommandModel.status.in_(["queued", "claimed"]),
                )
                .with_for_update()
                .all()
            )
            for command in commands:
                command.status = "expired"
                command.updated_at = now
        row.status = "expired"
        row.terminal_reason_code = "enrollment_ttl_elapsed"
        row.updated_at = now
        db.flush()

    @staticmethod
    def _require_owner(row: ProviderEnrollmentModel, *, user_id: int) -> None:
        if int(row.created_by_user_id) != int(user_id):
            raise ProviderEnrollmentError("enrollment_owner_mismatch", "Only the member who started this provider enrollment may complete it.", http_status=403)

    @staticmethod
    def _serialize_enrollment(row: ProviderEnrollmentModel) -> dict[str, Any]:
        metadata = dict(row.metadata_json or {})
        return {
            "enrollment_id": row.id,
            "workspace_id": int(row.workspace_id),
            "provider_key": row.provider_key,
            "authorization_method": row.authorization_method,
            "status": (
                "expired"
                if row.status not in {"completed", "cancelled", "expired", "failed"} and _is_expired(row.expires_at)
                else row.status
            ),
            "connection_name": row.connection_name,
            "environment": metadata.pop("environment", None),
            "synchronization_profile": row.synchronization_profile,
            "evidence_categories": list(row.requested_evidence_categories or []),
            "expires_at": row.expires_at.isoformat(),
            "selected_account_ref": row.selected_account_ref,
            "terminal_reason_code": row.terminal_reason_code,
            "metadata": metadata,
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
        }


def _safe_label(value: Any, max_length: int) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not text:
        return None
    return text[:max_length]


def _enrollment_reference_secret() -> bytes:
    # A dedicated key prevents stable account references from being linkable
    # across deployments or across workspaces.
    from app.core.config import settings

    configured = getattr(settings, "PROVIDER_ENROLLMENT_REFERENCE_KEY", None)
    getter = getattr(configured, "get_secret_value", None)
    value = getter() if callable(getter) else configured
    normalized = str(value or "").strip()
    if len(normalized) < 32:
        raise ProviderEnrollmentError(
            "enrollment_reference_key_unavailable",
            "Configure PROVIDER_ENROLLMENT_REFERENCE_KEY on the backend before account discovery.",
            http_status=503,
        )
    return normalized.encode("utf-8")


provider_enrollment_service = ProviderEnrollmentService()


__all__ = [
    "ProviderEnrollmentError",
    "ProviderEnrollmentService",
    "provider_enrollment_service",
    "PROVIDER_ENROLLMENT_CATALOG",
    "provider_catalog",
]
