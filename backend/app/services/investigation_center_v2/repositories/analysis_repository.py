from __future__ import annotations
import json
from typing import Any, Mapping
from sqlalchemy import text


class AnalysisRepository:
    def __init__(self, db): self.db = db

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)

    def get_case(self, workspace_id: int, investigation_id: str, *, for_update: bool = False) -> dict[str, Any]:
        sql = "SELECT * FROM ttl_investigation_cases_v2 WHERE workspace_id=:w AND investigation_id=:i"
        if for_update: sql += " FOR UPDATE"
        row = self.db.execute(text(sql), {"w": workspace_id, "i": investigation_id}).mappings().first()
        if row is None: raise KeyError("Investigation not found")
        return dict(row)

    def get_scope(self, case: Mapping[str, Any]) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT s.scope_version_id, s.version_number AS scope_version_number, s.mandate_id,
                   s.mandate_version, s.status AS scope_status, m.status AS mandate_status,
                   s.scope_hash, m.mandate_hash
            FROM ttl_iis_scope_versions_v2 s
            JOIN ttl_iis_mandates_v2 m ON m.workspace_id=s.workspace_id AND m.investigation_id=s.investigation_id
              AND m.mandate_id=s.mandate_id AND m.mandate_version=s.mandate_version
            WHERE s.workspace_id=:w AND s.investigation_id=:i
              AND s.version_number=:sv AND s.status='APPROVED'
              AND m.mandate_version=:mv AND m.status='APPROVED'
        """), {"w": case["workspace_id"], "i": case["investigation_id"],
              "sv": int(case.get("current_scope_version") or 0), "mv": int(case.get("current_mandate_version") or 0)}).mappings().first()
        if row is None: raise ValueError("Current approved mandate and scope could not be resolved")
        return dict(row)

    def get_approved_workplan(self, case: Mapping[str, Any], scope: Mapping[str, Any]) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT workplan_id, version_number, scope_version_id, status, plan_hash,
                   CAST(:scope_version_number AS INTEGER) AS scope_version_number
            FROM ttl_iis_workplans_v2
            WHERE workspace_id=:w AND investigation_id=:i AND status='APPROVED'
              AND version_number=:v AND scope_version_id=:scope
        """), {"w": case["workspace_id"], "i": case["investigation_id"],
              "v": int(case.get("current_workplan_version") or 0), "scope": scope["scope_version_id"],
              "scope_version_number": int(scope["scope_version_number"])}).mappings().first()
        if row is None: raise ValueError("Current approved IIS-03 workplan could not be resolved")
        return dict(row)

    def get_workpaper(self, workspace_id: int, investigation_id: str, workpaper_id: str) -> dict[str, Any]:
        row = self.db.execute(text("SELECT * FROM ttl_iis_analysis_workpapers_v2 WHERE workspace_id=:w AND investigation_id=:i AND workpaper_id=:p"),
                              {"w": workspace_id, "i": investigation_id, "p": workpaper_id}).mappings().first()
        if row is None: raise KeyError("Analysis workpaper not found")
        data = dict(row)
        for key in ("question_ids_json", "hypothesis_ids_json", "input_manifest_json"):
            value = data.pop(key, None)
            if isinstance(value, str):
                try: data[key.removesuffix("_json")] = json.loads(value)
                except json.JSONDecodeError: data[key.removesuffix("_json")] = None
            else: data[key.removesuffix("_json")] = value
        return data

    def list_workpapers(self, workspace_id: int, investigation_id: str, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT w.workpaper_id, w.analysis_code, w.view_code, w.title, w.status,
                   w.methodology_name, w.methodology_version, w.created_by_user_id,
                   w.created_at, w.submitted_at, w.reviewed_at,
                   c.materiality AS materiality,
                   c.case_classification AS classification
            FROM ttl_iis_analysis_workpapers_v2 w
            JOIN ttl_investigation_cases_v2 c
              ON c.workspace_id=w.workspace_id
             AND c.investigation_id=w.investigation_id
            WHERE w.workspace_id=:w AND w.investigation_id=:i
            ORDER BY created_at DESC, workpaper_id LIMIT :lim
        """), {"w": workspace_id, "i": investigation_id, "lim": max(1, min(limit, 250))}).mappings().all()
        return [dict(r) for r in rows]

    def get_source_refs(self, *, workspace_id: int, investigation_id: str, ref_type: str, ids: list[str]) -> list[dict[str, Any]]:
        if not ids: return []
        tables = {
            "EVIDENCE_LINK": ("ttl_iis_evidence_links_v2", "evidence_link_id", "SELECT evidence_link_id AS reference_id, canonical_evidence_id, evidence_version AS reference_version, evidence_hash AS reference_hash, evidence_type AS reference_type, relationship_type AS relationship_type FROM ttl_iis_evidence_links_v2"),
            "TEMPORAL_RECORD": ("ttl_iis_temporal_records_v2", "temporal_record_id", "SELECT temporal_record_id AS reference_id, NULL::text AS canonical_evidence_id, NULL::integer AS reference_version, payload_hash AS reference_hash, record_type AS reference_type, source_domain AS relationship_type FROM ttl_iis_temporal_records_v2"),
            "TEMPORAL_RECONSTRUCTION": ("ttl_iis_temporal_reconstructions_v2", "reconstruction_id", "SELECT reconstruction_id AS reference_id, NULL::text AS canonical_evidence_id, NULL::integer AS reference_version, payload_hash AS reference_hash, reconstruction_type AS reference_type, epistemic_support AS relationship_type FROM ttl_iis_temporal_reconstructions_v2"),
            "HISTORICAL_REPLAY": ("ttl_iis_historical_replays_v2", "replay_id", "SELECT replay_id AS reference_id, NULL::text AS canonical_evidence_id, NULL::integer AS reference_version, snapshot_hash AS reference_hash, replay_status AS reference_type, knowledge_basis AS relationship_type FROM ttl_iis_historical_replays_v2"),
            "QUESTION": ("ttl_iis_questions_v2", "question_id", "SELECT question_id AS reference_id, NULL::text AS canonical_evidence_id, NULL::integer AS reference_version, record_hash AS reference_hash, question_code AS reference_type, record_status AS relationship_type FROM ttl_iis_questions_v2"),
            "HYPOTHESIS": ("ttl_iis_hypotheses_v2", "hypothesis_id", "SELECT hypothesis_id AS reference_id, NULL::text AS canonical_evidence_id, NULL::integer AS reference_version, record_hash AS reference_hash, hypothesis_code AS reference_type, hypothesis_state AS relationship_type FROM ttl_iis_hypotheses_v2"),
        }
        if ref_type not in tables: raise ValueError("Unsupported analysis input reference type")
        table, col, select = tables[ref_type]
        rows = self.db.execute(text(select + f" WHERE workspace_id=:w AND investigation_id=:i AND {col} = ANY(:ids)"),
                               {"w": workspace_id, "i": investigation_id, "ids": ids}).mappings().all()
        return [dict(r) for r in rows]

    def insert_workpaper(self, values: Mapping[str, Any]) -> None:
        self.db.execute(text("""
            INSERT INTO ttl_iis_analysis_workpapers_v2 (
              workpaper_id, workspace_id, investigation_id, mandate_id, mandate_version,
              scope_version_id, scope_version_number, workplan_id, workplan_version,
              analysis_code, view_code, title, objective, question_ids_json, hypothesis_ids_json,
              input_manifest_json, methodology_name, methodology_version, status,
              payload_hash, idempotency_key, created_by_user_id, created_at
            ) VALUES (
              :workpaper_id, :workspace_id, :investigation_id, :mandate_id, :mandate_version,
              :scope_version_id, :scope_version_number, :workplan_id, :workplan_version,
              :analysis_code, :view_code, :title, :objective, CAST(:question_ids_json AS JSONB),
              CAST(:hypothesis_ids_json AS JSONB), CAST(:input_manifest_json AS JSONB),
              :methodology_name, :methodology_version, 'DRAFT', :payload_hash,
              :idempotency_key, :created_by_user_id, NOW()
            )
        """), dict(values))

    def insert_input_refs(self, *, workspace_id: int, investigation_id: str, workpaper_id: str, refs: list[dict[str, Any]]) -> None:
        for item in refs:
            self.db.execute(text("""
                INSERT INTO ttl_iis_analysis_input_refs_v2
                (input_ref_id, workspace_id, investigation_id, workpaper_id, reference_type,
                 reference_id, reference_version, reference_hash, reference_metadata_json, created_at)
                VALUES (:id,:w,:i,:p,:t,:r,:v,:h,CAST(:m AS JSONB),NOW())
            """), {"id": item["input_ref_id"], "w": workspace_id, "i": investigation_id,
                  "p": workpaper_id, "t": item["reference_type"], "r": item["reference_id"],
                  "v": item.get("reference_version"), "h": item.get("reference_hash"),
                  "m": self._json(item.get("reference_metadata", {}))})

    def list_workpaper_components(self, workspace_id: int, investigation_id: str, workpaper_id: str) -> dict[str, Any]:
        params = {"w": workspace_id, "i": investigation_id, "p": workpaper_id}
        result = {}
        for name, sql in {
            "input_references": "SELECT reference_type, reference_id, reference_version, reference_hash, reference_metadata_json FROM ttl_iis_analysis_input_refs_v2 WHERE workspace_id=:w AND investigation_id=:i AND workpaper_id=:p ORDER BY reference_type, reference_id",
            "discrepancies": "SELECT discrepancy_id, discrepancy_type, statement, observed_difference, alternative_explanations_json, materiality_context, limitations_json, source_reference_ids_json, payload_hash, created_by_user_id, created_at FROM ttl_iis_analysis_discrepancies_v2 WHERE workspace_id=:w AND investigation_id=:i AND workpaper_id=:p ORDER BY created_at, discrepancy_id",
            "hypothesis_examinations": "SELECT examination_id, hypothesis_id, support_assessment, examination_basis, reasoning, source_reference_ids_json, limitations_json, payload_hash, created_by_user_id, created_at FROM ttl_iis_hypothesis_examinations_v2 WHERE workspace_id=:w AND investigation_id=:i AND workpaper_id=:p ORDER BY created_at, examination_id",
            "canonical_outputs": "SELECT output_reference_id, output_owner, output_type, output_id, output_version, snapshot_id, engine_version, methodology_version, calculated_at, published_at, reference_metadata_json, payload_hash, created_by_user_id, created_at FROM ttl_iis_analysis_output_refs_v2 WHERE workspace_id=:w AND investigation_id=:i AND workpaper_id=:p ORDER BY output_owner, output_type, created_at",
            "reviews": "SELECT review_id, decision, rationale, reviewer_user_id, reviewer_role, created_at FROM ttl_iis_analysis_reviews_v2 WHERE workspace_id=:w AND investigation_id=:i AND workpaper_id=:p ORDER BY created_at",
        }.items():
            result[name] = [dict(r) for r in self.db.execute(text(sql), params).mappings().all()]
        return result

    def insert_discrepancy(self, values: Mapping[str, Any]) -> None:
        self.db.execute(text("""
          INSERT INTO ttl_iis_analysis_discrepancies_v2
          (discrepancy_id,workspace_id,investigation_id,workpaper_id,discrepancy_type,statement,
           observed_difference,alternative_explanations_json,materiality_context,limitations_json,
           source_reference_ids_json,payload_hash,idempotency_key,created_by_user_id,created_at)
          VALUES (:id,:w,:i,:p,:type,:statement,:difference,CAST(:explanations AS JSONB),:materiality,
                  CAST(:limitations AS JSONB),CAST(:refs AS JSONB),:hash,:key,:actor,NOW())
        """), dict(values))

    def insert_examination(self, values: Mapping[str, Any]) -> None:
        self.db.execute(text("""
          INSERT INTO ttl_iis_hypothesis_examinations_v2
          (examination_id,workspace_id,investigation_id,workpaper_id,hypothesis_id,support_assessment,
           examination_basis,reasoning,source_reference_ids_json,limitations_json,payload_hash,
           idempotency_key,created_by_user_id,created_at)
          VALUES (:id,:w,:i,:p,:h,:assessment,:basis,:reasoning,CAST(:refs AS JSONB),
                  CAST(:limitations AS JSONB),:hash,:key,:actor,NOW())
        """), dict(values))

    def insert_output_reference(self, values: Mapping[str, Any]) -> None:
        self.db.execute(text("""
          INSERT INTO ttl_iis_analysis_output_refs_v2
          (output_reference_id,workspace_id,investigation_id,workpaper_id,output_owner,output_type,
           output_id,output_version,snapshot_id,engine_version,methodology_version,calculated_at,
           published_at,reference_metadata_json,payload_hash,idempotency_key,created_by_user_id,created_at)
          VALUES (:id,:w,:i,:p,:owner,:type,:output_id,:version,:snapshot,:engine,:method,:calculated,
                  :published,CAST(:metadata AS JSONB),:hash,:key,:actor,NOW())
        """), dict(values))

    def project_inputs(self, workspace_id: int, investigation_id: str) -> dict[str, Any]:
        case = self.get_case(workspace_id, investigation_id)
        evidence = self.db.execute(text("""
          SELECT evidence_link_id, canonical_evidence_id, evidence_version, evidence_type,
                 evidence_hash, relationship_type, independence_status, dependency_group,
                 relevance_rationale, linked_at
          FROM ttl_iis_evidence_links_v2 WHERE workspace_id=:w AND investigation_id=:i
          ORDER BY linked_at DESC LIMIT 500
        """), {"w": workspace_id, "i": investigation_id}).mappings().all()
        temporal = self.db.execute(text("""
          SELECT temporal_record_id, record_type, title, source_domain, event_occurred_at,
                 effective_from, effective_to, observation_period_start, observation_period_end,
                 source_published_at, source_as_of_at, source_vintage_date, acquired_at,
                 registered_at, processed_at, analyzed_at, epistemic_support, evidence_condition,
                 processing_lifecycle, payload_hash
          FROM ttl_iis_temporal_records_v2 WHERE workspace_id=:w AND investigation_id=:i
          ORDER BY event_occurred_at NULLS LAST, created_at LIMIT 1000
        """), {"w": workspace_id, "i": investigation_id}).mappings().all()
        outputs = self.db.execute(text("""
          SELECT output_owner, output_type, output_id, output_version, snapshot_id,
                 engine_version, methodology_version, calculated_at, published_at,
                 reference_metadata_json, payload_hash
          FROM ttl_iis_analysis_output_refs_v2 WHERE workspace_id=:w AND investigation_id=:i
          ORDER BY created_at DESC LIMIT 500
        """), {"w": workspace_id, "i": investigation_id}).mappings().all()
        workpapers = self.list_workpapers(workspace_id, investigation_id, 250)
        return {"case": case, "evidence": [dict(r) for r in evidence],
                "temporal": [dict(r) for r in temporal], "outputs": [dict(r) for r in outputs],
                "workpapers": workpapers}


__all__ = ["AnalysisRepository"]
