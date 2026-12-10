from __future__ import annotations
import json
from datetime import datetime, timezone
from uuid import uuid4
from typing import Any, Mapping
from sqlalchemy import text

from app.services.investigation_center_v2.contracts.analysis import (
    AnalysisConflict, AnalysisValidationError, canonical_json, normalize_workpaper,
    normalize_discrepancy, normalize_hypothesis_examination, normalize_output_reference,
    normalize_review, sha256_json, validate_workpaper_methodology,
)
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.policies.access_policy import require_case_access
from app.services.investigation_center_v2.policies.analysis_policy import (
    AnalysisPolicyConflict, require_current_analysis_context, require_review_separation,
)
from app.services.investigation_center_v2.projections.analysis_views import build_view
from app.services.investigation_center_v2.repositories.analysis_repository import AnalysisRepository
from app.services.investigation_center_v2.integrations.ucs_analysis import (
    UCSAnalysisAdapter, UCSAnalysisUnavailable, MarketEnvironmentAnalysisAdapter,
)


class InvestigativeAnalysisService:
    VERSION = "1.0.0"

    def __init__(self, db):
        self.db = db
        self.repo = AnalysisRepository(db)

    def _context(self, *, workspace_id: int, investigation_id: str, actor_id: str,
                 purpose: str, action: str, for_update: bool = False):
        access = require_case_access(self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                                     principal_id=str(actor_id), action=action, purpose=purpose)
        case = self.repo.get_case(workspace_id, investigation_id, for_update=for_update)
        scope = self.repo.get_scope(case)
        workplan = self.repo.get_approved_workplan(case, scope)
        require_current_analysis_context(case, scope, workplan)
        return case, scope, workplan, access

    @staticmethod
    def _input_ref_list(normalized: Mapping[str, Any]) -> list[tuple[str, list[str]]]:
        return [("QUESTION", list(normalized["question_ids"])), ("HYPOTHESIS", list(normalized["hypothesis_ids"])),
                ("EVIDENCE_LINK", list(normalized["evidence_link_ids"])), ("TEMPORAL_RECORD", list(normalized["temporal_record_ids"])),
                ("TEMPORAL_RECONSTRUCTION", list(normalized["reconstruction_ids"])), ("HISTORICAL_REPLAY", list(normalized["replay_ids"]))]

    def _validate_input_refs(self, workspace_id: int, investigation_id: str, normalized: Mapping[str, Any]) -> list[dict[str, Any]]:
        refs = []
        for ref_type, ids in self._input_ref_list(normalized):
            rows = self.repo.get_source_refs(workspace_id=workspace_id, investigation_id=investigation_id, ref_type=ref_type, ids=ids)
            found = {str(r["reference_id"]): r for r in rows}
            missing = set(ids) - set(found)
            if missing:
                raise AnalysisValidationError(f"{ref_type} references are not present in this case and workspace: {sorted(missing)[:5]}")
            for ref_id in ids:
                row = found[ref_id]
                refs.append({"reference_type": ref_type, "reference_id": ref_id,
                             "reference_version": row.get("reference_version"), "reference_hash": row.get("reference_hash"),
                             "reference_metadata": {k: row.get(k) for k in ("reference_type", "relationship_type", "canonical_evidence_id") if row.get(k) is not None}})
        return refs

    def create_workpaper(self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict[str, Any]:
        self._context(workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
                      purpose=purpose, action="MANAGE_ANALYSIS", for_update=True)
        normalized = normalize_workpaper(payload)
        case = self.repo.get_case(workspace_id, investigation_id)
        scope = self.repo.get_scope(case)
        workplan = self.repo.get_approved_workplan(case, scope)
        identity = normalized.get("claim_identity")
        if case.get("claim_id") is not None:
            expected = {"claim_id": int(case["claim_id"]), "claim_version": int(case["version_number"]),
                        "composite_snapshot_id": case.get("composite_snapshot_id")}
            if identity != expected:
                raise AnalysisValidationError("Workpaper must use the case's exact canonical UCS claim/version/composite snapshot")
        elif identity is not None:
            raise AnalysisValidationError("Unlinked case cannot introduce a claim identity into an IIS workpaper")
        workplan_row = self.db.execute(text("SELECT workplan_payload_json FROM ttl_iis_workplans_v2 WHERE workspace_id=:w AND investigation_id=:i AND workplan_id=:p"),
                                       {"w": workspace_id, "i": investigation_id, "p": workplan["workplan_id"]}).mappings().first()
        workplan_payload = (workplan_row or {}).get("workplan_payload_json")
        if not isinstance(workplan_payload, Mapping):
            raise AnalysisValidationError("The current approved workplan payload is unavailable")
        validate_workpaper_methodology(normalized, workplan, workplan_payload)
        allowed_questions = set(workplan_payload.get("question_ids", []))
        allowed_hypotheses = set(workplan_payload.get("hypothesis_ids", []))
        if normalized["question_ids"] and not set(normalized["question_ids"]).issubset(allowed_questions):
            raise AnalysisValidationError("Workpaper questions must belong to the current approved workplan")
        if normalized["hypothesis_ids"] and not set(normalized["hypothesis_ids"]).issubset(allowed_hypotheses):
            raise AnalysisValidationError("Workpaper hypotheses must belong to the current approved workplan")
        refs = self._validate_input_refs(workspace_id, investigation_id, normalized)
        safe_ucs = None
        if identity is not None:
            # Read the immutable canonical row for the exact claim version and snapshot.
            # The adapter returns lineage pointers only; metric/certificate/evidence payloads remain in their owners.
            exact_snapshot = UCSAnalysisAdapter.load_exact(
                self.db, workspace_id=workspace_id, claim_id=identity["claim_id"],
                version_number=identity["claim_version"], composite_snapshot_id=identity["composite_snapshot_id"],
            )
            safe_ucs = UCSAnalysisAdapter.extract(
                snapshot=exact_snapshot, workspace_id=workspace_id, claim_id=identity["claim_id"],
                version_number=identity["claim_version"], composite_snapshot_id=identity["composite_snapshot_id"],
            )
            refs.append({
                "reference_type": "UCS_SNAPSHOT",
                "reference_id": identity["composite_snapshot_id"],
                "reference_version": str(identity["claim_version"]),
                "reference_hash": sha256_json(safe_ucs),
                "reference_metadata": {
                    "workspace_id": workspace_id, "claim_id": identity["claim_id"],
                    "claim_version": identity["claim_version"],
                    "composite_snapshot_id": identity["composite_snapshot_id"],
                    "generated_at": safe_ucs.get("generated_at"),
                    "calculation_run_id": safe_ucs.get("calculation_run_id"),
                },
            })
        input_manifest = {
            "claim_identity": identity,
            "scope_version_id": scope["scope_version_id"],
            "scope_version_number": int(scope["scope_version_number"]),
            "mandate_id": scope["mandate_id"], "mandate_version": int(scope["mandate_version"]),
            "workplan_id": workplan["workplan_id"], "workplan_version": int(workplan["version_number"]),
            "reference_ids": refs,
            "canonical_ucs_output_lineage": safe_ucs,
            "assumptions": normalized["assumptions"], "limitations": normalized["limitations"],
        }
        request = {k: v for k, v in normalized.items() if k != "idempotency_key"}
        request_hash = sha256_json({"request": request, "manifest": input_manifest})
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"),
                        {"k": f"iis-analysis-workpaper:{workspace_id}:{investigation_id}:{normalized['idempotency_key']}"})
        existing = self.db.execute(text("""
          SELECT workpaper_id, payload_hash FROM ttl_iis_analysis_workpapers_v2
          WHERE workspace_id=:w AND investigation_id=:i AND idempotency_key=:key
        """), {"w": workspace_id, "i": investigation_id, "key": normalized["idempotency_key"]}).mappings().first()
        if existing:
            if str(existing["payload_hash"]) != request_hash:
                raise AnalysisConflict("Workpaper idempotency key was reused with a different request")
            return self.get_workpaper(workspace_id=workspace_id, investigation_id=investigation_id,
                                      workpaper_id=str(existing["workpaper_id"]), actor_id=actor_id, purpose=purpose)
        workpaper_id = f"iis-analysis:{uuid4()}"
        self.repo.insert_workpaper({
            "workpaper_id": workpaper_id, "workspace_id": workspace_id, "investigation_id": investigation_id,
            "mandate_id": scope["mandate_id"], "mandate_version": int(scope["mandate_version"]),
            "scope_version_id": scope["scope_version_id"], "scope_version_number": int(scope["scope_version_number"]),
            "workplan_id": workplan["workplan_id"], "workplan_version": int(workplan["version_number"]),
            "analysis_code": normalized["analysis_code"], "view_code": normalized["view_code"],
            "title": normalized["title"], "objective": normalized["objective"],
            "question_ids_json": self.repo._json(normalized["question_ids"]),
            "hypothesis_ids_json": self.repo._json(normalized["hypothesis_ids"]),
            "input_manifest_json": self.repo._json(input_manifest),
            "methodology_name": normalized["methodology_name"], "methodology_version": normalized["methodology_version"],
            "payload_hash": request_hash, "idempotency_key": normalized["idempotency_key"],
            "created_by_user_id": str(actor_id),
        })
        self.repo.insert_input_refs(workspace_id=workspace_id, investigation_id=investigation_id,
                                    workpaper_id=workpaper_id,
                                    refs=[dict(r, input_ref_id=f"iis-analysis-input:{uuid4()}") for r in refs])
        # Materialize only exact canonical output identifiers already referenced by this UCS snapshot.
        # Never copy TPS/DAS metrics, TVS scores/certificates, curves or source payloads into IIS.
        if safe_ucs is not None:
            auto_outputs = [
                ("UCS", "CLAIM_SNAPSHOT", safe_ucs["composite_snapshot_id"], str(safe_ucs["version_number"]),
                 {"composite_snapshot_id": safe_ucs["composite_snapshot_id"], "generated_at": safe_ucs.get("generated_at"), "calculation_run_id": safe_ucs.get("calculation_run_id")}),
                ("TPS", "PERFORMANCE_RESULT", safe_ucs["TPS"].get("result_id") or safe_ucs["TPS"].get("output_id") or safe_ucs["TPS"].get("snapshot_id"),
                 str(safe_ucs["TPS"].get("version") or safe_ucs["TPS"].get("engine_version") or "UNSPECIFIED"), safe_ucs["TPS"]),
                ("TVS", "VERIFICATION_CERTIFICATE", safe_ucs["TVS"].get("certificate_id") or safe_ucs["TVS"].get("snapshot_id"),
                 str(safe_ucs["TVS"].get("version") or "UNSPECIFIED"), safe_ucs["TVS"]),
                ("DAS", "DOMAIN_ANALYTICS_RESULT", safe_ucs["DAS"].get("result_id") or safe_ucs["DAS"].get("output_id"),
                 str(safe_ucs["DAS"].get("analytics_version") or safe_ucs["DAS"].get("version") or "UNSPECIFIED"), safe_ucs["DAS"]),
                ("EVIDENCE_REGISTRY", "REGISTRY_SNAPSHOT", safe_ucs["EVIDENCE"].get("snapshot_id"), "UNSPECIFIED", safe_ucs["EVIDENCE"]),
            ]
            for owner, output_type, output_id, output_version, metadata in auto_outputs:
                if not output_id:
                    continue
                safe_meta = {k: v for k, v in metadata.items() if k in {
                    "result_id", "output_id", "certificate_id", "snapshot_id", "registry_snapshot_id",
                    "composite_snapshot_id", "calculation_run_id", "version", "engine_version",
                    "methodology_version", "analytics_version", "generated_at", "calculated_at",
                    "published_at", "publicly_released_at", "limitations", "warnings",
                }}
                self.repo.insert_output_reference({
                    "id": f"iis-analysis-output:{uuid4()}", "w": workspace_id, "i": investigation_id,
                    "p": workpaper_id, "owner": owner, "type": output_type, "output_id": str(output_id),
                    "version": output_version, "snapshot": safe_meta.get("snapshot_id") or safe_meta.get("composite_snapshot_id") or safe_meta.get("registry_snapshot_id"),
                    "engine": safe_meta.get("engine_version"), "method": safe_meta.get("methodology_version"),
                    "calculated": safe_meta.get("calculated_at"),
                    "published": safe_meta.get("publicly_released_at") or safe_meta.get("published_at"),
                    "metadata": self.repo._json(safe_meta), "hash": sha256_json(safe_meta),
                    "key": f"ucs-auto:{owner}:{identity['composite_snapshot_id']}", "actor": str(actor_id),
                })
        event = append_event(self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            aggregate_type="CASE", aggregate_id=investigation_id, event_type="ANALYSIS_WORKPAPER_CREATED",
            payload={"workpaper_id": workpaper_id, "view_code": normalized["view_code"], "payload_hash": request_hash,
                     "scope_version_number": int(scope["scope_version_number"]), "workplan_version": int(workplan["version_number"])},
            actor_id=str(actor_id), correlation_id=str(case.get("correlation_id") or "") or None,
            idempotency_key=f"analysis-workpaper:{normalized['idempotency_key']}")
        self.db.commit()
        result = self.get_workpaper(workspace_id=workspace_id, investigation_id=investigation_id,
                                    workpaper_id=workpaper_id, actor_id=actor_id, purpose=purpose)
        result["event"] = event
        return result

    def _mutable_workpaper(self, *, workspace_id: int, investigation_id: str, workpaper_id: str,
                           actor_id: str, purpose: str, action: str = "MANAGE_ANALYSIS") -> dict[str, Any]:
        self._context(workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
                      purpose=purpose, action=action, for_update=True)
        row = self.repo.get_workpaper(workspace_id, investigation_id, workpaper_id)
        if row["status"] not in {"DRAFT", "RETURNED"}:
            raise AnalysisConflict("Only DRAFT or RETURNED workpapers can be changed")
        return row

    def _validate_discrepancy_sources(self, workspace_id: int, investigation_id: str, ids: list[str]) -> None:
        # Discrepancy references may point to case evidence links, temporal records or output refs.
        found = []
        for table, col in (("ttl_iis_evidence_links_v2", "evidence_link_id"),
                           ("ttl_iis_temporal_records_v2", "temporal_record_id"),
                           ("ttl_iis_analysis_output_refs_v2", "output_reference_id")):
            rows = self.db.execute(text(f"SELECT {col} AS rid FROM {table} WHERE workspace_id=:w AND investigation_id=:i AND {col}=ANY(:ids)"),
                                   {"w": workspace_id, "i": investigation_id, "ids": ids}).mappings().all()
            found.extend(str(r["rid"]) for r in rows)
        missing = set(ids) - set(found)
        if missing:
            raise AnalysisValidationError(f"Discrepancy source references are not linked to this case: {sorted(missing)[:5]}")

    def add_discrepancy(self, *, workspace_id: int, investigation_id: str, workpaper_id: str, payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict[str, Any]:
        self._mutable_workpaper(workspace_id=workspace_id, investigation_id=investigation_id, workpaper_id=workpaper_id,
                                actor_id=actor_id, purpose=purpose)
        item = normalize_discrepancy(payload)
        self._validate_discrepancy_sources(workspace_id, investigation_id, item["source_reference_ids"])
        body = {k: v for k, v in item.items() if k != "idempotency_key"}
        digest = sha256_json(body)
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"),
                        {"k": f"iis-analysis-discrepancy:{workspace_id}:{investigation_id}:{workpaper_id}:{item['idempotency_key']}"})
        existing = self.db.execute(text("SELECT discrepancy_id,payload_hash FROM ttl_iis_analysis_discrepancies_v2 WHERE workspace_id=:w AND investigation_id=:i AND workpaper_id=:p AND idempotency_key=:k"),
                                   {"w": workspace_id,"i": investigation_id,"p": workpaper_id,"k": item["idempotency_key"]}).mappings().first()
        if existing:
            if existing["payload_hash"] != digest: raise AnalysisConflict("Discrepancy idempotency key was reused with a different payload")
            return {"discrepancy_id": existing["discrepancy_id"], "payload_hash": digest, "replayed": True}
        discrepancy_id = f"iis-discrepancy:{uuid4()}"
        self.repo.insert_discrepancy({"id": discrepancy_id,"w": workspace_id,"i": investigation_id,"p": workpaper_id,
            "type": item["discrepancy_type"],"statement": item["statement"],"difference": item["observed_difference"],
            "explanations": self.repo._json(item["alternative_explanations"]),"materiality": item["materiality_context"],
            "limitations": self.repo._json(item["limitations"]),"refs": self.repo._json(item["source_reference_ids"]),
            "hash": digest,"key": item["idempotency_key"],"actor": str(actor_id)})
        append_event(self.db, workspace_id=workspace_id, investigation_id=investigation_id, aggregate_type="CASE", aggregate_id=investigation_id,
                     event_type="ANALYTICAL_DISCREPANCY_RECORDED", payload={"workpaper_id": workpaper_id,"discrepancy_id": discrepancy_id,"payload_hash": digest}, actor_id=str(actor_id))
        self.db.commit()
        return {"discrepancy_id": discrepancy_id, "payload_hash": digest, "replayed": False}

    def examine_hypothesis(self, *, workspace_id: int, investigation_id: str, workpaper_id: str, payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict[str, Any]:
        workpaper = self._mutable_workpaper(workspace_id=workspace_id, investigation_id=investigation_id, workpaper_id=workpaper_id,
                                            actor_id=actor_id, purpose=purpose)
        item = normalize_hypothesis_examination(payload)
        if item["hypothesis_id"] not in set(workpaper.get("hypothesis_ids") or []):
            raise AnalysisValidationError("Hypothesis must be included in this workpaper's exact approved workplan scope")
        self._validate_discrepancy_sources(workspace_id, investigation_id, item["source_reference_ids"])
        body = {k: v for k, v in item.items() if k != "idempotency_key"}
        digest = sha256_json(body)
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"),
                        {"k": f"iis-analysis-examination:{workspace_id}:{investigation_id}:{workpaper_id}:{item['idempotency_key']}"})
        existing = self.db.execute(text("SELECT examination_id,payload_hash FROM ttl_iis_hypothesis_examinations_v2 WHERE workspace_id=:w AND investigation_id=:i AND workpaper_id=:p AND idempotency_key=:k"),
                                   {"w":workspace_id,"i":investigation_id,"p":workpaper_id,"k":item["idempotency_key"]}).mappings().first()
        if existing:
            if existing["payload_hash"] != digest: raise AnalysisConflict("Hypothesis examination idempotency key was reused with a different payload")
            return {"examination_id": existing["examination_id"], "payload_hash": digest, "replayed": True}
        examination_id = f"iis-hypothesis-examination:{uuid4()}"
        self.repo.insert_examination({"id": examination_id,"w":workspace_id,"i":investigation_id,"p":workpaper_id,
            "h":item["hypothesis_id"],"assessment":item["support_assessment"],"basis":item["examination_basis"],
            "reasoning":item["reasoning"],"refs":self.repo._json(item["source_reference_ids"]),
            "limitations":self.repo._json(item["limitations"]),"hash":digest,"key":item["idempotency_key"],"actor":str(actor_id)})
        # Deliberately do not update ttl_iis_hypotheses_v2.hypothesis_state. An examination is not a finding.
        append_event(self.db, workspace_id=workspace_id, investigation_id=investigation_id, aggregate_type="CASE", aggregate_id=investigation_id,
                     event_type="HYPOTHESIS_EXAMINATION_RECORDED", payload={"workpaper_id":workpaper_id,"examination_id":examination_id,"hypothesis_id":item["hypothesis_id"],"support_assessment":item["support_assessment"]}, actor_id=str(actor_id))
        self.db.commit()
        return {"examination_id": examination_id,"payload_hash": digest,"replayed": False,
                "hypothesis_state_mutated": False,"finding_created": False}

    def add_output_reference(self, *, workspace_id: int, investigation_id: str, workpaper_id: str, payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict[str, Any]:
        self._mutable_workpaper(workspace_id=workspace_id, investigation_id=investigation_id, workpaper_id=workpaper_id,
                                actor_id=actor_id, purpose=purpose)
        item = normalize_output_reference(payload)
        case = self.repo.get_case(workspace_id, investigation_id)
        if case.get("claim_id") is None or not case.get("composite_snapshot_id"):
            raise AnalysisValidationError("Canonical analytical output references require an exact case-linked UCS snapshot")
        if item["output_owner"] == "MARKET_ENVIRONMENT":
            # ME is not part of the UCS bundle. Resolve only the caller-supplied exact
            # pre-materialized claim-context snapshot; never materialize or choose latest.
            canonical_meta = MarketEnvironmentAnalysisAdapter.load_exact_claim_context(
                self.db, workspace_id=workspace_id, claim_id=int(case["claim_id"]),
                version_number=int(case["version_number"]), context_snapshot_id=str(item["output_id"]),
            )
            MarketEnvironmentAnalysisAdapter.verify_reference(
                reference=item, canonical=canonical_meta, workspace_id=workspace_id,
                claim_id=int(case["claim_id"]), version_number=int(case["version_number"]),
            )
        else:
            exact_snapshot = UCSAnalysisAdapter.load_exact(
                self.db, workspace_id=workspace_id, claim_id=int(case["claim_id"]),
                version_number=int(case["version_number"]), composite_snapshot_id=str(case["composite_snapshot_id"]),
            )
            safe_ucs = UCSAnalysisAdapter.extract(
                snapshot=exact_snapshot, workspace_id=workspace_id, claim_id=int(case["claim_id"]),
                version_number=int(case["version_number"]), composite_snapshot_id=str(case["composite_snapshot_id"]),
            )
            allowed = {
                ("UCS", "CLAIM_SNAPSHOT"): safe_ucs["composite_snapshot_id"],
                ("TPS", "PERFORMANCE_RESULT"): safe_ucs["TPS"].get("result_id") or safe_ucs["TPS"].get("output_id") or safe_ucs["TPS"].get("snapshot_id"),
                ("TVS", "VERIFICATION_CERTIFICATE"): safe_ucs["TVS"].get("certificate_id") or safe_ucs["TVS"].get("snapshot_id"),
                ("DAS", "DOMAIN_ANALYTICS_RESULT"): safe_ucs["DAS"].get("result_id") or safe_ucs["DAS"].get("output_id"),
                ("EVIDENCE_REGISTRY", "REGISTRY_SNAPSHOT"): safe_ucs["EVIDENCE"].get("snapshot_id"),
            }
            expected_id = allowed.get((item["output_owner"], item["output_type"]))
            if not expected_id or str(item["output_id"]) != str(expected_id):
                raise AnalysisValidationError("Output identifier is not present in the exact canonical UCS snapshot for this case")
            canonical_meta = safe_ucs.get(item["output_owner"], {})
            expected_version = {
                "UCS": str(safe_ucs["version_number"]),
                "TPS": str(safe_ucs["TPS"].get("version") or safe_ucs["TPS"].get("engine_version") or "UNSPECIFIED"),
                "TVS": str(safe_ucs["TVS"].get("version") or "UNSPECIFIED"),
                "DAS": str(safe_ucs["DAS"].get("analytics_version") or safe_ucs["DAS"].get("version") or "UNSPECIFIED"),
                "EVIDENCE_REGISTRY": "UNSPECIFIED",
            }.get(item["output_owner"])
            if item["output_version"] != expected_version:
                raise AnalysisValidationError("Output version does not match the exact canonical UCS snapshot")
            for key, value in item["reference_metadata"].items():
                if key not in canonical_meta or canonical_meta[key] != value:
                    raise AnalysisValidationError("Output lineage metadata must match the exact canonical UCS snapshot")
        body = {k: v for k, v in item.items() if k != "idempotency_key"}
        digest = sha256_json(body)
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"),
                        {"k":f"iis-analysis-output:{workspace_id}:{investigation_id}:{workpaper_id}:{item['idempotency_key']}"})
        existing = self.db.execute(text("SELECT output_reference_id,payload_hash FROM ttl_iis_analysis_output_refs_v2 WHERE workspace_id=:w AND investigation_id=:i AND workpaper_id=:p AND idempotency_key=:k"),
            {"w":workspace_id,"i":investigation_id,"p":workpaper_id,"k":item["idempotency_key"]}).mappings().first()
        if existing:
            if existing["payload_hash"] != digest: raise AnalysisConflict("Canonical output idempotency key reused with a different payload")
            return {"output_reference_id": existing["output_reference_id"],"payload_hash":digest,"replayed":True}
        output_ref_id = f"iis-analysis-output:{uuid4()}"
        self.repo.insert_output_reference({"id":output_ref_id,"w":workspace_id,"i":investigation_id,"p":workpaper_id,
            "owner":item["output_owner"],"type":item["output_type"],"output_id":item["output_id"],"version":item["output_version"],
            "snapshot":item["snapshot_id"],"engine":item["engine_version"],"method":item["methodology_version"],
            "calculated":item["calculated_at"],"published":item["published_at"],
            "metadata":self.repo._json(item["reference_metadata"]),"hash":digest,"key":item["idempotency_key"],"actor":str(actor_id)})
        append_event(self.db, workspace_id=workspace_id, investigation_id=investigation_id, aggregate_type="CASE", aggregate_id=investigation_id,
                     event_type="CANONICAL_ANALYTICAL_OUTPUT_REFERENCED", payload={"workpaper_id":workpaper_id,"output_reference_id":output_ref_id,"output_owner":item["output_owner"],"output_type":item["output_type"],"output_id":item["output_id"],"payload_hash":digest}, actor_id=str(actor_id))
        self.db.commit()
        return {"output_reference_id":output_ref_id,"payload_hash":digest,"replayed":False}

    def submit_workpaper(self, *, workspace_id: int, investigation_id: str, workpaper_id: str, actor_id: str, purpose: str) -> dict[str, Any]:
        workpaper = self._mutable_workpaper(workspace_id=workspace_id, investigation_id=investigation_id, workpaper_id=workpaper_id,
                                            actor_id=actor_id, purpose=purpose)
        if not self.repo.list_workpaper_components(workspace_id, investigation_id, workpaper_id)["input_references"]:
            raise AnalysisConflict("A workpaper requires verified, case-linked input references")
        updated = self.db.execute(text("""
          UPDATE ttl_iis_analysis_workpapers_v2 SET status='SUBMITTED', submitted_by_user_id=:actor,
            submitted_at=NOW(), updated_at=NOW()
          WHERE workspace_id=:w AND investigation_id=:i AND workpaper_id=:p AND status IN ('DRAFT','RETURNED')
          RETURNING workpaper_id,status,submitted_by_user_id,submitted_at,payload_hash
        """), {"actor":str(actor_id),"w":workspace_id,"i":investigation_id,"p":workpaper_id}).mappings().first()
        if updated is None: raise AnalysisConflict("Workpaper changed concurrently; reload before submission")
        append_event(self.db, workspace_id=workspace_id, investigation_id=investigation_id, aggregate_type="CASE", aggregate_id=investigation_id,
                     event_type="ANALYSIS_WORKPAPER_SUBMITTED", payload={"workpaper_id":workpaper_id,"payload_hash":workpaper["payload_hash"]}, actor_id=str(actor_id))
        self.db.commit()
        return dict(updated)

    def review_workpaper(self, *, workspace_id: int, investigation_id: str, workpaper_id: str, payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict[str, Any]:
        case, scope, plan, access = self._context(workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id,purpose=purpose,action="REVIEW_ANALYSIS",for_update=True)
        workpaper = self.repo.get_workpaper(workspace_id, investigation_id, workpaper_id)
        if workpaper["status"] != "SUBMITTED": raise AnalysisConflict("Only submitted analytical workpapers can be independently reviewed")
        item = normalize_review(payload)
        require_review_separation(author_id=str(workpaper["created_by_user_id"]), reviewer_id=str(actor_id),
                                  case_initiator_id=str(case.get("initiated_by_user_id") or "") or None,
                                  reviewer_role=str(access.get("role") or ""))
        review_id = f"iis-analysis-review:{uuid4()}"
        digest = sha256_json({"workpaper_id":workpaper_id,"decision":item["decision"],"rationale":item["rationale"],"reviewer_id":str(actor_id)})
        self.db.execute(text("""
          INSERT INTO ttl_iis_analysis_reviews_v2
          (review_id,workspace_id,investigation_id,workpaper_id,decision,rationale,reviewer_user_id,reviewer_role,payload_hash,created_at)
          VALUES (:id,:w,:i,:p,:d,:r,:actor,:role,:hash,NOW())
        """), {"id":review_id,"w":workspace_id,"i":investigation_id,"p":workpaper_id,"d":item["decision"],
              "r":item["rationale"],"actor":str(actor_id),"role":str(access["role"]),"hash":digest})
        status = "REVIEWED" if item["decision"] == "ACCEPTED" else "RETURNED"
        self.db.execute(text("UPDATE ttl_iis_analysis_workpapers_v2 SET status=:s, reviewed_by_user_id=:a, reviewed_at=NOW(), updated_at=NOW() WHERE workspace_id=:w AND investigation_id=:i AND workpaper_id=:p AND status='SUBMITTED'"),
                        {"s":status,"a":str(actor_id),"w":workspace_id,"i":investigation_id,"p":workpaper_id})
        append_event(self.db, workspace_id=workspace_id, investigation_id=investigation_id, aggregate_type="CASE", aggregate_id=investigation_id,
                     event_type="ANALYSIS_WORKPAPER_REVIEWED", payload={"workpaper_id":workpaper_id,"review_id":review_id,"decision":item["decision"],"status":status}, actor_id=str(actor_id))
        self.db.commit()
        return {"review_id":review_id,"workpaper_id":workpaper_id,"decision":item["decision"],"workpaper_status":status,
                "finding_created":False,"claim_verification_mutated":False}

    def get_workpaper(self, *, workspace_id: int, investigation_id: str, workpaper_id: str, actor_id: str, purpose: str) -> dict[str, Any]:
        self._context(workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
                      purpose=purpose, action="READ_ANALYSIS")
        item = self.repo.get_workpaper(workspace_id, investigation_id, workpaper_id)
        item.update(self.repo.list_workpaper_components(workspace_id, investigation_id, workpaper_id))
        return item

    def list_workpapers(self, *, workspace_id: int, investigation_id: str, actor_id: str, purpose: str, limit: int = 100) -> list[dict[str, Any]]:
        self._context(workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
                      purpose=purpose, action="READ_ANALYSIS")
        return self.repo.list_workpapers(workspace_id, investigation_id, limit)

    @staticmethod
    def _event_payload(value: Any) -> dict[str, Any]:
        if isinstance(value, Mapping):
            return dict(value)
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                return {}
            return dict(parsed) if isinstance(parsed, Mapping) else {}
        return {}

    def _pinned_claim_intelligence_receipt(self, *, workspace_id: int, investigation_id: str,
                                           claim_id: int, claim_version: int,
                                           composite_snapshot_id: str) -> dict[str, Any] | None:
        rows = self.db.execute(text("""
            SELECT event_id, event_sequence, event_hash, occurred_at, payload_json
            FROM ttl_investigation_events_v2
            WHERE workspace_id=:workspace_id
              AND aggregate_type='CASE'
              AND aggregate_id=:investigation_id
              AND event_type='CASE_CLAIM_INTELLIGENCE_SNAPSHOT_PINNED'
              AND payload_json->'claim_identity'->>'claim_id'=:claim_id
              AND payload_json->'claim_identity'->>'claim_version'=:claim_version
              AND payload_json->'claim_identity'->>'composite_snapshot_id'=:snapshot_id
              AND COALESCE(payload_json->'claim_identity'->>'workspace_id', :workspace_id_text)=:workspace_id_text
            ORDER BY event_sequence DESC
            LIMIT 1
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "claim_id": str(int(claim_id)),
            "claim_version": str(int(claim_version)),
            "snapshot_id": str(composite_snapshot_id),
            "workspace_id_text": str(int(workspace_id)),
        }).mappings().all()
        for row in rows:
            payload = self._event_payload(row.get("payload_json"))
            identity = payload.get("claim_identity") if isinstance(payload.get("claim_identity"), Mapping) else {}
            if (
                int(identity.get("claim_id") or 0) == int(claim_id)
                and int(identity.get("claim_version") or 0) == int(claim_version)
                and str(identity.get("composite_snapshot_id") or "") == str(composite_snapshot_id)
                and int(identity.get("workspace_id") or workspace_id) == int(workspace_id)
            ):
                receipt = dict(payload)
                intelligence = receipt.get("claim_intelligence") if isinstance(receipt.get("claim_intelligence"), Mapping) else {}
                from app.services.investigation_center_v2.integrations.claim_intelligence_handoff import _hash as claim_intelligence_hash
                if not receipt.get("claim_intelligence_hash") or claim_intelligence_hash(intelligence) != receipt.get("claim_intelligence_hash"):
                    continue
                receipt["event_reference"] = {
                    "event_id": str(row["event_id"]),
                    "event_sequence": int(row["event_sequence"]),
                    "event_hash": str(row["event_hash"]),
                    "occurred_at": row["occurred_at"].isoformat() if row.get("occurred_at") else None,
                }
                return receipt
        return None

    def _claim_intelligence_signal_reviews(self, *, workspace_id: int, investigation_id: str) -> dict[str, dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT event_id, event_sequence, event_hash, occurred_at, payload_json
            FROM ttl_investigation_events_v2
            WHERE workspace_id=:workspace_id
              AND aggregate_type='CASE'
              AND aggregate_id=:investigation_id
              AND event_type='CLAIM_INTELLIGENCE_SIGNAL_REVIEWED'
            ORDER BY event_sequence
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().all()
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            payload = self._event_payload(row.get("payload_json"))
            signal_id = str(payload.get("signal_id") or "").strip()
            if not signal_id:
                continue
            result[signal_id] = {
                **payload,
                "event_reference": {
                    "event_id": str(row["event_id"]),
                    "event_sequence": int(row["event_sequence"]),
                    "event_hash": str(row["event_hash"]),
                    "occurred_at": row["occurred_at"].isoformat() if row.get("occurred_at") else None,
                },
            }
        return result

    def get_claim_intelligence_context(self, *, workspace_id: int, investigation_id: str,
                                       actor_id: str, purpose: str) -> dict[str, Any]:
        self._context(workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
                      purpose=purpose, action="READ_ANALYSIS")
        case = self.repo.get_case(workspace_id, investigation_id)
        if case.get("claim_id") is None or not case.get("composite_snapshot_id") or case.get("version_number") is None:
            return {
                "context_status": "NO_CANONICAL_CLAIM_LINK",
                "claim_identity": None,
                "claim_intelligence": None,
                "handoff_reviews": {},
                "limitations": ["This investigation is not linked to an exact canonical Claim Library/UCS claim version and composite snapshot."],
            }
        from app.services.investigation_center_v2.integrations.claim_intelligence_handoff import (
            ClaimIntelligenceHandoffAdapter,
            ClaimIntelligenceHandoffUnavailable,
        )
        identity = {
            "workspace_id": int(workspace_id),
            "claim_id": int(case["claim_id"]),
            "claim_version": int(case["version_number"]),
            "composite_snapshot_id": str(case["composite_snapshot_id"]),
        }
        pinned = self._pinned_claim_intelligence_receipt(
            workspace_id=workspace_id, investigation_id=investigation_id,
            claim_id=identity["claim_id"], claim_version=identity["claim_version"],
            composite_snapshot_id=identity["composite_snapshot_id"],
        )
        if pinned:
            receipt = pinned
            context_status = "PINNED_HISTORICAL_RECEIPT"
        else:
            try:
                receipt = ClaimIntelligenceHandoffAdapter.build_receipt_for_exact_snapshot(
                    self.db, workspace_id=workspace_id, claim_id=identity["claim_id"],
                    claim_version=identity["claim_version"],
                    composite_snapshot_id=identity["composite_snapshot_id"],
                )
            except (UCSAnalysisUnavailable, ClaimIntelligenceHandoffUnavailable) as exc:
                return {
                    "context_status": "EXACT_SNAPSHOT_UNAVAILABLE",
                    "claim_identity": identity,
                    "claim_intelligence": None,
                    "handoff_reviews": {},
                    "limitations": [str(exc), "IIS did not substitute a newer claim version or composite snapshot."],
                }
            receipt = dict(receipt)
            receipt["receipt_status"] = "AVAILABLE_NOT_PINNED"
            context_status = "AVAILABLE_NOT_PINNED"
        intelligence = receipt.get("claim_intelligence") if isinstance(receipt.get("claim_intelligence"), Mapping) else None
        return {
            "context_status": context_status,
            "claim_identity": identity,
            "receipt": receipt,
            "claim_intelligence": intelligence,
            "handoff_reviews": self._claim_intelligence_signal_reviews(
                workspace_id=workspace_id, investigation_id=investigation_id
            ),
            "pin_required": context_status == "AVAILABLE_NOT_PINNED",
            "limitations": list((intelligence or {}).get("limitations") or []),
        }

    def pin_claim_intelligence_snapshot(self, *, workspace_id: int, investigation_id: str,
                                        actor_id: str, purpose: str, rationale: str) -> dict[str, Any]:
        self._context(workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
                      purpose=purpose, action="MANAGE_ANALYSIS", for_update=True)
        rationale = str(rationale or "").strip()
        if len(rationale) < 16 or len(rationale) > 4000:
            raise AnalysisValidationError("Snapshot pin rationale must contain between 16 and 4000 characters")
        case = self.repo.get_case(workspace_id, investigation_id)
        if case.get("claim_id") is None or not case.get("composite_snapshot_id") or case.get("version_number") is None:
            raise AnalysisValidationError("A claim-linked case with an exact composite snapshot is required")
        from app.services.investigation_center_v2.integrations.claim_intelligence_handoff import ClaimIntelligenceHandoffAdapter
        identity = {
            "workspace_id": int(workspace_id), "claim_id": int(case["claim_id"]),
            "claim_version": int(case["version_number"]),
            "composite_snapshot_id": str(case["composite_snapshot_id"]),
        }
        existing = self._pinned_claim_intelligence_receipt(
            workspace_id=workspace_id, investigation_id=investigation_id,
            claim_id=identity["claim_id"], claim_version=identity["claim_version"],
            composite_snapshot_id=identity["composite_snapshot_id"],
        )
        if existing:
            return {"receipt": existing, "replayed": True}
        receipt = ClaimIntelligenceHandoffAdapter.build_receipt_for_exact_snapshot(
            self.db, workspace_id=workspace_id, claim_id=identity["claim_id"],
            claim_version=identity["claim_version"], composite_snapshot_id=identity["composite_snapshot_id"],
        )
        receipt["pin_rationale"] = rationale
        event = append_event(
            self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="CASE_CLAIM_INTELLIGENCE_SNAPSHOT_PINNED",
            payload=receipt, actor_id=str(actor_id),
            idempotency_key=sha256_json({"event": "CASE_CLAIM_INTELLIGENCE_SNAPSHOT_PINNED", **identity}),
        )
        self.db.commit()
        receipt["event_reference"] = event
        return {"receipt": receipt, "replayed": False}

    def review_claim_intelligence_signal(self, *, workspace_id: int, investigation_id: str,
                                         signal_id: str, disposition: str, rationale: str,
                                         idempotency_key: str, actor_id: str, purpose: str) -> dict[str, Any]:
        self._context(workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
                      purpose=purpose, action="REVIEW_ANALYSIS", for_update=True)
        signal_id = str(signal_id or "").strip()
        disposition = str(disposition or "").strip().upper()
        rationale = str(rationale or "").strip()
        idempotency_key = str(idempotency_key or "").strip()
        if not signal_id or len(signal_id) > 256:
            raise AnalysisValidationError("A valid Claim Intelligence handoff signal ID is required")
        if disposition not in {"ACCEPT_FOR_INVESTIGATIVE_REVIEW", "DEFER", "DISMISS"}:
            raise AnalysisValidationError("Disposition must be ACCEPT_FOR_INVESTIGATIVE_REVIEW, DEFER or DISMISS")
        if len(rationale) < 16 or len(rationale) > 4000:
            raise AnalysisValidationError("Handoff review rationale must contain between 16 and 4000 characters")
        if len(idempotency_key) < 8 or len(idempotency_key) > 256:
            raise AnalysisValidationError("Idempotency key must contain between 8 and 256 characters")

        case = self.repo.get_case(workspace_id, investigation_id)
        if case.get("claim_id") is None or not case.get("composite_snapshot_id") or case.get("version_number") is None:
            raise AnalysisValidationError("This case has no exact canonical Claim Intelligence snapshot")
        receipt = self._pinned_claim_intelligence_receipt(
            workspace_id=workspace_id, investigation_id=investigation_id,
            claim_id=int(case["claim_id"]), claim_version=int(case["version_number"]),
            composite_snapshot_id=str(case["composite_snapshot_id"]),
        )
        if not receipt:
            raise AnalysisValidationError("Pin the exact Claim Intelligence snapshot to the case before reviewing a handoff signal")
        intelligence = receipt.get("claim_intelligence") if isinstance(receipt.get("claim_intelligence"), Mapping) else {}
        signals = intelligence.get("iis_handoff_signals") if isinstance(intelligence.get("iis_handoff_signals"), list) else []
        signal = next((item for item in signals if isinstance(item, Mapping) and str(item.get("signal_id")) == signal_id), None)
        if signal is None or str(signal.get("boundary") or "").upper() != "HANDOFF_ONLY":
            raise AnalysisValidationError("The requested signal is not present as a HANDOFF_ONLY signal in the exact pinned snapshot")

        payload = {
            "signal_id": signal_id,
            "signal_hash": signal.get("signal_hash"),
            "signal_type": signal.get("signal_type"),
            "materiality": signal.get("materiality"),
            "boundary": "HANDOFF_ONLY",
            "disposition": disposition,
            "rationale": rationale,
            "claim_identity": receipt.get("claim_identity"),
            "snapshot_hash": receipt.get("claim_intelligence_hash"),
            "investigative_question_created": False,
            "finding_created": False,
            "evidence_acquisition_requested": False,
        }
        request_hash = sha256_json(payload)
        existing = self.db.execute(text("""
            SELECT event_id, event_sequence, event_hash, occurred_at, payload_json
            FROM ttl_investigation_events_v2
            WHERE workspace_id=:workspace_id AND aggregate_type='CASE'
              AND aggregate_id=:investigation_id AND idempotency_key=:idempotency_key
            LIMIT 1
        """), {
            "workspace_id": workspace_id, "investigation_id": investigation_id,
            "idempotency_key": idempotency_key,
        }).mappings().first()
        if existing:
            existing_payload = self._event_payload(existing.get("payload_json"))
            if sha256_json(existing_payload) != request_hash:
                raise AnalysisConflict("Claim Intelligence handoff idempotency key was reused with a different decision")
            return {
                "event": existing_payload,
                "event_reference": {
                    "event_id": str(existing["event_id"]),
                    "event_sequence": int(existing["event_sequence"]),
                    "event_hash": str(existing["event_hash"]),
                },
                "replayed": True,
            }
        event = append_event(
            self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="CLAIM_INTELLIGENCE_SIGNAL_REVIEWED",
            payload=payload, actor_id=str(actor_id), idempotency_key=idempotency_key,
        )
        self.db.commit()
        return {"event": payload, "event_reference": event, "replayed": False}

    def get_view(self, *, workspace_id: int, investigation_id: str, view_code: str, actor_id: str, purpose: str) -> dict[str, Any]:
        self._context(workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
                      purpose=purpose, action="READ_ANALYSIS")
        from app.services.investigation_center_v2.domain.analysis import require_view
        view = require_view(view_code)
        data = self.repo.project_inputs(workspace_id, investigation_id)
        outputs = list(data["outputs"])
        case = data["case"]
        if (case.get("claim_id") is not None and case.get("version_number") is not None
                and case.get("composite_snapshot_id")):
            snapshot = UCSAnalysisAdapter.load_exact(
                self.db, workspace_id=workspace_id, claim_id=int(case["claim_id"]),
                version_number=int(case["version_number"]), composite_snapshot_id=str(case["composite_snapshot_id"]),
            )
            safe = UCSAnalysisAdapter.extract(
                snapshot=snapshot, workspace_id=workspace_id, claim_id=int(case["claim_id"]),
                version_number=int(case["version_number"]), composite_snapshot_id=str(case["composite_snapshot_id"]),
            )
            exact_outputs = [
                ("UCS", "CLAIM_SNAPSHOT", safe["composite_snapshot_id"], safe["version_number"], {"composite_snapshot_id": safe["composite_snapshot_id"], "generated_at": safe.get("generated_at"), "calculation_run_id": safe.get("calculation_run_id")}),
                ("TPS", "PERFORMANCE_RESULT", safe["TPS"].get("result_id") or safe["TPS"].get("output_id") or safe["TPS"].get("snapshot_id"), safe["TPS"].get("version") or safe["TPS"].get("engine_version") or "UNSPECIFIED", safe["TPS"]),
                ("TVS", "VERIFICATION_CERTIFICATE", safe["TVS"].get("certificate_id") or safe["TVS"].get("snapshot_id"), safe["TVS"].get("version") or "UNSPECIFIED", safe["TVS"]),
                ("DAS", "DOMAIN_ANALYTICS_RESULT", safe["DAS"].get("result_id") or safe["DAS"].get("output_id"), safe["DAS"].get("analytics_version") or safe["DAS"].get("version") or "UNSPECIFIED", safe["DAS"]),
                ("EVIDENCE_REGISTRY", "REGISTRY_SNAPSHOT", safe["EVIDENCE"].get("snapshot_id"), "UNSPECIFIED", safe["EVIDENCE"]),
            ]
            for owner, output_type, output_id, output_version, metadata in exact_outputs:
                if not output_id:
                    continue
                safe_meta = {k: v for k, v in metadata.items() if k in {
                    "result_id", "output_id", "certificate_id", "snapshot_id", "registry_snapshot_id", "composite_snapshot_id",
                    "calculation_run_id", "version", "engine_version", "methodology_version", "analytics_version",
                    "generated_at", "calculated_at", "published_at", "publicly_released_at", "limitations", "warnings",
                }}
                outputs.append({"output_owner": owner, "output_type": output_type, "output_id": str(output_id),
                    "output_version": str(output_version), "snapshot_id": safe_meta.get("snapshot_id") or safe_meta.get("composite_snapshot_id"),
                    "engine_version": safe_meta.get("engine_version"), "methodology_version": safe_meta.get("methodology_version"),
                    "calculated_at": safe_meta.get("calculated_at"),
                    "published_at": safe_meta.get("publicly_released_at") or safe_meta.get("published_at"),
                    "reference_metadata_json": safe_meta, "lineage_origin": "EXACT_UCS_COMPOSITE_SNAPSHOT"})
        projection = build_view(view, case=case, evidence=data["evidence"], temporal=data["temporal"],
                                outputs=outputs, workpapers=data["workpapers"])
        if (view == "EVIDENCE_CLAIM_CONTEXT" and case.get("claim_id") is not None
                and case.get("version_number") is not None and case.get("composite_snapshot_id")):
            from app.services.investigation_center_v2.integrations.claim_intelligence_handoff import (
                ClaimIntelligenceHandoffAdapter,
                ClaimIntelligenceHandoffUnavailable,
            )
            try:
                claim_intelligence = ClaimIntelligenceHandoffAdapter.project_snapshot(
                    snapshot, workspace_id=workspace_id, claim_id=int(case["claim_id"]),
                    claim_version=int(case["version_number"]),
                    composite_snapshot_id=str(case["composite_snapshot_id"]),
                )
                projection["claim_operations_intelligence"] = claim_intelligence
            except ClaimIntelligenceHandoffUnavailable as exc:
                projection["claim_operations_intelligence"] = {
                    "projection_status": "UNAVAILABLE",
                    "limitations": [str(exc)],
                }
        return projection


__all__ = ["InvestigativeAnalysisService"]
