from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text


class AuthorityRepository:
    def __init__(self, db) -> None:
        self.db = db

    def get_case(self, *, workspace_id: int, investigation_id: str, for_update: bool = False) -> dict[str, Any]:
        sql = "SELECT * FROM ttl_investigation_cases_v2 WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id"
        if for_update:
            sql += " FOR UPDATE"
        row = self.db.execute(text(sql), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()
        if row is None:
            raise KeyError("Investigation not found")
        return dict(row)

    @staticmethod
    def _json(value: Any) -> Any:
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return value
        return value

    def get_bundle(self, *, workspace_id: int, investigation_id: str) -> dict[str, Any]:
        case = self.get_case(workspace_id=workspace_id, investigation_id=investigation_id)
        mandates = self.db.execute(text("""
            SELECT * FROM ttl_iis_mandates_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY mandate_version DESC
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        scopes = self.db.execute(text("""
            SELECT * FROM ttl_iis_scope_versions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY version_number DESC
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        jurisdiction_rows = self.db.execute(text("""
            SELECT * FROM ttl_iis_jurisdiction_assessments_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY mandate_version DESC, jurisdiction_code
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        decisions = self.db.execute(text("""
            SELECT * FROM ttl_iis_authority_decisions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY decided_at DESC
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        authority_approvers = self.db.execute(text("""
            SELECT
                a.assignment_id,
                a.workspace_id,
                a.investigation_id,
                a.principal_type,
                a.principal_id,
                a.role,
                a.actions_json,
                a.clearance_level,
                a.access_boundary_json,
                a.assignment_reason,
                a.assigned_by_user_id,
                a.effective_at,
                a.expires_at,
                a.revoked_at,
                a.revoked_by_user_id,
                a.assigned_at,
                wm.role AS workspace_role,
                COALESCE(
                    NULLIF(BTRIM(TO_JSONB(u)->>'full_name'), ''),
                    NULLIF(BTRIM(TO_JSONB(u)->>'display_name'), ''),
                    NULLIF(BTRIM(TO_JSONB(u)->>'name'), ''),
                    NULLIF(BTRIM(CONCAT_WS(' ', TO_JSONB(u)->>'first_name', TO_JSONB(u)->>'last_name')), ''),
                    'Name not recorded'
                ) AS display_name,
                TO_JSONB(u)->>'email' AS email,
                CASE
                    WHEN a.revoked_at IS NOT NULL THEN 'REVOKED'
                    WHEN a.effective_at > NOW() THEN 'PENDING'
                    WHEN a.expires_at IS NOT NULL AND a.expires_at <= NOW() THEN 'EXPIRED'
                    WHEN wm.user_id IS NULL THEN 'MEMBERSHIP_INACTIVE'
                    ELSE 'ACTIVE'
                END AS assignment_status
            FROM ttl_iis_case_access_v2 a
            LEFT JOIN users u
                ON u.id::text = a.principal_id
            LEFT JOIN workspace_memberships wm
                ON wm.workspace_id = a.workspace_id
               AND wm.user_id::text = a.principal_id
            WHERE a.workspace_id=:workspace_id
              AND a.investigation_id=:investigation_id
              AND a.principal_type='INTERNAL_USER'
              AND a.role='APPROVER'
            ORDER BY a.assigned_at DESC, a.assignment_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        approver_records = [
            self._decode_row(dict(row), ("actions_json", "access_boundary_json"))
            for row in authority_approvers
        ]
        assignment_ids = [str(row.get("assignment_id")) for row in approver_records if row.get("assignment_id")]
        revocations_by_assignment: dict[str, dict[str, Any]] = {}
        if assignment_ids:
            revocation_events = self.db.execute(text("""
                SELECT
                    e.event_id, e.event_sequence, e.event_hash, e.actor_id, e.occurred_at,
                    e.payload_json,
                    COALESCE(
                        NULLIF(BTRIM(TO_JSONB(u)->>'full_name'), ''),
                        NULLIF(BTRIM(TO_JSONB(u)->>'display_name'), ''),
                        NULLIF(BTRIM(TO_JSONB(u)->>'name'), ''),
                        NULLIF(BTRIM(CONCAT_WS(' ', TO_JSONB(u)->>'first_name', TO_JSONB(u)->>'last_name')), ''),
                        'Name not recorded'
                    ) AS actor_display_name
                FROM ttl_investigation_events_v2 e
                LEFT JOIN users u ON u.id::text=e.actor_id
                WHERE e.workspace_id=:workspace_id
                  AND e.investigation_id=:investigation_id
                  AND e.aggregate_type='CASE'
                  AND e.event_type='AUTHORITY_APPROVER_REVOKED'
                  AND e.payload_json->>'assignment_id' = ANY(CAST(:assignment_ids AS TEXT[]))
                ORDER BY e.event_sequence DESC
            """), {
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "assignment_ids": assignment_ids,
            }).mappings().all()
            for event_row in revocation_events:
                event = dict(event_row)
                payload = self._json(event.get("payload_json"))
                if not isinstance(payload, dict):
                    continue
                assignment_id = str(payload.get("assignment_id") or "")
                if not assignment_id or assignment_id in revocations_by_assignment:
                    continue
                revocations_by_assignment[assignment_id] = {
                    "revocation_reason": payload.get("revocation_reason"),
                    "revoked_by_user_id": event.get("actor_id"),
                    "revoked_by_display_name": event.get("actor_display_name"),
                    "revocation_event_id": event.get("event_id"),
                    "revocation_event_sequence": event.get("event_sequence"),
                    "revocation_event_hash": event.get("event_hash"),
                    "revocation_event_at": event.get("occurred_at"),
                }
        for record in approver_records:
            event = revocations_by_assignment.get(str(record.get("assignment_id") or ""))
            if event:
                record.update(event)

        designated_approver = None
        if mandates:
            latest_mandate = dict(mandates[0])
            latest_mandate_version = int(latest_mandate.get("mandate_version") or 0)
            designation_event_row = self.db.execute(text("""
                SELECT event_id, event_sequence, event_hash, actor_id, occurred_at, payload_json, event_type
                FROM ttl_investigation_events_v2
                WHERE workspace_id=:workspace_id
                  AND investigation_id=:investigation_id
                  AND aggregate_type='CASE'
                  AND event_type IN ('AUTHORITY_APPROVER_DESIGNATED','AUTHORITY_APPROVER_REASSIGNED')
                  AND payload_json->>'mandate_version'=:mandate_version
                ORDER BY event_sequence DESC
                LIMIT 1
            """), {
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "mandate_version": str(latest_mandate_version),
            }).mappings().first()
            if designation_event_row is not None:
                designation_event = dict(designation_event_row)
                designation_payload = self._json(designation_event.get("payload_json"))
                if isinstance(designation_payload, dict):
                    selected_assignment_id = str(designation_payload.get("assignment_id") or "")
                    selected_record = next(
                        (row for row in approver_records if str(row.get("assignment_id") or "") == selected_assignment_id),
                        None,
                    )
                    designated_approver = {
                        **(selected_record or {}),
                        "assignment_id": selected_assignment_id or None,
                        "approver_user_id": str(designation_payload.get("approver_user_id") or (selected_record or {}).get("principal_id") or ""),
                        "designation_reason": designation_payload.get("designation_reason"),
                        "designation_event_type": designation_event.get("event_type"),
                        "designation_event_id": designation_event.get("event_id"),
                        "designation_event_sequence": designation_event.get("event_sequence"),
                        "designation_event_hash": designation_event.get("event_hash"),
                        "designation_event_at": designation_event.get("occurred_at"),
                        "designated_by_user_id": designation_event.get("actor_id"),
                        "previous_assignment_id": designation_payload.get("previous_assignment_id"),
                        "mandate_version": latest_mandate_version,
                        "scope_version": designation_payload.get("scope_version"),
                    }

        return {
            "case": case,
            "mandates": [self._decode_row(dict(row), ("mandate_payload_json", "permitted_activities_json", "limitations_json")) for row in mandates],
            "scope_versions": [self._decode_row(dict(row), ("scope_payload_json",)) for row in scopes],
            "jurisdiction_assessments": [self._decode_row(dict(row), ("basis_reference_json",)) for row in jurisdiction_rows],
            "decisions": [self._decode_row(dict(row), ("decision_payload_json",)) for row in decisions],
            "authority_approvers": approver_records,
            "designated_approver": designated_approver,
        }

    @classmethod
    def _decode_row(cls, row: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
        for field in fields:
            if field in row:
                row[field] = cls._json(row[field])
        return row

    def get_mandate(self, *, workspace_id: int, investigation_id: str, mandate_version: int, for_update: bool = False) -> dict[str, Any]:
        sql = "SELECT * FROM ttl_iis_mandates_v2 WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id AND mandate_version=:mandate_version"
        if for_update:
            sql += " FOR UPDATE"
        row = self.db.execute(text(sql), {"workspace_id": workspace_id, "investigation_id": investigation_id, "mandate_version": mandate_version}).mappings().first()
        if row is None:
            raise KeyError("Mandate version not found")
        return self._decode_row(dict(row), ("mandate_payload_json", "permitted_activities_json", "limitations_json"))

    def get_scope(self, *, workspace_id: int, investigation_id: str, version_number: int, for_update: bool = False) -> dict[str, Any]:
        sql = "SELECT * FROM ttl_iis_scope_versions_v2 WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id AND version_number=:version_number"
        if for_update:
            sql += " FOR UPDATE"
        row = self.db.execute(text(sql), {"workspace_id": workspace_id, "investigation_id": investigation_id, "version_number": version_number}).mappings().first()
        if row is None:
            raise KeyError("Scope version not found")
        return self._decode_row(dict(row), ("scope_payload_json",))

    def jurisdictions_for_mandate(self, *, workspace_id: int, investigation_id: str, mandate_version: int) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT * FROM ttl_iis_jurisdiction_assessments_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id AND mandate_version=:mandate_version
            ORDER BY jurisdiction_code
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id, "mandate_version": mandate_version}).mappings().all()
        return [self._decode_row(dict(row), ("basis_reference_json",)) for row in rows]
