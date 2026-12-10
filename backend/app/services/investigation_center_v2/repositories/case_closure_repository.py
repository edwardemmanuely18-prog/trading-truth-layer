from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping
from uuid import uuid4
from sqlalchemy import text


class CaseClosureRepository:
    """Repository for immutable final snapshots and closure/reopening event history."""
    def __init__(self, db):
        self.db = db

    @staticmethod
    def _json(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)

    def lock_case(self, workspace_id: int, investigation_id: str) -> None:
        key = f"iis08-07:{int(workspace_id)}:{investigation_id}"
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"), {"k": key})

    def get_case(self, workspace_id: int, investigation_id: str, *, for_update: bool = False) -> dict[str, Any]:
        sql = "SELECT * FROM ttl_investigation_cases_v2 WHERE workspace_id=:w AND investigation_id=:i"
        if for_update:
            sql += " FOR UPDATE"
        row = self.db.execute(text(sql), {"w": workspace_id, "i": investigation_id}).mappings().first()
        if row is None:
            raise KeyError("Investigation not found")
        return dict(row)

    def get_mandate(self, workspace_id: int, investigation_id: str, mandate_version: int | None):
        if not mandate_version:
            return None
        row = self.db.execute(text("""SELECT mandate_id, mandate_version, status, mandate_hash, title, authority_type
          FROM ttl_iis_mandates_v2 WHERE workspace_id=:w AND investigation_id=:i AND mandate_version=:v"""),
          {"w": workspace_id, "i": investigation_id, "v": mandate_version}).mappings().first()
        return dict(row) if row else None

    def get_scope(self, workspace_id: int, investigation_id: str, scope_version: int | None):
        if not scope_version:
            return None
        row = self.db.execute(text("""SELECT scope_version_id, version_number, status, scope_hash, mandate_id, mandate_version,
          scope_payload_json, change_reason FROM ttl_iis_scope_versions_v2
          WHERE workspace_id=:w AND investigation_id=:i AND version_number=:v"""),
          {"w": workspace_id, "i": investigation_id, "v": scope_version}).mappings().first()
        return dict(row) if row else None

    def get_jurisdiction_summary(self, workspace_id: int, investigation_id: str, mandate_version: int | None):
        if not mandate_version:
            return {"total": 0, "in_scope": 0, "blocking": 0, "assessments": []}
        rows = self.db.execute(text("""SELECT jurisdiction_code, determination, rationale
          FROM ttl_iis_jurisdiction_assessments_v2 WHERE workspace_id=:w AND investigation_id=:i AND mandate_version=:v
          ORDER BY jurisdiction_code"""), {"w": workspace_id, "i": investigation_id, "v": mandate_version}).mappings().all()
        items = [dict(r) for r in rows]
        return {"total": len(items), "in_scope": sum(1 for r in items if r["determination"] == "IN_SCOPE"),
                "blocking": sum(1 for r in items if r["determination"] != "IN_SCOPE"), "assessments": items}

    def get_workplan(self, workspace_id: int, investigation_id: str, workplan_version: int | None):
        if workplan_version:
            row = self.db.execute(text("""SELECT workplan_id, version_number, status, plan_hash, scope_version_id, mandate_id, mandate_version,
              workplan_payload_json FROM ttl_iis_workplans_v2
              WHERE workspace_id=:w AND investigation_id=:i AND version_number=:v"""),
              {"w": workspace_id, "i": investigation_id, "v": workplan_version}).mappings().first()
        else:
            row = self.db.execute(text("""SELECT workplan_id, version_number, status, plan_hash, scope_version_id, mandate_id, mandate_version,
              workplan_payload_json FROM ttl_iis_workplans_v2 WHERE workspace_id=:w AND investigation_id=:i AND status='APPROVED'
              ORDER BY version_number DESC LIMIT 1"""), {"w": workspace_id, "i": investigation_id}).mappings().first()
        return dict(row) if row else None

    def list_current_findings(self, workspace_id: int, investigation_id: str):
        rows = self.db.execute(text("""SELECT DISTINCT ON (finding_id) finding_id, finding_version, workflow_status, outcome,
          payload_hash, limitations_json, unresolved_matters_json, scope_version_id, scope_version_number
          FROM ttl_iis_finding_versions_v2 WHERE workspace_id=:w AND investigation_id=:i
          ORDER BY finding_id, finding_version DESC"""), {"w": workspace_id, "i": investigation_id}).mappings().all()
        return [dict(r) for r in rows]

    def list_current_conclusions(self, workspace_id: int, investigation_id: str):
        rows = self.db.execute(text("""SELECT DISTINCT ON (conclusion_id) conclusion_id, conclusion_version, workflow_status, outcome,
          payload_hash, limitations_json, unresolved_matters_json, scope_version_id, scope_version_number
          FROM ttl_iis_conclusion_versions_v2 WHERE workspace_id=:w AND investigation_id=:i
          ORDER BY conclusion_id, conclusion_version DESC"""), {"w": workspace_id, "i": investigation_id}).mappings().all()
        return [dict(r) for r in rows]

    def list_actions(self, workspace_id: int, investigation_id: str):
        rows = self.db.execute(text("""SELECT a.action_id, a.recommendation_id, a.recommendation_version, a.current_version,
          a.current_status, a.completion_validation_status, a.issue_resolution_status, a.updated_at,
          v.action_plan_json, v.plan_hash FROM ttl_iis_actions_v2 a
          JOIN ttl_iis_action_versions_v2 v ON v.workspace_id=a.workspace_id AND v.investigation_id=a.investigation_id
            AND v.action_id=a.action_id AND v.version_number=a.current_version
          WHERE a.workspace_id=:w AND a.investigation_id=:i ORDER BY a.action_id"""),
          {"w": workspace_id, "i": investigation_id}).mappings().all()
        result = []
        for row in rows:
            item = dict(row)
            value = item.get("action_plan_json")
            if isinstance(value, str):
                try: value = json.loads(value)
                except Exception: value = {}
            item["action_plan"] = dict(value) if isinstance(value, Mapping) else {}
            item.pop("action_plan_json", None)
            result.append(item)
        return result

    def get_approved_report(self, workspace_id: int, investigation_id: str):
        row = self.db.execute(text("""SELECT v.report_id, v.version_number, v.title, v.workflow_status,
          v.scope_version_id, v.scope_version_number, v.contract_hash, v.source_snapshot_json,
          v.source_snapshot_sha256, v.methodology_json, a.report_approval_id,
          a.approver_user_id, a.approver_assignment_id, a.decided_at AS approved_at
          FROM ttl_iis_report_versions_v2 v
          JOIN ttl_iis_reports_v2 r ON r.workspace_id=v.workspace_id
            AND r.investigation_id=v.investigation_id AND r.report_id=v.report_id
            AND r.current_version=v.version_number
          JOIN ttl_iis_report_approvals_v2 a ON a.workspace_id=v.workspace_id
            AND a.investigation_id=v.investigation_id AND a.report_id=v.report_id
            AND a.version_number=v.version_number AND a.decision='APPROVE'
          WHERE v.workspace_id=:w AND v.investigation_id=:i AND v.workflow_status='APPROVED'
            AND a.report_contract_hash=v.contract_hash
          ORDER BY a.decided_at DESC, v.report_id, v.version_number DESC LIMIT 1"""),
          {"w": workspace_id, "i": investigation_id}).mappings().first()
        if not row:
            return None
        item = dict(row)
        for field in ("source_snapshot_json", "methodology_json"):
            value = item.get(field)
            if isinstance(value, str):
                try: value = json.loads(value)
                except Exception: value = {}
            item[field] = dict(value) if isinstance(value, Mapping) else value
        return item

    def get_generation_run(self, workspace_id: int, investigation_id: str, report_id: str, version_number: int):
        row = self.db.execute(text("""SELECT generation_run_id, report_id, version_number, generation_mode,
          report_contract_hash, source_snapshot_id, source_snapshot_sha256, document_id, document_sha256,
          artifact_id, artifact_sha256, artifact_byte_length, file_name, generation_event_id,
          generation_event_hash, generated_at FROM ttl_iis_report_generation_runs_v2
          WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r AND version_number=:v"""),
          {"w": workspace_id, "i": investigation_id, "r": report_id, "v": version_number}).mappings().first()
        return dict(row) if row else None

    def get_report_distribution_history(self, workspace_id: int, investigation_id: str,
                                        report_id: str | None, version_number: int | None):
        """Read the 08-06 immutable distribution ledger without creating a parallel owner."""
        if not report_id or not version_number:
            basis = {"report_id": report_id, "version_number": version_number, "events": [], "recipient_grants": []}
            return {**basis, "history_sha256": hashlib.sha256(self._json(basis).encode("utf-8")).hexdigest()}
        event_rows = self.db.execute(text("""SELECT distribution_event_id, distribution_id, event_sequence,
          event_type, disclosure_id, disclosure_layer, recipient_class, recipient_type, recipient_ref,
          purpose_code, delivery_channel, required_approvals, requester_user_id, actor_user_id,
          distribution_snapshot_json, event_payload_json, event_sha256, previous_event_sha256,
          case_event_id, case_event_hash, created_at
          FROM ttl_iis_report_distribution_events_v2
          WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r AND version_number=:v
          ORDER BY distribution_id, event_sequence"""),
          {"w": workspace_id, "i": investigation_id, "r": report_id, "v": version_number}).mappings().all()
        grant_rows = self.db.execute(text("""SELECT grant_id, distribution_id, disclosure_id, disclosure_layer,
          recipient_class, recipient_type, recipient_ref, purpose_code, delivery_channel,
          projection_sha256, redaction_manifest_sha256, policy_sha256, document_sha256, contract_hash,
          source_snapshot_sha256, required_approvals, approved_count, approval_manifest_sha256,
          approval_event_id, approval_event_sha256, requester_user_id, approved_by_user_id,
          expires_at, created_at
          FROM ttl_iis_report_recipient_grants_v2
          WHERE workspace_id=:w AND investigation_id=:i AND report_id=:r AND version_number=:v
          ORDER BY distribution_id"""),
          {"w": workspace_id, "i": investigation_id, "r": report_id, "v": version_number}).mappings().all()

        events = []
        for row in event_rows:
            item = dict(row)
            for field in ("distribution_snapshot_json", "event_payload_json"):
                value = item.get(field)
                if isinstance(value, str):
                    try: value = json.loads(value)
                    except Exception: value = {}
                item[field] = dict(value) if isinstance(value, Mapping) else value
            events.append(item)
        grants = [dict(row) for row in grant_rows]
        basis = {"report_id": report_id, "version_number": int(version_number),
                 "events": events, "recipient_grants": grants}
        digest = hashlib.sha256(self._json(basis).encode("utf-8")).hexdigest()
        return {**basis, "history_sha256": digest, "event_count": len(events), "recipient_grant_count": len(grants)}

    def get_origin_referral(self, case: Mapping[str, Any]):
        metadata = case.get("metadata_json") or {}
        if isinstance(metadata, str):
            try: metadata = json.loads(metadata)
            except Exception: metadata = {}
        referral_id = metadata.get("origin_referral_id") if isinstance(metadata, Mapping) else None
        if not referral_id:
            return []
        row = self.db.execute(text("""SELECT referral_id, producer_domain, event_type, referral_status,
          received_at, reason, limitations_json FROM ttl_iis_referrals_v2
          WHERE workspace_id=:w AND referral_id=:r"""), {"w": case["workspace_id"], "r": referral_id}).mappings().first()
        return [dict(row)] if row else []

    def get_case_event_head(self, workspace_id: int, investigation_id: str):
        row = self.db.execute(text("""SELECT event_sequence, event_hash, event_id FROM ttl_investigation_events_v2
          WHERE workspace_id=:w AND aggregate_type='CASE' AND aggregate_id=:i
          ORDER BY event_sequence DESC LIMIT 1"""), {"w": workspace_id, "i": investigation_id}).mappings().first()
        return dict(row) if row else {"event_sequence": 0, "event_hash": None, "event_id": None}

    def latest_snapshot(self, workspace_id: int, investigation_id: str):
        row = self.db.execute(text("""SELECT * FROM ttl_iis_case_final_snapshots_v2
          WHERE workspace_id=:w AND investigation_id=:i ORDER BY snapshot_sequence DESC LIMIT 1"""),
          {"w": workspace_id, "i": investigation_id}).mappings().first()
        return dict(row) if row else None

    def get_snapshot(self, workspace_id: int, investigation_id: str, snapshot_id: str):
        row = self.db.execute(text("""SELECT * FROM ttl_iis_case_final_snapshots_v2
          WHERE workspace_id=:w AND investigation_id=:i AND snapshot_id=:s"""),
          {"w": workspace_id, "i": investigation_id, "s": snapshot_id}).mappings().first()
        return dict(row) if row else None

    def insert_snapshot(self, value: Mapping[str, Any]):
        self.db.execute(text("""INSERT INTO ttl_iis_case_final_snapshots_v2
          (snapshot_id,workspace_id,investigation_id,closure_id,snapshot_sequence,disposition,
           case_status_before,case_status_after,snapshot_json,snapshot_sha256,source_event_high_watermark,
           source_event_head_hash,report_id,report_version_number,report_contract_hash,report_source_snapshot_sha256,
           generation_run_id,document_id,document_sha256,artifact_id,artifact_sha256,
           requested_by_user_id,requested_by_assignment_id,approved_by_user_id,approved_by_assignment_id,
           created_at)
          VALUES (:snapshot_id,:workspace_id,:investigation_id,:closure_id,:snapshot_sequence,:disposition,
           :case_status_before,:case_status_after,CAST(:snapshot_json AS JSONB),:snapshot_sha256,:source_event_high_watermark,
           :source_event_head_hash,:report_id,:report_version_number,:report_contract_hash,:report_source_snapshot_sha256,
           :generation_run_id,:document_id,:document_sha256,:artifact_id,:artifact_sha256,
           :requested_by_user_id,:requested_by_assignment_id,:approved_by_user_id,:approved_by_assignment_id,clock_timestamp())"""),
          {**dict(value), "snapshot_json": self._json(value["snapshot_json"])})

    def list_snapshots(self, workspace_id: int, investigation_id: str):
        rows = self.db.execute(text("""SELECT snapshot_id, closure_id, snapshot_sequence, disposition,
          case_status_before, case_status_after, snapshot_sha256, report_id, report_version_number,
          created_at FROM ttl_iis_case_final_snapshots_v2 WHERE workspace_id=:w AND investigation_id=:i
          ORDER BY snapshot_sequence DESC"""), {"w": workspace_id, "i": investigation_id}).mappings().all()
        return [dict(r) for r in rows]

    def latest_lifecycle_event(self, workspace_id: int, investigation_id: str, lifecycle_id: str):
        row = self.db.execute(text("""SELECT * FROM ttl_iis_case_lifecycle_events_v2
          WHERE workspace_id=:w AND investigation_id=:i AND lifecycle_id=:l
          ORDER BY event_sequence DESC LIMIT 1"""), {"w": workspace_id, "i": investigation_id, "l": lifecycle_id}).mappings().first()
        return dict(row) if row else None

    def list_lifecycle_events(self, workspace_id: int, investigation_id: str, lifecycle_id: str):
        rows = self.db.execute(text("""SELECT * FROM ttl_iis_case_lifecycle_events_v2
          WHERE workspace_id=:w AND investigation_id=:i AND lifecycle_id=:l ORDER BY event_sequence"""),
          {"w": workspace_id, "i": investigation_id, "l": lifecycle_id}).mappings().all()
        return [dict(r) for r in rows]

    def find_idempotency(self, workspace_id: int, investigation_id: str, idempotency_key: str):
        row = self.db.execute(text("""SELECT * FROM ttl_iis_case_lifecycle_events_v2
          WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:k"""),
          {"w": workspace_id, "i": investigation_id, "k": idempotency_key}).mappings().first()
        return dict(row) if row else None

    def insert_event(self, value: Mapping[str, Any]):
        self.db.execute(text("""INSERT INTO ttl_iis_case_lifecycle_events_v2
          (lifecycle_event_id,workspace_id,investigation_id,lifecycle_id,lifecycle_type,event_sequence,event_type,
           snapshot_id,disposition,requester_user_id,requester_assignment_id,actor_user_id,actor_assignment_id,
           event_payload_json,event_sha256,previous_event_sha256,idempotency_key,case_event_id,case_event_hash,created_at)
          VALUES (:lifecycle_event_id,:workspace_id,:investigation_id,:lifecycle_id,:lifecycle_type,:event_sequence,:event_type,
           :snapshot_id,:disposition,:requester_user_id,:requester_assignment_id,:actor_user_id,:actor_assignment_id,
           CAST(:event_payload_json AS JSONB),:event_sha256,:previous_event_sha256,:idempotency_key,:case_event_id,:case_event_hash,clock_timestamp())"""),
          {**dict(value), "event_payload_json": self._json(value["event_payload_json"])})

    def update_case_status(
        self,
        workspace_id: int,
        investigation_id: str,
        expected: str,
        target: str,
        *,
        actor_user_id: int | str | None = None,
    ) -> None:
        from app.services.entitlements_v2.investigation_capacity import (
            commit_active_investigation,
            enters_active_investigation,
            reserve_active_investigation,
        )

        reservation = None
        if enters_active_investigation(expected, target):
            reservation = reserve_active_investigation(
                self.db,
                workspace_id=int(workspace_id),
                investigation_id=str(investigation_id),
                idempotency_key=f"iis-case-reopen:{int(workspace_id)}:{uuid4().hex}",
                actor_user_id=actor_user_id,
            )

        result = self.db.execute(text("""UPDATE ttl_investigation_cases_v2 SET status=:target, updated_at=clock_timestamp()
          WHERE workspace_id=:w AND investigation_id=:i AND status=:expected"""),
          {"target": target, "w": workspace_id, "i": investigation_id, "expected": expected})
        if result.rowcount != 1:
            raise RuntimeError("Case status changed concurrently; reload and retry")
        if reservation is not None:
            commit_active_investigation(
                self.db,
                workspace_id=int(workspace_id),
                reservation=reservation,
                actor_user_id=actor_user_id,
            )

    def list_case_lifecycle(self, workspace_id: int, investigation_id: str):
        rows = self.db.execute(text("""SELECT DISTINCT ON (lifecycle_id) lifecycle_id,lifecycle_type,event_sequence,
          event_type,snapshot_id,disposition,requester_user_id,actor_user_id,created_at
          FROM ttl_iis_case_lifecycle_events_v2 WHERE workspace_id=:w AND investigation_id=:i
          ORDER BY lifecycle_id,event_sequence DESC"""), {"w": workspace_id, "i": investigation_id}).mappings().all()
        return [dict(r) for r in rows]


__all__ = ["CaseClosureRepository"]
