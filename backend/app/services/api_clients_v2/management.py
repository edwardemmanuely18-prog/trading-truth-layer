from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.rls_context import context_values
from app.models.api_client_dispatch_v2 import TTLAPIClientEventV2, TTLAPIClientV2
from app.models.api_client_credentials_v2 import (
    TTLAPIClientCredentialV2,
)
from app.services.api_clients_v2.credentials import (
    IssuedAPIClientCredential,
    issue_api_client_credential,
    revoke_api_client_credential,
)


class APIClientManagementError(ValueError):
    pass


def _require_internal_user_context(
    db: Session, *, workspace_id: int, actor_user_id: int
) -> None:
    values = context_values(db)
    if values.get("workspace_id") != str(int(workspace_id)):
        raise APIClientManagementError("api_client_workspace_context_mismatch")
    if values.get("user_id") != str(int(actor_user_id)):
        raise APIClientManagementError("api_client_management_requires_verified_user_context")


def create_pending_api_client(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    client_name: str,
    client_purpose: str | None = None,
    client_metadata: dict[str, Any] | None = None,
) -> TTLAPIClientV2:
    """Create a pending client; activation is a separate governed transition."""
    _require_internal_user_context(
        db, workspace_id=workspace_id, actor_user_id=actor_user_id
    )
    normalized_name = str(client_name or "").strip()
    if not 1 <= len(normalized_name) <= 120:
        raise APIClientManagementError("api_client_name_must_be_1_to_120_characters")
    normalized_purpose = str(client_purpose).strip() if client_purpose is not None else None
    if normalized_purpose is not None and len(normalized_purpose) > 1000:
        raise APIClientManagementError("api_client_purpose_too_long")
    metadata = client_metadata or {}
    if not isinstance(metadata, dict):
        raise APIClientManagementError("api_client_metadata_must_be_object")

    def reject_secret_fields(value: Any) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                normalized = str(key).strip().lower().replace("-", "_")
                if any(marker in normalized for marker in ("secret", "token", "credential", "password", "private_key", "api_key", "authorization")):
                    raise APIClientManagementError("api_client_metadata_must_not_contain_credentials_or_secrets")
                reject_secret_fields(child)
        elif isinstance(value, list):
            for child in value:
                reject_secret_fields(child)

    reject_secret_fields(metadata)
    import json
    try:
        encoded_metadata = json.dumps(metadata, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise APIClientManagementError("api_client_metadata_must_be_json_serializable") from exc
    if len(encoded_metadata.encode("utf-8")) > 8000:
        raise APIClientManagementError("api_client_metadata_too_large")

    client = TTLAPIClientV2(
        workspace_id=int(workspace_id),
        client_name=normalized_name,
        client_status="pending",
        client_purpose=normalized_purpose,
        created_by_user_id=int(actor_user_id),
        client_metadata=metadata,
    )
    db.add(client)
    db.flush()
    db.add(
        TTLAPIClientEventV2(
            workspace_id=int(workspace_id),
            api_client_id=client.api_client_id,
            event_type="registered",
            event_identity=f"registered:{client.api_client_id}",
            actor_user_id=int(actor_user_id),
            event_metadata={"initial_status": "pending"},
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.flush()
    return client


def transition_api_client(
    db: Session,
    *,
    workspace_id: int,
    api_client_id: UUID,
    actor_user_id: int,
    target_status: str,
    reason: str,
) -> dict[str, Any]:
    """Call the narrowly granted SECURITY DEFINER lifecycle function."""
    _require_internal_user_context(
        db, workspace_id=workspace_id, actor_user_id=actor_user_id
    )
    normalized_target = str(target_status or "").strip().lower()
    if normalized_target not in {"active", "suspended", "revoked"}:
        raise APIClientManagementError("unsupported_api_client_transition")
    normalized_reason = str(reason or "").strip()
    if not 10 <= len(normalized_reason) <= 500:
        raise APIClientManagementError("api_client_transition_reason_must_be_10_to_500_characters")

    row = db.execute(
        text(
            """
            SELECT api_client_id, previous_status, client_status, changed
            FROM public.ttl_b207_transition_api_client_v2(
                :workspace_id, :api_client_id, :target_status, :actor_user_id, :reason
            )
            """
        ),
        {
            "workspace_id": int(workspace_id),
            "api_client_id": api_client_id,
            "target_status": normalized_target,
            "actor_user_id": int(actor_user_id),
            "reason": normalized_reason,
        },
    ).mappings().one()
    return dict(row)


def issue_client_credential(
    db: Session,
    *,
    workspace_id: int,
    api_client_id: UUID,
    actor_user_id: int,
    expires_at: datetime | None = None,
) -> IssuedAPIClientCredential:
    _require_internal_user_context(
        db, workspace_id=workspace_id, actor_user_id=actor_user_id
    )
    return issue_api_client_credential(
        db,
        workspace_id=workspace_id,
        api_client_id=api_client_id,
        actor_user_id=actor_user_id,
        expires_at=expires_at,
        event_type="issued",
    )


def revoke_client_credential(
    db: Session,
    *,
    workspace_id: int,
    credential_id: UUID,
    actor_user_id: int,
    reason: str,
) -> bool:
    _require_internal_user_context(
        db, workspace_id=workspace_id, actor_user_id=actor_user_id
    )
    return revoke_api_client_credential(
        db,
        workspace_id=workspace_id,
        credential_id=credential_id,
        actor_user_id=actor_user_id,
        reason=reason,
    )


def serialize_api_client(db: Session, client: TTLAPIClientV2) -> dict[str, Any]:
    """Return safe management metadata; never return credential verifier hashes."""
    credentials = (
        db.query(TTLAPIClientCredentialV2)
        .filter(
            TTLAPIClientCredentialV2.workspace_id == client.workspace_id,
            TTLAPIClientCredentialV2.api_client_id == client.api_client_id,
        )
        .order_by(TTLAPIClientCredentialV2.created_at.desc())
        .all()
    )
    return {
        "api_client_id": str(client.api_client_id),
        "workspace_id": int(client.workspace_id),
        "client_name": client.client_name,
        "client_status": client.client_status,
        "client_purpose": client.client_purpose,
        "client_metadata": client.client_metadata or {},
        "created_by_user_id": client.created_by_user_id,
        "created_at": client.created_at.isoformat() if client.created_at else None,
        "updated_at": client.updated_at.isoformat() if client.updated_at else None,
        "activated_at": client.activated_at.isoformat() if client.activated_at else None,
        "suspended_at": client.suspended_at.isoformat() if client.suspended_at else None,
        "revoked_at": client.revoked_at.isoformat() if client.revoked_at else None,
        "credentials": [
            {
                "credential_id": str(item.credential_id),
                "credential_prefix": item.credential_prefix,
                "credential_status": item.credential_status,
                "created_at": item.created_at.isoformat() if item.created_at else None,
                "expires_at": item.expires_at.isoformat() if item.expires_at else None,
                "revoked_at": item.revoked_at.isoformat() if item.revoked_at else None,
            }
            for item in credentials
        ],
    }


def get_api_client(
    db: Session, *, workspace_id: int, api_client_id: UUID
) -> TTLAPIClientV2:
    row = (
        db.query(TTLAPIClientV2)
        .filter(
            TTLAPIClientV2.workspace_id == int(workspace_id),
            TTLAPIClientV2.api_client_id == api_client_id,
        )
        .first()
    )
    if row is None:
        raise APIClientManagementError("api_client_not_found")
    return row


def list_api_clients(db: Session, *, workspace_id: int) -> list[TTLAPIClientV2]:
    return (
        db.query(TTLAPIClientV2)
        .filter(TTLAPIClientV2.workspace_id == int(workspace_id))
        .order_by(TTLAPIClientV2.created_at.desc())
        .all()
    )


def list_api_client_events(
    db: Session, *, workspace_id: int, api_client_id: UUID
) -> list[TTLAPIClientEventV2]:
    # Confirm the parent resource is in this workspace before reading its history.
    get_api_client(db, workspace_id=workspace_id, api_client_id=api_client_id)
    return (
        db.query(TTLAPIClientEventV2)
        .filter(
            TTLAPIClientEventV2.workspace_id == int(workspace_id),
            TTLAPIClientEventV2.api_client_id == api_client_id,
        )
        .order_by(TTLAPIClientEventV2.occurred_at.asc())
        .all()
    )


__all__ = [
    "APIClientManagementError",
    "create_pending_api_client",
    "transition_api_client",
    "issue_client_credential",
    "revoke_client_credential",
    "serialize_api_client",
    "get_api_client",
    "list_api_clients",
    "list_api_client_events",
]
