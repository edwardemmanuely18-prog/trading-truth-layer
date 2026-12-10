from __future__ import annotations
import json
from typing import Any, Mapping
from sqlalchemy import text

class ReportDistributionRepository:
    """Append-only distribution event and one-time recipient grant repository."""
    def __init__(self, db): self.db = db
    @staticmethod
    def _json(v): return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    def lock(self, workspace_id: int, investigation_id: str, distribution_id: str):
        key=f"iis08-06:{workspace_id}:{investigation_id}:{distribution_id}"
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"), {"k":key})
    def lock_request(self, workspace_id: int, investigation_id: str, idempotency_key: str):
        key=f"iis08-06-request:{workspace_id}:{investigation_id}:{idempotency_key}"
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"), {"k":key})
    def get_events(self, workspace_id: int, investigation_id: str, distribution_id: str) -> list[dict[str, Any]]:
        rows=self.db.execute(text("""SELECT * FROM ttl_iis_report_distribution_events_v2
          WHERE workspace_id=:w AND investigation_id=:i AND distribution_id=:d ORDER BY event_sequence"""),
          {"w":workspace_id,"i":investigation_id,"d":distribution_id}).mappings().all()
        return [dict(x) for x in rows]
    def get_by_idempotency(self, workspace_id: int, investigation_id: str, idempotency_key: str):
        row=self.db.execute(text("""SELECT * FROM ttl_iis_report_distribution_events_v2
          WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:k"""),
          {"w":workspace_id,"i":investigation_id,"k":idempotency_key}).mappings().first()
        return dict(row) if row else None
    def latest_event(self, workspace_id: int, investigation_id: str, distribution_id: str):
        row=self.db.execute(text("""SELECT * FROM ttl_iis_report_distribution_events_v2
          WHERE workspace_id=:w AND investigation_id=:i AND distribution_id=:d
          ORDER BY event_sequence DESC LIMIT 1"""), {"w":workspace_id,"i":investigation_id,"d":distribution_id}).mappings().first()
        return dict(row) if row else None
    def insert_event(self, v: Mapping[str, Any]):
        self.db.execute(text("""INSERT INTO ttl_iis_report_distribution_events_v2 (
          distribution_event_id,workspace_id,investigation_id,distribution_id,event_sequence,event_type,
          report_id,version_number,disclosure_id,disclosure_layer,recipient_class,recipient_type,
          recipient_ref,recipient_organization_ref,recipient_registry_ref,purpose_code,purpose_statement,
          delivery_channel,required_approvals,requester_user_id,requester_assignment_id,actor_user_id,
          actor_assignment_id,distribution_snapshot_json,event_payload_json,event_sha256,previous_event_sha256,
          idempotency_key,case_event_id,case_event_hash,created_at)
          VALUES (:distribution_event_id,:workspace_id,:investigation_id,:distribution_id,:event_sequence,:event_type,
          :report_id,:version_number,:disclosure_id,:disclosure_layer,:recipient_class,:recipient_type,
          :recipient_ref,:recipient_organization_ref,:recipient_registry_ref,:purpose_code,:purpose_statement,
          :delivery_channel,:required_approvals,:requester_user_id,:requester_assignment_id,:actor_user_id,
          :actor_assignment_id,CAST(:distribution_snapshot_json AS JSONB),CAST(:event_payload_json AS JSONB),
          :event_sha256,:previous_event_sha256,:idempotency_key,:case_event_id,:case_event_hash,clock_timestamp())"""),
          {**dict(v),"distribution_snapshot_json":self._json(v["distribution_snapshot_json"]),"event_payload_json":self._json(v["event_payload_json"])})
    def get_grant(self, workspace_id: int, investigation_id: str, distribution_id: str):
        row=self.db.execute(text("""SELECT * FROM ttl_iis_report_recipient_grants_v2
          WHERE workspace_id=:w AND investigation_id=:i AND distribution_id=:d"""),
          {"w":workspace_id,"i":investigation_id,"d":distribution_id}).mappings().first()
        return dict(row) if row else None
    def insert_grant(self, v: Mapping[str, Any]):
        self.db.execute(text("""INSERT INTO ttl_iis_report_recipient_grants_v2 (
          grant_id,workspace_id,investigation_id,distribution_id,report_id,version_number,disclosure_id,
          disclosure_layer,recipient_class,recipient_type,recipient_ref,recipient_organization_ref,
          recipient_registry_ref,purpose_code,delivery_channel,projection_sha256,redaction_manifest_sha256,
          policy_sha256,document_sha256,contract_hash,source_snapshot_sha256,required_approvals,
          approved_count,approval_manifest_json,approval_manifest_sha256,approval_event_id,approval_event_sha256,
          requester_user_id,requester_assignment_id,approved_by_user_id,approved_by_assignment_id,
          expires_at,created_at)
          VALUES (:grant_id,:workspace_id,:investigation_id,:distribution_id,:report_id,:version_number,:disclosure_id,
          :disclosure_layer,:recipient_class,:recipient_type,:recipient_ref,:recipient_organization_ref,
          :recipient_registry_ref,:purpose_code,:delivery_channel,:projection_sha256,:redaction_manifest_sha256,
          :policy_sha256,:document_sha256,:contract_hash,:source_snapshot_sha256,:required_approvals,
          :approved_count,CAST(:approval_manifest_json AS JSONB),:approval_manifest_sha256,:approval_event_id,:approval_event_sha256,
          :requester_user_id,:requester_assignment_id,:approved_by_user_id,:approved_by_assignment_id,
          :expires_at,clock_timestamp())"""),
          {**dict(v),"approval_manifest_json":self._json(v["approval_manifest_json"])})
    def list_case(self, workspace_id: int, investigation_id: str) -> list[dict[str, Any]]:
        rows=self.db.execute(text("""SELECT DISTINCT ON (distribution_id) *
          FROM ttl_iis_report_distribution_events_v2 WHERE workspace_id=:w AND investigation_id=:i
          ORDER BY distribution_id,event_sequence DESC"""), {"w":workspace_id,"i":investigation_id}).mappings().all()
        return [dict(x) for x in rows]

__all__=["ReportDistributionRepository"]
