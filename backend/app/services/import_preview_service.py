from typing import Any
import json

from sqlalchemy.orm import Session

from datetime import datetime

from app.models.import_preview_session import (
    ImportPreviewSession,
)

from app.services.trade_import import (
    process_import_rows,
    parse_rows_by_source,
)


def _json_safe(value):
    """
    Recursively convert preview payload values
    into JSON-safe primitives.
    """

    if isinstance(value, datetime):
        return value.isoformat()

    if isinstance(value, dict):
        return {
            k: _json_safe(v)
            for k, v in value.items()
        }

    if isinstance(value, list):
        return [
            _json_safe(v)
            for v in value
        ]

    return value


def build_import_preview(
    *,
    workspace_id: int,
    source_type: str,
    file_bytes: bytes,
    source_timezone: str | None = None,
    existing_fingerprints: set[str] | None = None,
) -> dict[str, Any]:

    rows = parse_rows_by_source(
        source_type=source_type,
        file_bytes=file_bytes,
    )

    result = process_import_rows(
        rows,
        source_type=source_type,
        source_timezone=source_timezone,
        existing_fingerprints=(
            existing_fingerprints or set()
        ),
    )

    return {
        "workspace_id": workspace_id,
        "source_type": source_type,
        "source_timezone": source_timezone,

        "rows_received": result["stats"]["received"],
        "rows_accepted": result["stats"]["accepted"],
        "rows_rejected": result["stats"]["rejected"],
        "rows_duplicates": result["stats"]["duplicates"],

        # UI PREVIEW ONLY
        "normalized_preview": (
            result["normalized"][:25]
        ),

        # FULL CANONICAL PERSISTENCE PAYLOAD
        "normalized_rows_full": (
            result["normalized"]
        ),

        "rejected_preview": (
            result["rejected"][:25]
        ),

        "duplicate_preview": (
            result["duplicates"][:25]
        ),
    }


def create_import_preview_session(
    *,
    db: Session,
    workspace_id: int,
    source_type: str,
    filename: str,
    preview_payload: dict,
):

    session = ImportPreviewSession(
        workspace_id=workspace_id,
        source_type=source_type,
        filename=filename,
        preview_payload_json=json.dumps(
            _json_safe(preview_payload)
        ),
        status="pending_confirmation",
    )

    db.add(session)

    db.commit()

    db.refresh(session)

    return session


def get_import_preview_session(
    db: Session,
    preview_session_id: int,
):

    return (
        db.query(ImportPreviewSession)
        .filter(
            ImportPreviewSession.id
            == preview_session_id
        )
        .first()
    )


def mark_preview_session_confirmed(
    *,
    db: Session,
    preview_session: ImportPreviewSession,
):

    preview_session.status = "confirmed"

    db.add(preview_session)

    db.commit()

    db.refresh(preview_session)

    return preview_session


def mark_preview_session_rejected(
    *,
    db: Session,
    preview_session: ImportPreviewSession,
):

    preview_session.status = "rejected"

    db.add(preview_session)

    db.commit()

    db.refresh(preview_session)

    return preview_session