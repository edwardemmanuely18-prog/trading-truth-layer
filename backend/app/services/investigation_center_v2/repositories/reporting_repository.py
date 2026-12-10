from __future__ import annotations

import json
from typing import Any, Mapping

from sqlalchemy import text


class ReportRepository:
    """Persistence adapter for IIS-08-02 immutable report contracts and decisions."""

    def __init__(self, db) -> None:
        self.db = db

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)

    def lock_case(self, workspace_id: int, investigation_id: str) -> None:
        self.db.execute(text("""
            SELECT investigation_id FROM ttl_investigation_cases_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            FOR UPDATE
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()

    def get_case(self, workspace_id: int, investigation_id: str, *, for_update: bool = False) -> dict[str, Any]:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT investigation_id, workspace_id, status, case_classification,
                   authority_status, initiated_by_user_id, composite_snapshot_id,
                   claim_id, version_number, subject_reference_json, correlation_id, detected_at
            FROM ttl_investigation_cases_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id{suffix}
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()
        if row is None:
            raise KeyError("Investigation not found")
        return dict(row)


    def lock_idempotency(self, workspace_id: int, investigation_id: str, operation: str, key: str) -> None:
        lock_key = f"iis08-report:{workspace_id}:{investigation_id}:{operation}:{key}"
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"), {"lock_key": lock_key})

    def get_case_snapshot_stamp(self, workspace_id: int, investigation_id: str) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT event_sequence, event_hash, recorded_at
            FROM ttl_investigation_events_v2
            WHERE workspace_id=:w AND investigation_id=:i
              AND aggregate_type='CASE' AND aggregate_id=:i
            ORDER BY event_sequence DESC LIMIT 1
        """), {"w": workspace_id, "i": investigation_id}).mappings().first()
        if row is None:
            return {"event_sequence": None, "event_hash": None, "recorded_at": None}
        return dict(row)

    def get_current_approved_scope(self, workspace_id: int, investigation_id: str) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT scope_version_id, version_number, status, scope_hash, mandate_id, mandate_version
            FROM ttl_iis_scope_versions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id AND status='APPROVED'
            ORDER BY version_number DESC LIMIT 1
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()
        if row is None:
            raise RuntimeError("Investigation report contracts require an approved current scope version")
        return dict(row)

    def verify_iis_source_references(
        self,
        workspace_id: int,
        investigation_id: str,
        references: list[Mapping[str, Any]],
        current_scope: Mapping[str, Any],
    ) -> None:
        """Validate IIS-owned references; other canonical domains remain their own authority."""
        for ref in references:
            if str(ref.get("source_domain") or "").upper() != "IIS":
                continue
            object_type = str(ref.get("object_type") or "").upper()
            canonical_id = str(ref.get("canonical_id") or "")
            source_version = str(ref.get("source_version") or "")
            if object_type == "SCOPE_VERSION":
                if canonical_id != str(current_scope["scope_version_id"]) or source_version != str(current_scope["version_number"]):
                    raise RuntimeError("Report source snapshot contains a scope reference outside the exact current approved scope")
                if ref.get("content_sha256") and str(ref["content_sha256"]).lower() != str(current_scope["scope_hash"]).lower():
                    raise RuntimeError("Report source snapshot scope hash does not match the canonical IIS scope version")
            elif object_type == "INVESTIGATION_CASE":
                if canonical_id != investigation_id:
                    raise RuntimeError("Report source snapshot contains a cross-case IIS case reference")
            elif object_type == "FINDING_VERSION":
                row = self.db.execute(text("""
                    SELECT finding_version, workflow_status, payload_hash, scope_version_id, scope_version_number
                    FROM ttl_iis_finding_versions_v2
                    WHERE workspace_id=:w AND investigation_id=:i AND finding_id=:id
                      AND finding_version=:version
                """), {"w": workspace_id, "i": investigation_id, "id": canonical_id, "version": int(source_version)}).mappings().first()
                if row is None or str(row["workflow_status"]).upper() != "APPROVED":
                    raise RuntimeError("Report source snapshot finding reference must resolve to an approved exact finding version")
                if (str(row["scope_version_id"]) != str(current_scope["scope_version_id"])
                        or int(row["scope_version_number"]) != int(current_scope["version_number"])):
                    raise RuntimeError("Report source snapshot finding version is outside the report's exact approved scope")
                if ref.get("content_sha256") and str(ref["content_sha256"]).lower() != str(row["payload_hash"]).lower():
                    raise RuntimeError("Report source snapshot finding hash does not match the canonical IIS finding version")
            elif object_type == "CONCLUSION_VERSION":
                row = self.db.execute(text("""
                    SELECT conclusion_version, workflow_status, payload_hash, scope_version_id, scope_version_number
                    FROM ttl_iis_conclusion_versions_v2
                    WHERE workspace_id=:w AND investigation_id=:i AND conclusion_id=:id
                      AND conclusion_version=:version
                """), {"w": workspace_id, "i": investigation_id, "id": canonical_id, "version": int(source_version)}).mappings().first()
                if row is None or str(row["workflow_status"]).upper() != "APPROVED":
                    raise RuntimeError("Report source snapshot conclusion reference must resolve to an approved exact conclusion version")
                if (str(row["scope_version_id"]) != str(current_scope["scope_version_id"])
                        or int(row["scope_version_number"]) != int(current_scope["version_number"])):
                    raise RuntimeError("Report source snapshot conclusion version is outside the report's exact approved scope")
                if ref.get("content_sha256") and str(ref["content_sha256"]).lower() != str(row["payload_hash"]).lower():
                    raise RuntimeError("Report source snapshot conclusion hash does not match the canonical IIS conclusion version")
            elif object_type == "EVIDENCE_LINK":
                row = self.db.execute(text("""
                    SELECT l.evidence_version, l.evidence_hash,
                           COALESCE(r.scope_version_id, d.scope_version_id) AS scope_version_id,
                           sv.version_number AS scope_version_number
                    FROM ttl_iis_evidence_links_v2 l
                    LEFT JOIN ttl_iis_evidence_requirements_v2 r
                      ON r.workspace_id=l.workspace_id AND r.investigation_id=l.investigation_id
                     AND r.evidence_requirement_id=l.evidence_requirement_id
                    LEFT JOIN ttl_iis_derived_artifact_requests_v2 d
                      ON d.workspace_id=l.workspace_id AND d.investigation_id=l.investigation_id
                     AND d.derived_request_id=l.derived_request_id
                    LEFT JOIN ttl_iis_scope_versions_v2 sv
                      ON sv.workspace_id=l.workspace_id AND sv.investigation_id=l.investigation_id
                     AND sv.scope_version_id=COALESCE(r.scope_version_id, d.scope_version_id)
                    WHERE l.workspace_id=:w AND l.investigation_id=:i AND l.evidence_link_id=:id
                """), {"w": workspace_id, "i": investigation_id, "id": canonical_id}).mappings().first()
                if row is None or str(row["evidence_version"]) != source_version:
                    raise RuntimeError("Report source snapshot evidence reference must resolve to the exact linked Registry evidence version")
                if str(row["evidence_hash"]).lower() != str(ref["content_sha256"]).lower():
                    raise RuntimeError("Report source snapshot evidence hash does not match the IIS canonical evidence-link reference")
                if row.get("scope_version_id") is not None and (
                    str(row["scope_version_id"]) != str(current_scope["scope_version_id"])
                    or int(row["scope_version_number"]) != int(current_scope["version_number"])
                ):
                    raise RuntimeError("Report source snapshot evidence requirement is outside the report's exact approved scope")
            elif object_type == "ACTION_VERSION":
                row = self.db.execute(text("""
                    SELECT plan_hash, scope_version_id, scope_version_number FROM ttl_iis_action_versions_v2
                    WHERE workspace_id=:w AND investigation_id=:i AND action_id=:id AND version_number=:version
                """), {"w": workspace_id, "i": investigation_id, "id": canonical_id, "version": int(source_version)}).mappings().first()
                if row is None:
                    raise RuntimeError("Report source snapshot action reference must resolve to an exact IIS action-plan version")
                if (str(row["scope_version_id"]) != str(current_scope["scope_version_id"])
                        or int(row["scope_version_number"]) != int(current_scope["version_number"])):
                    raise RuntimeError("Report source snapshot action version is outside the report's exact approved scope")
                if ref.get("content_sha256") and str(ref["content_sha256"]).lower() != str(row["plan_hash"]).lower():
                    raise RuntimeError("Report source snapshot action hash does not match the canonical IIS action-plan version")
            elif object_type == "ANALYSIS_WORKPAPER":
                row = self.db.execute(text("""
                    SELECT payload_hash, status, scope_version_id, scope_version_number, workplan_version
                    FROM ttl_iis_analysis_workpapers_v2
                    WHERE workspace_id=:w AND investigation_id=:i AND workpaper_id=:id
                      AND workplan_version=:version
                """), {"w": workspace_id, "i": investigation_id, "id": canonical_id, "version": int(source_version)}).mappings().first()
                if row is None or str(row["status"]).upper() not in {"SUBMITTED", "REVIEWED"}:
                    raise RuntimeError("Report source snapshot analysis workpaper must be submitted or reviewed")
                if str(row["workplan_version"]) != source_version:
                    raise RuntimeError("Report source snapshot analysis workpaper must identify its exact approved workplan version")
                if (str(row["scope_version_id"]) != str(current_scope["scope_version_id"])
                        or int(row["scope_version_number"]) != int(current_scope["version_number"])):
                    raise RuntimeError("Report source snapshot workpaper is outside the report's exact approved scope")
                if ref.get("content_sha256") and str(ref["content_sha256"]).lower() != str(row["payload_hash"]).lower():
                    raise RuntimeError("Report source snapshot analysis hash does not match the canonical IIS workpaper")
            elif object_type == "TEMPORAL_RECONSTRUCTION":
                if source_version != "1":
                    raise RuntimeError("Temporal reconstruction references use the immutable canonical version '1'")
                row = self.db.execute(text("""
                    SELECT payload_hash, scope_version_id, scope_version_number
                    FROM ttl_iis_temporal_reconstructions_v2
                    WHERE workspace_id=:w AND investigation_id=:i AND reconstruction_id=:id
                """), {"w": workspace_id, "i": investigation_id, "id": canonical_id}).mappings().first()
                if row is None:
                    raise RuntimeError("Report source snapshot temporal reconstruction reference was not found")
                if (str(row["scope_version_id"]) != str(current_scope["scope_version_id"])
                        or int(row["scope_version_number"]) != int(current_scope["version_number"])):
                    raise RuntimeError("Report source snapshot temporal reconstruction is outside the report's exact approved scope")
                if ref.get("content_sha256") and str(ref["content_sha256"]).lower() != str(row["payload_hash"]).lower():
                    raise RuntimeError("Report source snapshot temporal reconstruction hash does not match IIS")
            elif object_type == "HISTORICAL_REPLAY":
                if source_version != "1":
                    raise RuntimeError("Historical replay references use the immutable canonical version '1'")
                row = self.db.execute(text("""
                    SELECT snapshot_hash, scope_version_id, scope_version_number
                    FROM ttl_iis_historical_replays_v2
                    WHERE workspace_id=:w AND investigation_id=:i AND replay_id=:id
                """), {"w": workspace_id, "i": investigation_id, "id": canonical_id}).mappings().first()
                if row is None:
                    raise RuntimeError("Report source snapshot historical replay reference was not found")
                if (str(row["scope_version_id"]) != str(current_scope["scope_version_id"])
                        or int(row["scope_version_number"]) != int(current_scope["version_number"])):
                    raise RuntimeError("Report source snapshot historical replay is outside the report's exact approved scope")
                if ref.get("content_sha256") and str(ref["content_sha256"]).lower() != str(row["snapshot_hash"]).lower():
                    raise RuntimeError("Report source snapshot historical replay hash does not match IIS")
            else:
                raise ValueError(f"Unsupported IIS-owned report source object type: {object_type}")

    def lock_report(self, workspace_id: int, investigation_id: str, report_id: str) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_reports_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:report_id
            FOR UPDATE
        """), {"w": workspace_id, "i": investigation_id, "report_id": report_id}).mappings().first()
        if row is None:
            raise KeyError("Investigation report not found")
        return dict(row)

    def insert_report(self, values: Mapping[str, Any]) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_reports_v2
                (report_id, workspace_id, investigation_id, report_type, current_version,
                 created_by_user_id, created_by_assignment_id, created_at)
            VALUES (:report_id,:workspace_id,:investigation_id,:report_type,1,
                    :created_by_user_id,:created_by_assignment_id,clock_timestamp())
        """), dict(values))

    def insert_version(self, values: Mapping[str, Any]) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_report_versions_v2 (
                workspace_id, investigation_id, report_id, version_number, supersedes_version,
                scope_version_id, scope_version_number, title, purpose, audience, disclosure_layer,
                classification, layout_id, layout_version, methodology_json, source_snapshot_json,
                source_snapshot_sha256, contract_json, contract_hash, workflow_status, idempotency_key,
                created_by_user_id, created_by_assignment_id, created_at, updated_at
            ) VALUES (
                :workspace_id,:investigation_id,:report_id,:version_number,:supersedes_version,
                :scope_version_id,:scope_version_number,:title,:purpose,:audience,:disclosure_layer,
                :classification,:layout_id,:layout_version,CAST(:methodology_json AS JSONB),
                CAST(:source_snapshot_json AS JSONB),:source_snapshot_sha256,
                CAST(:contract_json AS JSONB),:contract_hash,'DRAFT',:idempotency_key,
                :created_by_user_id,:created_by_assignment_id,clock_timestamp(),clock_timestamp()
            )
        """), {
            **dict(values),
            "methodology_json": self._json(values["methodology_json"]),
            "source_snapshot_json": self._json(values["source_snapshot_json"]),
            "contract_json": self._json(values["contract_json"]),
        })

    def update_current_version(self, workspace_id: int, investigation_id: str, report_id: str, version_number: int) -> None:
        self.db.execute(text("""
            UPDATE ttl_iis_reports_v2 SET current_version=:version, updated_at=clock_timestamp()
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:report_id
        """), {"w": workspace_id, "i": investigation_id, "report_id": report_id, "version": version_number})

    def get_version(self, workspace_id: int, investigation_id: str, report_id: str,
                    version_number: int, *, for_update: bool = False) -> dict[str, Any]:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT * FROM ttl_iis_report_versions_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:report_id
              AND version_number=:version{suffix}
        """), {"w": workspace_id, "i": investigation_id, "report_id": report_id, "version": version_number}).mappings().first()
        if row is None:
            raise KeyError("Investigation report version not found")
        return dict(row)

    def find_version_by_idempotency(self, workspace_id: int, investigation_id: str, key: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_versions_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": key}).mappings().first()
        return dict(row) if row else None

    def submit_version(self, *, workspace_id: int, investigation_id: str, report_id: str,
                       version_number: int, actor_id: str, assignment_id: str) -> None:
        result = self.db.execute(text("""
            UPDATE ttl_iis_report_versions_v2
            SET workflow_status='SUBMITTED', submitted_by_user_id=:actor_id,
                submitted_by_assignment_id=:assignment_id, submitted_at=clock_timestamp(),
                updated_at=clock_timestamp()
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:report_id
              AND version_number=:version AND workflow_status='DRAFT'
              AND submitted_by_user_id IS NULL AND submitted_at IS NULL
        """), {"w": workspace_id, "i": investigation_id, "report_id": report_id,
                "version": version_number, "actor_id": str(actor_id), "assignment_id": assignment_id})
        if result.rowcount != 1:
            raise RuntimeError("Report version was not in a submit-ready DRAFT state")

    def update_workflow_status(self, *, workspace_id: int, investigation_id: str, report_id: str,
                               version_number: int, expected_status: str, target_status: str) -> None:
        result = self.db.execute(text("""
            UPDATE ttl_iis_report_versions_v2
            SET workflow_status=:target, updated_at=clock_timestamp()
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:report_id
              AND version_number=:version AND workflow_status=:expected
        """), {"w": workspace_id, "i": investigation_id, "report_id": report_id,
                "version": version_number, "expected": expected_status, "target": target_status})
        if result.rowcount != 1:
            raise RuntimeError("Report version status changed concurrently; reload before retrying")

    def find_review_by_idempotency(self, workspace_id: int, investigation_id: str, key: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_reviews_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": key}).mappings().first()
        return dict(row) if row else None

    def latest_review(self, workspace_id: int, investigation_id: str, report_id: str, version_number: int) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_reviews_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r AND version_number=:v
            ORDER BY reviewed_at DESC LIMIT 1
        """), {"w": workspace_id, "i": investigation_id, "r": report_id, "v": version_number}).mappings().first()
        return dict(row) if row else None

    def insert_review(self, values: Mapping[str, Any]) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_report_reviews_v2 (
                report_review_id, workspace_id, investigation_id, report_id, version_number,
                reviewer_user_id, reviewer_assignment_id, decision, rationale,
                report_contract_hash, review_payload_hash, idempotency_key, reviewed_at
            ) VALUES (
                :report_review_id,:workspace_id,:investigation_id,:report_id,:version_number,
                :reviewer_user_id,:reviewer_assignment_id,:decision,:rationale,
                :report_contract_hash,:review_payload_hash,:idempotency_key,clock_timestamp()
            )
        """), dict(values))

    def find_approval_by_idempotency(self, workspace_id: int, investigation_id: str, key: str) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_approvals_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": key}).mappings().first()
        return dict(row) if row else None

    def insert_approval(self, values: Mapping[str, Any]) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_report_approvals_v2 (
                report_approval_id, workspace_id, investigation_id, report_id, version_number,
                report_review_id, approver_user_id, approver_assignment_id, decision, rationale,
                report_contract_hash, approval_payload_hash, idempotency_key, decided_at
            ) VALUES (
                :report_approval_id,:workspace_id,:investigation_id,:report_id,:version_number,
                :report_review_id,:approver_user_id,:approver_assignment_id,:decision,:rationale,
                :report_contract_hash,:approval_payload_hash,:idempotency_key,clock_timestamp()
            )
        """), dict(values))

    def get_report(self, workspace_id: int, investigation_id: str, report_id: str) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_reports_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:report_id
        """), {"w": workspace_id, "i": investigation_id, "report_id": report_id}).mappings().first()
        if row is None:
            raise KeyError("Investigation report not found")
        report = dict(row)
        report["current_version_record"] = self.get_version(workspace_id, investigation_id, report_id, int(report["current_version"]))
        report["current_review"] = self.latest_review(workspace_id, investigation_id, report_id, int(report["current_version"]))
        approval = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_approvals_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r AND version_number=:v
        """), {"w": workspace_id, "i": investigation_id, "r": report_id, "v": int(report["current_version"])}).mappings().first()
        report["current_approval"] = dict(approval) if approval else None
        versions = self.db.execute(text("""
            SELECT * FROM ttl_iis_report_versions_v2
            WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r
            ORDER BY version_number ASC
        """), {"w": workspace_id, "i": investigation_id, "r": report_id}).mappings().all()
        history = []
        for version_row in versions:
            version = dict(version_row)
            review = self.latest_review(workspace_id, investigation_id, report_id, int(version["version_number"]))
            decision = self.db.execute(text("""
                SELECT * FROM ttl_iis_report_approvals_v2
                WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r AND version_number=:v
            """), {"w": workspace_id, "i": investigation_id, "r": report_id, "v": int(version["version_number"])}).mappings().first()
            history.append({"version": version, "review": review, "approval": dict(decision) if decision else None})
        report["version_history"] = history
        return report

    def list_reports(self, workspace_id: int, investigation_id: str, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT r.*, v.title, v.audience, v.disclosure_layer, v.classification, v.workflow_status,
                   v.created_at AS current_version_created_at
            FROM ttl_iis_reports_v2 r
            JOIN ttl_iis_report_versions_v2 v
              ON v.workspace_id=r.workspace_id AND v.investigation_id=r.investigation_id
             AND v.report_id=r.report_id AND v.version_number=r.current_version
            WHERE r.workspace_id=:w AND r.investigation_id=:i
            ORDER BY r.updated_at DESC, r.report_id
            LIMIT :limit
        """), {"w": workspace_id, "i": investigation_id, "limit": limit}).mappings().all()
        return [dict(row) for row in rows]


__all__ = ["ReportRepository"]
