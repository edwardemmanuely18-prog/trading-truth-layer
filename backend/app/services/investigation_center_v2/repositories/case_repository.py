from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from sqlalchemy import text


class ConcurrentCaseUpdate(RuntimeError):
    """The case changed after it was read for a governed update."""


class CaseRepository:
    def __init__(self, db) -> None:
        self.db = db

    def create_from_intake(
        self,
        *,
        workspace_id: int,
        intake: dict[str, Any],
        actor_id: str,
        trigger_key: str,
    ) -> dict[str, Any]:
        investigation_id = f"iis:{uuid4()}"
        subject_reference = intake.get("subject_reference_json") or {}
        boundary = {
            "subject_reference": subject_reference,
            "claim_id": int(intake["claim_id"]) if intake.get("claim_id") is not None else None,
            "claim_version": int(intake["claim_version"]) if intake.get("claim_version") is not None else None,
        }
        self.db.execute(
            text("""
                INSERT INTO ttl_investigation_cases_v2
                    (investigation_id, workspace_id, claim_id, version_number,
                     calculation_run_id, case_type, status, materiality, trigger_source,
                     trigger_key, title, summary, detected_at, actor_id, metadata_json,
                     case_classification, case_purpose, initiated_by_user_id,
                     subject_reference_json, correlation_id, composite_snapshot_id)
                VALUES
                    (:id, :workspace_id, :claim_id, :claim_version, NULL,
                     :case_type, 'AUTHORIZATION_PENDING', :materiality, 'IIS_INTAKE',
                     :trigger_key, :title, :summary, NOW(), :actor_id,
                     CAST(:metadata AS JSONB), :classification, :purpose, :actor_id,
                     CAST(:subject_reference AS JSONB), :correlation_id, :composite_snapshot_id)
            """),
            {
                "id": investigation_id,
                "workspace_id": workspace_id,
                "claim_id": intake["claim_id"],
                "claim_version": intake["claim_version"],
                "case_type": intake["case_type"],
                "materiality": intake["preliminary_materiality"],
                "trigger_key": trigger_key,
                "title": intake["title"],
                "summary": intake["summary"],
                "actor_id": actor_id,
                "metadata": json.dumps(
                    {
                        "origin_intake_id": intake["intake_id"],
                        "origin_referral_id": intake.get("referral_id"),
                        "composite_snapshot_id": intake.get("composite_snapshot_id"),
                        "scope": intake.get("scope_json"),
                        "initial_questions": intake.get("initial_questions_json"),
                        "evidence_limitations": intake.get("evidence_limitations_json"),
                        "triage_rationale": intake.get("triage_rationale"),
                        "formal_authority": "PENDING",
                    },
                    default=str,
                    sort_keys=True,
                ),
                "classification": intake["classification"],
                "purpose": intake["purpose"],
                "subject_reference": json.dumps(subject_reference, default=str, sort_keys=True),
                "correlation_id": intake.get("correlation_id"),
                "composite_snapshot_id": intake.get("composite_snapshot_id"),
            },
        )
        self.db.execute(
            text("""
                INSERT INTO ttl_iis_case_access_v2
                    (assignment_id, workspace_id, investigation_id, principal_type,
                     principal_id, role, actions_json, clearance_level,
                     access_boundary_json, assignment_reason, assigned_by_user_id,
                     effective_at, assigned_at)
                VALUES
                    (:assignment_id, :workspace_id, :investigation_id, 'INTERNAL_USER',
                     :principal_id, 'CASE_LEAD',
                     '["READ","UPDATE","TRIAGE","MANAGE_CASE","DECLARE_CONFLICT"]'::jsonb,
                     :clearance_level, CAST(:access_boundary AS JSONB),
                     'Initial case lead assigned through accepted intake triage',
                     :assigned_by, NOW(), NOW())
            """),
            {
                "assignment_id": f"iis-assignment:{uuid4()}",
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "principal_id": str(actor_id),
                "clearance_level": intake["classification"],
                "access_boundary": json.dumps(boundary, sort_keys=True),
                "assigned_by": str(actor_id),
            },
        )
        return self.get_case(workspace_id=workspace_id, investigation_id=investigation_id)

    def get_case(
        self,
        *,
        workspace_id: int,
        investigation_id: str,
        for_update: bool = False,
    ) -> dict[str, Any]:
        statement = "SELECT * FROM ttl_investigation_cases_v2 WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id"
        if for_update:
            statement += " FOR UPDATE"
        row = self.db.execute(
            text(statement),
            {"workspace_id": workspace_id, "investigation_id": investigation_id},
        ).mappings().first()
        if row is None:
            raise KeyError("Investigation not found")
        return dict(row)

    def list_accessible(
        self,
        *,
        workspace_id: int,
        principal_id: str,
        status: str | None,
        claim_id: int | None,
        limit: int,
        subject_reference: dict[str, Any] | None = None,
        version_number: int | None = None,
    ) -> list[dict[str, Any]]:
        clauses = [
            "c.workspace_id=:workspace_id",
            "a.principal_type='INTERNAL_USER'",
            "a.principal_id=:principal_id",
            "a.revoked_at IS NULL",
            "a.effective_at <= NOW()",
            "(a.expires_at IS NULL OR a.expires_at > NOW())",
            "a.role IN ('CASE_LEAD','CASE_MANAGER','INVESTIGATOR','REVIEWER','WORKPLAN_REVIEWER','APPROVER','OBSERVER')",
            "a.actions_json ? 'READ'",
            "CASE a.clearance_level WHEN 'INTERNAL' THEN 1 WHEN 'CONFIDENTIAL' THEN 2 WHEN 'RESTRICTED' THEN 3 ELSE 0 END "
            ">= CASE c.case_classification WHEN 'INTERNAL' THEN 1 WHEN 'CONFIDENTIAL' THEN 2 WHEN 'RESTRICTED' THEN 3 ELSE 99 END",
            "a.access_boundary_json->'subject_reference' = c.subject_reference_json",
            "COALESCE(a.access_boundary_json->>'claim_id','') = COALESCE(c.claim_id::text,'')",
            "COALESCE(a.access_boundary_json->>'claim_version','') = COALESCE(c.version_number::text,'')",
            "NOT EXISTS (SELECT 1 FROM ttl_iis_case_conflicts_v2 x "
            "WHERE x.workspace_id=c.workspace_id AND x.investigation_id=c.investigation_id "
            "AND x.principal_type='INTERNAL_USER' AND x.principal_id=:principal_id "
            "AND x.conflict_status IN ('DECLARED','UNDER_REVIEW','RECUSAL_REQUIRED'))",
        ]
        params: dict[str, Any] = {
            "workspace_id": workspace_id,
            "principal_id": str(principal_id),
            "limit": max(1, min(limit, 200)),
        }
        if status:
            clauses.append("c.status=:status")
            params["status"] = status.upper()
        if claim_id is not None:
            clauses.append("c.claim_id=:claim_id")
            params["claim_id"] = claim_id
        if version_number is not None:
            clauses.append("c.version_number=:version_number")
            params["version_number"] = int(version_number)
        if subject_reference is not None:
            # Match the canonical subject identity, not the entire JSON document.
            # IIS subject references may legitimately contain resolution metadata,
            # reported labels and other provenance fields alongside type/id.
            # The exact assignment-boundary comparison above remains unchanged,
            # so this does not broaden case access or weaken assignment scoping.
            subject_type = str(subject_reference.get("type") or "").upper()
            subject_id = str(subject_reference.get("id") or "")
            if not subject_type or not subject_id:
                clauses.append("FALSE")
            else:
                clauses.append(
                    "UPPER(COALESCE(c.subject_reference_json->>'type', '')) = :subject_reference_type"
                )
                clauses.append(
                    "COALESCE(c.subject_reference_json->>'id', '') = :subject_reference_id"
                )
                params["subject_reference_type"] = subject_type
                params["subject_reference_id"] = subject_id
        rows = self.db.execute(
            text("""
                SELECT DISTINCT c.*
                FROM ttl_investigation_cases_v2 c
                JOIN ttl_iis_case_access_v2 a
                  ON a.workspace_id=c.workspace_id AND a.investigation_id=c.investigation_id
                WHERE """ + " AND ".join(clauses) + " ORDER BY c.detected_at DESC LIMIT :limit"),
            params,
        ).mappings().all()
        return [dict(row) for row in rows]

    def update_status(
        self,
        *,
        workspace_id: int,
        investigation_id: str,
        expected_status: str,
        status: str,
        actor_user_id: int | str | None = None,
    ) -> dict[str, Any]:
        from app.services.entitlements_v2.investigation_capacity import (
            commit_active_investigation,
            enters_active_investigation,
            reserve_active_investigation,
        )

        reservation = None
        if enters_active_investigation(expected_status, status):
            reservation = reserve_active_investigation(
                self.db,
                workspace_id=int(workspace_id),
                investigation_id=str(investigation_id),
                idempotency_key=f"iis-case-active:{int(workspace_id)}:{uuid4().hex}",
                actor_user_id=actor_user_id,
            )

        result = self.db.execute(
            text("""
                UPDATE ttl_investigation_cases_v2
                SET status=:status, updated_at=NOW()
                WHERE workspace_id=:workspace_id
                  AND investigation_id=:investigation_id
                  AND status=:expected_status
            """),
            {
                "status": status,
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "expected_status": expected_status,
            },
        )
        if result.rowcount != 1:
            raise ConcurrentCaseUpdate("Case status changed concurrently; reload and retry")
        if reservation is not None:
            commit_active_investigation(
                self.db,
                workspace_id=int(workspace_id),
                reservation=reservation,
                actor_user_id=actor_user_id,
            )
        return self.get_case(workspace_id=workspace_id, investigation_id=investigation_id)
