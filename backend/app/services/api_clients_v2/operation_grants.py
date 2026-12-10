from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.rls_context import context_values
from app.models.api_client_dispatch_v2 import TTLAPIClientV2
from app.models.authorization_v2_grant import AuthorizationV2Grant
from app.services.audit_service import log_audit_event


OPERATION_KEY = "iec.general_acquisition.create"
OPERATION_CAPABILITY = "evidence.acquisition.manage"


class APIClientOperationGrantError(ValueError):
    def __init__(self, code: str, status_code: int = 422) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code


def _require_human_workspace_context(
    db: Session, *, workspace_id: int, actor_user_id: int
) -> None:
    values = context_values(db)
    if values.get("workspace_id") != str(int(workspace_id)):
        raise APIClientOperationGrantError("api_client_operation_grant_workspace_context_mismatch", 404)
    if values.get("user_id") != str(int(actor_user_id)):
        raise APIClientOperationGrantError("api_client_operation_grant_requires_verified_human_context", 403)
    if values.get("api_client_id"):
        raise APIClientOperationGrantError("api_client_operation_grant_requires_human_principal", 403)


def _normalize_reason(reason: str) -> str:
    value = str(reason or "").strip()
    if not 10 <= len(value) <= 500:
        raise APIClientOperationGrantError("api_client_operation_grant_reason_must_be_10_to_500_characters", 422)
    return value


def _validate_expiry(expires_at: datetime) -> datetime:
    if not isinstance(expires_at, datetime) or expires_at.tzinfo is None or expires_at.utcoffset() is None:
        raise APIClientOperationGrantError("api_client_operation_grant_expiry_must_include_timezone", 422)
    normalized = expires_at.astimezone(timezone.utc)
    if normalized <= datetime.now(timezone.utc):
        raise APIClientOperationGrantError("api_client_operation_grant_expiry_must_be_in_future", 422)
    return normalized


def _translate_function_error(exc: SQLAlchemyError) -> APIClientOperationGrantError | None:
    original = getattr(exc, "orig", None)
    message_parts = [str(exc), str(original) if original is not None else ""]
    diag = getattr(original, "diag", None)
    primary = getattr(diag, "message_primary", None) if diag is not None else None
    if primary:
        message_parts.append(str(primary))
    message = " ".join(message_parts)
    state = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    mappings = (
        ("B2_07_API_CLIENT_OPERATION_GRANT_ALREADY_ACTIVE", 409),
        ("B2_07_API_CLIENT_NOT_FOUND_IN_WORKSPACE", 404),
        ("B2_07_API_CLIENT_OPERATION_GRANT_NOT_FOUND", 404),
        ("B2_07_OPERATION_GRANT_WORKSPACE_CONTEXT_MISMATCH", 404),
        ("B2_07_OPERATION_GRANT_ACTOR_CONTEXT_MISMATCH", 403),
        ("B2_07_OPERATION_GRANT_REQUIRES_ACTIVE_WORKSPACE_MEMBER", 403),
        ("B2_07_OPERATION_GRANT_REQUIRES_ACTIVE_API_CLIENT", 409),
        ("B2_07_OPERATION_GRANT_REQUIRES_RUNTIME_SESSION", 403),
        ("B2_07_OPERATION_GRANT_REASON_MUST_BE_10_TO_500_CHARACTERS", 422),
        ("B2_07_OPERATION_GRANT_EXPIRY_MUST_BE_IN_FUTURE", 422),
        ("B2_07_OPERATION_GRANT_EXPIRY_MUST_BE_FINITE", 422),
    )
    for marker, status_code in mappings:
        if marker in message:
            return APIClientOperationGrantError(marker.lower(), status_code)
    if state == "23505":
        return APIClientOperationGrantError("api_client_operation_grant_conflict", 409)
    if state == "P0002":
        return APIClientOperationGrantError("api_client_operation_grant_not_found", 404)
    if state == "42501":
        return APIClientOperationGrantError("api_client_operation_grant_forbidden", 403)
    if state == "22023":
        return APIClientOperationGrantError("api_client_operation_grant_invalid_request", 422)
    return None


def _require_client_in_workspace(
    db: Session, *, workspace_id: int, api_client_id: UUID
) -> TTLAPIClientV2:
    client = (
        db.query(TTLAPIClientV2)
        .filter(
            TTLAPIClientV2.workspace_id == int(workspace_id),
            TTLAPIClientV2.api_client_id == api_client_id,
        )
        .first()
    )
    if client is None:
        raise APIClientOperationGrantError("api_client_not_found", 404)
    return client


