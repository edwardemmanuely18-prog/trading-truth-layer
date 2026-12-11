from __future__ import annotations

import json
from typing import Any, Mapping

from sqlalchemy import text


class ReportGenerationRepository:
    """Append-only index of successful report generation runs."""

    def __init__(self, db) -> None:
        self.db = db

    def lock_idempotency(self, workspace_id: int, investigation_id: str, key: str) -> None:
        lock_key = f"iis08-04:{workspace_id}:{investigation_id}:{key}"
        self.db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
            {"lock_key": lock_key},
        )

    def get_by_idempotency(self, workspace_id: int, investigation_id: str, key: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_generation_runs_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:k
        """), {"w": workspace_id, "i": investigation_id, "k": key}).mappings().first()
        return dict(row) if row else None

    def get_for_version(self, workspace_id: int, investigation_id: str, report_id: str, version_number: int) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_generation_runs_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r AND version_number=:v
        """), {"w": workspace_id, "i": investigation_id, "r": report_id, "v": version_number}).mappings().first()
        return dict(row) if row else None

    def insert(self, values: Mapping[str, Any]) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_report_generation_runs_v2 (
                generation_run_id, workspace_id, investigation_id, report_id, version_number,
                generation_mode, generation_reason, request_sha256, report_contract_hash,
                source_snapshot_id, source_snapshot_sha256, document_id, document_sha256,
                artifact_id, artifact_sha256, artifact_byte_length, file_name,
                layout_id, layout_version, renderer_id, renderer_version, engine_version,
                generator_id, generator_version, created_by_user_id, created_by_assignment_id,
                idempotency_key, generation_event_id, generation_event_hash, generated_at
            ) VALUES (
                :generation_run_id,:workspace_id,:investigation_id,:report_id,:version_number,
                :generation_mode,:generation_reason,:request_sha256,:report_contract_hash,
                :source_snapshot_id,:source_snapshot_sha256,:document_id,:document_sha256,
                :artifact_id,:artifact_sha256,:artifact_byte_length,:file_name,
                :layout_id,:layout_version,:renderer_id,:renderer_version,:engine_version,
                :generator_id,:generator_version,:created_by_user_id,:created_by_assignment_id,
                :idempotency_key,:generation_event_id,:generation_event_hash,clock_timestamp()
            )
        """), dict(values))

    def list_for_report(self, workspace_id: int, investigation_id: str, report_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT generation_run_id, report_id, version_number, generation_mode,
                   generation_reason, request_sha256, report_contract_hash,
                   source_snapshot_id, source_snapshot_sha256, document_id, document_sha256,
                   artifact_id, artifact_sha256, artifact_byte_length, file_name,
                   layout_id, layout_version, renderer_id, renderer_version, engine_version,
                   generator_id, generator_version, created_by_user_id,
                   created_by_assignment_id, idempotency_key, generation_event_id,
                   generation_event_hash, generated_at
            FROM ttl_iis_report_generation_runs_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r
            ORDER BY version_number DESC, generated_at DESC
        """), {"w": workspace_id, "i": investigation_id, "r": report_id}).mappings().all()
        return [dict(row) for row in rows]


__all__ = ["ReportGenerationRepository"]
