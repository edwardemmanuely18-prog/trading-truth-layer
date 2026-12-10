from __future__ import annotations

import json
from typing import Any, Mapping
from sqlalchemy import bindparam, text


class ConcurrentIntakeUpdate(RuntimeError):
    """The intake changed before the requested triage disposition was applied."""


class IntakeRepository:
    def __init__(self, db) -> None:
        self.db = db

    def insert_referral(self, *, referral_id: str, workspace_id: int, payload: Mapping[str, Any], actor_id: str, correlation_id: str, request_hash: str) -> dict[str, Any]:
        self.db.execute(
            text("""
                INSERT INTO ttl_iis_referrals_v2
                    (referral_id, workspace_id, producer_domain, producer_identity_status,
                     event_type, source_event_id, reason, limitations_json,
                     canonical_references_json, scope_json,
                     subject_reference_json, claim_id, claim_version, composite_snapshot_id,
                     source_occurred_at, source_detected_at, source_published_at,
                     producer_context_json, referral_status, idempotency_key,
                     correlation_id, payload_hash, received_at, received_by_user_id)
                VALUES
                    (:referral_id, :workspace_id, :producer_domain, 'UNVERIFIED',
                     :event_type, :source_event_id, :reason, CAST(:limitations AS JSONB),
                     CAST(:canonical_references AS JSONB), CAST(:scope AS JSONB),
                     CAST(:subject_reference AS JSONB),
                     :claim_id, :claim_version, :composite_snapshot_id,
                     :source_occurred_at, :source_detected_at, :source_published_at,
                     CAST(:producer_context AS JSONB), 'RECEIVED', :idempotency_key,
                     :correlation_id, :payload_hash, NOW(), :actor_id)
            """),
            {
                "referral_id": referral_id,
                "workspace_id": workspace_id,
                "producer_domain": payload["producer_domain"],
                "event_type": payload["event_type"],
                "source_event_id": payload["source_event_id"],
                "reason": payload["reason"],
                "limitations": json.dumps(payload["limitations"]),
                "canonical_references": json.dumps(payload["canonical_references"]),
                "scope": json.dumps(payload["scope"]),
                "subject_reference": json.dumps(payload["subject_reference"]),
                "claim_id": payload["claim_id"],
                "claim_version": payload["claim_version"],
                "composite_snapshot_id": payload["composite_snapshot_id"],
                "source_occurred_at": payload["source_occurred_at"],
                "source_detected_at": payload["source_detected_at"],
                "source_published_at": payload["source_published_at"],
                "producer_context": json.dumps(payload["producer_context"]),
                "idempotency_key": payload["idempotency_key"],
                "correlation_id": correlation_id,
                "payload_hash": request_hash,
                "actor_id": actor_id,
            },
        )
        return self.get_referral(workspace_id=workspace_id, referral_id=referral_id)


    def find_by_source_event(self, *, workspace_id: int, producer_domain: str, source_event_id: str) -> dict[str, Any] | None:
        row = self.db.execute(
            text("""
                SELECT * FROM ttl_iis_referrals_v2
                WHERE workspace_id=:workspace_id AND producer_domain=:producer_domain
                  AND source_event_id=:source_event_id
                LIMIT 1
            """),
            {"workspace_id": workspace_id, "producer_domain": producer_domain, "source_event_id": source_event_id},
        ).mappings().first()
        return dict(row) if row is not None else None

    def get_referral(self, *, workspace_id: int, referral_id: str, for_update: bool = False) -> dict[str, Any]:
        statement = "SELECT * FROM ttl_iis_referrals_v2 WHERE workspace_id=:workspace_id AND referral_id=:referral_id"
        if for_update:
            statement += " FOR UPDATE"
        row = self.db.execute(
            text(statement),
            {"workspace_id": workspace_id, "referral_id": referral_id},
        ).mappings().first()
        if row is None:
            raise KeyError("IIS referral not found")
        return dict(row)

    def list_referrals(self, *, workspace_id: int, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.execute(
            text("SELECT * FROM ttl_iis_referrals_v2 WHERE workspace_id=:workspace_id ORDER BY received_at DESC LIMIT :limit"),
            {"workspace_id": workspace_id, "limit": max(1, min(limit, 200))},
        ).mappings().all()
        return [dict(row) for row in rows]

    def insert_intake(self, *, intake_id: str, workspace_id: int, payload: Mapping[str, Any], actor_id: str, correlation_id: str, request_hash: str) -> dict[str, Any]:
        self.db.execute(
            text("""
                INSERT INTO ttl_iis_intakes_v2
                    (intake_id, workspace_id, referral_id, intake_source, case_type,
                     title, summary, purpose, classification, subject_reference_json,
                     scope_json, claim_id, claim_version, composite_snapshot_id,
                     initial_questions_json, evidence_limitations_json, subject_resolution_status,
                     iec_source_context_json, intake_status, preliminary_materiality,
                     idempotency_key, correlation_id, payload_hash, created_at, created_by_user_id)
                VALUES
                    (:intake_id, :workspace_id, :referral_id, :intake_source, :case_type,
                     :title, :summary, :purpose, :classification, CAST(:subject_reference AS JSONB),
                     CAST(:scope AS JSONB), :claim_id, :claim_version, :composite_snapshot_id,
                     CAST(:initial_questions AS JSONB), CAST(:evidence_limitations AS JSONB),
                     :subject_resolution_status, CAST(:iec_source_context AS JSONB),
                     'UNDER_TRIAGE', 'NOT_ASSESSED', :idempotency_key, :correlation_id,
                     :payload_hash, NOW(), :actor_id)
            """),
            {
                "intake_id": intake_id,
                "workspace_id": workspace_id,
                "referral_id": payload["referral_id"],
                "intake_source": payload["intake_source"],
                "case_type": payload["case_type"],
                "title": payload["title"],
                "summary": payload["summary"],
                "purpose": payload["purpose"],
                "classification": payload["classification"],
                "subject_reference": json.dumps(payload["subject_reference"]),
                "scope": json.dumps(payload["scope"]),
                "claim_id": payload["claim_id"],
                "claim_version": payload["claim_version"],
                "composite_snapshot_id": payload["composite_snapshot_id"],
                "initial_questions": json.dumps(payload["initial_questions"]),
                "evidence_limitations": json.dumps(payload["evidence_limitations"]),
                "subject_resolution_status": payload["subject_resolution_status"],
                "iec_source_context": json.dumps(payload.get("iec_source_context") or {}),
                "idempotency_key": payload["idempotency_key"],
                "correlation_id": correlation_id,
                "payload_hash": request_hash,
                "actor_id": actor_id,
            },
        )
        if payload["referral_id"]:
            self.db.execute(
                text("UPDATE ttl_iis_referrals_v2 SET referral_status='ACCEPTED_INTO_INTAKE', intake_id=:intake_id WHERE workspace_id=:workspace_id AND referral_id=:referral_id"),
                {"intake_id": intake_id, "workspace_id": workspace_id, "referral_id": payload["referral_id"]},
            )
        return self.get_intake(workspace_id=workspace_id, intake_id=intake_id)

    def resolve_iec_source_context(
        self,
        *,
        workspace_id: int,
        institutional_profile_id: str,
        parent_system_connection_ids: list[str],
    ) -> dict[str, Any]:
        """Resolve selected IEC parent APIs within one workspace/profile.

        Only registered parent connections and already-registered child connections
        are snapshotted. URLs, paths, auth modes, credential references, grants,
        capabilities payloads and source evidence are intentionally excluded.
        """
        if not parent_system_connection_ids:
            return {}
        profile = self.db.execute(
            text("""
                SELECT institutional_profile_id, legal_name, institution_type
                FROM iec_institutional_profiles
                WHERE workspace_id=:workspace_id
                  AND institutional_profile_id=:profile_id
            """),
            {"workspace_id": workspace_id, "profile_id": institutional_profile_id},
        ).mappings().first()
        if profile is None:
            raise ValueError("The selected IEC profile does not belong to this workspace")

        parent_statement = text("""
            SELECT c.system_connection_id, c.source_node_id, c.psc_id,
                   c.system_key, c.system_name, c.vendor_name, c.source_role,
                   c.state AS connection_state, c.last_test_at, c.last_discovery_at,
                   n.source_label, n.source_category, n.state AS topology_state
            FROM iec_institutional_system_connections c
            JOIN iec_source_nodes n
              ON n.workspace_id=c.workspace_id
             AND n.institutional_profile_id=c.institutional_profile_id
             AND n.source_node_id=c.source_node_id
            WHERE c.workspace_id=:workspace_id
              AND c.institutional_profile_id=:profile_id
              AND c.system_connection_id IN :parent_ids
              AND n.parent_source_node_id IS NULL
              AND c.last_test_at IS NOT NULL
              AND UPPER(c.state) IN ('HEALTHY', 'CAPABILITIES_DISCOVERED')
            ORDER BY c.system_name, c.system_connection_id
        """).bindparams(bindparam("parent_ids", expanding=True))
        parent_rows = [dict(row) for row in self.db.execute(
            parent_statement,
            {
                "workspace_id": workspace_id,
                "profile_id": institutional_profile_id,
                "parent_ids": parent_system_connection_ids,
            },
        ).mappings().all()]
        by_parent_id = {str(row["system_connection_id"]): row for row in parent_rows}
        if len(by_parent_id) != len(parent_system_connection_ids):
            raise ValueError(
                "Every selected IEC parent API must be a tested, healthy, top-level connection "
                "registered in the selected workspace profile"
            )

        child_statement = text("""
            SELECT parent.system_connection_id AS parent_system_connection_id,
                   child.system_connection_id, child.source_node_id, child.psc_id,
                   child.system_key, child.system_name, child.vendor_name, child.source_role,
                   child.state AS connection_state, child.last_test_at, child.last_discovery_at,
                   child_node.source_label, child_node.source_category,
                   child_node.state AS topology_state
            FROM iec_institutional_system_connections parent
            JOIN iec_source_nodes parent_node
              ON parent_node.workspace_id=parent.workspace_id
             AND parent_node.institutional_profile_id=parent.institutional_profile_id
             AND parent_node.source_node_id=parent.source_node_id
            JOIN iec_source_nodes child_node
              ON child_node.workspace_id=parent_node.workspace_id
             AND child_node.institutional_profile_id=parent_node.institutional_profile_id
             AND child_node.parent_source_node_id=parent_node.source_node_id
            JOIN iec_institutional_system_connections child
              ON child.workspace_id=child_node.workspace_id
             AND child.institutional_profile_id=child_node.institutional_profile_id
             AND child.source_node_id=child_node.source_node_id
            WHERE parent.workspace_id=:workspace_id
              AND parent.institutional_profile_id=:profile_id
              AND parent.system_connection_id IN :parent_ids
            ORDER BY parent.system_connection_id, child.system_name, child.system_connection_id
        """).bindparams(bindparam("parent_ids", expanding=True))
        child_rows = [dict(row) for row in self.db.execute(
            child_statement,
            {
                "workspace_id": workspace_id,
                "profile_id": institutional_profile_id,
                "parent_ids": parent_system_connection_ids,
            },
        ).mappings().all()]
        children_by_parent: dict[str, list[dict[str, Any]]] = {
            parent_id: [] for parent_id in parent_system_connection_ids
        }
        for child in child_rows:
            parent_id = str(child["parent_system_connection_id"])
            if parent_id in children_by_parent:
                children_by_parent[parent_id].append({
                    "system_connection_id": str(child["system_connection_id"]),
                    "source_node_id": str(child["source_node_id"]),
                    "psc_id": str(child["psc_id"]),
                    "system_key": str(child["system_key"]),
                    "system_name": str(child["system_name"]),
                    "vendor_name": str(child["vendor_name"]),
                    "source_role": str(child["source_role"]),
                    "connection_state": str(child["connection_state"]),
                    "last_test_at": child["last_test_at"].isoformat() if child["last_test_at"] else None,
                    "last_discovery_at": child["last_discovery_at"].isoformat() if child["last_discovery_at"] else None,
                    "topology": {
                        "source_label": str(child["source_label"]),
                        "source_category": str(child["source_category"]),
                        "state": str(child["topology_state"]),
                    },
                })

        selected_parents = []
        for parent_id in parent_system_connection_ids:
            parent = by_parent_id[parent_id]
            selected_parents.append({
                "system_connection_id": str(parent["system_connection_id"]),
                "source_node_id": str(parent["source_node_id"]),
                "psc_id": str(parent["psc_id"]),
                "system_key": str(parent["system_key"]),
                "system_name": str(parent["system_name"]),
                "vendor_name": str(parent["vendor_name"]),
                "source_role": str(parent["source_role"]),
                "connection_state": str(parent["connection_state"]),
                "last_test_at": parent["last_test_at"].isoformat() if parent["last_test_at"] else None,
                "last_discovery_at": parent["last_discovery_at"].isoformat() if parent["last_discovery_at"] else None,
                "topology": {
                    "source_label": str(parent["source_label"]),
                    "source_category": str(parent["source_category"]),
                    "state": str(parent["topology_state"]),
                },
                "registered_child_connections": children_by_parent[parent_id],
            })

        return {
            "contract": "TTL_IIS_INTAKE_IEC_SOURCE_CONTEXT",
            "version": "1.0",
            "institutional_profile": {
                "institutional_profile_id": str(profile["institutional_profile_id"]),
                "legal_name": str(profile["legal_name"]),
                "institution_type": str(profile["institution_type"]),
            },
            "selected_parent_connections": selected_parents,
            "evidence_acquired": False,
            "discovery_performed": False,
            "connectivity_test_performed": False,
            "acquisition_enabled": False,
        }

    def get_intake(self, *, workspace_id: int, intake_id: str, for_update: bool = False) -> dict[str, Any]:
        statement = "SELECT * FROM ttl_iis_intakes_v2 WHERE workspace_id=:workspace_id AND intake_id=:intake_id"
        if for_update:
            statement += " FOR UPDATE"
        row = self.db.execute(
            text(statement),
            {"workspace_id": workspace_id, "intake_id": intake_id},
        ).mappings().first()
        if row is None:
            raise KeyError("IIS intake not found")
        return dict(row)

    def list_intakes(self, *, workspace_id: int, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.execute(
            text("SELECT * FROM ttl_iis_intakes_v2 WHERE workspace_id=:workspace_id ORDER BY created_at DESC LIMIT :limit"),
            {"workspace_id": workspace_id, "limit": max(1, min(limit, 200))},
        ).mappings().all()
        return [dict(row) for row in rows]

    def update_subject_resolution(
        self, *, workspace_id: int, intake_id: str,
        subject_reference: Mapping[str, Any], resolution_status: str,
    ) -> dict[str, Any]:
        """Persist an owner-verified subject refresh while the intake is under triage."""
        if resolution_status not in {"PENDING", "RESOLVED"}:
            raise ValueError("Unsupported subject resolution status")
        result = self.db.execute(
            text("""
                UPDATE ttl_iis_intakes_v2
                SET subject_reference_json=CAST(:subject_reference AS JSONB),
                    subject_resolution_status=:resolution_status,
                    updated_at=NOW()
                WHERE workspace_id=:workspace_id AND intake_id=:intake_id
                  AND intake_status='UNDER_TRIAGE'
            """),
            {
                "subject_reference": json.dumps(subject_reference, sort_keys=True, separators=(",", ":"), default=str),
                "resolution_status": resolution_status,
                "workspace_id": workspace_id,
                "intake_id": intake_id,
            },
        )
        if result.rowcount != 1:
            raise ConcurrentIntakeUpdate("Intake is no longer under triage; reload before refreshing subject resolution")
        return self.get_intake(workspace_id=workspace_id, intake_id=intake_id)

    def update_triage(self, *, workspace_id: int, intake_id: str, disposition: str, materiality: str, rationale: str, actor_id: str, case_id: str | None) -> dict[str, Any]:
        result = self.db.execute(
            text("""
                UPDATE ttl_iis_intakes_v2
                SET intake_status=:disposition, preliminary_materiality=:materiality,
                    triage_rationale=:rationale, triaged_at=NOW(), triaged_by_user_id=:actor_id,
                    investigation_id=:case_id, updated_at=NOW()
                WHERE workspace_id=:workspace_id AND intake_id=:intake_id
                  AND intake_status='UNDER_TRIAGE'
            """),
            {
                "disposition": disposition,
                "materiality": materiality,
                "rationale": rationale,
                "actor_id": actor_id,
                "case_id": case_id,
                "workspace_id": workspace_id,
                "intake_id": intake_id,
            },
        )
        if result.rowcount != 1:
            raise ConcurrentIntakeUpdate("Intake is no longer under triage; reload and retry")
        if disposition in {"DECLINED", "DEFERRED"}:
            self.db.execute(
                text("""
                    UPDATE ttl_iis_referrals_v2
                    SET referral_status=:referral_status, updated_at=NOW()
                    WHERE workspace_id=:workspace_id AND referral_id=(
                        SELECT referral_id FROM ttl_iis_intakes_v2
                        WHERE workspace_id=:workspace_id AND intake_id=:intake_id
                    )
                """),
                {
                    "referral_status": disposition,
                    "workspace_id": workspace_id,
                    "intake_id": intake_id,
                },
            )
        return self.get_intake(workspace_id=workspace_id, intake_id=intake_id)
