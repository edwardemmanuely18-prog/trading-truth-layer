from __future__ import annotations

import json
from typing import Any, Mapping

from sqlalchemy import text


class FindingRepository:
    """Persistence adapter for IIS-07 finding and conclusion records.

    This repository writes only to the additive IIS-07 tables introduced by
    direct Neon migration 008. It never updates canonical source-domain records.
    """

    def __init__(self, db):
        self.db = db

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)

    @staticmethod
    def _decode(value: Any, default: Any):
        if value is None:
            return default
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return default
        return value

    def lock_idempotency(self, *, workspace_id: int, investigation_id: str, key: str, record_type: str) -> None:
        self.db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
            {"lock_key": f"iis07:{record_type}:{workspace_id}:{investigation_id}:{key}"},
        )

    def find_finding_idempotency(self, workspace_id: int, investigation_id: str, key: str):
        row = self.db.execute(text("""
            SELECT finding_id, finding_version, payload_hash
            FROM ttl_iis_finding_versions_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": key}).mappings().first()
        return dict(row) if row else None

    def find_conclusion_idempotency(self, workspace_id: int, investigation_id: str, key: str):
        row = self.db.execute(text("""
            SELECT conclusion_id, conclusion_version, payload_hash
            FROM ttl_iis_conclusion_versions_v2
            WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": key}).mappings().first()
        return dict(row) if row else None

    def insert_finding_anchor(self, *, finding_id: str, workspace_id: int, investigation_id: str, actor_id: str) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_findings_v2
                (finding_id, workspace_id, investigation_id, created_by_user_id, created_at)
            VALUES (:id,:w,:i,:actor,NOW())
        """), {"id": finding_id, "w": workspace_id, "i": investigation_id, "actor": str(actor_id)})

    def insert_finding_version(self, *, workspace_id: int, actor_id: str, item: Mapping[str, Any], payload_hash: str) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_finding_versions_v2 (
                workspace_id, investigation_id, finding_id, finding_version, supersedes_version,
                scope_version_id, scope_version_number, finding_type, title, statement,
                subject_reference_json, scope_statement, criteria_json, epistemic_support,
                evidence_condition, outcome, workflow_status, limitations_json,
                unresolved_matters_json, claim_verification_reference_json, payload_hash,
                idempotency_key, created_by_user_id, created_at, updated_at
            ) VALUES (
                :w,:i,:id,:version,:supersedes,:scope_id,:scope_number,:finding_type,:title,:statement,
                CAST(:subject AS JSONB),:scope_statement,CAST(:criteria AS JSONB),:epistemic,
                :evidence_condition,:outcome,:workflow,CAST(:limitations AS JSONB),
                CAST(:unresolved AS JSONB),CAST(:claim_reference AS JSONB),:hash,
                :idempotency_key,:actor,NOW(),NOW()
            )
        """), {
            "w": workspace_id, "i": item["investigation_id"], "id": item["finding_id"],
            "version": item["finding_version"], "supersedes": item["supersedes_version"],
            "scope_id": item["scope_version_id"], "scope_number": item["scope_version_number"],
            "finding_type": item["finding_type"], "title": item["title"], "statement": item["statement"],
            "subject": self._json(item["subject_reference"]), "scope_statement": item["scope_statement"],
            "criteria": self._json(item["criteria"]), "epistemic": item["epistemic_support"],
            "evidence_condition": item["evidence_condition"], "outcome": item["outcome"],
            "workflow": item["workflow_status"], "limitations": self._json(item["limitations"]),
            "unresolved": self._json(item["unresolved_matters"]),
            "claim_reference": self._json(item["claim_verification_reference"]) if item["claim_verification_reference"] else None,
            "hash": payload_hash, "idempotency_key": item["idempotency_key"], "actor": str(actor_id),
        })

    def insert_finding_relationships(self, *, workspace_id: int, actor_id: str, item: Mapping[str, Any], relationships: list[dict[str, Any]]) -> None:
        for index, relationship in enumerate(relationships, 1):
            reference = relationship["canonical_reference"]
            relationship_hash = self._hash({"relationship_type": relationship["relationship_type"], **relationship})
            self.db.execute(text("""
                INSERT INTO ttl_iis_finding_evidence_relationships_v2 (
                    relationship_id, workspace_id, investigation_id, finding_id, finding_version,
                    relationship_type, canonical_domain, canonical_object_type, canonical_id,
                    canonical_version, canonical_snapshot_id, canonical_reference_json,
                    rationale, payload_hash, created_by_user_id, created_at
                ) VALUES (
                    :rid,:w,:i,:fid,:version,:rtype,:domain,:otype,:cid,:cversion,:snapshot,
                    CAST(:reference AS JSONB),:rationale,:hash,:actor,NOW()
                )
            """), {
                "rid": f"iis07-finding-rel:{item['finding_id']}:{item['finding_version']}:{index}",
                "w": workspace_id, "i": item["investigation_id"], "fid": item["finding_id"],
                "version": item["finding_version"], "rtype": relationship["relationship_type"],
                "domain": reference["domain"], "otype": reference["object_type"],
                "cid": reference["canonical_id"], "cversion": reference.get("version"),
                "snapshot": reference.get("snapshot_id"), "reference": self._json(reference),
                "rationale": relationship["rationale"], "hash": relationship_hash, "actor": str(actor_id),
            })

    def insert_finding_materiality(self, *, workspace_id: int, actor_id: str, item: Mapping[str, Any], payload_hash: str) -> None:
        assessment = item["materiality_assessment"]
        self.db.execute(text("""
            INSERT INTO ttl_iis_finding_materiality_assessments_v2 (
                workspace_id, investigation_id, assessment_id, assessment_version,
                finding_id, finding_version, scope_version_id, scope_version_number,
                assessment, reason_codes_json, rationale, policy_code, policy_version,
                assessed_at, payload_hash, created_by_user_id, created_at
            ) VALUES (
                :w,:i,:aid,:av,:fid,:fv,:sid,:sv,:assessment,CAST(:reasons AS JSONB),
                :rationale,:policy,:policy_version,:assessed_at,:hash,:actor,NOW()
            )
        """), {
            "w": workspace_id, "i": item["investigation_id"], "aid": assessment["assessment_id"],
            "av": assessment["assessment_version"], "fid": item["finding_id"],
            "fv": item["finding_version"], "sid": item["scope_version_id"],
            "sv": item["scope_version_number"], "assessment": assessment["assessment"],
            "reasons": self._json(assessment["reason_codes"]), "rationale": assessment["rationale"],
            "policy": assessment["policy_code"], "policy_version": assessment["policy_version"],
            "assessed_at": assessment["assessed_at"], "hash": payload_hash, "actor": str(actor_id),
        })

    def update_finding_status(self, *, workspace_id: int, investigation_id: str, finding_id: str,
                              finding_version: int, current_status: str, target_status: str) -> bool:
        row = self.db.execute(text("""
            UPDATE ttl_iis_finding_versions_v2 SET workflow_status=:target, updated_at=NOW()
            WHERE workspace_id=:w AND investigation_id=:i AND finding_id=:id
              AND finding_version=:version AND workflow_status=:current
            RETURNING finding_id
        """), {"target": target_status, "w": workspace_id, "i": investigation_id,
              "id": finding_id, "version": finding_version, "current": current_status}).first()
        return row is not None

    def get_finding(self, workspace_id: int, investigation_id: str, finding_id: str,
                    finding_version: int | None = None, *, for_update: bool = False) -> dict[str, Any]:
        sql = """
            SELECT a.finding_id, a.created_by_user_id AS anchor_created_by_user_id, a.created_at AS anchor_created_at,
                   v.*
            FROM ttl_iis_findings_v2 a
            JOIN ttl_iis_finding_versions_v2 v
              ON v.workspace_id=a.workspace_id AND v.investigation_id=a.investigation_id AND v.finding_id=a.finding_id
            WHERE a.workspace_id=:w AND a.investigation_id=:i AND a.finding_id=:id
        """
        params = {"w": workspace_id, "i": investigation_id, "id": finding_id}
        if finding_version is not None:
            sql += " AND v.finding_version=:version"
            params["version"] = int(finding_version)
        else:
            sql += " ORDER BY v.finding_version DESC LIMIT 1"
        if for_update:
            sql += " FOR UPDATE OF v"
        row = self.db.execute(text(sql), params).mappings().first()
        if row is None:
            raise KeyError("Finding version not found in this investigation")
        result = dict(row)
        for field, column, default in (
            ("subject_reference", "subject_reference_json", {}), ("criteria", "criteria_json", []),
            ("limitations", "limitations_json", []), ("unresolved_matters", "unresolved_matters_json", []),
            ("claim_verification_reference", "claim_verification_reference_json", None),
        ):
            result[field] = self._decode(result.pop(column, None), default)
        result["evidence_relationships"] = self.list_finding_relationships(
            workspace_id, investigation_id, finding_id, int(result["finding_version"])
        )
        result["materiality_assessments"] = self.list_finding_materiality(
            workspace_id, investigation_id, finding_id, int(result["finding_version"])
        )
        return result

    def list_finding_relationships(self, workspace_id: int, investigation_id: str,
                                   finding_id: str, finding_version: int) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT relationship_id, relationship_type, canonical_reference_json,
                   rationale, payload_hash, created_by_user_id, created_at
            FROM ttl_iis_finding_evidence_relationships_v2
            WHERE workspace_id=:w AND investigation_id=:i AND finding_id=:id AND finding_version=:v
            ORDER BY created_at, relationship_id
        """), {"w": workspace_id, "i": investigation_id, "id": finding_id, "v": finding_version}).mappings().all()
        result = []
        for row in rows:
            item = dict(row)
            item["canonical_reference"] = self._decode(item.pop("canonical_reference_json", None), {})
            result.append(item)
        return result

    def list_finding_materiality(self, workspace_id: int, investigation_id: str,
                                 finding_id: str, finding_version: int) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT assessment_id, assessment_version, scope_version_id, scope_version_number,
                   assessment, reason_codes_json, rationale, policy_code, policy_version, assessed_at,
                   payload_hash, created_by_user_id, created_at
            FROM ttl_iis_finding_materiality_assessments_v2
            WHERE workspace_id=:w AND investigation_id=:i AND finding_id=:id AND finding_version=:v
            ORDER BY assessed_at, assessment_id, assessment_version
        """), {"w": workspace_id, "i": investigation_id, "id": finding_id, "v": finding_version}).mappings().all()
        result = []
        for row in rows:
            item = dict(row)
            item["reason_codes"] = self._decode(item.pop("reason_codes_json", None), [])
            result.append(item)
        return result

    def list_findings(self, workspace_id: int, investigation_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """Return latest finding versions with lifecycle and case-context projections.

        The workflow status stored on the immutable version remains authoritative.
        ``status`` is a display projection that distinguishes submission from a
        completed independent review without mutating the stored lifecycle state.
        Materiality is sourced from the exact finding-version assessment; the
        classification is inherited from the parent investigation case.
        """
        rows = self.db.execute(text("""
            SELECT a.finding_id, v.finding_version, v.title, v.finding_type, v.outcome,
                   v.workflow_status,
                   CASE
                     WHEN v.workflow_status='APPROVED' THEN 'APPROVED'
                     WHEN EXISTS (
                       SELECT 1 FROM ttl_iis_finding_decisions_v2 d
                       WHERE d.workspace_id=v.workspace_id AND d.investigation_id=v.investigation_id
                         AND d.finding_id=v.finding_id AND d.finding_version=v.finding_version
                         AND d.decision='APPROVE'
                     ) THEN 'APPROVED'
                     WHEN EXISTS (
                       SELECT 1 FROM ttl_iis_finding_decisions_v2 d
                       WHERE d.workspace_id=v.workspace_id AND d.investigation_id=v.investigation_id
                         AND d.finding_id=v.finding_id AND d.finding_version=v.finding_version
                         AND d.decision='RETURN_FOR_REVISION'
                     ) THEN 'RETURNED_FOR_REVISION'
                     WHEN EXISTS (
                       SELECT 1 FROM ttl_iis_finding_decisions_v2 d
                       WHERE d.workspace_id=v.workspace_id AND d.investigation_id=v.investigation_id
                         AND d.finding_id=v.finding_id AND d.finding_version=v.finding_version
                         AND d.decision='DECLINE_APPROVAL'
                     ) THEN 'DECLINED'
                     WHEN v.workflow_status='UNDER_REVIEW' AND EXISTS (
                       SELECT 1 FROM ttl_iis_finding_reviews_v2 r
                       WHERE r.workspace_id=v.workspace_id AND r.investigation_id=v.investigation_id
                         AND r.finding_id=v.finding_id AND r.finding_version=v.finding_version
                     ) THEN 'REVIEWED'
                     WHEN v.workflow_status='UNDER_REVIEW' THEN 'SUBMITTED'
                     ELSE v.workflow_status
                   END AS status,
                   ma.assessment AS materiality,
                   c.case_classification AS classification,
                   c.case_classification,
                   v.scope_version_id, v.scope_version_number,
                   v.created_by_user_id, v.created_at, v.payload_hash
            FROM ttl_iis_findings_v2 a
            JOIN ttl_iis_finding_versions_v2 v
              ON v.workspace_id=a.workspace_id AND v.investigation_id=a.investigation_id AND v.finding_id=a.finding_id
            JOIN ttl_investigation_cases_v2 c
              ON c.workspace_id=a.workspace_id AND c.investigation_id=a.investigation_id
            LEFT JOIN LATERAL (
                SELECT m.assessment
                FROM ttl_iis_finding_materiality_assessments_v2 m
                WHERE m.workspace_id=v.workspace_id AND m.investigation_id=v.investigation_id
                  AND m.finding_id=v.finding_id AND m.finding_version=v.finding_version
                ORDER BY m.assessed_at DESC, m.assessment_version DESC, m.assessment_id DESC
                LIMIT 1
            ) ma ON TRUE
            WHERE a.workspace_id=:w AND a.investigation_id=:i
              AND v.finding_version=(SELECT MAX(v2.finding_version) FROM ttl_iis_finding_versions_v2 v2
                 WHERE v2.workspace_id=a.workspace_id AND v2.investigation_id=a.investigation_id AND v2.finding_id=a.finding_id)
            ORDER BY v.created_at DESC, a.finding_id LIMIT :lim
        """), {"w": workspace_id, "i": investigation_id, "lim": max(1, min(int(limit), 250))}).mappings().all()
        return [dict(row) for row in rows]

    def list_case_events(self, workspace_id: int, investigation_id: str, limit: int = 250) -> list[dict[str, Any]]:
        """Return a bounded, minimal projection of this case's immutable event ledger."""
        rows = self.db.execute(text("""
            SELECT event_id, event_type, event_sequence, occurred_at
            FROM ttl_investigation_events_v2
            WHERE workspace_id=:w AND investigation_id=:i
              AND aggregate_type='CASE' AND aggregate_id=:aggregate_id
            ORDER BY event_sequence DESC, event_id DESC
            LIMIT :lim
        """), {
            "w": workspace_id, "i": investigation_id, "aggregate_id": investigation_id,
            "lim": max(1, min(int(limit), 500)),
        }).mappings().all()
        return [dict(row) for row in rows]

    def validate_case_evidence_link(self, *, workspace_id: int, investigation_id: str,
                                    canonical_evidence_id: str, evidence_version: int) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT evidence_link_id, canonical_evidence_id, evidence_version, evidence_hash,
                   evidence_type, relationship_type, registry_lifecycle
            FROM ttl_iis_evidence_links_v2
            WHERE workspace_id=:w AND investigation_id=:i
              AND canonical_evidence_id=:eid AND evidence_version=:version
            ORDER BY linked_at DESC, evidence_link_id LIMIT 1
        """), {"w": workspace_id, "i": investigation_id,
              "eid": canonical_evidence_id, "version": evidence_version}).mappings().first()
        if row is None:
            raise KeyError("Canonical Evidence Registry record/version is not linked to this investigation")
        return dict(row)

    def validate_case_reference(self, *, workspace_id: int, investigation_id: str,
                                reference: Mapping[str, Any], expected_scope_version_id: str | None = None,
                                expected_scope_version_number: int | None = None) -> dict[str, Any]:
        domain = str(reference.get("domain") or "").upper()
        object_type = str(reference.get("object_type") or "").upper()
        canonical_id = str(reference.get("canonical_id") or "")
        version = reference.get("version")
        if domain == "IIS":
            internal = {
                "EVIDENCE_LINK": ("ttl_iis_evidence_links_v2", "evidence_link_id", "evidence_version", None, None),
                "CASE_EVENT": ("ttl_investigation_events_v2", "event_id", "event_sequence", None, None),
                "TEMPORAL_RECORD": ("ttl_iis_temporal_records_v2", "temporal_record_id", None, "scope_version_id", "scope_version_number"),
                "TEMPORAL_RECONSTRUCTION": ("ttl_iis_temporal_reconstructions_v2", "reconstruction_id", None, "scope_version_id", "scope_version_number"),
                "HISTORICAL_REPLAY": ("ttl_iis_historical_replays_v2", "replay_id", None, "scope_version_id", "scope_version_number"),
                "HYPOTHESIS": ("ttl_iis_hypotheses_v2", "hypothesis_id", None, "scope_version_id", None),
                "QUESTION": ("ttl_iis_questions_v2", "question_id", None, "scope_version_id", None),
                "ANALYSIS_WORKPAPER": ("ttl_iis_analysis_workpapers_v2", "workpaper_id", None, "scope_version_id", "scope_version_number"),
            }
            if object_type == "ANALYSIS_OUTPUT_REFERENCE":
                if version is None:
                    raise ValueError("IIS analytical output references must identify an exact output version")
                row = self.db.execute(text("""
                    SELECT r.output_reference_id AS canonical_id, r.output_version AS canonical_version,
                           w.scope_version_id AS canonical_scope_version_id,
                           w.scope_version_number AS canonical_scope_version_number
                    FROM ttl_iis_analysis_output_refs_v2 r
                    JOIN ttl_iis_analysis_workpapers_v2 w
                      ON w.workspace_id=r.workspace_id AND w.investigation_id=r.investigation_id
                     AND w.workpaper_id=r.workpaper_id
                    WHERE r.workspace_id=:w AND r.investigation_id=:i
                      AND r.output_reference_id=:id AND r.output_version=:version
                    LIMIT 1
                """), {"w": workspace_id, "i": investigation_id,
                      "id": canonical_id, "version": version}).mappings().first()
                if row is None:
                    raise KeyError("Canonical IIS analysis output reference is not present in this investigation")
                result = dict(row)
            else:
                if object_type not in internal:
                    raise ValueError(f"Unsupported IIS canonical reference type: {object_type}")
                table, id_column, version_column, scope_column, scope_number_column = internal[object_type]
                sql = f"SELECT {id_column} AS canonical_id"
                sql += f", {version_column} AS canonical_version" if version_column else ", NULL::text AS canonical_version"
                sql += f", {scope_column} AS canonical_scope_version_id" if scope_column else ", NULL::text AS canonical_scope_version_id"
                sql += f", {scope_number_column} AS canonical_scope_version_number" if scope_number_column else ", NULL::integer AS canonical_scope_version_number"
                sql += f" FROM {table} WHERE workspace_id=:w AND investigation_id=:i AND {id_column}=:id"
                if object_type == "CASE_EVENT":
                    sql += " AND aggregate_type='CASE' AND aggregate_id=:aggregate_id"
                params: dict[str, Any] = {"w": workspace_id, "i": investigation_id, "id": canonical_id}
                if object_type == "CASE_EVENT":
                    params["aggregate_id"] = investigation_id
                if version is not None:
                    if version_column is None:
                        raise ValueError(f"{object_type} does not expose a separately versioned canonical reference")
                    sql += f" AND {version_column}=:version"
                    if version_column in {"evidence_version", "event_sequence"}:
                        if not str(version).isdigit() or int(version) < 1:
                            raise ValueError(f"{object_type} version must be a positive integer")
                        params["version"] = int(version)
                    else:
                        params["version"] = str(version)
                row = self.db.execute(text(sql), params).mappings().first()
                if row is None:
                    raise KeyError(f"Canonical IIS {object_type} reference is not present in this investigation")
                result = dict(row)
            if expected_scope_version_id is not None and result.get("canonical_scope_version_id") is not None:
                if str(result["canonical_scope_version_id"]) != str(expected_scope_version_id):
                    raise ValueError(f"Canonical IIS {object_type} reference belongs to a different scope version")
            if expected_scope_version_number is not None and result.get("canonical_scope_version_number") is not None:
                if int(result["canonical_scope_version_number"]) != int(expected_scope_version_number):
                    raise ValueError(f"Canonical IIS {object_type} reference belongs to a different scope version number")
            return result

        output_types = {
            ("TVS", "VERIFICATION_CERTIFICATE"),
            ("TPS", "PERFORMANCE_RESULT"),
            ("DAS", "DOMAIN_ANALYTICS_RESULT"),
            ("UCS", "CLAIM_SNAPSHOT"),
            ("MARKET_ENVIRONMENT", "MARKET_CONTEXT_SNAPSHOT"),
            ("EVIDENCE_REGISTRY", "REGISTRY_SNAPSHOT"),
        }
        if (domain, object_type) not in output_types:
            raise ValueError(f"Unsupported canonical reference owner/type: {domain}/{object_type}")
        if version is None:
            raise ValueError("Canonical analytical output references must identify an exact output version")
        sql = """
            SELECT r.output_id AS canonical_id, r.output_version AS canonical_version,
                   r.snapshot_id AS canonical_snapshot_id, r.output_reference_id,
                   w.scope_version_id AS canonical_scope_version_id,
                   w.scope_version_number AS canonical_scope_version_number
            FROM ttl_iis_analysis_output_refs_v2 r
            JOIN ttl_iis_analysis_workpapers_v2 w
              ON w.workspace_id=r.workspace_id AND w.investigation_id=r.investigation_id
             AND w.workpaper_id=r.workpaper_id
            WHERE r.workspace_id=:w AND r.investigation_id=:i
              AND r.output_owner=:owner AND r.output_type=:otype AND r.output_id=:id
              AND r.output_version=:version
        """
        params = {"w": workspace_id, "i": investigation_id, "owner": domain,
                  "otype": object_type, "id": canonical_id, "version": version}
        if reference.get("snapshot_id") is not None:
            sql += " AND r.snapshot_id=:snapshot"
            params["snapshot"] = reference["snapshot_id"]
        row = self.db.execute(text(sql + " ORDER BY r.created_at DESC LIMIT 1"), params).mappings().first()
        if row is None:
            raise KeyError("Canonical output reference is not present in this investigation's analytical lineage")
        result = dict(row)
        if expected_scope_version_id is not None and str(result.get("canonical_scope_version_id")) != str(expected_scope_version_id):
            raise ValueError("Canonical analytical output belongs to a different scope version")
        if expected_scope_version_number is not None and int(result.get("canonical_scope_version_number") or 0) != int(expected_scope_version_number):
            raise ValueError("Canonical analytical output belongs to a different scope version number")
        return result

    def list_finding_versions(self, workspace_id: int, investigation_id: str, finding_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT finding_version, supersedes_version, scope_version_id, scope_version_number,
                   title, outcome, workflow_status, created_by_user_id, created_at, updated_at, payload_hash
            FROM ttl_iis_finding_versions_v2
            WHERE workspace_id=:w AND investigation_id=:i AND finding_id=:id
            ORDER BY finding_version
        """), {"w": workspace_id, "i": investigation_id, "id": finding_id}).mappings().all()
        return [dict(row) for row in rows]

    def insert_conclusion_anchor(self, *, conclusion_id: str, workspace_id: int, investigation_id: str, actor_id: str) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_conclusions_v2
                (conclusion_id, workspace_id, investigation_id, created_by_user_id, created_at)
            VALUES (:id,:w,:i,:actor,NOW())
        """), {"id": conclusion_id, "w": workspace_id, "i": investigation_id, "actor": str(actor_id)})

    def insert_conclusion_version(self, *, workspace_id: int, actor_id: str, item: Mapping[str, Any], payload_hash: str) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_conclusion_versions_v2 (
                workspace_id, investigation_id, conclusion_id, conclusion_version, supersedes_version,
                scope_version_id, scope_version_number, title, statement, conclusion_basis,
                outcome, workflow_status, limitations_json, unresolved_matters_json,
                claim_verification_reference_json, payload_hash, idempotency_key,
                created_by_user_id, created_at, updated_at
            ) VALUES (
                :w,:i,:id,:version,:supersedes,:scope_id,:scope_number,:title,:statement,:basis,
                :outcome,:workflow,CAST(:limitations AS JSONB),CAST(:unresolved AS JSONB),
                CAST(:claim_reference AS JSONB),:hash,:idempotency_key,:actor,NOW(),NOW()
            )
        """), {
            "w": workspace_id, "i": item["investigation_id"], "id": item["conclusion_id"],
            "version": item["conclusion_version"], "supersedes": item["supersedes_version"],
            "scope_id": item["scope_version_id"], "scope_number": item["scope_version_number"],
            "title": item["title"], "statement": item["statement"], "basis": item["conclusion_basis"],
            "outcome": item["outcome"], "workflow": item["workflow_status"],
            "limitations": self._json(item["limitations"]), "unresolved": self._json(item["unresolved_matters"]),
            "claim_reference": self._json(item["claim_verification_reference"]) if item["claim_verification_reference"] else None,
            "hash": payload_hash, "idempotency_key": item["idempotency_key"], "actor": str(actor_id),
        })

    def insert_conclusion_finding_refs(self, *, workspace_id: int, actor_id: str,
                                       item: Mapping[str, Any], finding_refs: list[dict[str, Any]]) -> None:
        for ref in finding_refs:
            self.db.execute(text("""
                INSERT INTO ttl_iis_conclusion_finding_refs_v2 (
                    workspace_id, investigation_id, conclusion_id, conclusion_version,
                    finding_id, finding_version, created_by_user_id, created_at
                ) VALUES (:w,:i,:cid,:cv,:fid,:fv,:actor,NOW())
            """), {"w": workspace_id, "i": item["investigation_id"], "cid": item["conclusion_id"],
                  "cv": item["conclusion_version"], "fid": ref["finding_id"],
                  "fv": ref["finding_version"], "actor": str(actor_id)})

    def insert_conclusion_materiality(self, *, workspace_id: int, actor_id: str, item: Mapping[str, Any], payload_hash: str) -> None:
        assessment = item["materiality_assessment"]
        self.db.execute(text("""
            INSERT INTO ttl_iis_conclusion_materiality_assessments_v2 (
                workspace_id, investigation_id, assessment_id, assessment_version,
                conclusion_id, conclusion_version, scope_version_id, scope_version_number,
                assessment, reason_codes_json, rationale, policy_code, policy_version,
                assessed_at, payload_hash, created_by_user_id, created_at
            ) VALUES (
                :w,:i,:aid,:av,:cid,:cv,:sid,:sv,:assessment,CAST(:reasons AS JSONB),
                :rationale,:policy,:policy_version,:assessed_at,:hash,:actor,NOW()
            )
        """), {
            "w": workspace_id, "i": item["investigation_id"], "aid": assessment["assessment_id"],
            "av": assessment["assessment_version"], "cid": item["conclusion_id"],
            "cv": item["conclusion_version"], "sid": item["scope_version_id"],
            "sv": item["scope_version_number"], "assessment": assessment["assessment"],
            "reasons": self._json(assessment["reason_codes"]), "rationale": assessment["rationale"],
            "policy": assessment["policy_code"], "policy_version": assessment["policy_version"],
            "assessed_at": assessment["assessed_at"], "hash": payload_hash, "actor": str(actor_id),
        })

    def update_conclusion_status(self, *, workspace_id: int, investigation_id: str, conclusion_id: str,
                                 conclusion_version: int, current_status: str, target_status: str) -> bool:
        row = self.db.execute(text("""
            UPDATE ttl_iis_conclusion_versions_v2 SET workflow_status=:target, updated_at=NOW()
            WHERE workspace_id=:w AND investigation_id=:i AND conclusion_id=:id
              AND conclusion_version=:version AND workflow_status=:current
            RETURNING conclusion_id
        """), {"target": target_status, "w": workspace_id, "i": investigation_id,
              "id": conclusion_id, "version": conclusion_version, "current": current_status}).first()
        return row is not None

    def get_conclusion(self, workspace_id: int, investigation_id: str, conclusion_id: str,
                       conclusion_version: int | None = None, *, for_update: bool = False) -> dict[str, Any]:
        sql = """
            SELECT a.conclusion_id, a.created_by_user_id AS anchor_created_by_user_id,
                   a.created_at AS anchor_created_at, v.*
            FROM ttl_iis_conclusions_v2 a
            JOIN ttl_iis_conclusion_versions_v2 v
              ON v.workspace_id=a.workspace_id AND v.investigation_id=a.investigation_id AND v.conclusion_id=a.conclusion_id
            WHERE a.workspace_id=:w AND a.investigation_id=:i AND a.conclusion_id=:id
        """
        params = {"w": workspace_id, "i": investigation_id, "id": conclusion_id}
        if conclusion_version is not None:
            sql += " AND v.conclusion_version=:version"
            params["version"] = int(conclusion_version)
        else:
            sql += " ORDER BY v.conclusion_version DESC LIMIT 1"
        if for_update:
            sql += " FOR UPDATE OF v"
        row = self.db.execute(text(sql), params).mappings().first()
        if row is None:
            raise KeyError("Conclusion version not found in this investigation")
        result = dict(row)
        for field, column, default in (
            ("limitations", "limitations_json", []), ("unresolved_matters", "unresolved_matters_json", []),
            ("claim_verification_reference", "claim_verification_reference_json", None),
        ):
            result[field] = self._decode(result.pop(column, None), default)
        result["finding_references"] = self.list_conclusion_finding_refs(
            workspace_id, investigation_id, conclusion_id, int(result["conclusion_version"])
        )
        result["materiality_assessments"] = self.list_conclusion_materiality(
            workspace_id, investigation_id, conclusion_id, int(result["conclusion_version"])
        )
        return result

    def list_conclusion_finding_refs(self, workspace_id: int, investigation_id: str,
                                    conclusion_id: str, conclusion_version: int) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT finding_id, finding_version, created_by_user_id, created_at
            FROM ttl_iis_conclusion_finding_refs_v2
            WHERE workspace_id=:w AND investigation_id=:i AND conclusion_id=:id AND conclusion_version=:v
            ORDER BY finding_id, finding_version
        """), {"w": workspace_id, "i": investigation_id, "id": conclusion_id, "v": conclusion_version}).mappings().all()
        return [dict(row) for row in rows]

    def list_conclusion_materiality(self, workspace_id: int, investigation_id: str,
                                   conclusion_id: str, conclusion_version: int) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT assessment_id, assessment_version, scope_version_id, scope_version_number,
                   assessment, reason_codes_json, rationale, policy_code, policy_version, assessed_at,
                   payload_hash, created_by_user_id, created_at
            FROM ttl_iis_conclusion_materiality_assessments_v2
            WHERE workspace_id=:w AND investigation_id=:i AND conclusion_id=:id AND conclusion_version=:v
            ORDER BY assessed_at, assessment_id, assessment_version
        """), {"w": workspace_id, "i": investigation_id, "id": conclusion_id, "v": conclusion_version}).mappings().all()
        result = []
        for row in rows:
            item = dict(row)
            item["reason_codes"] = self._decode(item.pop("reason_codes_json", None), [])
            result.append(item)
        return result

    def get_finding_versions_for_conclusion(self, *, workspace_id: int, investigation_id: str,
                                            finding_references: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result = []
        for reference in finding_references:
            row = self.db.execute(text("""
                SELECT finding_id, finding_version, workflow_status, scope_version_id, scope_version_number,
                       outcome, payload_hash
                FROM ttl_iis_finding_versions_v2
                WHERE workspace_id=:w AND investigation_id=:i
                  AND finding_id=:fid AND finding_version=:fv
            """), {"w": workspace_id, "i": investigation_id, "fid": reference["finding_id"],
                  "fv": reference["finding_version"]}).mappings().first()
            if row is None:
                raise KeyError("Conclusion finding reference is not present in the same investigation")
            result.append(dict(row))
        return result

    def list_conclusions(self, workspace_id: int, investigation_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """Return latest conclusion versions with lifecycle and case-context projections."""
        rows = self.db.execute(text("""
            SELECT a.conclusion_id, v.conclusion_version, v.title, v.outcome, v.workflow_status,
                   CASE
                     WHEN v.workflow_status='APPROVED' THEN 'APPROVED'
                     WHEN EXISTS (
                       SELECT 1 FROM ttl_iis_conclusion_decisions_v2 d
                       WHERE d.workspace_id=v.workspace_id AND d.investigation_id=v.investigation_id
                         AND d.conclusion_id=v.conclusion_id AND d.conclusion_version=v.conclusion_version
                         AND d.decision='APPROVE'
                     ) THEN 'APPROVED'
                     WHEN EXISTS (
                       SELECT 1 FROM ttl_iis_conclusion_decisions_v2 d
                       WHERE d.workspace_id=v.workspace_id AND d.investigation_id=v.investigation_id
                         AND d.conclusion_id=v.conclusion_id AND d.conclusion_version=v.conclusion_version
                         AND d.decision='RETURN_FOR_REVISION'
                     ) THEN 'RETURNED_FOR_REVISION'
                     WHEN EXISTS (
                       SELECT 1 FROM ttl_iis_conclusion_decisions_v2 d
                       WHERE d.workspace_id=v.workspace_id AND d.investigation_id=v.investigation_id
                         AND d.conclusion_id=v.conclusion_id AND d.conclusion_version=v.conclusion_version
                         AND d.decision='DECLINE_APPROVAL'
                     ) THEN 'DECLINED'
                     WHEN v.workflow_status='UNDER_REVIEW' AND EXISTS (
                       SELECT 1 FROM ttl_iis_conclusion_reviews_v2 r
                       WHERE r.workspace_id=v.workspace_id AND r.investigation_id=v.investigation_id
                         AND r.conclusion_id=v.conclusion_id AND r.conclusion_version=v.conclusion_version
                     ) THEN 'REVIEWED'
                     WHEN v.workflow_status='UNDER_REVIEW' THEN 'SUBMITTED'
                     ELSE v.workflow_status
                   END AS status,
                   ma.assessment AS materiality,
                   c.case_classification AS classification,
                   c.case_classification,
                   v.scope_version_id, v.scope_version_number,
                   v.created_by_user_id, v.created_at, v.payload_hash
            FROM ttl_iis_conclusions_v2 a
            JOIN ttl_iis_conclusion_versions_v2 v
              ON v.workspace_id=a.workspace_id AND v.investigation_id=a.investigation_id AND v.conclusion_id=a.conclusion_id
            JOIN ttl_investigation_cases_v2 c
              ON c.workspace_id=a.workspace_id AND c.investigation_id=a.investigation_id
            LEFT JOIN LATERAL (
                SELECT m.assessment
                FROM ttl_iis_conclusion_materiality_assessments_v2 m
                WHERE m.workspace_id=v.workspace_id AND m.investigation_id=v.investigation_id
                  AND m.conclusion_id=v.conclusion_id AND m.conclusion_version=v.conclusion_version
                ORDER BY m.assessed_at DESC, m.assessment_version DESC, m.assessment_id DESC
                LIMIT 1
            ) ma ON TRUE
            WHERE a.workspace_id=:w AND a.investigation_id=:i
              AND v.conclusion_version=(SELECT MAX(v2.conclusion_version) FROM ttl_iis_conclusion_versions_v2 v2
                 WHERE v2.workspace_id=a.workspace_id AND v2.investigation_id=a.investigation_id AND v2.conclusion_id=a.conclusion_id)
            ORDER BY v.created_at DESC, a.conclusion_id LIMIT :lim
        """), {"w": workspace_id, "i": investigation_id, "lim": max(1, min(int(limit), 250))}).mappings().all()
        results = [dict(row) for row in rows]
        if not results:
            return results

        # A register row represents one permanent conclusion identity. Attach all
        # immutable versions beneath that current row so the UI can show a complete
        # version timeline without duplicating the anchor in the register.
        history_rows = self.db.execute(text("""
            SELECT v.conclusion_id, v.conclusion_version, v.supersedes_version,
                   v.workflow_status, v.outcome, v.scope_version_id,
                   v.scope_version_number, v.created_at, v.updated_at,
                   v.payload_hash,
                   CASE
                     WHEN v.workflow_status='APPROVED' THEN 'APPROVED'
                     WHEN EXISTS (
                       SELECT 1 FROM ttl_iis_conclusion_decisions_v2 d
                       WHERE d.workspace_id=v.workspace_id AND d.investigation_id=v.investigation_id
                         AND d.conclusion_id=v.conclusion_id AND d.conclusion_version=v.conclusion_version
                         AND d.decision='APPROVE'
                     ) THEN 'APPROVED'
                     WHEN EXISTS (
                       SELECT 1 FROM ttl_iis_conclusion_decisions_v2 d
                       WHERE d.workspace_id=v.workspace_id AND d.investigation_id=v.investigation_id
                         AND d.conclusion_id=v.conclusion_id AND d.conclusion_version=v.conclusion_version
                         AND d.decision='RETURN_FOR_REVISION'
                     ) THEN 'RETURNED_FOR_REVISION'
                     WHEN EXISTS (
                       SELECT 1 FROM ttl_iis_conclusion_decisions_v2 d
                       WHERE d.workspace_id=v.workspace_id AND d.investigation_id=v.investigation_id
                         AND d.conclusion_id=v.conclusion_id AND d.conclusion_version=v.conclusion_version
                         AND d.decision='DECLINE_APPROVAL'
                     ) THEN 'DECLINED'
                     WHEN v.workflow_status='UNDER_REVIEW' AND EXISTS (
                       SELECT 1 FROM ttl_iis_conclusion_reviews_v2 r
                       WHERE r.workspace_id=v.workspace_id AND r.investigation_id=v.investigation_id
                         AND r.conclusion_id=v.conclusion_id AND r.conclusion_version=v.conclusion_version
                     ) THEN 'REVIEWED'
                     WHEN v.workflow_status='UNDER_REVIEW' THEN 'SUBMITTED'
                     ELSE v.workflow_status
                   END AS status,
                   ma.assessment AS materiality,
                   COALESCE(rv.review_decisions, '[]'::jsonb) AS review_decisions,
                   COALESCE(dc.approval_decisions, '[]'::jsonb) AS approval_decisions
            FROM ttl_iis_conclusion_versions_v2 v
            LEFT JOIN LATERAL (
                SELECT m.assessment
                FROM ttl_iis_conclusion_materiality_assessments_v2 m
                WHERE m.workspace_id=v.workspace_id AND m.investigation_id=v.investigation_id
                  AND m.conclusion_id=v.conclusion_id AND m.conclusion_version=v.conclusion_version
                ORDER BY m.assessed_at DESC, m.assessment_version DESC, m.assessment_id DESC
                LIMIT 1
            ) ma ON TRUE
            LEFT JOIN LATERAL (
                SELECT jsonb_agg(jsonb_build_object(
                    'review_decision', r.review_decision,
                    'reviewer_user_id', r.reviewer_user_id,
                    'reviewed_at', r.reviewed_at
                ) ORDER BY r.reviewed_at, r.review_id) AS review_decisions
                FROM ttl_iis_conclusion_reviews_v2 r
                WHERE r.workspace_id=v.workspace_id AND r.investigation_id=v.investigation_id
                  AND r.conclusion_id=v.conclusion_id AND r.conclusion_version=v.conclusion_version
            ) rv ON TRUE
            LEFT JOIN LATERAL (
                SELECT jsonb_agg(jsonb_build_object(
                    'decision', d.decision,
                    'approver_user_id', d.approver_user_id,
                    'decided_at', d.decided_at
                ) ORDER BY d.decided_at, d.decision_id) AS approval_decisions
                FROM ttl_iis_conclusion_decisions_v2 d
                WHERE d.workspace_id=v.workspace_id AND d.investigation_id=v.investigation_id
                  AND d.conclusion_id=v.conclusion_id AND d.conclusion_version=v.conclusion_version
            ) dc ON TRUE
            WHERE v.workspace_id=:w AND v.investigation_id=:i
              AND v.conclusion_id = ANY(:ids)
            ORDER BY v.conclusion_id, v.conclusion_version
        """), {
            "w": workspace_id,
            "i": investigation_id,
            "ids": [str(item["conclusion_id"]) for item in results],
        }).mappings().all()

        history_by_id: dict[str, list[dict[str, Any]]] = {}
        for history_row in history_rows:
            version_item = dict(history_row)
            conclusion_id = str(version_item.pop("conclusion_id"))
            history_by_id.setdefault(conclusion_id, []).append(version_item)
        for item in results:
            current_version = int(item["conclusion_version"])
            history = history_by_id.get(str(item["conclusion_id"]), [])
            for version_item in history:
                version_item["is_current"] = int(version_item["conclusion_version"]) == current_version
            item["version_history"] = history
        return results

    @staticmethod
    def _hash(value: Any) -> str:
        import hashlib
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()
