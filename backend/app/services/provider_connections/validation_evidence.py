"""Canonical Provider Connection validation evidence projection."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping

from sqlalchemy.orm import Session

from app.models.evidence_registry import EvidenceRegistryModel
from app.models.provider_connection import ProviderConnectionModel
from app.models.provider_enrollment import ProviderAuthorizationModel, ProviderConnectionAccountBindingModel
from app.services.evidence_registry_v2.persistence.database import database_evidence_registry_persistence
from app.services.provider_connections.credential_references import open_provider_account_identity
from app.services.provider_source_context.service import provider_source_context_service
from app.services.institutional_source_topology.models import (
    normalize_account_id,
    normalize_environment,
    normalize_provider_id,
)
from app.services.institutional_source_topology.persistence import (
    WorkspaceAccountModel,
    WorkspaceAccountSourceBindingModel,
)
from app.services.universal_evidence_adapter.synchronization.evidence_registry import EvidenceLifecycle, EvidenceRegistryRecord, ProviderIdentity


def _mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        dumped = model_dump(mode="json")
        return dict(dumped) if isinstance(dumped, Mapping) else {}
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        dumped = to_dict()
        return dict(dumped) if isinstance(dumped, Mapping) else {}
    return {}


def _first_nonempty(*values: Any) -> str | None:
    for value in values:
        if value is None:
            continue
        token = str(value).strip()
        if token:
            return token
    return None




def _iso_timestamp(value: Any) -> str | None:
    if isinstance(value, datetime):
        parsed = value
    elif value is not None:
        token = str(value).strip()
        if not token:
            return None
        try:
            parsed = datetime.fromisoformat(token.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def _resolve_verified_workspace_account_id(
    db: Session,
    *,
    workspace_id: int,
    connection_id: str,
    provider_key: str,
    environment: str | None,
    provider_account_id: str,
) -> str:
    """Resolve the exact active canonical account binding for one verified provider account.

    Provider-native account IDs are not workspace identities. Authentication
    evidence used by a claim with an ACCOUNT boundary must carry the canonical
    Workspace Account ID reached through an active binding in the same workspace.
    """
    bindings = (
        db.query(WorkspaceAccountSourceBindingModel)
        .filter(
            WorkspaceAccountSourceBindingModel.workspace_id == int(workspace_id),
            WorkspaceAccountSourceBindingModel.provider_connection_id == str(connection_id),
            WorkspaceAccountSourceBindingModel.source_type == "PROVIDER_CONNECTION",
            WorkspaceAccountSourceBindingModel.state == "ACTIVE",
        )
        .all()
    )
    normalized_provider = normalize_provider_id(provider_key)
    normalized_environment = normalize_environment(environment)
    normalized_account = normalize_account_id(provider_account_id)
    if not normalized_provider or not normalized_account:
        raise ValueError("Verified provider account identity is incomplete for canonical Workspace Account binding.")

    matches: dict[str, Any] = {}
    for binding in bindings:
        canonical_id = str(getattr(binding, "workspace_account_id", "") or "").strip()
        if not canonical_id:
            continue
        account = (
            db.query(WorkspaceAccountModel)
            .filter(
                WorkspaceAccountModel.workspace_id == int(workspace_id),
                WorkspaceAccountModel.workspace_account_id == canonical_id,
            )
            .first()
        )
        if account is None:
            continue
        if (
            normalize_provider_id(getattr(account, "provider_id", None)) != normalized_provider
            or normalize_environment(getattr(account, "environment", None)) != normalized_environment
            or normalize_account_id(getattr(account, "provider_account_id", None)) != normalized_account
        ):
            continue
        if str(getattr(account, "identity_state", "") or "").strip().upper() != "VERIFIED":
            raise ValueError("Canonical Workspace Account identity is not VERIFIED.")
        matches[canonical_id] = account

    if len(matches) != 1:
        raise ValueError(
            "Verified provider account must resolve to exactly one active, VERIFIED "
            "canonical Workspace Account in the same workspace and provider connection."
        )
    return next(iter(matches))


def _provider_engine(value: Any) -> str:
    token = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if token in {"desktop", "desktop_trading_engine"}:
        return "DESKTOP_TRADING_ENGINE"
    if token in {"gateway", "gateway_trading_engine"}:
        return "GATEWAY_ENGINE"
    if token in {"financial", "financial_engine"}:
        return "FINANCIAL_ENGINE"
    return token.upper() or "UNKNOWN_PROVIDER_ENGINE"


def register_successful_provider_connection_validation(
    db: Session,
    *,
    workspace_id: int,
    connection_id: str,
    validation_result: Any,
) -> dict[str, Any]:
    """Persist credential-free AUTHENTICATION evidence after a real successful validation."""
    result = _mapping(validation_result)
    if not bool(result.get("verified")):
        return {"status": "not_registered", "reason": "connection_not_verified", "evidence_ids": []}

    connection = (
        db.query(ProviderConnectionModel)
        .filter(
            ProviderConnectionModel.id == str(connection_id),
            ProviderConnectionModel.workspace_id == int(workspace_id),
        )
        .with_for_update()
        .first()
    )
    if connection is None:
        raise ValueError("Verified Provider Connection was not found in the authorized workspace.")

    provider_key = str(connection.provider or "").strip().lower().replace("-", "_").replace(" ", "_")
    if not provider_key:
        raise ValueError("Verified Provider Connection has no canonical provider identity.")
    actual_engine = _provider_engine(connection.engine)
    configuration = dict(connection.configuration) if isinstance(connection.configuration, Mapping) else {}
    snapshot = _mapping(result.get("snapshot"))
    account_snapshot = _mapping(snapshot.get("account")) if snapshot.get("account") is not None else {}
    snapshot = {**account_snapshot, **snapshot}

    binding = (
        db.query(ProviderConnectionAccountBindingModel)
        .filter(
            ProviderConnectionAccountBindingModel.workspace_id == int(workspace_id),
            ProviderConnectionAccountBindingModel.provider_connection_id == str(connection_id),
        )
        .first()
    )
    account_projection = dict(binding.account_projection_json) if binding is not None and isinstance(binding.account_projection_json, Mapping) else {}
    authorization = None
    if binding is not None and binding.authorization_id:
        authorization = (
            db.query(ProviderAuthorizationModel)
            .filter(
                ProviderAuthorizationModel.workspace_id == int(workspace_id),
                ProviderAuthorizationModel.id == str(binding.authorization_id),
                ProviderAuthorizationModel.enrollment_id == str(binding.enrollment_id),
            )
            .first()
        )
        if authorization is not None and (
            str(authorization.status or "").strip().lower() != "authorized"
            or authorization.revoked_at is not None
        ):
            authorization = None

    account_identity = None
    if binding is not None and binding.account_identity_ciphertext:
        try:
            account_identity = open_provider_account_identity(str(binding.account_identity_ciphertext))
        except Exception:
            account_identity = None
    account_id = _first_nonempty(
        account_identity,
        snapshot.get("account_id"),
        snapshot.get("provider_account_id"),
        snapshot.get("account_number"),
        account_projection.get("account_id"),
        account_projection.get("provider_account_id"),
        configuration.get("ctid_trader_account_id"),
        configuration.get("provider_account_id"),
        configuration.get("account_id"),
        configuration.get("account_number"),
    )
    raw_account_ids = result.get("account_ids")
    account_ids = sorted({_first_nonempty(v) for v in raw_account_ids if _first_nonempty(v)}) if isinstance(raw_account_ids, (list, tuple, set)) else []
    if account_id:
        account_ids = [str(account_id)]
    if not account_ids:
        account_ids = [None]

    source_binding = provider_source_context_service.get_connection_binding(
        workspace_id=int(workspace_id),
        provider_connection_id=str(connection_id),
        db_session=db,
    )
    psc_id = _first_nonempty(
        source_binding.get("psc_id") if isinstance(source_binding, Mapping) else None,
        configuration.get("provider_source_context_id"),
    )
    environment = str(connection.environment or "").strip().lower() or None
    account_name = _first_nonempty(snapshot.get("account_name"), account_projection.get("account_name"), configuration.get("account_name"))
    account_currency = _first_nonempty(snapshot.get("currency"), snapshot.get("account_currency"), account_projection.get("currency"), account_projection.get("account_currency"), configuration.get("currency"))
    account_type = _first_nonempty(snapshot.get("account_type"), account_projection.get("account_type"))
    server = _first_nonempty(snapshot.get("server"), snapshot.get("broker_server"), account_projection.get("server"), configuration.get("server"), configuration.get("broker_server"))
    scopes = sorted({str(v).strip() for v in (getattr(authorization, "scopes", None) or ()) if str(v).strip()})
    authorization_id = str(authorization.id) if authorization is not None else None
    authorization_observed_at = getattr(authorization, "authorized_at", None) if authorization is not None else None
    authorization_context = (
        dict(authorization.authorization_context_json)
        if authorization is not None and isinstance(getattr(authorization, "authorization_context_json", None), Mapping)
        else {}
    )
    authorization_valid_from = _iso_timestamp(
        authorization_observed_at or authorization_context.get("authorized_at")
    )
    authorization_valid_until = _iso_timestamp(
        authorization_context.get("access_token_expires_at")
        or getattr(authorization, "expires_at", None)
    )
    if not authorization_valid_from or not authorization_valid_until:
        authorization_valid_from = None
        authorization_valid_until = None
    elif authorization_valid_until < authorization_valid_from:
        authorization_valid_from = None
        authorization_valid_until = None
    registered_at = datetime.now(timezone.utc)
    observed_at = registered_at.isoformat()
    registered_at_iso = observed_at
    source_timestamp = authorization_valid_from or _iso_timestamp(authorization_observed_at) or observed_at
    checks = result.get("checks")
    safe_checks = sorted({
        name
        for item in (checks if isinstance(checks, (list, tuple)) else ())
        if (item_data := _mapping(item)).get("passed") is True
        if (name := _first_nonempty(item_data.get("name")))
    })
    verification_scope = _first_nonempty(result.get("verification_scope"), "provider_connection")
    provider_name = provider_key
    provider_platform = provider_key
    evidence_ids: list[str] = []

    for current_account_id in account_ids:
        workspace_account_id = (
            _resolve_verified_workspace_account_id(
                db,
                workspace_id=int(workspace_id),
                connection_id=str(connection_id),
                provider_key=provider_key,
                environment=environment,
                provider_account_id=str(current_account_id),
            )
            if current_account_id is not None
            else None
        )
        identity_material = {
            "evidence_type": "AUTHENTICATION",
            "workspace_id": int(workspace_id),
            "provider_key": provider_key,
            "provider_connection_id": str(connection_id),
            "provider_account_id": current_account_id,
            "workspace_account_id": workspace_account_id,
            "provider_source_context_id": psc_id,
            "provider_engine": actual_engine,
            "verified_at": observed_at,
            "authorization_id": authorization_id,
            "authorization_scopes": scopes,
            "authorization_valid_from": authorization_valid_from,
            "authorization_valid_until": authorization_valid_until,
        }
        identity_json = json.dumps(identity_material, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        evidence_hash = hashlib.sha256(identity_json.encode("utf-8")).hexdigest()
        canonical_key = f"provider-connection-validation:{int(workspace_id)}:{evidence_hash}"
        canonical_evidence_id = "CE-" + hashlib.sha256(canonical_key.encode("utf-8")).hexdigest()[:32].upper()
        existing = (
            db.query(EvidenceRegistryModel)
            .filter(
                EvidenceRegistryModel.workspace_id == int(workspace_id),
                EvidenceRegistryModel.canonical_evidence_id == canonical_evidence_id,
            )
            .first()
        )
        if existing is not None:
            if str(existing.evidence_hash) != evidence_hash or str(existing.evidence_type or "").strip().upper() != "AUTHENTICATION":
                raise ValueError("Provider validation evidence identity conflicts with an existing Registry record.")
            evidence_ids.append(canonical_evidence_id)
            continue

        metadata = {
            "active": True,
            "authenticated": True,
            "authentication_state": "VERIFIED",
            "authentication_method": "provider_connection_validation",
            "validation_state": "VERIFIED",
            "validation_scope": verification_scope,
            "provider_connection_id": str(connection_id),
            "provider_connection_name": str(connection.connection_name or ""),
            "provider_engine": actual_engine,
            "source_engine": actual_engine,
            "acquisition_engine": actual_engine,
            "validation_evidence_contract": "PROVIDER_CONNECTION_VALIDATION_V1",
            "evidence_origin": "PROVIDER_CONNECTION_VALIDATION",
            "origin": "ACQUISITION",
            "provider_reference": str(connection_id),
            "provider_reference_type": "ttl_provider_connection_id",
            "provider_account_id": current_account_id,
            "account_id": current_account_id,
            "workspace_account_id": workspace_account_id,
            "account_name": account_name,
            "account_type": account_type,
            "account_state": environment,
            "environment": environment,
            "account_environment": environment,
            "account_currency": account_currency,
            "currency": account_currency,
            "broker_server": server,
            "provider_source_context_id": psc_id,
            "authentication_id": f"{provider_key}:{connection_id}:{current_account_id or 'connection'}:{authorization_id or 'provider-validation'}",
            "authentication_method": "provider_connection_validation",
            "authenticated": True,
            "provider": str(connection.provider or provider_name),
            **({"organization": organization}
               if (organization := _first_nonempty(snapshot.get("organization"), account_projection.get("organization"))) else {}),
            "api_key_present": False,
            "certificate_present": False,
            "token_present": bool(authorization_id and scopes),
            "token_expiration": authorization_valid_until,
            "validity_period_start": authorization_valid_from,
            "validity_period_end": authorization_valid_until,
            "effective_at": source_timestamp,
            "source": "PROVIDER_CONNECTION_VALIDATION",
            "provenance_level": "PROVIDER_NATIVE_VERIFIED",
            "native_identifiers": {
                "provider_connection_id": str(connection_id),
                "provider_account_id": current_account_id,
                "provider_authorization_id": authorization_id,
                "provider_source_context_id": psc_id,
                "workspace_account_id": workspace_account_id,
            },
            "synchronization": {
                "method": "provider_connection_validation",
                "id": canonical_evidence_id,
                "batch": str(connection_id),
                "observed_at": registered_at_iso,
            },
            "provider_authorization_id": authorization_id,
            "provider_authorization_record_id": authorization_id,
            "provider_authorization_observed_at": _iso_timestamp(authorization_observed_at),
            "provider_authorization_valid_from": authorization_valid_from,
            "provider_authorization_valid_until": authorization_valid_until,
            "authentication_permissions": scopes,
            "authorization_permissions": scopes,
            "permissions": scopes,
            "validation_checks": safe_checks,
            "validation_observed_at": observed_at,
            "observed_at": observed_at,
            "timestamp": source_timestamp,
            "registered_at": registered_at_iso,
            "synchronized_at": registered_at_iso,
            "synchronization_method": "provider_connection_validation",
            "synchronization_id": canonical_evidence_id,
            "synchronization_batch": str(connection_id),
            "synchronization_session": f"{provider_key}:{current_account_id or 'connection'}:validation",
            "credential_material_exposed": False,
        }
        provenance_payload = {
            "workspace_id": int(workspace_id),
            "canonical_evidence_id": canonical_evidence_id,
            "evidence_hash": evidence_hash,
            "provider_connection_id": str(connection_id),
            "provider_account_id": current_account_id,
            "workspace_account_id": workspace_account_id,
            "provider_source_context_id": psc_id,
            "provider_engine": actual_engine,
            "source_engine": actual_engine,
            "evidence_origin": "PROVIDER_CONNECTION_VALIDATION",
            "source_timestamp": source_timestamp,
            "observed_at": observed_at,
            "registered_at": registered_at_iso,
            "provider_authorization_id": authorization_id,
            "provider_authorization_valid_from": authorization_valid_from,
            "provider_authorization_valid_until": authorization_valid_until,
        }
        canonical_payload = {
            "timing": {
                "timestamp": source_timestamp,
                "observed_at": observed_at,
                "validity_period_start": authorization_valid_from,
                "validity_period_end": authorization_valid_until,
            },
            "identity": {
                "evidence_hash": evidence_hash,
                "evidence_version": 1,
                "canonical_evidence_id": canonical_evidence_id,
                "workspace_account_id": workspace_account_id,
            },
            "metadata": metadata,
            "provider": {
                "provider_name": provider_name,
                "provider_platform": provider_platform,
                "broker_server": server,
                "broker_account_id": current_account_id,
                "broker_account_name": account_name,
                "account_state": environment,
                "account_currency": account_currency,
            },
            "provenance": provenance_payload,
        }
        payload_json = json.dumps({"canonical": canonical_payload, "provenance": provenance_payload}, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        record = EvidenceRegistryRecord(
            canonical_evidence_id=canonical_evidence_id,
            provider=ProviderIdentity(
                provider_name=provider_name,
                provider_platform=provider_platform,
                broker_server=server,
                broker_account_id=current_account_id,
                broker_account_name=account_name,
                account_state=environment,
                account_currency=account_currency,
            ),
            workspace_id=int(workspace_id),
            provider_id=f"{provider_key}:{connection_id}:{current_account_id or 'connection'}:validation",
            evidence_hash=evidence_hash,
            evidence_type="AUTHENTICATION",
            evidence_version=1,
            lifecycle=EvidenceLifecycle.REGISTERED,
            synchronization_batch=str(connection_id),
            synchronization_session=f"{provider_key}:{current_account_id or 'connection'}:validation",
            registered_at=registered_at,
            metadata=metadata,
        )
        database_evidence_registry_persistence.save(
            record,
            canonical_payload=canonical_payload,
            provenance_payload=provenance_payload,
            payload_hash=hashlib.sha256(payload_json.encode("utf-8")).hexdigest(),
            evidence_payload_size=len(payload_json.encode("utf-8")),
            db_session=db,
        )
        evidence_ids.append(canonical_evidence_id)

    return {
        "status": "registered",
        "evidence_type": "AUTHENTICATION",
        "record_count": len(evidence_ids),
        "evidence_ids": evidence_ids,
        "provider_source_context_linked": bool(psc_id),
    }
