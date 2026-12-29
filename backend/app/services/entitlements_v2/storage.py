"""Shared reservation helpers for workspace retained-file storage."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .usage import commit_quota_reservation, release_quota_reservation, reserve_quota


STORAGE_BYTES_QUOTA_KEY = "quota.storage.bytes"


def reserve_storage_bytes(
    db: Session,
    *,
    workspace_id: int,
    byte_length: int,
    idempotency_key: str,
    operation_key: str,
    operation_reference: str,
    actor_user_id: int | None = None,
    ttl_seconds: int = 3600,
) -> dict[str, Any]:
    """Reserve retained bytes before an object-store or filesystem write.

    The caller must keep this reservation and its storage/database write in the
    same caller-owned database transaction. Concurrent writers serialize on
    the existing workspace storage-quota advisory lock.
    """
    if isinstance(byte_length, bool) or not isinstance(byte_length, int) or byte_length <= 0:
        raise ValueError("storage byte_length must be a positive integer")
    return reserve_quota(
        db,
        workspace_id=workspace_id,
        quota_key=STORAGE_BYTES_QUOTA_KEY,
        requested_quantity=byte_length,
        idempotency_key=idempotency_key,
        operation_key=operation_key,
        operation_reference=operation_reference,
        actor_user_id=actor_user_id,
        ttl_seconds=ttl_seconds,
    )


def commit_storage_bytes(
    db: Session,
    *,
    workspace_id: int,
    reservation_id: str,
    byte_length: int,
    actor_user_id: int | None = None,
) -> dict[str, Any]:
    """Commit a successful storage write in the same DB transaction."""
    if isinstance(byte_length, bool) or not isinstance(byte_length, int) or byte_length <= 0:
        raise ValueError("storage byte_length must be a positive integer")
    return commit_quota_reservation(
        db,
        workspace_id=workspace_id,
        reservation_id=reservation_id,
        committed_quantity=byte_length,
        actor_user_id=actor_user_id,
    )


def release_storage_bytes(
    db: Session,
    *,
    workspace_id: int,
    byte_length: int,
    idempotency_key: str,
    operation_key: str,
    operation_reference: str,
    actor_user_id: int | None = None,
) -> dict[str, Any]:
    """Release a pending upload reservation after its storage object is removed."""
    reservation = reserve_storage_bytes(
        db,
        workspace_id=workspace_id,
        byte_length=byte_length,
        idempotency_key=idempotency_key,
        operation_key=operation_key,
        operation_reference=operation_reference,
        actor_user_id=actor_user_id,
    )
    if reservation.get("reservation_status") != "reserved":
        return {**reservation, "release_skipped": True}
    released = release_quota_reservation(
        db,
        workspace_id=workspace_id,
        reservation_id=str(reservation["usage_reservation_id"]),
        actor_user_id=actor_user_id,
    )
    return {**released, "release_skipped": False}


__all__ = [
    "STORAGE_BYTES_QUOTA_KEY",
    "reserve_storage_bytes",
    "commit_storage_bytes",
    "release_storage_bytes",
]
