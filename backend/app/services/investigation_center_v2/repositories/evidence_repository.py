from __future__ import annotations

import json
from typing import Any, Mapping
from sqlalchemy import text


class EvidenceRepository:
    def __init__(self, db) -> None:
        self.db = db

    def get_case(self, *, workspace_id: int, investigation_id: str, for_update: bool = False) -> dict:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT investigation_id, workspace_id, status, authority_status,
                   current_mandate_version, current_scope_version, current_workplan_version,
                   initiated_by_user_id, case_classification, subject_reference_json,
                   claim_id, version_number, composite_snapshot_id, correlation_id
            FROM ttl_investigation_cases_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            {suffix}
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()
        if row is None:
            raise KeyError("Investigation not found")
        return dict(row)

    def get_scope(self, *, workspace_id: int, investigation_id: str, version_number: int) -> dict:
        row = self.db.execute(text("""
            SELECT s.scope_version_id, s.mandate_id, s.mandate_version, s.version_number,
                   s.scope_payload_json, s.status
            FROM ttl_iis_scope_versions_v2 s
            WHERE s.workspace_id=:workspace_id AND s.investigation_id=:investigation_id
              AND s.version_number=:version_number AND s.status='APPROVED'
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "version_number": version_number}).mappings().first()
        if row is None:
            raise ValueError("Current approved scope version was not found")
        result = dict(row)
        if isinstance(result.get("scope_payload_json"), str):
            result["scope_payload_json"] = json.loads(result["scope_payload_json"])
        return result

    def get_requirement(self, *, workspace_id: int, investigation_id: str,
                        requirement_id: str, for_update: bool = False) -> dict:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT * FROM ttl_iis_evidence_requirements_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND evidence_requirement_id=:requirement_id {suffix}
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "requirement_id": requirement_id}).mappings().first()
        if row is None:
            raise KeyError("Evidence requirement not found")
        return dict(row)

    def get_evidence_link(self, *, workspace_id: int, investigation_id: str,
                          evidence_link_id: str, for_update: bool = False) -> dict:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT * FROM ttl_iis_evidence_links_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND evidence_link_id=:evidence_link_id {suffix}
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "evidence_link_id": evidence_link_id}).mappings().first()
        if row is None:
            raise KeyError("Investigation evidence link not found")
        return dict(row)

    def list_matrix(self, *, workspace_id: int, investigation_id: str, include_acquisitions: bool = True) -> dict:
        reqs = self.db.execute(text("""
            SELECT * FROM ttl_iis_evidence_requirements_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY created_at, requirement_code
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        links = self.db.execute(text("""
            SELECT * FROM ttl_iis_evidence_links_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY linked_at, evidence_link_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        acquisition_summary_row = self.db.execute(text("""
            SELECT
                COUNT(*) AS total_requests,
                COUNT(*) FILTER (WHERE request_status='READY_FOR_IEC') AS ready_for_iec,
                COUNT(*) FILTER (WHERE request_status='SUBMITTED') AS submitted,
                COUNT(*) FILTER (WHERE request_status='COMPLETED') AS completed,
                COUNT(*) FILTER (WHERE request_status='PARTIAL') AS partial,
                COUNT(*) FILTER (WHERE request_status='FAILED') AS failed,
                COUNT(*) FILTER (WHERE request_status='CANCELLED') AS cancelled
            FROM ttl_iis_evidence_acquisition_requests_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().one()
        acquisition_summary = {key: int(value or 0) for key, value in dict(acquisition_summary_row).items()}

        if include_acquisitions:
            requests = self.db.execute(text("""
                SELECT acquisition_request_id, evidence_requirement_id, institutional_profile_id,
                       system_connection_id, request_status, iec_endpoint_path, iec_request_body_json,
                       iec_request_id, correlation_id, iec_result_id, registered_evidence_refs_json,
                       registered_source_metric_refs_json, limitations_json,
                       created_by_user_id, created_at, submitted_at, completed_at
                FROM ttl_iis_evidence_acquisition_requests_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                ORDER BY created_at DESC, acquisition_request_id DESC
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
            active_requests = [dict(row) for row in requests
                               if row["request_status"] in ("READY_FOR_IEC", "SUBMITTED")]
            acquisition_requests = [dict(x) for x in requests]
        else:
            acquisition_requests = []
            active_requests = self.db.execute(text("""
                SELECT acquisition_request_id, evidence_requirement_id, institutional_profile_id,
                       system_connection_id, request_status, iec_endpoint_path, iec_request_body_json,
                       iec_request_id, correlation_id, iec_result_id, registered_evidence_refs_json,
                       registered_source_metric_refs_json, limitations_json,
                       created_by_user_id, created_at, submitted_at, completed_at
                FROM ttl_iis_evidence_acquisition_requests_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND request_status IN ('READY_FOR_IEC', 'SUBMITTED')
                ORDER BY created_at DESC, acquisition_request_id DESC
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
            active_requests = [dict(x) for x in active_requests]
        preservation = self.db.execute(text("""
            SELECT * FROM ttl_iis_preservation_records_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY created_at DESC
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        derived = self.db.execute(text("""
            SELECT * FROM ttl_iis_derived_artifact_requests_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY created_at DESC
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        return {
            "requirements": [dict(x) for x in reqs],
            "evidence_links": [dict(x) for x in links],
            "acquisition_requests": acquisition_requests,
            "active_acquisition_requests": active_requests,
            "acquisition_summary": acquisition_summary,
            "preservation_records": [dict(x) for x in preservation],
            "derived_artifact_requests": [dict(x) for x in derived],
        }

    def list_acquisition_requests_page(
        self, *, workspace_id: int, investigation_id: str, page: int, page_size: int,
    ) -> dict:
        """Return a stable, case-scoped page of the historical IEC acquisition register."""
        if page < 1:
            raise ValueError("page must be greater than zero")
        if page_size not in (10, 25, 50):
            raise ValueError("page_size must be one of 10, 25 or 50")
        total_records = int(self.db.execute(text("""
            SELECT COUNT(*)
            FROM ttl_iis_evidence_acquisition_requests_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).scalar_one())
        offset = (page - 1) * page_size
        rows = self.db.execute(text("""
            SELECT acquisition_request_id, evidence_requirement_id, institutional_profile_id,
                   system_connection_id, request_status, iec_endpoint_path, iec_request_body_json,
                   iec_request_id, correlation_id, iec_result_id, registered_evidence_refs_json,
                   registered_source_metric_refs_json, limitations_json,
                   created_by_user_id, created_at, submitted_at, completed_at
            FROM ttl_iis_evidence_acquisition_requests_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY created_at DESC, acquisition_request_id DESC
            LIMIT :page_size OFFSET :offset
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "page_size": page_size,
            "offset": offset,
        }).mappings().all()
        total_pages = (total_records + page_size - 1) // page_size
        return {
            "records": [dict(row) for row in rows],
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total_records": total_records,
                "total_pages": total_pages,
                "has_previous": page > 1 and total_records > 0,
                "has_next": page < total_pages,
            },
        }

    def get_acquisition_request(self, *, workspace_id: int, investigation_id: str,
                                request_id: str, for_update: bool = False) -> dict:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT * FROM ttl_iis_evidence_acquisition_requests_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND acquisition_request_id=:request_id {suffix}
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "request_id": request_id}).mappings().first()
        if row is None:
            raise KeyError("Evidence acquisition request not found")
        return dict(row)

    def get_preservation(self, *, workspace_id: int, investigation_id: str,
                         preservation_id: str, for_update: bool = False) -> dict:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT * FROM ttl_iis_preservation_records_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND preservation_record_id=:preservation_id {suffix}
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "preservation_id": preservation_id}).mappings().first()
        if row is None:
            raise KeyError("Preservation record not found")
        return dict(row)

    def get_derived(self, *, workspace_id: int, investigation_id: str,
                    request_id: str, for_update: bool = False) -> dict:
        suffix = " FOR UPDATE" if for_update else ""
        row = self.db.execute(text(f"""
            SELECT * FROM ttl_iis_derived_artifact_requests_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND derived_request_id=:request_id {suffix}
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "request_id": request_id}).mappings().first()
        if row is None:
            raise KeyError("Derived artifact registration request not found")
        return dict(row)


__all__ = ["EvidenceRepository"]
