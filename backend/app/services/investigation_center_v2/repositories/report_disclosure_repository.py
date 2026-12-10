from __future__ import annotations

import json
from typing import Any, Mapping

from sqlalchemy import text


class ReportDisclosureRepository:
    """Append-only repository for immutable IIS audience disclosure projections."""

    def __init__(self, db) -> None:
        self.db = db

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)

    def lock_idempotency(self, workspace_id: int, investigation_id: str, key: str) -> None:
        lock_key = f"iis08-05:{workspace_id}:{investigation_id}:{key}"
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"), {"lock_key": lock_key})

    def get_by_idempotency(self, workspace_id: int, investigation_id: str, key: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_disclosures_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:k
        """), {"w": workspace_id, "i": investigation_id, "k": key}).mappings().first()
        return dict(row) if row else None

    def get(self, workspace_id: int, investigation_id: str, report_id: str, version_number: int,
            disclosure_id: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_disclosures_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r
              AND version_number=:v AND disclosure_id=:d
        """), {"w": workspace_id, "i": investigation_id, "r": report_id,
                "v": version_number, "d": disclosure_id}).mappings().first()
        return dict(row) if row else None

    def insert(self, values: Mapping[str, Any]) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_report_disclosures_v2 (
                disclosure_id, workspace_id, investigation_id, report_id, version_number,
                document_id, disclosure_layer, recipient_class, projection_status, redaction_count,
                projection_json, projection_sha256, redaction_manifest_json,
                redaction_manifest_sha256, policy_snapshot_json, policy_sha256,
                document_sha256, contract_hash, source_snapshot_sha256,
                request_sha256, rationale, created_by_user_id, created_by_assignment_id,
                idempotency_key, disclosure_event_id, disclosure_event_hash, created_at
            ) VALUES (
                :disclosure_id,:workspace_id,:investigation_id,:report_id,:version_number,
                :document_id,:disclosure_layer,:recipient_class,:projection_status,:redaction_count,
                CAST(:projection_json AS JSONB),:projection_sha256,
                CAST(:redaction_manifest_json AS JSONB),:redaction_manifest_sha256,
                CAST(:policy_snapshot_json AS JSONB),:policy_sha256,
                :document_sha256,:contract_hash,:source_snapshot_sha256,
                :request_sha256,:rationale,:created_by_user_id,:created_by_assignment_id,
                :idempotency_key,:disclosure_event_id,:disclosure_event_hash,clock_timestamp()
            )
        """), {
            **dict(values),
            "projection_json": self._json(values["projection_json"]),
            "redaction_manifest_json": self._json(values["redaction_manifest_json"]),
            "policy_snapshot_json": self._json(values["policy_snapshot_json"]),
        })

    def list_for_version(self, workspace_id: int, investigation_id: str, report_id: str,
                         version_number: int) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT disclosure_id, report_id, version_number, document_id,
                   disclosure_layer, recipient_class, projection_status,
                   projection_sha256, redaction_manifest_sha256, policy_sha256,
                   document_sha256, contract_hash, source_snapshot_sha256,
                   redaction_count, created_by_user_id, created_at
            FROM ttl_iis_report_disclosures_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r AND version_number=:v
            ORDER BY created_at DESC, disclosure_id
        """), {"w": workspace_id, "i": investigation_id, "r": report_id, "v": version_number}).mappings().all()
        return [dict(row) for row in rows]


__all__ = ["ReportDisclosureRepository"]