def _serialize_grant(row: AuthorizationV2Grant) -> dict[str, Any]:
    return {
        "grant_id": row.grant_id,
        "workspace_id": int(row.workspace_id),
        "api_client_id": str(row.principal_id),
        "principal_kind": row.principal_kind,
        "capability": row.capability,
        "resource_kind": row.resource_kind,
        "resource_id": row.resource_id,
        "scope_kind": row.scope_kind,
        "status": row.status,
        "issued_at": row.issued_at.isoformat() if row.issued_at else None,
        "effective_at": row.effective_at.isoformat() if row.effective_at else None,
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "issued_by_kind": row.issued_by_kind,
        "issued_by_id": row.issued_by_id,
        "reason": row.reason,
        "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None,
        "revoked_by_kind": row.revoked_by_kind,
        "revoked_by_id": row.revoked_by_id,
        "revocation_reason": row.revocation_reason,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def list_api_client_operation_grants(
    db: Session, *, workspace_id: int, api_client_id: UUID, limit: int = 100, offset: int = 0
) -> list[dict[str, Any]]:
    _require_client_in_workspace(db, workspace_id=workspace_id, api_client_id=api_client_id)
    rows = (
        db.query(AuthorizationV2Grant)
        .filter(
            AuthorizationV2Grant.workspace_id == int(workspace_id),
            AuthorizationV2Grant.principal_kind == "api_client",
            AuthorizationV2Grant.principal_id == str(api_client_id),
            AuthorizationV2Grant.capability == OPERATION_CAPABILITY,
            AuthorizationV2Grant.resource_kind == "api_operation",
            AuthorizationV2Grant.resource_id == OPERATION_KEY,
            AuthorizationV2Grant.scope_kind == "workspace",
        )
        .order_by(AuthorizationV2Grant.issued_at.desc(), AuthorizationV2Grant.id.desc())
        .offset(max(0, int(offset)))
        .limit(min(500, max(1, int(limit))))
        .all()
    )
    return [_serialize_grant(row) for row in rows]


def issue_api_client_operation_grant(
    db: Session,
    *,
    workspace_id: int,
    api_client_id: UUID,
    actor_user_id: int,
    expires_at: datetime,
    reason: str,
) -> dict[str, Any]:
    _require_human_workspace_context(db, workspace_id=workspace_id, actor_user_id=actor_user_id)
    expiry = _validate_expiry(expires_at)
    normalized_reason = _normalize_reason(reason)
    client = _require_client_in_workspace(db, workspace_id=workspace_id, api_client_id=api_client_id)
    if client.client_status != "active":
        raise APIClientOperationGrantError("api_client_operation_grant_requires_active_api_client", 409)

    try:
        result = db.execute(
            text(
                """
                SELECT result_grant_id, result_expires_at
                FROM public.ttl_b207_issue_api_client_operation_grant_v2(
                    :workspace_id, :api_client_id, :actor_user_id, :expires_at, :reason
                )
                """
            ),
            {
                "workspace_id": int(workspace_id),
                "api_client_id": api_client_id,
                "actor_user_id": int(actor_user_id),
                "expires_at": expiry,
                "reason": normalized_reason,
            },
        ).mappings().one()
    except SQLAlchemyError as exc:
        translated = _translate_function_error(exc)
        if translated is not None:
            raise translated from exc
        raise

    grant_id = str(result["result_grant_id"])
    result_expiry = result["result_expires_at"]
    log_audit_event(
        db,
        event_type="api_client_operation_grant_issued",
        entity_type="api_client_operation_grant",
        entity_id=grant_id,
        actor_id=str(actor_user_id),
        workspace_id=str(int(workspace_id)),
        provenance_scope="WORKSPACE",
        old_state=None,
        new_state={"status": "active", "expires_at": result_expiry, "operation_key": OPERATION_KEY},
        metadata={
            "api_client_id": str(api_client_id),
            "grant_id": grant_id,
            "operation_key": OPERATION_KEY,
            "capability": OPERATION_CAPABILITY,
            "reason": normalized_reason,
        },
        commit=False,
    )
    return {
        "grant_id": grant_id,
        "workspace_id": int(workspace_id),
        "api_client_id": str(api_client_id),
        "operation_key": OPERATION_KEY,
        "capability": OPERATION_CAPABILITY,
        "status": "active",
        "expires_at": result_expiry.isoformat() if result_expiry else None,
        "reason": normalized_reason,
    }


def revoke_api_client_operation_grant(
    db: Session,
    *,
    workspace_id: int,
    api_client_id: UUID,
    grant_id: str,
    actor_user_id: int,
    reason: str,
) -> dict[str, Any]:
    _require_human_workspace_context(db, workspace_id=workspace_id, actor_user_id=actor_user_id)
    normalized_reason = _normalize_reason(reason)
    normalized_grant_id = str(grant_id or "").strip()
    if not normalized_grant_id or len(normalized_grant_id) > 128:
        raise APIClientOperationGrantError("api_client_operation_grant_id_invalid", 422)
    _require_client_in_workspace(db, workspace_id=workspace_id, api_client_id=api_client_id)

    try:
        result = db.execute(
            text(
                """
                SELECT result_grant_id, changed, previous_status, current_status
                FROM public.ttl_b207_revoke_api_client_operation_grant_v2(
                    :workspace_id, :api_client_id, :grant_id, :actor_user_id, :reason
                )
                """
            ),
            {
                "workspace_id": int(workspace_id),
                "api_client_id": api_client_id,
                "grant_id": normalized_grant_id,
                "actor_user_id": int(actor_user_id),
                "reason": normalized_reason,
            },
        ).mappings().one()
    except SQLAlchemyError as exc:
        translated = _translate_function_error(exc)
        if translated is not None:
            raise translated from exc
        raise

    changed = bool(result["changed"])
    if changed:
        log_audit_event(
            db,
            event_type="api_client_operation_grant_revoked",
            entity_type="api_client_operation_grant",
            entity_id=normalized_grant_id,
            actor_id=str(actor_user_id),
            workspace_id=str(int(workspace_id)),
            provenance_scope="WORKSPACE",
            old_state={"status": result["previous_status"]},
            new_state={"status": result["current_status"]},
            metadata={
                "api_client_id": str(api_client_id),
                "grant_id": normalized_grant_id,
                "operation_key": OPERATION_KEY,
                "capability": OPERATION_CAPABILITY,
                "reason": normalized_reason,
            },
            commit=False,
        )
    return {
        "grant_id": normalized_grant_id,
        "api_client_id": str(api_client_id),
        "operation_key": OPERATION_KEY,
        "changed": changed,
        "previous_status": result["previous_status"],
        "current_status": result["current_status"],
    }


__all__ = [
    "APIClientOperationGrantError",
    "list_api_client_operation_grants",
    "issue_api_client_operation_grant",
    "revoke_api_client_operation_grant",
]
