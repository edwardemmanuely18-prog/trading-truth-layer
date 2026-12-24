"""Provider Enrollment V2 shared lifecycle service.

The enrollment control plane is deliberately separate from ProviderConnection:
an enrollment is temporary, workspace-scoped and idempotent; a canonical
ProviderConnection is created only after authorization, account discovery and
explicit account selection have passed their provider-specific gates.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping
from uuid import uuid4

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
        return self._serialize_enrollment(row)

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
        user_id: int,
        accounts: list[Mapping[str, Any]],
    ) -> dict[str, Any]:
        row = self._get(db, workspace_id=workspace_id, enrollment_id=enrollment_id, lock=True)
        self._require_owner(row, user_id=user_id)
        if row.status not in {"account_discovery_required", "account_selection_required"}:
            raise ProviderEnrollmentError("enrollment_state_conflict", "Provider authorization must complete before account discovery.")
        if not accounts or len(accounts) > 500:
            raise ProviderEnrollmentError("account_discovery_empty", "No eligible provider accounts were returned.", http_status=422)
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
        if authorization.expires_at is not None and _is_expired(authorization.expires_at):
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
            reference = hmac.new(
                secret,
                f"{workspace_id}:{row.id}:{account_id}".encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            if reference in seen:
                continue
            seen.add(reference)
            projected.append({
                "account_ref": reference,
                "account_identity_ciphertext": seal_provider_account_identity(account_id),
                "account_name": _safe_label(source.get("account_name"), 128),
                "account_type": _safe_label(source.get("account_type"), 64),
                "currency": _safe_label(source.get("currency"), 16),
                "status": _safe_label(source.get("status"), 48),
                "environment": str(source.get("environment") or (row.metadata_json or {}).get("environment") or "unknown"),
                "eligible": bool(source.get("eligible", True)),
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
                authorization_id=authorization.id,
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
            .with_for_update()
            .first()
        )
        if snapshot is None:
            raise ProviderEnrollmentError("account_snapshot_stale", "Refresh account discovery before choosing an account.")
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
        if authorization.expires_at is not None and _is_expired(authorization.expires_at):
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
            .with_for_update()
            .first()
        )
        if row.status == "completed" and existing is not None:
            if str(existing.provider_connection_id) != str(provider_connection_id):
                raise ProviderEnrollmentError("finalization_conflict", "This enrollment was already finalized to a different Provider Connection.")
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
            .with_for_update()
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
            raise ProviderEnrollmentError("authorization_required", "The cTrader OAuth grant is no longer active.")
        authorization.credential_ciphertext = None
        authorization.credential_vault_ref = f"provider_connection:{provider_connection_id}"
        authorization.updated_at = _utcnow()
        binding = ProviderConnectionAccountBindingModel(
            id=str(uuid4()),
            workspace_id=int(workspace_id),
            provider_connection_id=str(provider_connection_id),
            enrollment_id=row.id,
            authorization_id=authorization.id,
            connector_id=None,
            snapshot_id=snapshot.id,
            account_ref=str(row.selected_account_ref),
            account_identity_ciphertext=str(selected.get("account_identity_ciphertext") or ""),
            account_projection_json={
                key: selected.get(key)
                for key in ("account_name", "account_type", "currency", "status", "environment")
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
        descriptor = PROVIDER_ENROLLMENT_CATALOG[row.provider_key]
        if not descriptor["connector_required"]:
            raise ProviderEnrollmentError("connector_not_required", "This provider uses a direct authorization flow.")
        if descriptor["availability"] != "available":
            raise ProviderEnrollmentError("connector_not_available", str(descriptor["notes"]))
        key = str(public_key or "").strip()
        if not key or len(key) > 4096:
            raise ProviderEnrollmentError("connector_public_key_invalid", "A valid connector public key is required.", http_status=422)
        fingerprint = hashlib.sha256(key.encode("utf-8")).hexdigest()
        connector = ProviderConnectorModel(
            id=str(uuid4()),
            workspace_id=int(workspace_id),
            enrollment_id=row.id,
            provider_key=row.provider_key,
            public_key=key,
            public_key_fingerprint=fingerprint,
            software_name=_safe_label(software_name, 96) or "TTL Connector",
            software_version=_safe_label(software_version, 64) or "unknown",
            device_label=_safe_label(device_label, 128) or "Customer device",
            status="pending",
            created_at=_utcnow(),
            updated_at=_utcnow(),
        )
        db.add(connector)
        row.status = "connector_pairing_required"
        row.updated_at = _utcnow()
        db.flush()
        return {"connector_id": connector.id, "status": connector.status, "fingerprint": fingerprint}

    def _get(self, db: Session, *, workspace_id: int, enrollment_id: str, lock: bool) -> ProviderEnrollmentModel:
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
