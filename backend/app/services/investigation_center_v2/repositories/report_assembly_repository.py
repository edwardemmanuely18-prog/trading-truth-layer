from __future__ import annotations

import json
from typing import Any, Mapping

from sqlalchemy import text


class ReportAssemblyRepository:
    """Persistence adapter for immutable IIS-08-03 report documents and PDF artifacts."""

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)

    def __init__(self, db) -> None:
        self.db = db

    def lock_idempotency(self, workspace_id: int, investigation_id: str, operation: str, key: str) -> None:
        lock_key = f"iis08-03:{workspace_id}:{investigation_id}:{operation}:{key}"
        self.db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
            {"lock_key": lock_key},
        )

    def get_document(
        self, workspace_id: int, investigation_id: str, report_id: str, version_number: int,

    ) -> dict[str, Any] | None:

        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_documents_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r AND version_number=:v
        """), {"w": workspace_id, "i": investigation_id, "r": report_id, "v": version_number}).mappings().first()
        return dict(row) if row else None

    def find_document_by_idempotency(
        self, workspace_id: int, investigation_id: str, idempotency_key: str,
    ) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_documents_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:k
        """), {"w": workspace_id, "i": investigation_id, "k": idempotency_key}).mappings().first()
        return dict(row) if row else None

    def insert_document(self, values: Mapping[str, Any]) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_report_documents_v2 (
                document_id, workspace_id, investigation_id, report_id, version_number,
                document_json, document_sha256, contract_hash, source_snapshot_sha256,
                section_count, created_by_user_id, created_by_assignment_id,
                idempotency_key, created_at
            ) VALUES (
                :document_id,:workspace_id,:investigation_id,:report_id,:version_number,
                CAST(:document_json AS JSONB),:document_sha256,:contract_hash,:source_snapshot_sha256,
                :section_count,:created_by_user_id,:created_by_assignment_id,:idempotency_key,clock_timestamp()
            )
        """), {
            **dict(values),
            "document_json": self._json(values["document_json"]),
        })

    def find_artifact_by_idempotency(
        self, workspace_id: int, investigation_id: str, idempotency_key: str,
    ) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_artifacts_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:k
        """), {"w": workspace_id, "i": investigation_id, "k": idempotency_key}).mappings().first()
        return dict(row) if row else None

    def get_artifact_for_document(
        self, workspace_id: int, investigation_id: str, report_id: str, version_number: int,
        document_id: str,
    ) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_artifacts_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r
              AND version_number=:v AND document_id=:d
        """), {"w": workspace_id, "i": investigation_id, "r": report_id, "v": version_number, "d": document_id}).mappings().first()
        return dict(row) if row else None

    def insert_artifact(self, values: Mapping[str, Any]) -> None:
        integrity_fields = (
            "integrity_artifact_id",
            "integrity_artifact_version",
            "integrity_manifest_sha256",
            "integrity_signing_key_id",
        )
        integrity_values = [values.get(field) for field in integrity_fields]
        if any(value is not None for value in integrity_values) and not all(value is not None for value in integrity_values):
            raise ValueError("IIS shared-integrity link must provide all four immutable reference fields")

        if all(value is None for value in integrity_values):
            # Preserve compatibility while the additive IIS link migration has
            # not yet been applied or when the global integrity mode is DISABLED.
            self.db.execute(text("""
                INSERT INTO ttl_iis_report_artifacts_v2 (
                    artifact_id, workspace_id, investigation_id, report_id, version_number, document_id,
                    artifact_format, audience, disclosure_layer, classification, layout_id, layout_version,
                    renderer_id, renderer_version, engine_version, media_type, file_name, storage_key,
                    content_sha256, document_sha256, contract_hash, source_snapshot_sha256, byte_length,
                    artifact_status, created_by_user_id, created_by_assignment_id, idempotency_key, rendered_at
                ) VALUES (
                    :artifact_id,:workspace_id,:investigation_id,:report_id,:version_number,:document_id,
                    :artifact_format,:audience,:disclosure_layer,:classification,:layout_id,:layout_version,
                    :renderer_id,:renderer_version,:engine_version,:media_type,:file_name,:storage_key,
                    :content_sha256,:document_sha256,:contract_hash,:source_snapshot_sha256,:byte_length,
                    :artifact_status,:created_by_user_id,:created_by_assignment_id,:idempotency_key,clock_timestamp()
                )
            """), dict(values))
            return

        self.db.execute(text("""
            INSERT INTO ttl_iis_report_artifacts_v2 (
                artifact_id, workspace_id, investigation_id, report_id, version_number, document_id,
                artifact_format, audience, disclosure_layer, classification, layout_id, layout_version,
                renderer_id, renderer_version, engine_version, media_type, file_name, storage_key,
                content_sha256, document_sha256, contract_hash, source_snapshot_sha256, byte_length,
                artifact_status, created_by_user_id, created_by_assignment_id, idempotency_key,
                integrity_artifact_id, integrity_artifact_version, integrity_manifest_sha256,
                integrity_signing_key_id, rendered_at
            ) VALUES (
                :artifact_id,:workspace_id,:investigation_id,:report_id,:version_number,:document_id,
                :artifact_format,:audience,:disclosure_layer,:classification,:layout_id,:layout_version,
                :renderer_id,:renderer_version,:engine_version,:media_type,:file_name,:storage_key,
                :content_sha256,:document_sha256,:contract_hash,:source_snapshot_sha256,:byte_length,
                :artifact_status,:created_by_user_id,:created_by_assignment_id,:idempotency_key,
                CAST(:integrity_artifact_id AS uuid),:integrity_artifact_version,:integrity_manifest_sha256,
                :integrity_signing_key_id,clock_timestamp()
            )
        """), dict(values))

    def get_integrity_record_link(
        self, workspace_id: int, artifact_id: str, artifact_version: int,
    ) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT workspace_id, artifact_id, artifact_version, producer_domain, producer_kind,
                   producer_artifact_ref, producer_version, artifact_role, file_name, media_type,
                   classification, byte_length, content_sha256, manifest_sha256, signing_key_id
            FROM public.ttl_artifact_integrity_records_v2
            WHERE workspace_id=:w AND artifact_id=CAST(:a AS uuid) AND artifact_version=:v
        """), {"w": workspace_id, "a": artifact_id, "v": artifact_version}).mappings().first()
        return dict(row) if row else None

    def get_artifact(
        self, workspace_id: int, investigation_id: str, report_id: str, version_number: int,
        artifact_id: str,
    ) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_artifacts_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r
              AND version_number=:v AND artifact_id=:a
        """), {"w": workspace_id, "i": investigation_id, "r": report_id, "v": version_number, "a": artifact_id}).mappings().first()
        return dict(row) if row else None

    def list_artifacts(self, workspace_id: int, investigation_id: str, report_id: str, version_number: int) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT artifact_id, report_id, version_number, document_id, artifact_format, audience,
                   disclosure_layer, classification, media_type, file_name, content_sha256,
                   document_sha256, byte_length, artifact_status, rendered_at
            FROM ttl_iis_report_artifacts_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r AND version_number=:v
            ORDER BY rendered_at, artifact_id
        """), {"w": workspace_id, "i": investigation_id, "r": report_id, "v": version_number}).mappings().all()
        return [dict(row) for row in rows]


__all__ = ["ReportAssemblyRepository"]
