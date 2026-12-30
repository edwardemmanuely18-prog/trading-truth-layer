"""Quota-aware registration helpers for locally retained Report Registry PDFs."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.services.entitlements_v2.storage import (
    commit_storage_bytes,
    reserve_storage_bytes,
)


def reserve_report_pdf_storage(
    db: Session,
    *,
    workspace_id: int,
    report_id: str,
    pdf_bytes: bytes,
    actor_user_id: int | None = None,
) -> dict[str, Any]:
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes:
        raise ValueError("report PDF bytes must be non-empty")
    return reserve_storage_bytes(
        db,
        workspace_id=workspace_id,
        byte_length=len(pdf_bytes),
        idempotency_key=f"report-registry:{workspace_id}:{report_id}",
        operation_key="report_registry.retained_pdf",
        operation_reference=report_id,
        actor_user_id=actor_user_id,
        ttl_seconds=1800,
    )


def commit_report_pdf_storage(
    db: Session,
    *,
    workspace_id: int,
    report_id: str,
    pdf_bytes: bytes,
    reservation: dict[str, Any],
    actor_user_id: int | None = None,
) -> dict[str, Any]:
    if reservation.get("reservation_status") != "reserved":
        raise RuntimeError("report_storage_reservation_not_open")
    result = commit_storage_bytes(
        db,
        workspace_id=workspace_id,
        reservation_id=str(reservation["usage_reservation_id"]),
        byte_length=len(pdf_bytes),
        actor_user_id=actor_user_id,
    )
    if result.get("idempotent_replay") is True:
        raise RuntimeError("report_storage_reservation_already_committed")
    return result
