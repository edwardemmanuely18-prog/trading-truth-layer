from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core.rls_context import context_values
from app.models.api_client_dispatch_v2 import TTLAPIClientV2
from app.models.api_client_credentials_v2 import (
    TTLAPIClientCredentialEventV2,
    TTLAPIClientCredentialV2,
)

API_KEY_PREFIX = "ttl_api_v2_"
API_KEY_RANDOM_BYTES = 32


class APIClientCredentialError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class IssuedAPIClientCredential:
    credential_id: UUID
    credential_prefix: str
    plaintext_credential: str
    expires_at: datetime | None


def credential_sha256(plaintext_credential: str) -> str:
    """Return the verifier digest for a high-entropy API credential."""
    value = str(plaintext_credential or "")
    if not value.startswith(API_KEY_PREFIX) or len(value) < len(API_KEY_PREFIX) + 32 or len(value) > 256:
        raise APIClientCredentialError("invalid_api_client_credential_format")
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _require_user_workspace_context(db: Session, *, workspace_id: int, actor_user_id: int) -> None:
    values = context_values(db)
    if values.get("workspace_id") != str(int(workspace_id)):
        raise APIClientCredentialError("api_client_workspace_context_mismatch")
    if values.get("user_id") != str(int(actor_user_id)):
        raise APIClientCredentialError("api_client_credential_management_requires_verified_user_context")


def issue_api_client_credential(
    db: Session,
    *,
    workspace_id: int,
    api_client_id: UUID,
    actor_user_id: int,
    expires_at: datetime | None = None,
    event_type: str = "issued",
) -> IssuedAPIClientCredential:
    """Issue a random credential for an already-active client.

    The caller must first enforce the relevant internal-user Administration V2
    permission. This function verifies the request's user/workspace RLS context,
    writes the verifier and append-only event in the caller's transaction, and
    returns the plaintext exactly once. It deliberately does not commit.
    """
    _require_user_workspace_context(db, workspace_id=workspace_id, actor_user_id=actor_user_id)
    now = datetime.now(timezone.utc)
    if expires_at is not None:
        if expires_at.tzinfo is None or expires_at <= now:
            raise APIClientCredentialError("api_client_credential_expiry_must_be_future_and_timezone_aware")
    if event_type not in {"issued", "rotated"}:
        raise APIClientCredentialError("invalid_api_client_credential_issue_event")

    client = (
        db.query(TTLAPIClientV2)
        .filter(
            TTLAPIClientV2.workspace_id == int(workspace_id),
            TTLAPIClientV2.api_client_id == api_client_id,
            TTLAPIClientV2.client_status == "active",
        )
        .with_for_update()
        .first()
    )
    if client is None:
        raise APIClientCredentialError("api_client_missing_inactive_or_outside_workspace")

    plaintext = API_KEY_PREFIX + secrets.token_urlsafe(API_KEY_RANDOM_BYTES)
    digest = credential_sha256(plaintext)
    credential_id = uuid4()
    prefix = plaintext[:24]

    credential = TTLAPIClientCredentialV2(
        credential_id=credential_id,
        workspace_id=int(workspace_id),
        api_client_id=api_client_id,
        credential_prefix=prefix,
        credential_hash=digest,
        credential_status="active",
        created_by_user_id=int(actor_user_id),
        created_at=now,
        expires_at=expires_at,
        updated_at=now,
    )
    db.add(credential)
    db.add(TTLAPIClientCredentialEventV2(
        credential_event_id=uuid4(),
        workspace_id=int(workspace_id),
        credential_id=credential_id,
        event_type=event_type,
        event_identity=f"{event_type}:{credential_id}",
        actor_user_id=int(actor_user_id),
        event_metadata={"credential_prefix": prefix, "expires_at": expires_at.isoformat() if expires_at else None},
        occurred_at=now,
    ))
    db.flush()
    return IssuedAPIClientCredential(
        credential_id=credential_id,
        credential_prefix=prefix,
        plaintext_credential=plaintext,
        expires_at=expires_at,
    )


def revoke_api_client_credential(
    db: Session,
    *,
    workspace_id: int,
    credential_id: UUID,
    actor_user_id: int,
    reason: str,
) -> bool:
    """Revoke one credential with an append-only event; never deletes history."""
    _require_user_workspace_context(db, workspace_id=workspace_id, actor_user_id=actor_user_id)
    normalized_reason = str(reason or "").strip()
    if not normalized_reason or len(normalized_reason) > 500:
        raise APIClientCredentialError("credential_revocation_reason_required")

    credential = (
        db.query(TTLAPIClientCredentialV2)
        .filter(
            TTLAPIClientCredentialV2.workspace_id == int(workspace_id),
            TTLAPIClientCredentialV2.credential_id == credential_id,
        )
        .with_for_update()
        .first()
    )
    if credential is None:
        raise APIClientCredentialError("api_client_credential_not_found")
    if credential.credential_status == "revoked":
        return False

    now = datetime.now(timezone.utc)
    credential.credential_status = "revoked"
    credential.revoked_at = now
    credential.revoked_by_user_id = int(actor_user_id)
    credential.revocation_reason = normalized_reason
    credential.updated_at = now
    db.add(TTLAPIClientCredentialEventV2(
        credential_event_id=uuid4(),
        workspace_id=int(workspace_id),
        credential_id=credential_id,
        event_type="revoked",
        event_identity=f"revoked:{credential_id}",
        actor_user_id=int(actor_user_id),
        event_metadata={"reason": normalized_reason},
        occurred_at=now,
    ))
    db.flush()
    return True


__all__ = [
    "API_KEY_PREFIX",
    "APIClientCredentialError",
    "IssuedAPIClientCredential",
    "credential_sha256",
    "issue_api_client_credential",
    "revoke_api_client_credential",
]
