from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from app.services.investigation_center_v2.contracts.reporting import (
    ReportContractValidationError,
    normalize_report_approval,
    normalize_report_contract,
    normalize_report_review,
    sha256_json,
)
from app.services.investigation_center_v2.domain.finding_review import (
    require_approver_assignment,
    require_reviewer_assignment,
)
from app.services.investigation_center_v2.domain.reporting import (
    ReportContractConflict,
    next_report_version_status,
    validate_current_approved_scope,
    validate_report_approver_separation,
    validate_report_reviewer_separation,
)
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.policies.access_policy import require_case_access
from app.services.investigation_center_v2.repositories.reporting_repository import ReportRepository
from app.services.investigation_center_v2.repositories.report_assembly_repository import ReportAssemblyRepository


class ReportContractServiceValidationError(ValueError):
    """The proposed report contract is incomplete or inconsistent with IIS source state."""


class ReportContractServiceConflict(ReportContractConflict):
    """The requested report contract operation conflicts with governed IIS state."""


_CLASSIFICATION_RANK = {"INTERNAL": 1, "CONFIDENTIAL": 2, "RESTRICTED": 3}


class ReportContractService:
    """IIS-08-02 report metadata, source snapshot, version and decision contracts.

    Internal approval is a case-governance decision only. It does not grant
    Public Trust Layer publication, allocator disclosure or external delivery.
    """

    VERSION = "1.0.0"

    def __init__(self, db, *, repository: ReportRepository | None = None) -> None:
        self.db = db
        self.repo = repository or ReportRepository(db)

    def _authorized_case(self, *, workspace_id: int, investigation_id: str, actor_id: str,
                         purpose: str, action: str, write: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
        access = require_case_access(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action=action, purpose=purpose,
        )
        case = self.repo.get_case(workspace_id, investigation_id, for_update=write)
        if write:
            authority_status = str(case.get("authority_status") or "").upper()
            if authority_status != "AUTHORIZED":
                raise ReportContractServiceConflict("Investigation reporting requires an authorized IIS mandate")
            if str(case.get("status") or "").upper() in {"CLOSED", "RESOLVED", "CANCELLED"}:
                raise ReportContractServiceConflict("Closed, resolved or cancelled investigations cannot create or decide report contracts")
        return access, case

    def _snapshot(self, *, workspace_id: int, investigation_id: str, case: Mapping[str, Any],
                  scope: Mapping[str, Any], source_references: list[dict[str, Any]]) -> dict[str, Any]:
        self.repo.verify_iis_source_references(workspace_id, investigation_id, source_references, scope)
        stamp = self.repo.get_case_snapshot_stamp(workspace_id, investigation_id)
        if stamp.get("event_hash"):
            case_source_version = str(stamp.get("event_sequence"))
            case_snapshot_ref = str(stamp.get("event_hash"))
            case_snapshot_hash = str(stamp.get("event_hash"))
        else:
            # Legacy cases with no event row are still snapshot-bound to the exact
            # current case identity/state; the hash is computed server-side.
            fallback = {
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "status": str(case.get("status") or ""),
                "authority_status": str(case.get("authority_status") or ""),
                "classification": str(case.get("case_classification") or ""),
                "composite_snapshot_id": case.get("composite_snapshot_id"),
            }
            case_snapshot_hash = sha256_json(fallback)
            case_source_version = "CASE_STATE_1"
            case_snapshot_ref = case_snapshot_hash
        case_reference = {
            "source_domain": "IIS", "object_type": "INVESTIGATION_CASE",
            "canonical_id": investigation_id, "source_version": case_source_version,
            "source_snapshot_ref": case_snapshot_ref, "content_sha256": case_snapshot_hash,
            "relationship": "CONTEXTUALIZES", "scope": "Exact IIS case state at report contract capture",
        }
        scope_reference = {
            "source_domain": "IIS", "object_type": "SCOPE_VERSION",
            "canonical_id": str(scope["scope_version_id"]), "source_version": str(scope["version_number"]),
            "source_snapshot_ref": str(scope["scope_hash"]), "content_sha256": str(scope["scope_hash"]).lower(),
            "relationship": "LIMITS", "scope": "Exact approved investigation scope bound to this report version",
        }
        all_refs = [case_reference, scope_reference, *source_references]
        for reference in all_refs:
            reference["resolution_state"] = (
                "VERIFIED_AGAINST_IIS_CANONICAL_RECORD"
                if reference["source_domain"] == "IIS"
                else "EXTERNAL_CANONICAL_REFERENCE_ONLY"
            )
        all_refs.sort(key=lambda item: (
            item["source_domain"], item["object_type"], item["canonical_id"],
            item["source_version"], item.get("source_snapshot_ref") or "",
        ))
        captured_at = datetime.now(timezone.utc).isoformat()
        body = {
            "snapshot_id": f"iis-report-source-snapshot:{uuid4()}",
            "captured_at": captured_at,
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "case_status": str(case.get("status") or "").upper(),
            "case_classification": str(case.get("case_classification") or "CONFIDENTIAL").upper(),
            "authority_status": str(case.get("authority_status") or "").upper(),
            "case_composite_snapshot_id": case.get("composite_snapshot_id"),
            "scope_version_id": str(scope["scope_version_id"]),
            "scope_version_number": int(scope["version_number"]),
            "scope_hash": str(scope["scope_hash"]).lower(),
            "snapshot_semantics": "IMMUTABLE_SOURCE_REFERENCE_MANIFEST",
            "snapshot_hash_scope": "Snapshot metadata and canonical reference manifest; not a digest of external source payloads",
            "external_reference_validation": "REMAINS_WITH_EACH_CANONICAL_SOURCE_DOMAIN",
            "references": all_refs,
        }
        body["snapshot_sha256"] = sha256_json(body)
        return body

    @staticmethod
    def _stored_contract_matches(version: Mapping[str, Any], normalized_contract: Mapping[str, Any]) -> bool:
        stored = version.get("contract_json")
        if isinstance(stored, str):
            import json
            try:
                stored = json.loads(stored)
            except (TypeError, ValueError):
                return False
        if not isinstance(stored, Mapping):
            return False
        stable = dict(stored)
        stable.pop("source_snapshot", None)
        return sha256_json(stable) == sha256_json(dict(normalized_contract))

    def _normalize_and_snapshot(self, *, payload: Mapping[str, Any], workspace_id: int,
                                investigation_id: str, case: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any], str]:
        try:
            contract = normalize_report_contract(payload)
        except ReportContractValidationError as exc:
            raise ReportContractServiceValidationError(str(exc)) from exc
        scope = self.repo.get_current_approved_scope(workspace_id, investigation_id)
        try:
            validate_current_approved_scope(contract, scope)
        except ReportContractConflict as exc:
            raise ReportContractServiceConflict(str(exc)) from exc
        if _CLASSIFICATION_RANK[contract["classification"]] < _CLASSIFICATION_RANK.get(
            str(case.get("case_classification") or "CONFIDENTIAL").upper(), 2
        ):
            raise ReportContractServiceValidationError("Report classification cannot be less restrictive than its source investigation")
        snapshot = self._snapshot(
            workspace_id=workspace_id, investigation_id=investigation_id,
            case=case, scope=scope, source_references=contract["source_references"],
        )
        snapshot_hash = str(snapshot["snapshot_sha256"])
        contract_payload = {**contract, "source_snapshot": snapshot}
        contract_hash = sha256_json(contract_payload)
        return contract, snapshot, contract_hash

    def create_report(self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any],
                      actor_id: str, purpose: str) -> dict[str, Any]:
        access, case = self._authorized_case(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="MANAGE_REPORTS", write=True,
        )
        contract, snapshot, contract_hash = self._normalize_and_snapshot(
            payload=payload, workspace_id=workspace_id, investigation_id=investigation_id, case=case,
        )
        self.repo.lock_idempotency(workspace_id, investigation_id, "CREATE", contract["idempotency_key"])
        replay = self.repo.find_version_by_idempotency(workspace_id, investigation_id, contract["idempotency_key"])
        if replay:
            if (int(replay["version_number"]) != 1
                    or str(replay["report_type"]).upper() != contract["report_type"]
                    or not self._stored_contract_matches(replay, contract)):
                raise ReportContractServiceConflict("The idempotency key is already bound to a different report operation or contract")
            self.db.commit()
            return self.repo.get_report(workspace_id, investigation_id, str(replay["report_id"]))

        report_id = f"IIS-RPT-{uuid4()}"
        version_values = {
            "workspace_id": workspace_id, "investigation_id": investigation_id,
            "report_id": report_id, "version_number": 1, "supersedes_version": None,
            "scope_version_id": contract["scope_version_id"],
            "scope_version_number": contract["scope_version_number"],
            "title": contract["title"], "purpose": contract["purpose"],
            "audience": contract["audience"], "disclosure_layer": contract["disclosure_layer"],
            "classification": contract["classification"], "layout_id": contract["layout_id"],
            "layout_version": contract["layout_version"], "methodology_json": contract["methodology"],
            "source_snapshot_json": snapshot, "source_snapshot_sha256": snapshot["snapshot_sha256"],
            "contract_json": {**contract, "source_snapshot": snapshot}, "contract_hash": contract_hash,
            "idempotency_key": contract["idempotency_key"], "created_by_user_id": str(actor_id),
            "created_by_assignment_id": str(access["assignment_id"]),
        }
        try:
            self.repo.insert_report({
                "report_id": report_id, "workspace_id": workspace_id,
                "investigation_id": investigation_id, "report_type": contract["report_type"],
                "created_by_user_id": str(actor_id), "created_by_assignment_id": str(access["assignment_id"]),
            })
            self.repo.insert_version(version_values)
            append_event(
                self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                investigation_id=investigation_id, event_type="INVESTIGATION_REPORT_DRAFT_CREATED",
                actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                idempotency_key=f"report-create:{contract['idempotency_key']}",
                payload={"report_id": report_id, "version_number": 1, "report_type": contract["report_type"],
                         "audience": contract["audience"], "disclosure_layer": contract["disclosure_layer"],
                         "contract_hash": contract_hash, "source_snapshot_sha256": snapshot["snapshot_sha256"]},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_report(workspace_id, investigation_id, report_id)

    def create_version(self, *, workspace_id: int, investigation_id: str, report_id: str,
                       payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict[str, Any]:
        access, case = self._authorized_case(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="MANAGE_REPORTS", write=True,
        )
        contract, snapshot, contract_hash = self._normalize_and_snapshot(
            payload=payload, workspace_id=workspace_id, investigation_id=investigation_id, case=case,
        )
        self.repo.lock_idempotency(workspace_id, investigation_id, "VERSION", contract["idempotency_key"])
        replay = self.repo.find_version_by_idempotency(workspace_id, investigation_id, contract["idempotency_key"])
        if replay:
            if str(replay["report_id"]) != report_id or not self._stored_contract_matches(replay, contract):
                raise ReportContractServiceConflict("The idempotency key is already bound to another report or different contract")
            self.db.commit()
            return self.repo.get_report(workspace_id, investigation_id, report_id)
        try:
            report = self.repo.lock_report(workspace_id, investigation_id, report_id)
            if str(report["report_type"]).upper() != contract["report_type"]:
                raise ReportContractServiceValidationError("report_type is immutable for a report identity; create a new report for another type")
            previous_version = int(report["current_version"])
            previous = self.repo.get_version(workspace_id, investigation_id, report_id, previous_version, for_update=True)
            if str(previous["workflow_status"]).upper() not in {"RETURNED", "APPROVED"}:
                raise ReportContractServiceConflict("A new report version can only supersede a returned or approved version")
            version_number = previous_version + 1
            self.repo.insert_version({
                "workspace_id": workspace_id, "investigation_id": investigation_id,
                "report_id": report_id, "version_number": version_number,
                "supersedes_version": previous_version,
                "scope_version_id": contract["scope_version_id"],
                "scope_version_number": contract["scope_version_number"],
                "title": contract["title"], "purpose": contract["purpose"],
                "audience": contract["audience"], "disclosure_layer": contract["disclosure_layer"],
                "classification": contract["classification"], "layout_id": contract["layout_id"],
                "layout_version": contract["layout_version"], "methodology_json": contract["methodology"],
                "source_snapshot_json": snapshot, "source_snapshot_sha256": snapshot["snapshot_sha256"],
                "contract_json": {**contract, "source_snapshot": snapshot}, "contract_hash": contract_hash,
                "idempotency_key": contract["idempotency_key"], "created_by_user_id": str(actor_id),
                "created_by_assignment_id": str(access["assignment_id"]),
            })
            self.repo.update_current_version(workspace_id, investigation_id, report_id, version_number)
            append_event(
                self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                investigation_id=investigation_id, event_type="INVESTIGATION_REPORT_VERSION_CREATED",
                actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                idempotency_key=f"report-version:{contract['idempotency_key']}",
                payload={"report_id": report_id, "version_number": version_number,
                         "supersedes_version": previous_version, "contract_hash": contract_hash,
                         "source_snapshot_sha256": snapshot["snapshot_sha256"]},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_report(workspace_id, investigation_id, report_id)

    def submit_version(self, *, workspace_id: int, investigation_id: str, report_id: str,
                       version_number: int, actor_id: str, purpose: str) -> dict[str, Any]:
        access, case = self._authorized_case(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="MANAGE_REPORTS", write=True,
        )
        try:
            report = self.repo.lock_report(workspace_id, investigation_id, report_id)
            version = self.repo.get_version(workspace_id, investigation_id, report_id, version_number, for_update=True)
            if int(report["current_version"]) != version_number:
                raise ReportContractServiceConflict("Only the current report version can be submitted")
            status = str(version["workflow_status"]).upper()
            if status != "DRAFT":
                # A retry after a successful submit is safe only for the exact
                # actor who submitted this immutable version.
                if str(version.get("submitted_by_user_id") or "") == str(actor_id) and status in {
                    "SUBMITTED", "REVIEW_RECOMMENDED", "RETURNED", "APPROVED", "REJECTED",
                }:
                    self.db.commit()
                    return self.repo.get_report(workspace_id, investigation_id, report_id)
                raise ReportContractServiceConflict("Only an unsubmitted DRAFT report version can be submitted")
            if str(access.get("role") or "").upper() not in {"CASE_LEAD", "CASE_MANAGER", "INVESTIGATOR"}:
                raise ReportContractServiceConflict("Report submission requires an assigned case lead, case manager or investigator")
            assembly_repo = ReportAssemblyRepository(self.db)
            assembled_document = assembly_repo.get_document(
                workspace_id, investigation_id, report_id, version_number
            )
            if assembled_document is None:
                raise ReportContractServiceConflict(
                    "Report submission requires an immutable IIS-08-03 assembled document"
                )
            rendered_artifact = assembly_repo.get_artifact_for_document(
                workspace_id, investigation_id, report_id, version_number,
                str(assembled_document["document_id"]),
            )
            if rendered_artifact is None:
                raise ReportContractServiceConflict(
                    "Report submission requires a verified internal PDF artifact rendered from the exact assembled document"
                )
            if (
                str(assembled_document.get("contract_hash") or "").lower() != str(version["contract_hash"]).lower()
                or str(assembled_document.get("source_snapshot_sha256") or "").lower() != str(version["source_snapshot_sha256"]).lower()
                or str(rendered_artifact.get("document_sha256") or "").lower() != str(assembled_document.get("document_sha256") or "").lower()
                or str(rendered_artifact.get("contract_hash") or "").lower() != str(version["contract_hash"]).lower()
                or str(rendered_artifact.get("source_snapshot_sha256") or "").lower() != str(version["source_snapshot_sha256"]).lower()
            ):
                raise ReportContractServiceConflict(
                    "Report document or PDF artifact is not bound to the exact immutable contract and source snapshot"
                )
            # Database metadata checks are not sufficient: re-read the stored PDF and
            # verify its exact bytes before allowing the report lifecycle transition.
            from app.services.investigation_center_v2.services.report_assembly import ReportAssemblyService

            ReportAssemblyService(self.db).assert_artifact_ready_for_submission(
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                report_id=report_id,
                version_number=version_number,
                expected_contract_hash=str(version["contract_hash"]),
                expected_source_snapshot_sha256=str(version["source_snapshot_sha256"]),
            )
            self.repo.submit_version(
                workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
                version_number=version_number, actor_id=str(actor_id), assignment_id=str(access["assignment_id"]),
            )
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                investigation_id=investigation_id, event_type="INVESTIGATION_REPORT_SUBMITTED",
                actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                payload={"report_id": report_id, "version_number": version_number,
                         "contract_hash": version["contract_hash"], "submitted_by_user_id": str(actor_id),
                         "submitted_by_assignment_id": str(access["assignment_id"])})
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_report(workspace_id, investigation_id, report_id)

    def review_version(self, *, workspace_id: int, investigation_id: str, report_id: str,
                       version_number: int, payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict[str, Any]:
        access, case = self._authorized_case(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="REVIEW_REPORTS", write=True,
        )
        try:
            normalized = normalize_report_review(payload)
        except ReportContractValidationError as exc:
            raise ReportContractServiceValidationError(str(exc)) from exc
        self.repo.lock_idempotency(workspace_id, investigation_id, "REVIEW", normalized["idempotency_key"])
        replay = self.repo.find_review_by_idempotency(workspace_id, investigation_id, normalized["idempotency_key"])
        if replay:
            if (str(replay["report_id"]) != report_id or int(replay["version_number"]) != version_number
                    or str(replay["reviewer_user_id"]) != str(actor_id)
                    or str(replay["decision"]).upper() != normalized["decision"]
                    or str(replay["rationale"]) != normalized["rationale"]):
                raise ReportContractServiceConflict("The review idempotency key is already bound to a different report decision payload")
            self.db.commit()
            return self.repo.get_report(workspace_id, investigation_id, report_id)
        try:
            report = self.repo.lock_report(workspace_id, investigation_id, report_id)
            version = self.repo.get_version(workspace_id, investigation_id, report_id, version_number, for_update=True)
            if int(report["current_version"]) != version_number:
                raise ReportContractServiceConflict("Only the current report version can receive independent review")
            if str(version["workflow_status"]).upper() != "SUBMITTED":
                raise ReportContractServiceConflict("Independent report review requires a SUBMITTED report version")
            review_assignment_id = require_reviewer_assignment(access)
            validate_report_reviewer_separation(
                actor_id=str(actor_id), author_id=str(version["created_by_user_id"]),
                submitter_id=str(version.get("submitted_by_user_id") or "") or None,
                initiator_id=str(case.get("initiated_by_user_id") or "") or None,
            )
            if self.repo.latest_review(workspace_id, investigation_id, report_id, version_number):
                raise ReportContractServiceConflict("This report version already has an independent review record")
            review_id = f"iis-report-review:{uuid4()}"
            review_hash = sha256_json({
                "workspace_id": workspace_id, "investigation_id": investigation_id,
                "report_id": report_id, "version_number": version_number,
                "reviewer_user_id": str(actor_id), "decision": normalized["decision"],
                "rationale": normalized["rationale"], "report_contract_hash": version["contract_hash"],
            })
            self.repo.insert_review({
                "report_review_id": review_id, "workspace_id": workspace_id,
                "investigation_id": investigation_id, "report_id": report_id,
                "version_number": version_number, "reviewer_user_id": str(actor_id),
                "reviewer_assignment_id": review_assignment_id, "decision": normalized["decision"],
                "rationale": normalized["rationale"], "report_contract_hash": version["contract_hash"],
                "review_payload_hash": review_hash, "idempotency_key": normalized["idempotency_key"],
            })
            target = next_report_version_status(str(version["workflow_status"]), normalized["decision"])
            self.repo.update_workflow_status(workspace_id=workspace_id, investigation_id=investigation_id,
                report_id=report_id, version_number=version_number, expected_status="SUBMITTED", target_status=target)
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                investigation_id=investigation_id, event_type="INVESTIGATION_REPORT_INDEPENDENT_REVIEW_RECORDED",
                actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                payload={"report_id": report_id, "version_number": version_number,
                         "review_id": review_id, "decision": normalized["decision"], "review_payload_hash": review_hash})
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_report(workspace_id, investigation_id, report_id)

    def approve_version(self, *, workspace_id: int, investigation_id: str, report_id: str,
                        version_number: int, payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict[str, Any]:
        access, case = self._authorized_case(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="APPROVE_REPORTS", write=True,
        )
        try:
            normalized = normalize_report_approval(payload)
        except ReportContractValidationError as exc:
            raise ReportContractServiceValidationError(str(exc)) from exc
        self.repo.lock_idempotency(workspace_id, investigation_id, "APPROVAL", normalized["idempotency_key"])
        replay = self.repo.find_approval_by_idempotency(workspace_id, investigation_id, normalized["idempotency_key"])
        if replay:
            if (str(replay["report_id"]) != report_id or int(replay["version_number"]) != version_number
                    or str(replay["approver_user_id"]) != str(actor_id)
                    or str(replay["decision"]).upper() != normalized["decision"]
                    or str(replay["rationale"]) != normalized["rationale"]):
                raise ReportContractServiceConflict("The approval idempotency key is already bound to a different report decision payload")
            self.db.commit()
            return self.repo.get_report(workspace_id, investigation_id, report_id)
        try:
            report = self.repo.lock_report(workspace_id, investigation_id, report_id)
            version = self.repo.get_version(workspace_id, investigation_id, report_id, version_number, for_update=True)
            if int(report["current_version"]) != version_number:
                raise ReportContractServiceConflict("Only the current report version can receive final approval")
            if str(version["workflow_status"]).upper() != "REVIEW_RECOMMENDED":
                raise ReportContractServiceConflict("Final approval requires an independent review recommendation")
            approver_assignment_id = require_approver_assignment(access)
            latest_review = self.repo.latest_review(workspace_id, investigation_id, report_id, version_number)
            if not latest_review or str(latest_review["decision"]).upper() != "RECOMMEND_APPROVAL":
                raise ReportContractServiceConflict("The latest independent reviewer must recommend approval")
            validate_report_approver_separation(
                actor_id=str(actor_id), author_id=str(version["created_by_user_id"]),
                reviewer_id=str(latest_review["reviewer_user_id"]),
                submitter_id=str(version.get("submitted_by_user_id") or "") or None,
                initiator_id=str(case.get("initiated_by_user_id") or "") or None,
            )
            approval_id = f"iis-report-approval:{uuid4()}"
            approval_hash = sha256_json({
                "workspace_id": workspace_id, "investigation_id": investigation_id,
                "report_id": report_id, "version_number": version_number,
                "report_review_id": latest_review["report_review_id"],
                "approver_user_id": str(actor_id), "decision": normalized["decision"],
                "rationale": normalized["rationale"], "report_contract_hash": version["contract_hash"],
            })
            self.repo.insert_approval({
                "report_approval_id": approval_id, "workspace_id": workspace_id,
                "investigation_id": investigation_id, "report_id": report_id,
                "version_number": version_number, "report_review_id": latest_review["report_review_id"],
                "approver_user_id": str(actor_id), "approver_assignment_id": approver_assignment_id,
                "decision": normalized["decision"], "rationale": normalized["rationale"],
                "report_contract_hash": version["contract_hash"], "approval_payload_hash": approval_hash,
                "idempotency_key": normalized["idempotency_key"],
            })
            target = next_report_version_status(str(version["workflow_status"]), normalized["decision"])
            self.repo.update_workflow_status(workspace_id=workspace_id, investigation_id=investigation_id,
                report_id=report_id, version_number=version_number,
                expected_status="REVIEW_RECOMMENDED", target_status=target)
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                investigation_id=investigation_id, event_type="INVESTIGATION_REPORT_APPROVAL_DECIDED",
                actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                payload={"report_id": report_id, "version_number": version_number,
                         "approval_id": approval_id, "decision": normalized["decision"],
                         "approval_payload_hash": approval_hash,
                         "publication_authorized": False})
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_report(workspace_id, investigation_id, report_id)

    def get_report(self, *, workspace_id: int, investigation_id: str, report_id: str,
                   actor_id: str, purpose: str) -> dict[str, Any]:
        self._authorized_case(workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="READ_REPORTS", write=False)
        result = self.repo.get_report(workspace_id, investigation_id, report_id)
        result["internal_approval_grants_publication"] = False
        result["publication_status"] = "NOT_AUTHORIZED_BY_IIS_REPORT_APPROVAL"
        return result

    def list_reports(self, *, workspace_id: int, investigation_id: str,
                     actor_id: str, purpose: str, limit: int = 100) -> list[dict[str, Any]]:
        self._authorized_case(workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="READ_REPORTS", write=False)
        return self.repo.list_reports(workspace_id, investigation_id, max(1, min(int(limit), 250)))


__all__ = ["ReportContractService", "ReportContractServiceValidationError", "ReportContractServiceConflict"]
